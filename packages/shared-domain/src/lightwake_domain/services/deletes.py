# SPDX-License-Identifier: AGPL-3.0-or-later
"""Safe deletes of parts, shots, locations, permits, people and project documents (ADR-036).

Every call is ONE transaction: it resolves what was asked, takes an automatic project snapshot
(ADR-015), and only then deletes. Editor or owner only. Batches are idempotent: a reference that
no longer exists is reported as `missing`, never an error. When nothing exists there is nothing to
undo, so no snapshot is taken either.

The cascade of each relation is decided in ADR-036. Where the database already does the right
thing (`ON DELETE CASCADE` or `SET NULL`) the service relies on it and only counts what it takes
along, so the answer can say it. Original files in object storage are NEVER touched from here:
assets may be shared, so only database rows go.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import LocationRole, Role
from lightwake_domain.errors import ConflictError, ValidationError
from lightwake_domain.persistence.models import (
    CanvasNode,
    ClientShareFeedback,
    Document,
    Frame,
    Location,
    Part,
    Permit,
    Person,
    Project,
    Shot,
    ShotGear,
    ShotLocation,
    ShotPermit,
    ShotPerson,
    ShotTake,
    SoundCue,
    StockUse,
)
from lightwake_domain.services import comments, snapshots
from lightwake_domain.services.common import audit, get_project, shot_code, slugify

MAX_BATCH = 500
_LABEL_MAX = 300


@dataclass
class DeleteResult:
    """What a delete did. `deleted` and `missing` echo the references the caller sent."""

    deleted: list[str] = field(default_factory=list)
    missing: list[str] = field(default_factory=list)
    snapshot_id: uuid.UUID | None = None
    snapshot_label: str | None = None
    cascade: dict[str, int] = field(default_factory=dict)

    def to_dict(self) -> dict[str, object]:
        return {
            "deleted": self.deleted,
            "missing": self.missing,
            "snapshot_id": str(self.snapshot_id) if self.snapshot_id else None,
            "snapshot_label": self.snapshot_label,
            "undo": (
                f"The owner can undo this by restoring the snapshot «{self.snapshot_label}» "
                f"(restore_snapshot, or Snapshots in the web app)."
                if self.snapshot_id
                else None
            ),
            "cascade": {k: v for k, v in self.cascade.items() if v},
        }


def _label(what: str, names: Sequence[str]) -> str:
    text = f"auto: before deleting {what} " + ", ".join(names)
    return text if len(text) <= _LABEL_MAX else text[: _LABEL_MAX - 1] + "…"


def _clean(refs: Sequence[str]) -> list[str]:
    out = list(dict.fromkeys(str(r).strip() for r in refs if str(r).strip()))
    if not out:
        raise ValidationError("nothing to delete")
    if len(out) > MAX_BATCH:
        raise ValidationError("too many references", max=MAX_BATCH)
    return out


def _as_uuid(ref: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(ref)
    except ValueError:
        return None


def _resolve[T](
    refs: list[str], keys: dict[str, list[T]], ident: dict[uuid.UUID, T]
) -> tuple[list[tuple[str, T]], list[str]]:
    """Maps each reference to one row (by id, else by its key). Ambiguous keys are refused."""
    found: list[tuple[str, T]] = []
    missing: list[str] = []
    for ref in refs:
        uid = _as_uuid(ref)
        if uid is not None:
            row = ident.get(uid)
            matches = [row] if row is not None else []
        else:
            matches = keys.get(ref, [])
        if len(matches) > 1:
            raise ValidationError("ambiguous reference, use the id", ref=ref)
        if matches:
            found.append((ref, matches[0]))
        else:
            missing.append(ref)
    return found, missing


async def _count(session: AsyncSession, column, ids: Sequence[uuid.UUID]) -> int:
    if not ids:
        return 0
    return (
        await session.execute(
            select(func.count()).select_from(column.class_).where(column.in_(ids))
        )
    ).scalar_one()


async def _snapshot(
    session: AsyncSession,
    actor: Actor,
    project: Project,
    what: str,
    names: Sequence[str],
    result: DeleteResult,
    keep_auto: int,
) -> None:
    """Takes the automatic snapshot (and prunes the oldest automatic ones, ADR-036) and notes it
    on the result. Deleting is editor-or-owner; restoring stays owner-only (ADR-015)."""
    snap = await snapshots.take(
        session,
        actor,
        str(project.id),
        _label(what, names),
        created_by=actor.via,
        keep_auto=keep_auto,
    )
    result.snapshot_id, result.snapshot_label = snap.id, snap.label


# ── Shots ───────────────────────────────────────────────────────────────────


async def _shots_by_ref(
    session: AsyncSession, project: Project
) -> tuple[dict[str, list[tuple[Shot, str]]], dict[uuid.UUID, tuple[Shot, str]]]:
    rows = [
        (shot, shot_code(order, shot.order))
        for shot, order in (
            await session.execute(
                select(Shot, Part.order)
                .join(Part, Part.id == Shot.part_id)
                .where(Shot.project_id == project.id)
            )
        ).all()
    ]
    return {code: [(s, code)] for s, code in rows}, {s.id: (s, code) for s, code in rows}


async def _drop_shots(session: AsyncSession, shots: Sequence[Shot]) -> dict[str, int]:
    """Deletes the rows and compacts the order of the survivors of each touched part.

    Cascade (see ADR-036): frames, stock uses, gear, location/permit/person links, client
    feedback and canvas nodes (and their edges) go with the shot through `ON DELETE CASCADE`.
    Takes and sound cues stay, detached (`SET NULL`); voice blocks and their takes were never tied
    to a shot. The counts are taken before, to report them.
    """
    ids = [s.id for s in shots]
    counts = {
        "frames": await _count(session, Frame.shot_id, ids),
        "stock_uses": await _count(session, StockUse.shot_id, ids),
        "gear_links": await _count(session, ShotGear.shot_id, ids),
        "canvas_nodes": await _count(session, CanvasNode.shot_id, ids),
        "client_feedback": await _count(session, ClientShareFeedback.shot_id, ids),
        "takes_detached": await _count(session, ShotTake.shot_id, ids),
        "sound_cues_detached": await _count(session, SoundCue.anchor_shot_id, ids),
    }
    part_ids = {s.part_id for s in shots}
    counts["threads_archived"] = await comments.archive_targets(
        session, shots[0].project_id, "shot", ids
    )
    await session.execute(delete(Shot).where(Shot.id.in_(ids)))
    await session.flush()
    for part_id in part_ids:
        left = (
            await session.execute(select(Shot).where(Shot.part_id == part_id).order_by(Shot.order))
        ).scalars()
        for position, shot in enumerate(left, start=1):
            if shot.order != position:
                shot.order = position
    await session.flush()
    return counts


async def delete_shots(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    refs: Sequence[str],
    *,
    keep_auto: int = snapshots.DEFAULT_AUTO_KEEP,
) -> DeleteResult:
    """`refs` are shot codes (`1.2`) or shot ids. Survivors of each part are renumbered 1..n."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    wanted = _clean(refs)
    by_code, by_id = await _shots_by_ref(session, project)
    found, missing = _resolve(wanted, by_code, by_id)
    result = DeleteResult(missing=missing)
    unique = {s.id: (s, code) for _, (s, code) in found}
    if not unique:
        return result
    codes = [code for _, code in sorted(unique.values(), key=lambda x: x[1])]
    await _snapshot(session, actor, project, "shots", codes, result, keep_auto)
    result.cascade = await _drop_shots(session, [s for s, _ in unique.values()])
    result.deleted = codes
    audit(session, actor, "shot.deleted", project.slug, codes=",".join(codes))
    await live.emit(session, project.id, live.SHOTS, None, actor)
    return result


async def delete_example_shots(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    *,
    keep_auto: int = snapshots.DEFAULT_AUTO_KEEP,
) -> DeleteResult:
    """Deletes every shot still marked as a template example (ADR-043), by the rules of
    `delete_shots` (automatic snapshot first, survivors renumbered). None left: nothing happens."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    ids = (
        await session.execute(
            select(Shot.id).where(Shot.project_id == project.id, Shot.is_example.is_(True))
        )
    ).scalars()
    refs = [str(i) for i in ids]
    if not refs:
        return DeleteResult()
    return await delete_shots(session, actor, ref, refs, keep_auto=keep_auto)


# ── Parts ───────────────────────────────────────────────────────────────────


async def delete_parts(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    refs: Sequence[str],
    *,
    with_shots: bool = False,
    keep_auto: int = snapshots.DEFAULT_AUTO_KEEP,
) -> DeleteResult:
    """`refs` are part numbers (`2`) or part ids. A part that still has shots is refused unless
    `with_shots`; then its shots go by the shot rules. Part numbers are NOT compacted: a part
    number is authored (it can be sparse), so the remaining parts keep theirs."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    wanted = _clean(refs)
    parts = list(
        (await session.execute(select(Part).where(Part.project_id == project.id))).scalars()
    )
    found, missing = _resolve(
        wanted,
        {str(p.order): [p] for p in parts},
        {p.id: p for p in parts},
    )
    result = DeleteResult(missing=missing)
    unique = {p.id: p for _, p in found}
    if not unique:
        return result
    shots = list(
        (await session.execute(select(Shot).where(Shot.part_id.in_(list(unique))))).scalars()
    )
    orders = {p.id: p.order for p in unique.values()}
    if shots and not with_shots:
        codes = sorted(shot_code(orders[s.part_id], s.order) for s in shots)
        raise ConflictError(
            "part still has shots; delete them first or pass with_shots",
            parts=sorted(str(o) for o in orders.values()),
            shots=codes,
        )
    names = [str(o) for o in sorted(orders.values())]
    await _snapshot(session, actor, project, "parts", names, result, keep_auto)
    if shots:
        result.cascade = await _drop_shots(session, shots)
    result.cascade["canvas_nodes"] = result.cascade.get("canvas_nodes", 0) + await _count(
        session, CanvasNode.part_id, list(unique)
    )
    result.cascade["threads_archived"] = result.cascade.get(
        "threads_archived", 0
    ) + await comments.archive_targets(session, project.id, "part", list(unique))
    await session.execute(delete(Part).where(Part.id.in_(list(unique))))
    await session.flush()
    result.deleted = names
    audit(session, actor, "part.deleted", project.slug, parts=",".join(names), shots=len(shots))
    await live.emit(session, project.id, live.PARTS, None, actor)
    return result


# ── Locations ───────────────────────────────────────────────────────────────


async def delete_locations(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    refs: Sequence[str],
    *,
    keep_auto: int = snapshots.DEFAULT_AUTO_KEEP,
) -> DeleteResult:
    """`refs` are location ids, slugs or exact names. Shots are detached (the link goes, the
    shot stays) and the remaining places of each shot are renumbered, the first one primary."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    wanted = _clean(refs)
    locs = list(
        (await session.execute(select(Location).where(Location.project_id == project.id))).scalars()
    )
    keys: dict[str, list[Location]] = {}
    for loc in locs:
        keys.setdefault(loc.name, []).append(loc)
        slug = slugify(loc.name)
        if slug != loc.name:
            keys.setdefault(slug, []).append(loc)
    found, missing = _resolve(wanted, keys, {loc.id: loc for loc in locs})
    result = DeleteResult(missing=missing)
    unique = {loc.id: loc for _, loc in found}
    if not unique:
        return result
    ids = list(unique)
    names = sorted(loc.name for loc in unique.values())
    await _snapshot(session, actor, project, "locations", names, result, keep_auto)
    affected = set(
        (
            await session.execute(
                select(ShotLocation.shot_id).where(ShotLocation.location_id.in_(ids))
            )
        ).scalars()
    )
    result.cascade = {
        "shots_detached": len(affected),
        "canvas_nodes": await _count(session, CanvasNode.location_id, ids),
        "threads_archived": await comments.archive_targets(session, project.id, "location", ids),
    }
    await session.execute(delete(Location).where(Location.id.in_(ids)))
    await session.flush()
    if affected:
        links = (
            await session.execute(
                select(ShotLocation)
                .where(ShotLocation.shot_id.in_(affected))
                .order_by(ShotLocation.shot_id, ShotLocation.order)
            )
        ).scalars()
        position: dict[uuid.UUID, int] = {}
        for link in links:
            i = position.get(link.shot_id, 0)
            position[link.shot_id] = i + 1
            link.order = i
            link.role = LocationRole.PRIMARY if i == 0 else LocationRole.ALTERNATIVE
        await session.flush()
    result.deleted = names
    audit(session, actor, "location.deleted", project.slug, names=",".join(names))
    await live.emit(session, project.id, live.LOCATIONS, None, actor)
    return result


# ── Permits, people, documents ──────────────────────────────────────────────


async def delete_permits(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    refs: Sequence[str],
    *,
    keep_auto: int = snapshots.DEFAULT_AUTO_KEEP,
) -> DeleteResult:
    """`refs` are permit ids or exact entity names. Shots are detached; a permit has no link to
    a location in the model, so there is nothing to detach there."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    wanted = _clean(refs)
    permits = list(
        (await session.execute(select(Permit).where(Permit.project_id == project.id))).scalars()
    )
    keys: dict[str, list[Permit]] = {}
    for p in permits:
        keys.setdefault(p.entity, []).append(p)
    found, missing = _resolve(wanted, keys, {p.id: p for p in permits})
    result = DeleteResult(missing=missing)
    unique = {p.id: p for _, p in found}
    if not unique:
        return result
    ids = list(unique)
    names = sorted(p.entity for p in unique.values())
    await _snapshot(session, actor, project, "permits", names, result, keep_auto)
    result.cascade = {
        "shots_detached": await _count(session, ShotPermit.permit_id, ids),
        "canvas_nodes": await _count(session, CanvasNode.permit_id, ids),
        "threads_archived": await comments.archive_targets(session, project.id, "permit", ids),
    }
    await session.execute(delete(Permit).where(Permit.id.in_(ids)))
    await session.flush()
    result.deleted = names
    audit(session, actor, "permit.deleted", project.slug, names=",".join(names))
    await live.emit(session, project.id, live.PERMITS, None, actor)
    return result


async def delete_people(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    refs: Sequence[str],
    *,
    keep_auto: int = snapshots.DEFAULT_AUTO_KEEP,
) -> DeleteResult:
    """`refs` are person ids or exact names of the PROJECT's people. Workspace contacts are shared
    by other projects and are refused. Shots are detached. The project's people are in the
    snapshot (format 2), so the owner can bring them back with `restore_snapshot`."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    wanted = _clean(refs)
    people = list(
        (
            await session.execute(
                select(Person).where(
                    (Person.project_id == project.id) | (Person.project_id.is_(None))
                )
            )
        ).scalars()
    )
    keys: dict[str, list[Person]] = {}
    for p in people:
        if p.project_id is not None:
            keys.setdefault(p.name, []).append(p)
    found, missing = _resolve(wanted, keys, {p.id: p for p in people})
    result = DeleteResult(missing=missing)
    unique = {p.id: p for _, p in found}
    shared = sorted(p.name for p in unique.values() if p.project_id is None)
    if shared:
        raise ValidationError("workspace contacts belong to every project", people=shared)
    if not unique:
        return result
    ids = list(unique)
    names = sorted(p.name for p in unique.values())
    await _snapshot(session, actor, project, "people", names, result, keep_auto)
    result.cascade = {
        "shots_detached": await _count(session, ShotPerson.person_id, ids),
        "threads_archived": await comments.archive_targets(session, project.id, "person", ids),
    }
    await session.execute(delete(Person).where(Person.id.in_(ids)))
    await session.flush()
    result.deleted = names
    audit(session, actor, "person.deleted", project.slug, names=",".join(names))
    await live.emit(session, project.id, live.PEOPLE, None, actor)
    return result


async def delete_documents(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    refs: Sequence[str],
    *,
    keep_auto: int = snapshots.DEFAULT_AUTO_KEEP,
) -> DeleteResult:
    """`refs` are document ids or exact titles. Canvas nodes that show them go too."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    wanted = _clean(refs)
    docs = list(
        (await session.execute(select(Document).where(Document.project_id == project.id))).scalars()
    )
    keys: dict[str, list[Document]] = {}
    for d in docs:
        keys.setdefault(d.title, []).append(d)
    found, missing = _resolve(wanted, keys, {d.id: d for d in docs})
    result = DeleteResult(missing=missing)
    unique = {d.id: d for _, d in found}
    if not unique:
        return result
    ids = list(unique)
    names = sorted(d.title for d in unique.values())
    await _snapshot(session, actor, project, "documents", names, result, keep_auto)
    result.cascade = {
        "canvas_nodes": await _count(session, CanvasNode.document_id, ids),
        "threads_archived": await comments.archive_targets(session, project.id, "document", ids),
    }
    await session.execute(delete(Document).where(Document.id.in_(ids)))
    await session.flush()
    result.deleted = names
    audit(session, actor, "document.deleted", project.slug, titles=",".join(names))
    await live.emit(session, project.id, live.DOCUMENTS, None, actor)
    return result
