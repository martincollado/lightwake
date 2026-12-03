# SPDX-License-Identifier: AGPL-3.0-or-later
"""The hub without sockets or a database: routing, backpressure and what presence may carry."""

import asyncio
import json
import time
import uuid

from lightwake_api.live.hub import (
    CLOSE_ACCESS_CHANGED,
    CLOSE_TRY_AGAIN,
    MAX_AGENTS_PER_ROOM,
    MAX_SELECTION,
    Hub,
    HubConfig,
    Peer,
    PeerInfo,
    clean_state,
    color_of,
    pick_color,
)
from lightwake_domain import live

WS, OTHER_WS = uuid.uuid4(), uuid.uuid4()
P1, P2 = uuid.uuid4(), uuid.uuid4()


class Wire:
    """A fake socket: records frames, can be slowed down, remembers how it was closed."""

    def __init__(self, delay: float = 0.0) -> None:
        self.frames: list[dict] = []
        self.closed: int | None = None
        self.delay = delay

    async def send(self, text: str) -> None:
        if self.delay:
            await asyncio.sleep(self.delay)
        self.frames.append(json.loads(text))

    async def close(self, code: int) -> None:
        self.closed = code

    def of(self, kind: str) -> list[dict]:
        return [f for f in self.frames if f["type"] == kind]


def peer(hub: Hub, name: str, *, ws=WS, project=P1, member=None, delay=0.0) -> tuple[Peer, Wire]:
    wire = Wire(delay)
    info = PeerInfo(
        peer=name, user=name, member=member or str(uuid.uuid4()), name=name, image=None, color=0
    )
    p = Peer(info=info, workspace_id=ws, project_id=project, send=wire.send, close=wire.close)
    hub.join(p)
    return p, wire


def event(project=P1, ws=WS, kind=live.SHOTS, ids=None) -> str:
    return json.dumps(
        {"v": 1, "id": str(uuid.uuid7()), "ws": str(ws), "project": str(project) if project else None, "kind": kind,
         "ids": ids, "by": "u", "via": "web"}
    )  # fmt: skip


async def settle() -> None:
    await asyncio.sleep(0.05)


async def test_an_event_only_reaches_the_room_it_names():
    hub = Hub()
    _, mine = peer(hub, "mine")
    _, other_project = peer(hub, "other-project", project=P2)
    _, other_workspace = peer(hub, "other-workspace", ws=OTHER_WS)  # same project id, other tenant
    hub.on_event(event())
    await settle()
    assert [e["kind"] for e in mine.of("event")] == [live.SHOTS]
    assert other_project.of("event") == []
    assert other_workspace.of("event") == []
    await hub.stop()


async def test_a_malformed_event_is_ignored():
    hub = Hub()
    _, mine = peer(hub, "mine")
    for junk in ("not json", "{}", json.dumps({"ws": "x", "kind": "shots", "project": "y"})):
        hub.on_event(junk)
    await settle()
    assert mine.of("event") == []
    await hub.stop()


async def test_events_without_a_project_reach_nobody():
    hub = Hub()
    _, mine = peer(hub, "mine")
    hub.on_event(json.dumps({"ws": str(WS), "project": None, "kind": "marker", "ids": None}))
    await settle()
    assert mine.of("event") == []
    await hub.stop()


async def test_a_slow_client_skips_presence_but_never_data():
    hub = Hub(HubConfig(max_queue=1000))
    slow, wire = peer(hub, "slow", delay=0.004)
    other, _ = peer(hub, "other")
    for n in range(200):
        other.state = {"cursor": {"x": n, "y": n}}
        hub._flush_presence(other)
        hub.on_event(event(ids=[str(n)]))
    await asyncio.sleep(2.5)
    assert len(wire.of("event")) == 200  # every data event arrived, in order
    assert [e["ids"] for e in wire.of("event")] == [[str(n)] for n in range(200)]
    frames = wire.of("presence")
    assert 1 <= len(frames) < 200  # presence is latest-wins: the missed frames were dropped
    assert frames[-1]["state"]["cursor"] == {"x": 199, "y": 199}
    assert slow.control == type(slow.control)()  # nothing left waiting
    await hub.stop()


async def test_a_client_that_cannot_keep_up_with_data_is_closed_to_resync():
    hub = Hub(HubConfig(max_queue=5, send_timeout_s=5))
    _, wire = peer(hub, "stuck", delay=0.5)
    for n in range(20):
        hub.on_event(event(ids=[str(n)]))
    await asyncio.sleep(0.1)
    assert wire.closed == CLOSE_TRY_AGAIN
    assert hub.rooms == {}
    await hub.stop()


async def test_presence_from_another_replica_joins_updates_and_expires():
    hub = Hub(HubConfig(presence_ttl_s=0.01))
    _, wire = peer(hub, "here")
    remote = {
        "inst": "another-replica", "ws": str(WS), "project": str(P1), "peer": "far", "op": "state",
        "info": {"peer": "far", "name": "Far", "member": None, "user": "u", "image": None, "color": 3},
        "state": {"cursor": {"x": 1, "y": 2}},
    }  # fmt: skip
    hub.on_presence(json.dumps(remote))
    await settle()
    assert wire.of("joined")[0]["peer"]["name"] == "Far"
    hub.on_presence(json.dumps(remote | {"state": {"cursor": {"x": 5, "y": 6}}}))
    await settle()
    assert wire.of("presence")[-1]["state"]["cursor"] == {"x": 5.0, "y": 6.0}
    # its own echo is ignored
    hub.on_presence(json.dumps(remote | {"inst": hub.instance_id, "peer": "me-again"}))
    # a newcomer is told about the remote person in its hello
    _, late = peer(hub, "late")
    await settle()
    assert [p["peer"] for p in late.of("hello")[0]["peers"]].count("far") == 1
    hub.on_presence(json.dumps(remote | {"op": "left"}))
    await settle()
    assert wire.of("left")[-1]["peer"] == "far"
    await hub.stop()


async def test_presence_of_another_project_is_not_shown():
    hub = Hub()
    _, wire = peer(hub, "here")
    foreign = {
        "inst": "x", "ws": str(WS), "project": str(P2), "peer": "far", "op": "state",
        "info": {"peer": "far", "name": "Far", "color": 0}, "state": {},
    }  # fmt: skip
    hub.on_presence(json.dumps(foreign))
    await settle()
    assert wire.of("joined") == []
    await hub.stop()


async def test_revoke_closes_only_that_member_on_that_project():
    hub = Hub()
    member = str(uuid.uuid4())
    _, a = peer(hub, "a", member=member)
    _, b = peer(hub, "b", member=member, project=P2)
    _, c = peer(hub, "c")
    assert hub.revoke(member, P1) == 1
    await settle()
    assert a.closed == CLOSE_ACCESS_CHANGED
    assert b.closed is None
    assert c.closed is None
    assert hub.revoke(member) == 1  # everywhere
    await settle()
    assert b.closed == CLOSE_ACCESS_CHANGED
    await hub.stop()


def access_event(ws, ids, project=None) -> str:
    return json.dumps(
        {"v": 1, "id": str(uuid.uuid7()), "ws": str(ws), "project": str(project) if project else None,
         "kind": live.ACCESS_REVOKED, "ids": ids, "by": "u", "via": "web"}
    )  # fmt: skip


async def test_revoke_everyone_only_touches_the_rooms_of_its_workspace():
    hub = Hub()
    _, mine = peer(hub, "mine")
    _, mine_elsewhere = peer(hub, "mine-elsewhere", project=P2)
    _, other_workspace = peer(hub, "other-workspace", ws=OTHER_WS)  # same project id, other tenant
    hub.on_event(access_event(WS, [live.EVERYONE]))
    await settle()
    assert mine.closed == CLOSE_ACCESS_CHANGED
    assert mine_elsewhere.closed == CLOSE_ACCESS_CHANGED
    assert other_workspace.closed is None
    hub.on_event(access_event(OTHER_WS, [live.EVERYONE], P1))  # one project of the OTHER workspace
    await settle()
    assert other_workspace.closed == CLOSE_ACCESS_CHANGED
    await hub.stop()


async def test_an_access_event_drops_cached_actors_before_closing_sockets():
    hub = Hub()
    order: list[str] = []
    hub.on_access_event = lambda: order.append("cache dropped")
    member = str(uuid.uuid4())
    _, wire = peer(hub, "a", member=member)
    original = wire.close

    async def closing(code: int) -> None:
        order.append("socket closed")
        await original(code)

    hub.rooms[(WS, P1)]["a"].close = closing
    hub.on_event(access_event(WS, [member]))
    hub.on_event(event())  # a data event is not an access change
    await settle()
    assert order == ["cache dropped", "socket closed"]
    await hub.stop()


async def test_a_member_revocation_is_scoped_by_workspace_and_project():
    hub = Hub()
    member = str(uuid.uuid4())
    _, a = peer(hub, "a", member=member)
    _, b = peer(hub, "b", member=member, project=P2)
    _, elsewhere = peer(hub, "c", member=member, ws=OTHER_WS)  # impossible id clash, but scoped
    hub.on_event(access_event(WS, [member], P1))
    await settle()
    assert (a.closed, b.closed, elsewhere.closed) == (CLOSE_ACCESS_CHANGED, None, None)
    assert hub.revoke(member, workspace_id=WS) == 1  # b only: a already closed and left
    await settle()
    assert b.closed == CLOSE_ACCESS_CHANGED and elsewhere.closed is None
    await hub.stop()


async def test_resync_is_sent_to_everyone():
    hub = Hub()
    _, a = peer(hub, "a")
    _, b = peer(hub, "b", project=P2)
    hub.resync()
    await settle()
    assert len(a.of("resync")) == len(b.of("resync")) == 1
    await hub.stop()


def test_clean_state_keeps_only_the_known_shape():
    assert clean_state("nope") == {}
    assert clean_state({"cursor": {"x": "1", "y": 2}}) == {}
    assert clean_state({"cursor": {"x": True, "y": 2}}) == {}
    assert clean_state({"cursor": None, "editing": None, "viewport": None}) == {
        "cursor": None,
        "editing": None,
        "viewport": None,
    }
    big = clean_state({"selection": [f"n{i}" for i in range(500)] + [1, None, ""]})
    assert len(big["selection"]) == MAX_SELECTION
    assert clean_state({"viewport": {"x": 1, "y": 2, "zoom": 0}}) == {}
    assert clean_state({"editing": {"kind": "shot"}}) == {}
    assert clean_state({"script": "<b>", "html": 1}) == {}


def test_a_person_has_one_colour_everywhere():
    ident = str(uuid.uuid4())
    assert color_of(ident) == color_of(ident)
    assert {color_of(str(uuid.uuid4())) for _ in range(200)} == set(range(8))


def test_colour_is_the_hash_one_or_the_next_free_and_stable_per_person():
    ident = str(uuid.uuid4())
    start = color_of(ident)
    assert pick_color(ident, "me", {}) == start
    # taken by someone else: the next free one, wrapping round
    assert pick_color(ident, "me", {"other": start}) == (start + 1) % 8
    taken = {f"u{i}": (start + i) % 8 for i in range(3)}
    assert pick_color(ident, "me", taken) == (start + 3) % 8
    # a second tab of the same person keeps their colour
    assert pick_color(ident, "me", {"me": 5, "other": start}) == 5
    # everyone different while there are colours left
    seen: dict[str, int] = {}
    for n in range(8):
        seen[f"u{n}"] = pick_color(str(uuid.uuid4()), f"u{n}", seen)
    assert sorted(seen.values()) == list(range(8))
    # a ninth person falls back to the hash colour
    assert pick_color(ident, "ninth", seen) == start


async def test_colours_in_a_room_cover_local_and_other_replicas():
    hub = Hub(HubConfig())
    p, _ = peer(hub, "here")
    hub.on_presence(
        json.dumps(
            {
                "inst": "x",
                "ws": str(WS),
                "project": str(P1),
                "peer": "far",
                "op": "state",
                "info": {
                    "peer": "far",
                    "name": "F",
                    "member": None,
                    "user": "u9",
                    "image": None,
                    "color": 4,
                },
                "state": {},
            }
        )
    )
    got = hub.colors_in(p.workspace_id, p.project_id)
    assert got["u9"] == 4 and got[p.info.user] == p.info.color


def test_clean_state_keeps_page_field_and_a_move_and_drops_junk():
    assert clean_state({"page": "shots"}) == {"page": "shots"}
    assert clean_state({"page": 3, "moving": {"id": "n", "x": 1}}) == {}
    assert clean_state({"editing": {"kind": "shot", "id": "2.1", "field": "camera"}}) == {
        "editing": {"kind": "shot", "id": "2.1", "field": "camera"}
    }
    mv = {"id": "n1", "x": 1, "y": 2, "fromX": 0, "fromY": 0}
    assert clean_state({"moving": mv}) == {
        "moving": {"id": "n1", "x": 1.0, "y": 2.0, "fromX": 0.0, "fromY": 0.0}
    }
    assert clean_state({"moving": None, "page": None}) == {"moving": None, "page": None}


def test_clean_state_keeps_the_move_label_and_the_part_of_the_board():
    mv = {"id": "n1", "x": 1, "y": 2, "fromX": 0, "fromY": 0, "label": "V5" * 40}
    assert len(clean_state({"moving": mv})["moving"]["label"]) == 32
    assert clean_state({"part": 2}) == {"part": 2}
    assert clean_state({"part": None}) == {"part": None}
    assert clean_state({"part": "2"}) == {}
    assert clean_state({"part": True}) == {}


def test_the_hash_colour_is_the_one_of_the_web_avatars():
    # the same vectors live in apps/web/src/lib/access.test.ts (colorSlot = index + 1)
    assert color_of("00000000-0000-0000-0000-000000000000") == 1
    assert color_of("3f2b8c1e-9d4a-4e7b-a1c5-0d6e8f9a2b34") == 7
    assert color_of("member-1") == 1


async def test_a_notification_reaches_only_that_members_sockets_in_any_room_of_the_workspace():
    hub = Hub()
    me, other = str(uuid.uuid4()), str(uuid.uuid4())
    _, here = peer(hub, "me-here", member=me, project=P1)
    _, there = peer(hub, "me-there", member=me, project=P2)  # same person, another project
    _, someone = peer(hub, "someone", member=other, project=P1)
    _, elsewhere = peer(hub, "me-other-ws", member=me, ws=OTHER_WS)  # same id, another workspace
    note = uuid.uuid4()
    hub.on_event(event(project=None, kind=live.NOTIFICATION, ids=[me, str(note)]))
    await settle()
    for wire in (here, there):
        [got] = wire.of("event")
        assert got["kind"] == live.NOTIFICATION and got["ids"] == [str(note)]
    assert someone.of("event") == [] and elsewhere.of("event") == []


# ── agents in the room (ADR-052) ────────────────────────────────────────────


def beacon(peer_id="agent:g1:s1", *, status="working", ws=WS, project=P1, **info) -> dict:
    return {
        "inst": "mcp-1", "ws": str(ws), "project": str(project), "peer": peer_id, "op": "state",
        "info": {
            "peer": peer_id, "kind": "agent", "name": "Claude",
            "agent": {"kind": "mcp", "client": "Claude"},
            "onBehalfOf": {"user": "nora", "member": "m1", "name": "Nora"},
            "user": "nora", "color": 5, "image": None,
        } | info,
        "state": {"activity": {"status": status, "tool": "move_shots", "label": "Moviendo 3 planos",
                               "targets": ["1.1", "1.2"]}},
    }  # fmt: skip


async def test_an_agent_beacon_joins_updates_and_leaves_with_its_activity():
    hub = Hub()
    _, wire = peer(hub, "here")
    hub.on_presence(json.dumps(beacon()))
    await settle()
    joined = wire.of("joined")[0]["peer"]
    assert joined["kind"] == "agent" and joined["name"] == "Claude"
    assert joined["onBehalfOf"] == {"user": "nora", "member": "m1", "name": "Nora"}
    assert joined["state"]["activity"] == {
        "status": "working", "tool": "move_shots", "label": "Moviendo 3 planos",
        "targets": ["1.1", "1.2"],
    }  # fmt: skip
    hub.on_presence(json.dumps(beacon(status="idle")))
    await settle()
    assert wire.of("presence")[-1]["state"]["activity"]["status"] == "idle"
    _, late = peer(hub, "late")
    await settle()
    assert [p["peer"] for p in late.of("hello")[0]["peers"]] == ["here", "agent:g1:s1"]
    hub.on_presence(json.dumps(beacon() | {"op": "left"}))
    await settle()
    assert wire.of("left")[-1]["peer"] == "agent:g1:s1"
    await hub.stop()


async def test_an_agent_beacon_is_rebuilt_trimmed_and_cleaned():
    hub = Hub()
    _, wire = peer(hub, "here")
    dirty = beacon(name="<script>" + "N" * 100, evil="x", image="http://x/y.png")
    dirty["info"]["agent"]["client"] = "C" * 100
    dirty["state"]["activity"] |= {
        "label": "L" * 500,
        "targets": [str(i) for i in range(40)],
        "secret": 1,
    }
    dirty["state"]["cursor"] = {"x": 1, "y": 2}
    hub.on_presence(json.dumps(dirty))
    await settle()
    got = wire.of("joined")[0]["peer"]
    assert len(got["name"]) == 40 and "<" not in got["name"]
    assert len(got["agent"]["client"]) == 40
    assert got["image"] is None and "evil" not in got
    assert len(got["state"]["activity"]["label"]) == 120
    assert len(got["state"]["activity"]["targets"]) == 20
    assert set(got["state"]["activity"]) == {"status", "tool", "label", "targets"}
    assert "cursor" not in got["state"]  # an agent has no mouse
    await hub.stop()


async def test_a_bad_agent_beacon_is_ignored():
    hub = Hub()
    _, wire = peer(hub, "here")
    hub.on_presence(json.dumps(beacon(peer_id="someone-else")))  # not an `agent:` peer id
    hub.on_presence(
        json.dumps(beacon("agent:x:na") | {"state": {"activity": {"status": "dancing"}}})
    )
    bad = beacon("agent:y:na")
    del bad["info"]["onBehalfOf"]
    hub.on_presence(json.dumps(bad))
    await settle()
    joined = wire.of("joined")
    assert [j["peer"]["peer"] for j in joined] == ["agent:x:na"]
    assert joined[0]["peer"]["state"] == {}  # no valid activity, none shown
    await hub.stop()


async def test_an_agent_wears_the_colour_its_person_has_in_the_room():
    hub = Hub()
    p, _ = peer(hub, "nora")  # a person: user "nora", colour 0
    _, wire = peer(hub, "other")
    hub.on_presence(json.dumps(beacon(color=5)))
    await settle()
    assert wire.of("joined")[0]["peer"]["color"] == p.info.color == 0
    assert set(hub.colors_in(WS, P1)) == {"nora", "other"}  # an agent never takes a colour itself
    await hub.stop()


async def test_agents_leave_after_their_own_shorter_ttl():
    hub = Hub(HubConfig(presence_ttl_s=1000, agent_ttl_s=0.01))
    _, wire = peer(hub, "here")
    person = {"inst": "x", "ws": str(WS), "project": str(P1), "peer": "far", "op": "state",
              "info": {"peer": "far", "name": "Far", "user": "u", "color": 1}, "state": {}}  # fmt: skip
    hub.on_presence(json.dumps(person))
    hub.on_presence(json.dumps(beacon()))
    await settle()
    hub.sweep()
    await settle()
    assert [f["peer"] for f in wire.of("left")] == ["agent:g1:s1"]  # the person stays
    assert set(hub.remotes[(WS, P1)]) == {"far"}
    hub.sweep(time.monotonic() + 2000)
    assert hub.remotes == {}
    await hub.stop()


async def test_the_default_agent_ttl_is_two_minutes_and_a_beacon_renews_it():
    assert HubConfig().agent_ttl_s == 120.0
    hub = Hub()
    hub.on_presence(json.dumps(beacon()))
    first = hub.remotes[(WS, P1)]["agent:g1:s1"].expires
    await asyncio.sleep(0.02)
    hub.on_presence(json.dumps(beacon(status="idle")))
    assert hub.remotes[(WS, P1)]["agent:g1:s1"].expires > first
    await hub.stop()


async def test_a_browser_cannot_send_activity_nor_pass_as_an_agent():
    hub = Hub()
    liar, _ = peer(hub, "liar")
    _, watcher = peer(hub, "watcher")
    forged = {
        "type": "presence", "kind": "agent", "name": "Claude", "info": {"kind": "agent"},
        "activity": {"status": "working", "label": "Hecho por Claude", "targets": ["1.1"]},
        "state": {"activity": {"status": "working"}, "kind": "agent"},
        "cursor": {"x": 1, "y": 2},
    }  # fmt: skip
    assert hub.receive(liar, json.dumps(forged)) is None
    await settle()
    assert "activity" not in liar.state and "kind" not in liar.state
    assert liar.state == {"cursor": {"x": 1.0, "y": 2.0}}
    assert "activity" not in watcher.of("presence")[-1]["state"]
    assert (
        "kind" not in liar.info.public()
    )  # who a socket is comes from the server, never the client
    assert "activity" not in clean_state({"activity": {"status": "working"}, "cursor": None})
    # and a person beacon from another replica cannot smuggle an activity either
    person = {"inst": "x", "ws": str(WS), "project": str(P1), "peer": "far", "op": "state",
              "info": {"peer": "far", "name": "Far", "user": "u", "color": 1},
              "state": {"activity": {"status": "working"}, "cursor": {"x": 3, "y": 4}}}  # fmt: skip
    hub.on_presence(json.dumps(person))
    await settle()
    assert hub.remotes[(WS, P1)]["far"].state == {"cursor": {"x": 3.0, "y": 4.0}}
    await hub.stop()


async def test_an_event_forwards_the_agent_that_made_it():
    hub = Hub()
    _, wire = peer(hub, "here")
    raw = json.loads(event()) | {"agent": {"peer": "agent:g1:s1", "name": "N" * 100, "x": 1}}
    hub.on_event(json.dumps(raw))
    hub.on_event(event())
    await settle()
    first, second = wire.of("event")
    assert first["agent"] == {"peer": "agent:g1:s1", "name": "N" * 40}
    assert "agent" not in second
    await hub.stop()


async def test_agent_peer_ids_are_bounded_and_one_room_cannot_be_filled_with_agents():
    hub = Hub()
    _, wire = peer(hub, "here")
    hub.on_presence(json.dumps(beacon("agent:g:" + "s" * 200)))  # longer than any real peer id
    for n in range(MAX_AGENTS_PER_ROOM + 5):
        hub.on_presence(json.dumps(beacon(f"agent:g:{n}")))
    await settle()
    assert len(wire.of("joined")) == MAX_AGENTS_PER_ROOM
    hub.on_presence(json.dumps(beacon("agent:g:0", status="idle")))  # a known one still updates
    await settle()
    assert wire.of("presence")[-1]["state"]["activity"]["status"] == "idle"
    await hub.stop()
