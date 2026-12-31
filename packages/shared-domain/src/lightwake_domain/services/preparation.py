# SPDX-License-Identifier: AGPL-3.0-or-later
"""The «Preparation» screen: permits, people and checklist lines written by id.

Every row is looked up by id AND project. That matters for checklists: the workspace template
rows have `project_id` NULL and row level security only separates workspaces.
"""

from collections.abc import Sequence
from typing import Any
import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import ChecklistKind, Role
from lightwake_domain.errors import ConflictError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import (
    ChecklistItem,
    Part,
    Permit,
    Person,
    Project,
    Shot,
    ShotPermit,
    ShotPerson,
)
from lightwake_domain.schemas import (
    GUARD_KEYS,
    ChecklistPatch,
    PermitBulkItem,
    PermitCreate,
    PermitPatch,
    PersonBulkItem,
    PersonPatch,
)
from lightwake_domain.services import media
from lightwake_domain.services.common import (
    get_project,
    record,
    shot_code,
    shots_by_code,
    stamp_requested_on,
    summary_ids,
)
from lightwake_domain.services.concurrency import require_fresh


async def _editable(session: AsyncSession, actor: Actor, ref: str) -> Project:
    actor.write()
    return await get_project(session, actor, ref, need=Role.EDITOR)


async def _rows(
    session: AsyncSession, model: Any, project: Project, ids: Sequence[uuid.UUID], what: str
) -> dict[uuid.UUID, Any]:
    """The rows of THIS project with these ids, locked (in id order, so two bulk edits cannot
    deadlock). Any id that is not one of them fails the whole call."""
    found = (
        await session.execute(
            select(model)
            .where(model.project_id == project.id, model.id.in_(ids))
            .order_by(model.id)
            .with_for_update()
        )
    ).scalars()
    rows = {row.id: row for row in found}
    missing = [str(i) for i in ids if i not in rows]
    if missing:
        raise NotFoundError(f"{what} not found", ids=missing)
    return rows


async def _shot_codes(
    session: AsyncSession, project: Project, link: Any, column: Any
) -> dict[uuid.UUID, list[str]]:
    """Row id (a permit or a person) to the codes of THIS project's shots it is linked to."""
    found = await session.execute(
        select(column, Part.order, Shot.order)
        .select_from(link)
        .join(Shot, Shot.id == link.shot_id)
        .join(Part, Part.id == Shot.part_id)
        .where(Shot.project_id == project.id)
        .order_by(Part.order, Shot.order)
    )
    codes: dict[uuid.UUID, list[str]] = {}
    for row_id, part, shot in found:
        codes.setdefault(row_id, []).append(shot_code(part, shot))
    return codes


async def _replace_links(
    session: AsyncSession,
    actor: Actor,
    project: Project,
    link: Any,
    key: str,
    row_id: uuid.UUID,
    codes: list[str],
) -> bool:
    """Makes the shots named by `codes` the only ones linked to the row. True if that changed."""
    wanted = set(await shots_by_code(session, project, codes))
    column = getattr(link, key)
    have = set((await session.execute(select(link.shot_id).where(column == row_id))).scalars())
    if wanted == have:
        return False
    await session.execute(delete(link).where(column == row_id, link.shot_id.in_(have - wanted)))
    for shot_id in wanted - have:
        session.add(link(workspace_id=actor.workspace_id, shot_id=shot_id, **{key: row_id}))
    await session.flush()
    return True


# ── Permits ─────────────────────────────────────────────────────────────────


def _iso(value: Any) -> str | None:
    return value.isoformat() if value else None


async def _permits_json(
    session: AsyncSession, project: Project, permits: list[Permit]
) -> list[dict[str, Any]]:
    codes = await _shot_codes(session, project, ShotPermit, ShotPermit.permit_id)
    out = []
    for p in permits:
        await session.refresh(p)  # `updated_at` comes from the database
        out.append(
            {
                "id": str(p.id),
                "updated_at": p.updated_at.isoformat(),
                "entity": p.entity,
                "scope": p.scope,
                "kind": p.kind,
                "contact": p.contact,
                "status": p.status,
                "requested_on": _iso(p.requested_on),
                "on_date": _iso(p.on_date),
                "notes": p.notes,
                "shots": codes.get(p.id, []),
            }
        )
    return out


async def _refuse_entity_clash(
    session: AsyncSession, project: Project, entity: str, own: uuid.UUID | None = None
) -> None:
    """No unique index backs this, so writes that name an entity queue on the project row."""
    await session.execute(
        select(Project.id).where(Project.id == project.id).with_for_update(key_share=True)
    )
    stmt = select(Permit.id).where(
        Permit.project_id == project.id, func.lower(Permit.entity) == func.lower(entity)
    )
    if own is not None:
        stmt = stmt.where(Permit.id != own)
    if (await session.execute(stmt.limit(1))).first() is not None:
        raise ConflictError("there is already a permit for this entity", entity=entity)


async def create_permit(
    session: AsyncSession, actor: Actor, ref: str, data: PermitCreate
) -> dict[str, Any]:
    project = await _editable(session, actor, ref)
    await _refuse_entity_clash(session, project, data.entity)
    fields = data.model_dump(exclude_unset=True, exclude={"shots"})
    permit = Permit(workspace_id=actor.workspace_id, project_id=project.id, **fields)
    stamp_requested_on(project, permit, None, fields)
    session.add(permit)
    await session.flush()
    if data.shots:
        await _replace_links(
            session, actor, project, ShotPermit, "permit_id", permit.id, data.shots
        )
    record(session, actor, "permit.created", project.slug, id=permit.id)
    await live.emit(session, project.id, live.PERMITS, [permit.id], actor)
    if data.shots:
        await live.emit(session, project.id, live.SHOTS, None, actor)
    return (await _permits_json(session, project, [permit]))[0]


async def update_permit(
    session: AsyncSession, actor: Actor, ref: str, permit_id: uuid.UUID, data: PermitPatch
) -> dict[str, Any]:
    project = await _editable(session, actor, ref)
    permit = (await _rows(session, Permit, project, [permit_id], "permit"))[permit_id]
    if data.expected_updated_at is not None:
        codes = await _shot_codes(session, project, ShotPermit, ShotPermit.permit_id)
        await require_fresh(
            session, permit, data.expected_updated_at, shots=codes.get(permit.id, [])
        )
    fields = data.model_dump(exclude_unset=True, exclude={"shots", *GUARD_KEYS})
    if "entity" in fields and fields["entity"] != permit.entity:
        await _refuse_entity_clash(session, project, fields["entity"], permit.id)
    previous = permit.status
    for name, value in fields.items():
        setattr(permit, name, value)
    stamp_requested_on(project, permit, previous, fields)
    relinked = data.shots is not None and await _replace_links(
        session, actor, project, ShotPermit, "permit_id", permit.id, data.shots
    )
    if relinked:
        permit.updated_at = func.now()  # the links are part of what the sheet saves
    await session.flush()
    record(session, actor, "permit.updated", project.slug, id=permit.id)
    await live.emit(session, project.id, live.PERMITS, [permit.id], actor)
    if relinked:
        await live.emit(session, project.id, live.SHOTS, None, actor)
    return (await _permits_json(session, project, [permit]))[0]


def _distinct(ids: list[uuid.UUID]) -> list[uuid.UUID]:
    if len(set(ids)) != len(ids):
        raise ValidationError("a row is named twice")
    return ids


async def update_permits(
    session: AsyncSession, actor: Actor, ref: str, items: list[PermitBulkItem]
) -> list[dict[str, Any]]:
    """Atomic: the bulk edit of the list, and its undo. Returns the permits in the order sent."""
    project = await _editable(session, actor, ref)
    rows = await _rows(session, Permit, project, _distinct([i.id for i in items]), "permit")
    for item in items:  # every guard first: nothing is changed if one row is stale
        await require_fresh(session, rows[item.id], item.expected_updated_at)
    for item in items:
        permit = rows[item.id]
        previous = permit.status
        fields = item.model_dump(exclude_unset=True, exclude={"id", *GUARD_KEYS})
        for name, value in fields.items():
            setattr(permit, name, value)
        stamp_requested_on(project, permit, previous, fields)
    await session.flush()
    record(
        session,
        actor,
        "permits.updated",
        project.slug,
        count=len(items),
        ids=summary_ids(rows),
    )
    await live.emit(session, project.id, live.PERMITS, [i.id for i in items], actor)
    return await _permits_json(session, project, [rows[i.id] for i in items])


# ── People ──────────────────────────────────────────────────────────────────


async def people_json(
    session: AsyncSession, project: Project, people: list[Person], *, written: bool = True
) -> list[dict[str, Any]]:
    """`written` rows are reloaded (`updated_at` comes from the database); just-read ones not."""
    codes = await _shot_codes(session, project, ShotPerson, ShotPerson.person_id)
    out = []
    for p in people:
        if written:
            await session.refresh(p)
        out.append(
            {
                "id": str(p.id),
                "updated_at": p.updated_at.isoformat(),
                "name": p.name,
                "role": p.role,
                "planned": p.planned,
                "contact": p.contact,
                "image_release": p.image_release,
                "notes": p.notes,
                "workspace_level": p.project_id is None,
                "shots": codes.get(p.id, []),
            }
        )
    return out


async def list_people(session: AsyncSession, actor: Actor, ref: str) -> list[dict[str, Any]]:
    """The project's people and the workspace contacts, with this project's shots only."""
    people = await media.list_people(session, actor, ref)
    project = await get_project(session, actor, ref)
    return await people_json(session, project, people, written=False)


async def update_person(
    session: AsyncSession, actor: Actor, ref: str, person_id: uuid.UUID, data: PersonPatch
) -> dict[str, Any]:
    """Only the project's own people: a workspace contact belongs to other projects too."""
    project = await _editable(session, actor, ref)
    person = (await _rows(session, Person, project, [person_id], "person"))[person_id]
    if data.expected_updated_at is not None:
        codes = await _shot_codes(session, project, ShotPerson, ShotPerson.person_id)
        await require_fresh(
            session, person, data.expected_updated_at, shots=codes.get(person.id, [])
        )
    for name, value in data.model_dump(exclude_unset=True, exclude={"shots", *GUARD_KEYS}).items():
        setattr(person, name, value)
    if data.shots is not None and await _replace_links(
        session, actor, project, ShotPerson, "person_id", person.id, data.shots
    ):
        person.updated_at = func.now()
    await session.flush()
    record(session, actor, "person.updated", project.slug, id=person.id)
    await live.emit(session, project.id, live.PEOPLE, [person.id], actor)
    return (await people_json(session, project, [person]))[0]


async def update_people(
    session: AsyncSession, actor: Actor, ref: str, items: list[PersonBulkItem]
) -> list[dict[str, Any]]:
    """Atomic: the bulk image release edit, and its undo. Returns the people in the order sent."""
    project = await _editable(session, actor, ref)
    rows = await _rows(session, Person, project, _distinct([i.id for i in items]), "person")
    for item in items:
        await require_fresh(session, rows[item.id], item.expected_updated_at)
    for item in items:
        rows[item.id].image_release = item.image_release
    await session.flush()
    record(
        session,
        actor,
        "people.updated",
        project.slug,
        count=len(items),
        ids=summary_ids(rows),
    )
    await live.emit(session, project.id, live.PEOPLE, [i.id for i in items], actor)
    return await people_json(session, project, [rows[i.id] for i in items])


# ── Checklists ──────────────────────────────────────────────────────────────


def line_json(item: ChecklistItem) -> dict[str, Any]:
    return {
        "id": str(item.id),
        "list": item.list,
        "text": item.text,
        "order": item.order,
        "done": item.done,
    }


async def _lines(
    session: AsyncSession, project: Project, kind: ChecklistKind | None = None
) -> list[ChecklistItem]:
    stmt = select(ChecklistItem).where(ChecklistItem.project_id == project.id)
    if kind is not None:
        stmt = stmt.where(ChecklistItem.list == kind)
    stmt = stmt.order_by(ChecklistItem.list, ChecklistItem.order, ChecklistItem.id)
    return list((await session.execute(stmt)).scalars())


async def list_checklists(session: AsyncSession, actor: Actor, ref: str) -> list[dict[str, Any]]:
    project = await get_project(session, actor, ref)
    return [line_json(i) for i in await _lines(session, project)]


async def update_checklist_item(
    session: AsyncSession, actor: Actor, ref: str, item_id: uuid.UUID, data: ChecklistPatch
) -> dict[str, Any]:
    project = await _editable(session, actor, ref)
    item = (await _rows(session, ChecklistItem, project, [item_id], "checklist line"))[item_id]
    for name, value in data.model_dump(exclude_unset=True).items():
        setattr(item, name, value)
    await session.flush()
    record(session, actor, "checklist.item_updated", project.slug, id=item.id)
    await live.emit(session, project.id, live.CHECKLIST, [item.id], actor)
    return line_json(item)


async def order_checklist(
    session: AsyncSession, actor: Actor, ref: str, kind: ChecklistKind, ids: list[uuid.UUID]
) -> list[dict[str, Any]]:
    project = await _editable(session, actor, ref)
    rows = {i.id: i for i in await _lines(session, project, kind)}
    if len(ids) != len(rows) or set(ids) != set(rows):
        raise ValidationError("ids must be exactly the lines of the list", list=kind.value)
    for position, item_id in enumerate(ids, start=1):
        rows[item_id].order = position
    await session.flush()
    record(session, actor, "checklist.reordered", project.slug, list=kind.value)
    await live.emit(session, project.id, live.CHECKLIST, ids, actor)
    return [line_json(rows[i]) for i in ids]


async def delete_checklist_item(
    session: AsyncSession, actor: Actor, ref: str, item_id: uuid.UUID
) -> bool:
    """Idempotent: False when the project has no such line (gone, or never its own)."""
    project = await _editable(session, actor, ref)
    gone = await session.execute(
        delete(ChecklistItem)
        .where(ChecklistItem.project_id == project.id, ChecklistItem.id == item_id)
        .returning(ChecklistItem.id)
    )
    if gone.first() is None:
        return False
    record(session, actor, "checklist.item_deleted", project.slug, id=item_id)
    await live.emit(session, project.id, live.CHECKLIST, [item_id], actor)
    return True


async def tick_checklist(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    kind: ChecklistKind,
    texts: list[str],
    done: bool = True,
) -> list[dict[str, Any]]:
    """Ticks (or unticks) lines of one list by their text, all or none. Idempotent."""
    project = await _editable(session, actor, ref)
    lines = await _lines(session, project, kind)
    wanted = {t.strip() for t in texts}
    missing = sorted(wanted - {i.text.strip() for i in lines})
    if missing:
        raise NotFoundError("checklist line not found", texts=missing)
    named = [i for i in lines if i.text.strip() in wanted]
    changed = [i for i in named if i.done != done]
    for item in changed:
        item.done = done
    if changed:
        await session.flush()
        record(session, actor, "checklist.ticked", project.slug, count=len(changed), done=done)
        await live.emit(session, project.id, live.CHECKLIST, [i.id for i in changed], actor)
    return [line_json(i) for i in named]
