# SPDX-License-Identifier: AGPL-3.0-or-later
"""The live hub: who is looking at which project, and what reaches them (ADR-038 §3).

One hub per API process. It owns

- the rooms, one per (workspace, project), with the sockets joined to each (`Peer`);
- ONE asyncpg LISTEN connection on `lightwake_live` (data events written by the services at commit)
  and `lightwake_presence` (cursors of the people on other API replicas);
- the presence of the people in this process, in memory only.

NOTIFY is not scoped by row-level security: a socket is authorised when it joins (the route calls
`get_project` with the connecting actor) and the hub only ever forwards an event to the room of the
workspace AND project it names. Nothing about another project crosses a room.

Backpressure, per socket: data (events, joins, leaves, pings) waits in a bounded queue and, if the
client cannot keep up, the socket is closed so it reconnects and refetches; presence is only the
latest state of each peer, so a slow client simply skips the frames it missed.
"""

import asyncio
from collections import deque
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
import json
import time
from typing import Any
import uuid

import asyncpg
import structlog

from lightwake_domain import live
from lightwake_domain.auth import MAX_AGENT_PEER_CHARS, clean_label

log = structlog.get_logger()

# Close codes. 1xxx are the standard ones; 4xxx are ours: a browser treats 4401, 4403 and 4404 as
# final (no reconnect loop) and every other close as «try again with backoff, then refetch».
CLOSE_GOING_AWAY = 1001
CLOSE_TOO_BIG = 1009
CLOSE_TRY_AGAIN = 1013
CLOSE_POLICY = 1008
# Too many sockets for one person in this process: final for the browser, like 4401.
CLOSE_TOO_MANY = 4429
CLOSE_UNAUTHENTICATED = 4401
CLOSE_FORBIDDEN = 4403
CLOSE_NOT_FOUND = 4404
# Access changed: not final; the client reconnects and the route checks `get_project` again.
CLOSE_ACCESS_CHANGED = 4000

# How many colours the clients have for people (`--presence-1` … `--presence-8`, DESIGN.md §6f); the
# server only picks the index (0..7), so no colour value lives here.
PEER_COLORS = live.PEER_COLORS
color_of = live.color_of
PRESENCE_MIN_INTERVAL_S = 0.1  # about 10 updates a second per person
MAX_SELECTION = 50
MAX_ID_CHARS = 64
MAX_NAME_CHARS = 80
MAX_IMAGE_CHARS = 512
MAX_AGENT_NAME_CHARS = 40
MAX_ACTIVITY_LABEL_CHARS = 120
MAX_ACTIVITY_TARGETS = 20
AGENT_STATUSES = frozenset({"working", "idle"})
AGENT_PEER_PREFIX = "agent:"
MAX_AGENTS_PER_ROOM = 32

Send = Callable[[str], Awaitable[None]]
Close = Callable[[int], Awaitable[None]]


@dataclass(frozen=True)
class HubConfig:
    heartbeat_s: float = 25.0
    # A socket that sent nothing (not even a pong) for this long is dead.
    idle_timeout_s: float = 70.0
    max_message_bytes: int = 8192
    max_queue: int = 256
    send_timeout_s: float = 10.0
    presence_ttl_s: float = 70.0
    # An agent (ADR-052) has no socket and no heartbeat: its beacons come with each tool call, so
    # it leaves the room this long after the last one. The client shows «waiting» after ~30 s.
    agent_ttl_s: float = 120.0
    presence_fanout: bool = True


@dataclass(frozen=True)
class PeerInfo:
    """Who a socket is, as the SERVER knows it (never taken from the client)."""

    peer: str
    user: str
    member: str | None
    name: str
    image: str | None
    color: int

    def public(self) -> dict[str, Any]:
        return {
            "peer": self.peer,
            "user": self.user,
            "member": self.member,
            "name": self.name,
            "image": self.image,
            "color": self.color,
        }


def pick_color(identity: str, user: str, taken: dict[str, int]) -> int:
    """The colour of `user` in a project room: their hash colour, or the next free one.

    `taken` maps every person already connected to the room (any replica) to their colour. The
    server decides, once, when the socket joins, so every viewer sees the same colour for the same
    person for as long as they stay; two tabs of one person share it. With all eight in use the
    plain hash colour is reused (a ninth person cannot be told apart by colour, the label still does).
    """
    if user in taken:
        return taken[user]
    start = color_of(identity)
    used = set(taken.values())
    for step in range(PEER_COLORS):
        candidate = (start + step) % PEER_COLORS
        if candidate not in used:
            return candidate
    return start


def clean_state(raw: object) -> dict[str, Any]:
    """The only shape of presence that is ever forwarded. Anything else is dropped."""
    if not isinstance(raw, dict):
        return {}
    out: dict[str, Any] = {}

    def num(v: object) -> float | None:
        return float(v) if isinstance(v, int | float) and not isinstance(v, bool) else None

    if "cursor" in raw:
        c = raw["cursor"]
        if c is None:
            out["cursor"] = None
        elif isinstance(c, dict):
            x, y = num(c.get("x")), num(c.get("y"))
            if x is not None and y is not None:
                out["cursor"] = {"x": x, "y": y}
    if "selection" in raw:
        s = raw["selection"]
        if isinstance(s, list):
            out["selection"] = [
                x[:MAX_ID_CHARS] for x in s[:MAX_SELECTION] if isinstance(x, str) and x
            ]
    if "viewport" in raw:
        v = raw["viewport"]
        if v is None:
            out["viewport"] = None
        elif isinstance(v, dict):
            vx, vy, vz = num(v.get("x")), num(v.get("y")), num(v.get("zoom"))
            if vx is not None and vy is not None and vz is not None and vz > 0:
                out["viewport"] = {"x": vx, "y": vy, "zoom": vz}
    if "editing" in raw:
        e = raw["editing"]
        if e is None:
            out["editing"] = None
        elif (
            isinstance(e, dict) and isinstance(e.get("kind"), str) and isinstance(e.get("id"), str)
        ):
            editing = {"kind": e["kind"][:32], "id": e["id"][:MAX_ID_CHARS]}
            if isinstance(e.get("field"), str) and e["field"]:
                editing["field"] = e["field"][:MAX_ID_CHARS]  # the field being typed in (E71a)
            out["editing"] = editing
    if "page" in raw:
        # which screen of the project they are on («Tabla de planos»), for the people list
        pg = raw["page"]
        if pg is None:
            out["page"] = None
        elif isinstance(pg, str) and pg:
            out["page"] = pg[:32]
    if "moving" in raw:
        # a node being dragged right now: where it is (flow space) and where it came from (E70b)
        mv = raw["moving"]
        if mv is None:
            out["moving"] = None
        elif isinstance(mv, dict) and isinstance(mv.get("id"), str) and mv["id"]:
            x, y = num(mv.get("x")), num(mv.get("y"))
            ox, oy = num(mv.get("fromX")), num(mv.get("fromY"))
            if x is not None and y is not None and ox is not None and oy is not None:
                out["moving"] = {
                    "id": mv["id"][:MAX_ID_CHARS],
                    "x": x,
                    "y": y,
                    "fromX": ox,
                    "fromY": oy,
                }
                if isinstance(mv.get("label"), str) and mv["label"]:
                    out["moving"]["label"] = mv["label"][:32]  # «V5» in «Nora mueve V5»
    if "part" in raw:
        # the part of the board their view is on (1-based order), for «Lienzo · Parte 1»
        pt = raw["part"]
        if pt is None:
            out["part"] = None
        elif isinstance(pt, int) and not isinstance(pt, bool) and 0 <= pt < 10_000:
            out["part"] = pt
    return out


def _clean_text(value: object, limit: int) -> str:
    """Text a remote process chose (a client name, a label): printable, no angle brackets, trimmed.
    It is shown as text by the clients, never as HTML."""
    return clean_label(value, limit) if isinstance(value, str) else ""


def clean_activity(raw: object) -> dict[str, Any] | None:
    """The shape of `state.activity` an agent's beacon may carry (ADR-052), else None."""
    if not isinstance(raw, dict) or raw.get("status") not in AGENT_STATUSES:
        return None
    targets = raw.get("targets")
    return {
        "status": raw["status"],
        "tool": _clean_text(raw.get("tool"), 64),
        "label": _clean_text(raw.get("label"), MAX_ACTIVITY_LABEL_CHARS),
        "targets": [
            t[:MAX_ID_CHARS]
            for t in (targets if isinstance(targets, list) else [])[:MAX_ACTIVITY_TARGETS]
            if isinstance(t, str) and t
        ],
    }


def clean_agent_info(raw: dict[str, Any], peer_id: str, color: int | None) -> dict[str, Any] | None:
    """The `info` of an agent beacon, rebuilt field by field so nothing else gets through."""
    user = raw.get("user")
    behalf = raw.get("onBehalfOf")
    agent = raw.get("agent")
    if not isinstance(user, str) or not isinstance(behalf, dict) or not isinstance(agent, dict):
        return None
    member = behalf.get("member")
    beacon_color = raw.get("color")
    if color is None:
        color = beacon_color if isinstance(beacon_color, int) else color_of(user)
    return {
        "peer": peer_id,
        "kind": "agent",
        "name": _clean_text(raw.get("name"), MAX_AGENT_NAME_CHARS) or "Agent",
        "agent": {
            "kind": agent.get("kind")
            if agent.get("kind") in ("mcp", "assistant", "worker")
            else "mcp",
            "client": _clean_text(agent.get("client"), MAX_AGENT_NAME_CHARS) or "Agent",
        },
        "onBehalfOf": {
            "user": user[:MAX_ID_CHARS],
            "member": member[:MAX_ID_CHARS] if isinstance(member, str) else None,
            "name": _clean_text(behalf.get("name"), MAX_NAME_CHARS) or "?",
        },
        "user": user[:MAX_ID_CHARS],
        "color": int(color) % PEER_COLORS,
        "image": None,
    }


@dataclass
class Peer:
    """One joined socket. `send` and `close` are the socket's own coroutines."""

    info: PeerInfo
    workspace_id: uuid.UUID
    project_id: uuid.UUID
    send: Send
    close: Close
    state: dict[str, Any] = field(default_factory=dict)
    last_seen: float = field(default_factory=time.monotonic)
    # --- outgoing
    control: deque[str] = field(default_factory=deque)
    presence: dict[str, str] = field(default_factory=dict)
    wake: asyncio.Event = field(default_factory=asyncio.Event)
    closing: bool = False
    # --- incoming presence throttle
    sent_at: float = 0.0
    flush_handle: asyncio.TimerHandle | None = None

    @property
    def member_uuid(self) -> uuid.UUID | None:
        return uuid.UUID(self.info.member) if self.info.member else None


@dataclass
class Remote:
    """A person on another API replica, known only by the beacons they publish."""

    info: dict[str, Any]
    state: dict[str, Any]
    expires: float


Room = tuple[uuid.UUID, uuid.UUID]


class Hub:
    def __init__(self, config: HubConfig | None = None, instance_id: str | None = None) -> None:
        self.config = config or HubConfig()
        self.instance_id = instance_id or uuid.uuid4().hex
        self.rooms: dict[Room, dict[str, Peer]] = {}
        self.remotes: dict[Room, dict[str, Remote]] = {}
        self._tasks: set[asyncio.Task[Any]] = set()
        self._listen_dsn: str | None = None
        self._stopping = asyncio.Event()
        self._publisher: asyncpg.Connection | None = None
        self._publish_lock = asyncio.Lock()
        self.listening = asyncio.Event()
        #: runs on every access event, BEFORE sockets are closed: the API drops its cached actors
        #: there, so a reconnect (or the next request) re-reads the person's role and membership
        self.on_access_event: Callable[[], None] | None = None

    # ── lifecycle ───────────────────────────────────────────────────────────

    def start(self, listen_dsn: str) -> None:
        """Starts the listener and the sweeper in the background (the API never waits for them)."""
        self._listen_dsn = listen_dsn
        self._spawn(self._listen_loop())
        self._spawn(self._sweep_loop())

    async def stop(self) -> None:
        self._stopping.set()
        for peer in [p for room in self.rooms.values() for p in room.values()]:
            await self._close_peer(peer, CLOSE_GOING_AWAY)
        for task in list(self._tasks):
            task.cancel()
        await asyncio.gather(*self._tasks, return_exceptions=True)
        if self._publisher is not None and not self._publisher.is_closed():
            await self._publisher.close()

    def _spawn(self, coro: Awaitable[Any]) -> asyncio.Task[Any]:
        task = asyncio.ensure_future(coro)
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    # ── rooms ───────────────────────────────────────────────────────────────

    def peers_in(self, workspace_id: uuid.UUID, project_id: uuid.UUID) -> dict[str, Peer]:
        return self.rooms.get((workspace_id, project_id), {})

    def colors_in(self, workspace_id: uuid.UUID, project_id: uuid.UUID) -> dict[str, int]:
        """person (user id) -> colour, for everyone connected to the room on any replica."""
        room = (workspace_id, project_id)
        out: dict[str, int] = {}
        for r in self.remotes.get(room, {}).values():
            if (
                r.info.get("kind") == "agent"
            ):  # an agent wears its person's colour, it never takes one
                continue
            user, color = r.info.get("user"), r.info.get("color")
            if isinstance(user, str) and isinstance(color, int):
                out[user] = color
        out |= {p.info.user: p.info.color for p in self.rooms.get(room, {}).values()}
        return out

    def sockets_of(self, user: str) -> int:
        """Sockets of one person (auth user id) joined in this process, across every room."""
        return sum(p.info.user == user for peers in self.rooms.values() for p in peers.values())

    def join(self, peer: Peer) -> None:
        room = (peer.workspace_id, peer.project_id)
        others = self.rooms.setdefault(room, {})
        known = [p.info.public() | {"state": p.state} for p in others.values()]
        known += [r.info | {"state": r.state} for r in self.remotes.get(room, {}).values()]
        self._enqueue(
            peer,
            {
                "type": "hello",
                "you": peer.info.public(),
                "peers": known,
                "heartbeat_s": self.config.heartbeat_s,
                # server clock: a reconnecting client asks «what changed since» in THIS time
                "t": int(time.time() * 1000),
            },
        )
        others[peer.info.peer] = peer
        joined = {"type": "joined", "peer": peer.info.public() | {"state": peer.state}}
        for other in list(others.values()):
            if other is not peer:
                self._enqueue(other, joined)
        self._publish_presence(peer, "join")
        self._spawn(self._writer(peer))
        self._spawn(self._pinger(peer))

    def leave(self, peer: Peer) -> None:
        room = (peer.workspace_id, peer.project_id)
        peers = self.rooms.get(room)
        if peers is None or peers.pop(peer.info.peer, None) is None:
            return
        if peer.flush_handle is not None:
            peer.flush_handle.cancel()
        peer.closing = True
        peer.wake.set()
        left = {"type": "left", "peer": peer.info.peer}
        for other in list(peers.values()):
            self._enqueue(other, left)
        if not peers:
            del self.rooms[room]
        self._publish_presence(peer, "left")

    def revoke(
        self,
        member_id: uuid.UUID | str,
        project_id: uuid.UUID | None = None,
        workspace_id: uuid.UUID | None = None,
    ) -> int:
        """Closes every socket of `member_id` (a `members.id`), on one project or, with
        `project_id=None`, on all of them. `workspace_id` restricts it to the rooms of that
        workspace (always passed for an event off the wire: `EVERYONE` must never reach another
        workspace's sockets). THE place where losing access drops live connections:
        the access lane's `access_changed` hook calls `live.emit_access_revoked`, which reaches
        this method in every API process. Returns how many sockets were closed here."""
        wanted = str(member_id)
        dropped = 0
        for (room_workspace, room_project), peers in list(self.rooms.items()):
            if workspace_id is not None and room_workspace != workspace_id:
                continue
            if project_id is not None and room_project != project_id:
                continue
            for peer in list(peers.values()):
                if wanted == live.EVERYONE or peer.info.member == wanted:
                    dropped += 1
                    self._spawn(self._close_peer(peer, CLOSE_ACCESS_CHANGED))
        return dropped

    # ── from the client ─────────────────────────────────────────────────────

    def receive(self, peer: Peer, text: str) -> str | None:
        """Handles one client message. Returns a close reason for a protocol violation."""
        peer.last_seen = time.monotonic()
        if len(text.encode()) > self.config.max_message_bytes:
            return "message too big"
        try:
            msg = json.loads(text)
        except ValueError:
            return None
        if not isinstance(msg, dict):
            return None
        kind = msg.get("type")
        if kind == "ping":
            self._enqueue(peer, {"type": "pong"})
        elif kind == "presence":
            self._on_presence(peer, clean_state(msg))
        return None

    def _on_presence(self, peer: Peer, delta: dict[str, Any]) -> None:
        if not delta:
            return
        peer.state.update(delta)
        now = time.monotonic()
        wait = peer.sent_at + PRESENCE_MIN_INTERVAL_S - now
        if wait <= 0:
            self._flush_presence(peer)
        elif peer.flush_handle is None:  # trailing edge: the last position is never lost
            peer.flush_handle = asyncio.get_running_loop().call_later(
                wait, self._flush_presence, peer
            )

    def _flush_presence(self, peer: Peer) -> None:
        peer.flush_handle = None
        if peer.closing:
            return
        peer.sent_at = time.monotonic()
        message = json.dumps(
            {"type": "presence", "peer": peer.info.peer, "state": peer.state},
            separators=(",", ":"),
        )
        for other in self.peers_in(peer.workspace_id, peer.project_id).values():
            if other is not peer:
                other.presence[peer.info.peer] = message  # latest wins: a slow client skips frames
                other.wake.set()
        self._publish_presence(peer, "state")

    # ── to the client ───────────────────────────────────────────────────────

    def _enqueue(self, peer: Peer, message: dict[str, Any]) -> None:
        if peer.closing:
            return
        if len(peer.control) >= self.config.max_queue:
            # data is never dropped: a client this far behind reconnects and refetches
            self._spawn(self._close_peer(peer, CLOSE_TRY_AGAIN))
            return
        peer.control.append(json.dumps(message, separators=(",", ":")))
        peer.wake.set()

    async def _close_peer(self, peer: Peer, code: int) -> None:
        if peer.closing and code != CLOSE_GOING_AWAY:
            return
        self.leave(peer)
        peer.closing = True
        try:
            await peer.close(code)
        except Exception:  # already closed by the other side
            log.debug("live.close_failed", peer=peer.info.peer)

    async def _writer(self, peer: Peer) -> None:
        """The only task that writes to a socket: data first, then the latest presence frames."""
        try:
            while not peer.closing:
                await peer.wake.wait()
                peer.wake.clear()
                while peer.control and not peer.closing:
                    await self._send(peer, peer.control.popleft())
                if peer.presence and not peer.closing:
                    frames, peer.presence = list(peer.presence.values()), {}
                    for frame in frames:
                        await self._send(peer, frame)
        except TimeoutError, OSError, RuntimeError:
            await self._close_peer(peer, CLOSE_TRY_AGAIN)
        except asyncio.CancelledError:
            raise
        except Exception:  # the socket is gone; leaving cleans the room
            log.debug("live.writer_failed", peer=peer.info.peer, exc_info=True)
            await self._close_peer(peer, CLOSE_TRY_AGAIN)

    async def _send(self, peer: Peer, text: str) -> None:
        async with asyncio.timeout(self.config.send_timeout_s):
            await peer.send(text)

    async def _pinger(self, peer: Peer) -> None:
        """JSON ping every heartbeat (ASGI exposes no ping frames) and the dead-socket sweep."""
        while not peer.closing:
            await asyncio.sleep(self.config.heartbeat_s)
            if peer.closing:
                return
            if time.monotonic() - peer.last_seen > self.config.idle_timeout_s:
                log.info("live.idle_closed", peer=peer.info.peer)
                await self._close_peer(peer, CLOSE_TRY_AGAIN)
                return
            self._enqueue(peer, {"type": "ping", "t": int(time.time() * 1000)})
            self._publish_presence(peer, "state")  # the beacon other replicas expire by

    # ── from Postgres ───────────────────────────────────────────────────────

    def on_event(self, payload: str) -> None:
        """A data event committed by a service (any process). Forwarded only to ITS room."""
        try:
            event = json.loads(payload)
            workspace = uuid.UUID(event["ws"])
            kind = event["kind"]
        except ValueError, KeyError, TypeError:
            log.warning("live.bad_event", payload=payload[:200])
            return
        if kind == live.ACCESS_REVOKED:
            if self.on_access_event is not None:
                self.on_access_event()
            ids = event.get("ids") or []
            project = uuid.UUID(event["project"]) if event.get("project") else None
            for member in ids:
                self.revoke(member, project, workspace)
            return
        if kind == live.NOTIFICATION:
            self._deliver_notification(workspace, event)
            return
        if not event.get("project"):
            return
        try:
            room = (workspace, uuid.UUID(event["project"]))
        except ValueError:
            return
        message = {
            "type": "event",
            "id": event.get("id"),
            "kind": kind,
            "ids": event.get("ids"),
            "by": event.get("by"),
            "via": event.get("via"),
        }
        agent = event.get("agent")
        if isinstance(agent, dict) and isinstance(agent.get("peer"), str):
            message["agent"] = {
                "peer": agent["peer"][:MAX_AGENT_PEER_CHARS],
                "name": _clean_text(agent.get("name"), MAX_AGENT_NAME_CHARS) or "Agent",
            }
        for peer in list(self.rooms.get(room, {}).values()):
            self._enqueue(peer, message)

    def _deliver_notification(self, workspace: uuid.UUID, event: dict[str, Any]) -> None:
        """A notification arrived for ONE person (`ids[0]` is their `members.id`): every socket of
        theirs in this workspace gets it, whatever project it is on, and nobody else's does. The
        event carries ids only; the bell asks again for the list, which is filtered by access."""
        ids = event.get("ids") or []
        if not ids:
            return
        message = {
            "type": "event",
            "id": event.get("id"),
            "kind": live.NOTIFICATION,
            "ids": ids[1:],
            "by": None,
            "via": event.get("via"),
        }
        wanted = str(ids[0])
        for (room_workspace, _project), peers in list(self.rooms.items()):
            if room_workspace != workspace:
                continue
            for peer in list(peers.values()):
                if peer.info.member == wanted:
                    self._enqueue(peer, message)

    def on_presence(self, payload: str) -> None:
        """Presence from a peer on ANOTHER replica (ours is delivered directly)."""
        try:
            body = json.loads(payload)
            if body["inst"] == self.instance_id:
                return
            room = (uuid.UUID(body["ws"]), uuid.UUID(body["project"]))
            peer_id = str(body["peer"])
        except ValueError, KeyError, TypeError:
            return
        remotes = self.remotes.setdefault(room, {})
        locals_ = list(self.rooms.get(room, {}).values())
        if body.get("op") == "left":
            if remotes.pop(peer_id, None) is not None:
                for p in locals_:
                    self._enqueue(p, {"type": "left", "peer": peer_id})
            if not remotes:
                self.remotes.pop(room, None)
            return
        info, raw_state = body.get("info"), body.get("state")
        if not isinstance(info, dict):
            return
        state = clean_state(raw_state)  # a person: never an `activity`
        ttl = self.config.presence_ttl_s
        if info.get("kind") == "agent":
            # ADR-052: the only door for `activity` and `kind=agent` is a beacon from a server
            # process (this channel). Rebuilt field by field; wears its person's current colour.
            if not peer_id.startswith(AGENT_PEER_PREFIX) or len(peer_id) > MAX_AGENT_PEER_CHARS:
                return
            agents_here = sum(1 for r in remotes.values() if r.info.get("kind") == "agent")
            if peer_id not in remotes and agents_here >= MAX_AGENTS_PER_ROOM:
                return  # one grant cannot fill a room with made-up sessions
            taken = self.colors_in(*room).get(str(info.get("user")))
            cleaned = clean_agent_info(info, peer_id, taken)
            if cleaned is None:
                return
            info, ttl = cleaned, self.config.agent_ttl_s
            activity = clean_activity(
                raw_state.get("activity") if isinstance(raw_state, dict) else None
            )
            state = {"activity": activity} if activity else {}
        existing = remotes.get(peer_id)
        remote = Remote(info=info, state=state, expires=time.monotonic() + ttl)
        remotes[peer_id] = remote
        if existing is None:
            for p in locals_:
                self._enqueue(p, {"type": "joined", "peer": info | {"state": state}})
        else:
            frame = json.dumps(
                {"type": "presence", "peer": peer_id, "state": state}, separators=(",", ":")
            )
            for p in locals_:
                p.presence[peer_id] = frame
                p.wake.set()

    def resync(self) -> None:
        """Events may have been lost while the listener was away: tell every client to refetch."""
        for peers in list(self.rooms.values()):
            for peer in list(peers.values()):
                self._enqueue(peer, {"type": "resync"})

    def sweep(self, now: float | None = None) -> None:
        """Drops the remote peers (people on other replicas, agents) whose beacons stopped."""
        now = time.monotonic() if now is None else now
        for room, remotes in list(self.remotes.items()):
            for peer_id, remote in list(remotes.items()):
                if remote.expires <= now:
                    del remotes[peer_id]
                    for p in self.rooms.get(room, {}).values():
                        self._enqueue(p, {"type": "left", "peer": peer_id})
            if not remotes:
                self.remotes.pop(room, None)

    async def _sweep_loop(self) -> None:
        while not self._stopping.is_set():
            await asyncio.sleep(5)
            self.sweep()

    async def _listen_loop(self) -> None:
        """One LISTEN connection per process, reconnecting with backoff."""
        assert self._listen_dsn is not None
        delay, connected_before = 1.0, False
        while not self._stopping.is_set():
            lost = asyncio.Event()
            conn: asyncpg.Connection | None = None
            try:
                conn = await asyncpg.connect(self._listen_dsn)
                conn.add_termination_listener(lambda _c, lost=lost: lost.set())
                await conn.add_listener(
                    live.CHANNEL, lambda _c, _p, _ch, payload: self.on_event(payload)
                )
                if self.config.presence_fanout:
                    await conn.add_listener(
                        live.PRESENCE_CHANNEL,
                        lambda _c, _p, _ch, payload: self.on_presence(payload),
                    )
                log.info("live.listening", channel=live.CHANNEL)
                self.listening.set()
                if connected_before:
                    self.resync()  # events may have fallen in the gap
                connected_before, delay = True, 1.0
                waits = [
                    asyncio.ensure_future(lost.wait()),
                    asyncio.ensure_future(self._stopping.wait()),
                ]
                await asyncio.wait(waits, return_when=asyncio.FIRST_COMPLETED)
                for w in waits:
                    w.cancel()
            except (OSError, asyncpg.PostgresError) as exc:
                log.warning("live.listen_failed", error=str(exc))
            finally:
                self.listening.clear()
                if conn is not None and not conn.is_closed():
                    await conn.close()
            if self._stopping.is_set():
                return
            await asyncio.sleep(delay)
            delay = min(delay * 2, 30.0)

    # ── to Postgres (presence across replicas) ──────────────────────────────

    def _publish_presence(self, peer: Peer, op: str) -> None:
        if not self.config.presence_fanout or self._listen_dsn is None:
            return
        body: dict[str, Any] = {
            "inst": self.instance_id,
            "ws": str(peer.workspace_id),
            "project": str(peer.project_id),
            "peer": peer.info.peer,
            "op": op,
        }
        if op != "left":
            body["info"] = peer.info.public()
            body["state"] = peer.state
        raw = json.dumps(body, separators=(",", ":"))
        if len(raw.encode()) >= 7500:  # NOTIFY's limit is 8000: shrink the biggest part
            body["state"] = {k: v for k, v in peer.state.items() if k != "selection"}
            raw = json.dumps(body, separators=(",", ":"))
        self._spawn(self._notify(raw))

    async def _notify(self, raw: str) -> None:
        async with self._publish_lock:
            try:
                if self._publisher is None or self._publisher.is_closed():
                    assert self._listen_dsn is not None
                    self._publisher = await asyncpg.connect(self._listen_dsn)
                await self._publisher.execute(
                    "SELECT pg_notify($1, $2)", live.PRESENCE_CHANNEL, raw
                )
            except OSError, asyncpg.PostgresError:
                self._publisher = None  # presence is best effort: the next beacon reconnects
