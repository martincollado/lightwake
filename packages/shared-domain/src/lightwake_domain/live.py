# SPDX-License-Identifier: AGPL-3.0-or-later
"""Live events (ADR-038 §3): what a write tells the other people looking at the same project.

`emit` runs `SELECT pg_notify('lightwake_live', <json>)` inside the caller's transaction, so the
notification leaves at COMMIT and never on ROLLBACK. That makes the web, the MCP, the worker and an
accepted proposal all visible live, whoever wrote. The payload carries only ids and the kind of
change (Postgres refuses more than 8000 bytes, which would abort the write itself): the client
asks again for what it shows.

NOTIFY is not scoped by row-level security. Every payload therefore names its workspace and its
project, and the API hub, which authorises each socket when it joins, filters on both.

Two other channels live here so the whole protocol is in one place: `lightwake_presence` (cursors
and selections, never stored) and the `access.revoked` kind (drops a person's sockets everywhere).
"""

from collections.abc import Iterable
import json
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor

CHANNEL = "lightwake_live"
PRESENCE_CHANNEL = "lightwake_presence"

# How many colours the clients have for people (`--presence-1` ... `--presence-8`, DESIGN.md §6f).
PEER_COLORS = 8


def color_of(identity: str) -> int:
    """The colour a person STARTS from: FNV-1a over their member id, exactly what the web's
    `colorSlot` does. The hub and the agents' beacons (ADR-052) share it."""
    h = 0x811C9DC5
    for ch in identity:
        h = ((h ^ ord(ch)) * 0x01000193) & 0xFFFFFFFF
    return h % PEER_COLORS


# Past this many ids a payload could near Postgres' 8000-byte limit: `ids` becomes null, which
# tells the client "something of this kind changed, ask again for the list".
MAX_IDS = 50
# What a payload may weigh (ids are uuids or short codes, but a code could in theory be long).
MAX_PAYLOAD_BYTES = 6000

# The kinds a service emits. The web maps each one to the queries and pages it refreshes.
CANVAS = "canvas"  # nodes, edges, layout (and its undo)
SHOTS = "shots"  # shots, their order, reality, links to places and gear
PARTS = "parts"
LOCATIONS = "locations"  # places and their links to shots
PERMITS = "permits"
PEOPLE = "people"
DOCUMENTS = "documents"
VOICE = "voice"  # voice blocks and takes
MUSIC = "music"  # music pieces and cues of sound
CUES = "cues"
MIX = "mix"  # markers, mix spans and mix settings
TAKES = "takes"  # rush takes and the montage order
FRAMES = "frames"  # vignettes and their versions
REFERENCES = "references"  # references tagged for the project
SNAPSHOTS = "snapshots"  # a snapshot was taken or restored
PROPOSALS = "proposals"  # a proposal was made, accepted or discarded
GENERATIONS = "generations"  # a generation was approved, finished or failed
EXPORTS = "exports"  # an export finished
SHARE = "share"  # client links and what the client marked
GEAR = "gear"  # gear assigned to shots
PROJECT = "project"  # title, dates, settings, cover (also: the project was deleted)
BRIEF = "brief"  # the project brief was written
CHECKLIST = "checklist"  # the project's checklists
COMMENTS = "comments"  # a comment thread was opened, answered, resolved, reopened or archived
NOTIFICATION = "notification"  # per person: a notification arrived (not scoped to a project)
ACCESS_REVOKED = "access.revoked"  # a person lost access: their sockets close

KINDS = frozenset(
    {
        CANVAS,
        SHOTS,
        PARTS,
        LOCATIONS,
        PERMITS,
        PEOPLE,
        DOCUMENTS,
        VOICE,
        MUSIC,
        CUES,
        MIX,
        TAKES,
        FRAMES,
        REFERENCES,
        SNAPSHOTS,
        PROPOSALS,
        GENERATIONS,
        EXPORTS,
        SHARE,
        GEAR,
        PROJECT,
        BRIEF,
        CHECKLIST,
        COMMENTS,
    }
)


def _ids(ids: Iterable[object] | None) -> list[str] | None:
    if ids is None:
        return None
    out: list[str] = []
    for value in ids:
        out.append(str(value))
        if len(out) > MAX_IDS:
            return None
    return out


def build_payload(
    project_id: uuid.UUID | None,
    kind: str,
    ids: Iterable[object] | None,
    actor: Actor,
) -> str:
    """The JSON of one event. `ids: null` means "ask again for this kind"."""
    body: dict[str, object] = {
        "v": 1,
        # time-ordered, and unique: Postgres would otherwise collapse identical payloads
        "id": str(uuid.uuid7()),
        "ws": str(actor.workspace_id),
        "project": str(project_id) if project_id else None,
        "kind": kind,
        "ids": _ids(ids),
        "by": actor.user_id,
        "via": actor.via,
    }
    if actor.agent is not None:  # ADR-052: which agent made the change
        body["agent"] = {"peer": actor.agent.peer_id, "name": actor.agent.client}
    raw = json.dumps(body, separators=(",", ":"))
    if len(raw.encode()) > MAX_PAYLOAD_BYTES:
        body["ids"] = None
        raw = json.dumps(body, separators=(",", ":"))
    return raw


async def emit(
    session: AsyncSession,
    project_id: uuid.UUID | None,
    kind: str,
    ids: Iterable[object] | None,
    actor: Actor,
) -> str:
    """Announces a change of `kind` in the project, delivered at commit. Call it once per service
    function (not per row), after the write. Returns the event id."""
    payload = build_payload(project_id, kind, ids, actor)
    await session.execute(
        text("SELECT pg_notify(:channel, :payload)"), {"channel": CHANNEL, "payload": payload}
    )
    return str(json.loads(payload)["id"])


async def emit_notification(
    session: AsyncSession,
    actor: Actor,
    member_id: uuid.UUID | str,
    notification_id: uuid.UUID | str,
    project_id: uuid.UUID | None = None,
) -> None:
    """Tells the sockets of ONE person (`members.id`), whatever project they are looking at, that
    a notification arrived, so the bell refreshes. Delivered at commit. The payload has ids only:
    the bell asks again for the list (which is filtered by access)."""
    await emit(session, project_id, NOTIFICATION, [member_id, notification_id], actor)


EVERYONE = "*"  # in an access event: every member of the project (or workspace)


async def emit_access_revoked(
    session: AsyncSession,
    actor: Actor,
    member_id: uuid.UUID | str,
    project_id: uuid.UUID | None = None,
) -> None:
    """Tells every API process that `member_id` (a `members.id`) lost access to a project, or
    with `project_id=None` to the whole workspace, so each one calls `hub.revoke`. The access
    lane's `access_changed` hook calls this; delivery is at commit."""
    await emit(session, project_id, ACCESS_REVOKED, [member_id], actor)
