# SPDX-License-Identifier: AGPL-3.0-or-later
"""A project's activity feed (ADR-038 v2, DESIGN.md §6g): the project's audit trail, readable.

It is the existing `audit_log`, never a second log, scoped the way `/events` scopes it (the audit
target is the project slug or `slug/...`) plus the generations of the project (their audit rows
target the generation id). Access follows the project: `get_project` with `need=VIEWER`.

An ALLOWLIST maps each audit action to a type (PLANO, SITIO, COMENTARIO...). An action that is not
in the list is not shown, so assistant conversations (`assistant.*`) and any future audit action
stay out until someone decides they belong. Paged by keyset on `(at, id)`; filtered by person (the
audit `actor` is `via:user_id`) and by type; the counts of the type chips ignore the type filter.
"""

from collections import defaultdict
from datetime import UTC, datetime
from typing import Any, NamedTuple
import uuid

from sqlalchemy import String, and_, cast, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import NotificationKind, Role
from lightwake_domain.errors import ValidationError
from lightwake_domain.persistence.models import AuditEntry, Generation, Member, Notification
from lightwake_domain.services import access, notifications
from lightwake_domain.services.common import get_project

DEFAULT_PAGE = 20
MAX_PAGE = 100
#: «RECONECTADO · N CAMBIOS NUEVOS» never counts past this (the badge says 999+).
MAX_CHANGES = 999

#: audit action -> feed type. Anything else is hidden.
ACTION_TYPE: dict[str, str] = {
    **dict.fromkeys(
        (
            "shot.deleted",
            "shot.reality",
            "shot.gear_set",
            "shot.gear_kit",
            "shot.gear_added",
            "shots.upserted",
            "shots.gear_added",
            "shots.gear_removed",
            "frame.added",
            "frame.activated",
            "part.deleted",
            "person.deleted",
            "document.created",
            "document.deleted",
        ),
        "plano",
    ),
    **dict.fromkeys(
        (
            "location.created",
            "location.updated",
            "location.deleted",
            "location.shot_linked",
            "location.shot_unlinked",
            "location.shot_links_set",
            "permit.deleted",
        ),
        "sitio",
    ),
    "comment.created": "comentario",
    "thread.reopened": "comentario",
    "thread.resolved": "hilo_resuelto",
    **dict.fromkeys(
        (
            "generation.approved",
            "generation.approval_requested",
            "generation.discarded",
            "generation.registered",
            "generation.completed",
            "generation.failed",
        ),
        "gasto",
    ),
    **dict.fromkeys(
        ("project.member_set", "project.member_role", "project.member_removed"), "acceso"
    ),
    "proposal.accepted": "propuesta",
    **dict.fromkeys(("canvas.edge_removed", "canvas.note_promoted"), "lienzo"),
    **dict.fromkeys(
        (
            "project.created",
            "project.updated",
            "snapshot.taken",
            "snapshot.restored",
            "montage.ordered",
            "takes.reported",
            "export.requested",
            "dossier.requested",
            "share.created",
            "share.revoked",
            "audio.mix_set",
            "audio.take_activated",
            "audio.block_narrator_set",
            "project.narrator_set",
            "project.narrator_cleared",
            "studio.vision_set",
            "studio.take_chosen",
            "studio.cue_updated",
        ),
        "proyecto",
    ),
}
#: audit action -> the live kinds (`live.KINDS`) the same write emits, which is what a client that
#: missed the event refreshes. Paired by hand against each `audit(...)` and its `live.emit(...)`.
#: An empty tuple is a feed row that changes nothing a page shows (access): it is not counted.
ACTION_KINDS: dict[str, tuple[str, ...]] = {
    "shot.deleted": (live.SHOTS,),
    "shot.reality": (live.SHOTS,),
    "shots.upserted": (live.SHOTS,),
    "shot.gear_set": (live.GEAR,),
    "shot.gear_kit": (live.GEAR,),
    "shot.gear_added": (live.GEAR,),
    "shots.gear_added": (live.GEAR,),
    "shots.gear_removed": (live.GEAR,),
    "frame.added": (live.FRAMES,),
    "frame.activated": (live.FRAMES,),
    "part.deleted": (live.PARTS,),
    "person.deleted": (live.PEOPLE,),
    "document.created": (live.DOCUMENTS,),
    "document.deleted": (live.DOCUMENTS,),
    "location.created": (live.LOCATIONS,),
    "location.updated": (live.LOCATIONS,),
    "location.deleted": (live.LOCATIONS,),
    "location.shot_linked": (live.LOCATIONS,),
    "location.shot_unlinked": (live.LOCATIONS,),
    "location.shot_links_set": (live.LOCATIONS,),
    "permit.deleted": (live.PERMITS,),
    "comment.created": (live.COMMENTS,),
    "thread.reopened": (live.COMMENTS,),
    "thread.resolved": (live.COMMENTS,),
    "generation.approved": (live.GENERATIONS,),
    "generation.approval_requested": (live.GENERATIONS,),
    "generation.discarded": (live.GENERATIONS,),
    "generation.registered": (live.GENERATIONS,),
    "generation.completed": (live.GENERATIONS,),
    "generation.failed": (live.GENERATIONS,),
    "project.member_set": (),
    "project.member_role": (),
    "project.member_removed": (),
    "proposal.accepted": (live.PROPOSALS,),
    "canvas.edge_removed": (live.CANVAS,),
    "canvas.note_promoted": (live.CANVAS,),
    "project.created": (live.PROJECT,),
    "project.updated": (live.PROJECT,),
    "snapshot.taken": (live.SNAPSHOTS,),
    "snapshot.restored": (live.SNAPSHOTS,),
    "montage.ordered": (live.TAKES,),
    "takes.reported": (live.TAKES,),
    "export.requested": (live.EXPORTS,),
    "dossier.requested": (live.EXPORTS,),
    "share.created": (live.SHARE,),
    "share.revoked": (live.SHARE,),
    "audio.mix_set": (live.MIX,),
    "audio.take_activated": (live.VOICE,),
    "audio.block_narrator_set": (live.VOICE,),
    "project.narrator_set": (live.PROJECT, live.VOICE),
    "project.narrator_cleared": (live.PROJECT, live.VOICE),
    "studio.vision_set": (live.DOCUMENTS,),
    "studio.take_chosen": (live.VOICE,),
    "studio.cue_updated": (live.VOICE,),
}


class _Spec(NamedTuple):
    type: str
    kinds: tuple[str, ...]
    #: False: the action counts for `/changes` (a reconnecting page refreshes what it touches) but
    #: does not appear in the feed or in its chip counts, because it is too frequent or too small
    #: to read (a node moved, a cue trimmed).
    visible_in_feed: bool = True


#: The writes that emit a live event and used to leave no allowlisted entry (rastro, ADR-038).
#: Paired by hand against each `audit(...)`/`record(...)` and its `live.emit(...)`.
_RASTRO: dict[str, _Spec] = {
    # canvas
    "canvas.nodes_added": _Spec("lienzo", (live.CANVAS,)),
    "canvas.edges_added": _Spec("lienzo", (live.CANVAS,), False),
    "canvas.nodes_moved": _Spec("lienzo", (live.CANVAS,), False),
    "canvas.nodes_tagged": _Spec("lienzo", (live.CANVAS,), False),
    # a sketch is saved a few times per drawing: it tells the other viewers but stays out of the feed
    "canvas.sketch_updated": _Spec("lienzo", (live.CANVAS,), False),
    "canvas.note_updated": _Spec("lienzo", (live.CANVAS,), False),
    "canvas.node_removed": _Spec("lienzo", (live.CANVAS,)),
    "canvas.laid_out": _Spec("lienzo", (live.CANVAS,)),
    # proposals
    "proposal.created": _Spec("propuesta", (live.PROPOSALS,)),
    "proposal.discarded": _Spec("propuesta", (live.PROPOSALS,)),
    # project rows written in batches (one entry per call, with a count)
    "parts.upserted": _Spec("plano", (live.PARTS,)),
    "shots.moved": _Spec("plano", (live.SHOTS,), False),
    "locations.upserted": _Spec("sitio", (live.LOCATIONS,)),
    "permits.upserted": _Spec("sitio", (live.PERMITS,)),
    "people.added": _Spec("plano", (live.PEOPLE,)),
    "people.upserted": _Spec("plano", (live.PEOPLE,)),
    "documents.upserted": _Spec("plano", (live.DOCUMENTS,)),
    # a note saves itself while it is typed
    "document.updated": _Spec("plano", (live.DOCUMENTS,), False),
    "voice_blocks.upserted": _Spec("proyecto", (live.VOICE,)),
    "cues.added": _Spec("proyecto", (live.CUES,), False),
    "markers.upserted": _Spec("proyecto", (live.MIX,), False),
    "mix_spans.upserted": _Spec("proyecto", (live.MIX,), False),
    "checklist.items_added": _Spec("proyecto", (live.CHECKLIST,), False),
    # ticking, renaming and ordering lines: too small to read in the feed
    "checklist.item_updated": _Spec("proyecto", (live.CHECKLIST,), False),
    "checklist.item_deleted": _Spec("proyecto", (live.CHECKLIST,), False),
    "checklist.reordered": _Spec("proyecto", (live.CHECKLIST,), False),
    "checklist.ticked": _Spec("proyecto", (live.CHECKLIST,), False),
    "permit.created": _Spec("sitio", (live.PERMITS, live.SHOTS)),
    "permit.updated": _Spec("sitio", (live.PERMITS, live.SHOTS)),
    "permits.updated": _Spec("sitio", (live.PERMITS,)),
    "person.updated": _Spec("plano", (live.PEOPLE,)),
    "people.updated": _Spec("plano", (live.PEOPLE,)),
    "project.cover_set": _Spec("proyecto", (live.PROJECT,)),
    "project.cover_cleared": _Spec("proyecto", (live.PROJECT,)),
    # audio and studio
    "audio.take_added": _Spec("proyecto", (live.VOICE,)),
    "audio.cue_updated": _Spec("proyecto", (live.CUES,), False),
    "audio.cue_asset_set": _Spec("proyecto", (live.CUES,), False),
    "audio.segment_added": _Spec("proyecto", (live.MUSIC,)),
    "audio.segment_updated": _Spec("proyecto", (live.MUSIC,), False),
    "audio.segment_deleted": _Spec("proyecto", (live.MUSIC,)),
    "audio.music_upserted": _Spec("proyecto", (live.MUSIC,)),
    "audio.music_generated": _Spec("proyecto", (live.MUSIC,)),
    "audio.music_covered": _Spec("proyecto", (live.MUSIC,), False),
    "audio.trimmed_to_content": _Spec("proyecto", (live.PROJECT,), False),
    "studio.cue_split": _Spec("proyecto", (live.VOICE,), False),
    "studio.cue_merged": _Spec("proyecto", (live.VOICE,), False),
    "studio.retake_requested": _Spec("proyecto", (live.VOICE,), False),
    "studio.take_added": _Spec("proyecto", (live.VOICE,)),
    "studio.takes_deleted": _Spec("proyecto", (live.VOICE,)),
    "studio.take_updated": _Spec("proyecto", (live.VOICE,), False),
    "studio.take_kept_here": _Spec("proyecto", (live.VOICE,), False),
    # takes, exports, the guide, scouting, sharing, comments, references
    "take.updated": _Spec("proyecto", (live.TAKES,), False),
    "conform_package.created": _Spec("proyecto", (live.EXPORTS,)),
    "runner_package.created": _Spec("proyecto", (live.EXPORTS,)),
    "runner_package.reported": _Spec("proyecto", (live.EXPORTS,), False),
    "runner_package.mix_stored": _Spec("proyecto", (live.MIX, live.EXPORTS), False),
    "guide.progress_imported": _Spec("plano", (live.SHOTS,)),
    "brief.updated": _Spec("proyecto", (live.BRIEF,)),
    "scouting.photo_added": _Spec("sitio", (live.LOCATIONS,)),
    "scouting.photo_updated": _Spec("sitio", (live.LOCATIONS,), False),
    "share.marked": _Spec("proyecto", (live.SHARE,)),
    "comment.edited": _Spec("comentario", (live.COMMENTS,), False),
    "comment.deleted": _Spec("comentario", (live.COMMENTS,)),
    "comments.imported": _Spec("comentario", (live.COMMENTS,)),
    "reference.attached": _Spec("proyecto", (live.REFERENCES,), False),
    # generations (batches follow their first generation, see `_scope`)
    "generation.budgeted": _Spec("gasto", (live.GENERATIONS,)),
    "generation.running": _Spec("gasto", (live.GENERATIONS,), False),
    "generation.batch_budgeted": _Spec("gasto", (live.GENERATIONS,)),
    "generation.batch_approved": _Spec("gasto", (live.GENERATIONS,)),
    "generation.batch_discarded": _Spec("gasto", (live.GENERATIONS,)),
    "generation.set_approved": _Spec("gasto", (live.GENERATIONS,)),
    "generation.set_discarded": _Spec("gasto", (live.GENERATIONS,)),
}
ACTION_TYPE.update({a: spec.type for a, spec in _RASTRO.items()})
ACTION_KINDS.update({a: spec.kinds for a, spec in _RASTRO.items()})
#: Actions that count for `/changes` but are not listed in the feed (`visible_in_feed=False`).
FEED_HIDDEN: frozenset[str] = frozenset(
    a for a, spec in _RASTRO.items() if not spec.visible_in_feed
)
#: What the feed and its chip counts read.
FEED_ACTIONS: tuple[str, ...] = tuple(a for a in ACTION_TYPE if a not in FEED_HIDDEN)
TYPES = (
    "plano",
    "sitio",
    "comentario",
    "hilo_resuelto",
    "gasto",
    "acceso",
    "propuesta",
    "lienzo",
    "proyecto",
)
_ENTITY = {
    "shot": "shot",
    "shots": "shot",
    "frame": "shot",
    "location": "location",
    "comment": "thread",
    "thread": "thread",
    "generation": "generation",
}


def _split_actor(raw: str) -> str:
    return raw.split(":", 1)[1] if ":" in raw else raw


def _entity(action: str, target: str | None, slug: str, detail: dict[str, Any]) -> dict[str, Any]:
    kind = _ENTITY.get(action.split(".", 1)[0], "project")
    # a batch entry follows a generation, and relinked shots no single location: the project
    if "batch" in detail or action == "location.shot_links_set":
        kind = "project"
    ref = target or slug
    if target and target.startswith(f"{slug}/"):
        ref = target[len(slug) + 1 :]
    if kind == "thread":
        return {"kind": "thread", "ref": detail.get("thread"), "label": ref}
    if kind == "generation":
        return {"kind": "generation", "ref": target, "label": detail.get("kind") or None}
    if kind == "location":
        return {
            "kind": "location",
            "ref": detail.get("name") or ref,
            "label": detail.get("name") or ref,
        }
    if kind == "shot":
        return {"kind": "shot", "ref": ref, "label": ref}
    return {"kind": "project", "ref": slug, "label": None}


def _scope(slug: str, project_id: uuid.UUID) -> Any:
    own_generations = select(cast(Generation.id, String)).where(Generation.project_id == project_id)
    return or_(
        access.project_target(slug),
        and_(AuditEntry.action.like("generation.%"), AuditEntry.target.in_(own_generations)),
    )


def _cursor(raw: str | None) -> tuple[datetime, uuid.UUID] | None:
    if not raw:
        return None
    try:
        at, ident = raw.rsplit("|", 1)
        return datetime.fromisoformat(at), uuid.UUID(ident)
    except ValueError as exc:
        raise ValidationError("invalid cursor") from exc


async def list_activity(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    *,
    person: uuid.UUID | None = None,
    types: list[str] | None = None,
    since: datetime | None = None,
    limit: int = DEFAULT_PAGE,
    cursor: str | None = None,
) -> dict[str, Any]:
    """`{items, counts, next}`. `person` is a member id; `types` a subset of `TYPES`; `cursor` the
    `next` of the previous page."""
    actor.read()
    project = await get_project(session, actor, ref, need=Role.VIEWER)
    for t in types or []:
        if t not in TYPES:
            raise ValidationError("unknown activity type", type=t)
    limit = max(1, min(limit, MAX_PAGE))
    members = {
        m.id: m
        for m in (
            await session.execute(select(Member).where(Member.workspace_id == actor.workspace_id))
        ).scalars()
    }
    by_user = {m.user_id: m for m in members.values()}

    base = [AuditEntry.workspace_id == actor.workspace_id, _scope(project.slug, project.id)]
    base.append(AuditEntry.action.in_(list(FEED_ACTIONS)))
    if person is not None:
        who = members.get(person)
        base.append(AuditEntry.actor.like(f"%:{who.user_id}" if who else "%:\0none"))
    if since is not None:
        base.append(AuditEntry.at >= since)

    grouped = (
        await session.execute(
            select(AuditEntry.action, func.count()).where(*base).group_by(AuditEntry.action)
        )
    ).all()
    counts: dict[str, int] = defaultdict(int)
    for action, n in grouped:
        counts[ACTION_TYPE[action]] += n
    counts_out = {"all": sum(counts.values()), **{t: counts.get(t, 0) for t in TYPES}}

    where = list(base)
    if types:
        where.append(AuditEntry.action.in_([a for a, t in ACTION_TYPE.items() if t in types]))
    if (cur := _cursor(cursor)) is not None:
        where.append(
            or_(AuditEntry.at < cur[0], and_(AuditEntry.at == cur[0], AuditEntry.id < cur[1]))
        )
    rows = list(
        (
            await session.execute(
                select(AuditEntry)
                .where(*where)
                .order_by(AuditEntry.at.desc(), AuditEntry.id.desc())
                .limit(limit + 1)
            )
        ).scalars()
    )
    more = len(rows) > limit
    rows = rows[:limit]
    ask_ids = [r.target for r in rows if r.action == "generation.approval_requested" and r.target]
    pending: set[str] = set()
    if ask_ids:
        pending = set(
            (
                await session.execute(
                    select(Notification.payload["generation_id"].astext).where(
                        Notification.workspace_id == actor.workspace_id,
                        Notification.kind == NotificationKind.APPROVAL_REQUEST.value,
                        Notification.payload["status"].astext == "pending",
                        Notification.payload["generation_id"].astext.in_(ask_ids),
                    )
                )
            ).scalars()
        )
    items = []
    for r in rows:
        who = by_user.get(_split_actor(r.actor))
        detail = dict(r.detail or {})
        items.append(
            {
                "id": str(r.id),
                "at": r.at.isoformat(),
                "actor": {"member_id": str(who.id), "name": notifications.display_name(who)}
                if who
                else None,
                "via": r.actor.split(":", 1)[0],
                "action": r.action,
                "type": ACTION_TYPE[r.action],
                "entity": _entity(r.action, r.target, project.slug, detail),
                "detail": detail,
                "pending": r.action == "generation.approval_requested" and r.target in pending,
            }
        )
    nxt = f"{rows[-1].at.isoformat()}|{rows[-1].id}" if more and rows else None
    return {"items": items, "counts": counts_out, "next": nxt}


def _aware(at: datetime) -> datetime:
    return at if at.tzinfo else at.replace(tzinfo=UTC)


async def changes_since(
    session: AsyncSession, actor: Actor, ref: str, since: datetime
) -> dict[str, Any]:
    """What OTHER actors changed in the project after `since` (server time), for a client that was
    disconnected: `{count, kinds, by, until}`. `kinds` are live kinds, so the web refreshes exactly
    what they touch; `by` the members who did it; `until` the server's now, to chain the next ask.

    It reads the same audit trail and allowlist as the feed, so assistant conversations and every
    action nobody decided to show stay out. Your OWN web edits are not counted (the page you were
    on already shows them), but the MCP or the worker acting under your account are, exactly as
    the live pill treats them. `count` stops at `MAX_CHANGES`. Access follows the project."""
    actor.read()
    project = await get_project(session, actor, ref, need=Role.VIEWER)
    since = _aware(since)
    until = (await session.execute(select(func.now()))).scalar_one()
    counted = [a for a, kinds in ACTION_KINDS.items() if kinds]
    rows = (
        await session.execute(
            select(AuditEntry.action, AuditEntry.actor, func.count())
            .where(
                AuditEntry.workspace_id == actor.workspace_id,
                _scope(project.slug, project.id),
                AuditEntry.action.in_(counted),
                AuditEntry.at > since,
                AuditEntry.actor != f"web:{actor.user_id}",
            )
            .group_by(AuditEntry.action, AuditEntry.actor)
        )
    ).all()
    total = 0
    kinds: set[str] = set()
    people: set[str] = set()
    for action, who, n in rows:
        total += n
        kinds.update(ACTION_KINDS[action])
        people.add(_split_actor(who))
    by: list[dict[str, str]] = []
    if people:
        members = (
            await session.execute(
                select(Member).where(
                    Member.workspace_id == actor.workspace_id, Member.user_id.in_(people)
                )
            )
        ).scalars()
        by = sorted(
            ({"member_id": str(m.id), "name": notifications.display_name(m)} for m in members),
            key=lambda x: x["name"],
        )
    return {
        "count": min(total, MAX_CHANGES),
        "kinds": sorted(kinds),
        "by": by,
        "until": until.isoformat(),
    }
