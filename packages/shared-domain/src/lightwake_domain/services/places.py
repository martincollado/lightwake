# SPDX-License-Identifier: AGPL-3.0-or-later
"""A member's own reusable places («Mis sitios», ADR-057).

A place belongs to ONE member. Row level security only isolates the workspace, so every statement
here also filters by the owner: to anybody else (the workspace owner included) a place does not
exist. No audit entry and no live event names one, since the rest of the workspace reads those.

A project location made from a place is a COPY linked by `Location.place_id`: editing either one
never changes the other.
"""

import json
from typing import Any
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import Text, cast, delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import LocationRole, ProposalStatus, Role
from lightwake_domain.errors import ConflictError, ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import (
    Asset,
    AuditEntry,
    CanvasNode,
    CommentThread,
    Location,
    Part,
    Place,
    Project,
    Proposal,
    Shot,
    ShotLocation,
)
from lightwake_domain.schemas import (
    GUARD_KEYS,
    NewPlaceIn,
    PlaceIn,
    PlacePatch,
    SetShotLocationsIn,
    UsePlaceIn,
    UsePlaceOnShotsIn,
)
from lightwake_domain.services import access, deletes, locations
from lightwake_domain.services.common import audit, get_project, parse_shot_code
from lightwake_domain.services.concurrency import StaleError, require_fresh

DEFAULT_TIMEZONE = "Europe/Madrid"
#: what a project location copies from the place it is made from
COPIED = (
    "name",
    "setting",
    "map_query",
    "lat",
    "lon",
    "timezone",
    "access",
    "tide_station",
    "notes",
)


async def _owner(session: AsyncSession, actor: Actor) -> uuid.UUID:
    owner = await access.member_id(session, actor)
    if owner is None:
        raise ForbiddenError("places belong to a person: this connection is not one")
    return owner


def _mine(actor: Actor, owner: uuid.UUID) -> tuple[Any, Any]:
    return (Place.workspace_id == actor.workspace_id, Place.owner_member_id == owner)


async def _get(
    session: AsyncSession,
    actor: Actor,
    owner: uuid.UUID,
    place_id: uuid.UUID | str,
    *,
    lock: bool = False,
) -> Place:
    """One of the owner's places. A missing id and somebody else's answer the same."""
    try:
        pid = uuid.UUID(str(place_id))
    except ValueError:
        raise NotFoundError("place not found") from None
    stmt = select(Place).where(Place.id == pid, *_mine(actor, owner))
    if lock:
        stmt = stmt.with_for_update()
    place = (await session.execute(stmt)).scalar_one_or_none()
    if place is None:
        raise NotFoundError("place not found")
    return place


async def _named(session: AsyncSession, actor: Actor, owner: uuid.UUID, name: str) -> Place | None:
    stmt = select(Place).where(func.lower(Place.name) == func.lower(name), *_mine(actor, owner))
    return (await session.execute(stmt)).scalar_one_or_none()


async def _project_counts(
    session: AsyncSession, actor: Actor, ids: list[uuid.UUID]
) -> dict[uuid.UUID, int]:
    """Projects with a copy of each place, among those the actor can still see."""
    if not ids:
        return {}
    rows = await session.execute(
        select(Location.place_id, func.count(func.distinct(Location.project_id)))
        .where(
            Location.workspace_id == actor.workspace_id,
            Location.place_id.in_(ids),
            access.project_filter(actor, Location.project_id),
        )
        .group_by(Location.place_id)
    )
    return {place_id: n for place_id, n in rows if place_id is not None}


def _out(place: Place, project_count: int) -> dict[str, Any]:
    return {
        "id": str(place.id),
        "name": place.name,
        "setting": place.setting,
        "map_query": place.map_query,
        "lat": float(place.lat) if place.lat is not None else None,
        "lon": float(place.lon) if place.lon is not None else None,
        "timezone": place.timezone,
        "access": place.access,
        "tide_station": place.tide_station,
        "notes": place.notes,
        "project_count": project_count,
        "updated_at": place.updated_at.isoformat(),
    }


async def _one(session: AsyncSession, actor: Actor, place: Place) -> dict[str, Any]:
    await session.refresh(place)
    counts = await _project_counts(session, actor, [place.id])
    return _out(place, counts.get(place.id, 0))


def _check(place: Place) -> None:
    if (place.lat is None) != (place.lon is None):
        raise ValidationError("latitude and longitude go together")
    try:
        ZoneInfo(place.timezone)
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise ValidationError("unknown timezone", timezone=place.timezone) from exc


async def list_places(session: AsyncSession, actor: Actor) -> list[dict[str, Any]]:
    actor.read()
    owner = await access.member_id(session, actor)
    if owner is None:
        return []
    stmt = select(Place).where(*_mine(actor, owner)).order_by(func.lower(Place.name), Place.id)
    places = list((await session.execute(stmt)).scalars())
    counts = await _project_counts(session, actor, [p.id for p in places])
    return [_out(p, counts.get(p.id, 0)) for p in places]


async def _insert(session: AsyncSession, actor: Actor, owner: uuid.UUID, data: PlaceIn) -> Place:
    place = Place(workspace_id=actor.workspace_id, owner_member_id=owner, **data.model_dump())
    _check(place)
    try:
        async with session.begin_nested():  # the unique name settles two creations at once
            session.add(place)
    except IntegrityError as exc:
        raise ConflictError("you already have a place with this name", name=data.name) from exc
    return place


async def create_place(session: AsyncSession, actor: Actor, data: PlaceIn) -> dict[str, Any]:
    actor.write()
    owner = await _owner(session, actor)
    if await _named(session, actor, owner, data.name):
        raise ConflictError("you already have a place with this name", name=data.name)
    return await _one(session, actor, await _insert(session, actor, owner, data))


async def update_place(
    session: AsyncSession, actor: Actor, place_id: uuid.UUID | str, patch: PlacePatch
) -> dict[str, Any]:
    """Absent keeps, null clears. The project copies are never touched."""
    actor.write()
    owner = await _owner(session, actor)
    place = await _get(session, actor, owner, place_id)
    counts = await _project_counts(session, actor, [place.id])
    await require_fresh(
        session, place, patch.expected_updated_at, project_count=counts.get(place.id, 0)
    )
    changes = patch.model_dump(exclude_unset=True, exclude=GUARD_KEYS)
    for required in ("name", "setting", "timezone"):
        if required in changes and changes[required] is None:
            raise ValidationError(f"{required} cannot be cleared", field=required)
    if "name" in changes:
        other = await _named(session, actor, owner, changes["name"])
        if other is not None and other.id != place.id:
            raise ConflictError("you already have a place with this name", name=changes["name"])
    try:
        async with session.begin_nested():
            for k, v in changes.items():
                setattr(place, k, v)
            _check(place)
    except IntegrityError as exc:
        raise ConflictError("you already have a place with this name") from exc
    return await _one(session, actor, place)


async def delete_place(
    session: AsyncSession, actor: Actor, place_id: uuid.UUID | str
) -> deletes.DeleteResult:
    """The place only: the project copies stay, unlinked (ON DELETE SET NULL). There is no
    snapshot, because no project content goes."""
    actor.write()
    owner = await _owner(session, actor)
    place = await _get(session, actor, owner, place_id, lock=True)
    linked = (
        await session.execute(
            select(func.count())
            .select_from(Location)
            .where(
                Location.workspace_id == actor.workspace_id,
                Location.place_id == place.id,
                access.project_filter(actor, Location.project_id),
            )
        )
    ).scalar_one()
    result = deletes.DeleteResult(deleted=[place.name], cascade={"locations_unlinked": linked})
    await session.delete(place)
    await session.flush()
    return result


# ── Using a place on a shot ─────────────────────────────────────────────────


async def _timezone_for(session: AsyncSession, project: Project) -> str:
    """The zone the project's locations agree on, else the default."""
    zones = list(
        (
            await session.execute(
                select(Location.timezone).where(Location.project_id == project.id).distinct()
            )
        ).scalars()
    )
    return zones[0] if len(zones) == 1 else DEFAULT_TIMEZONE


async def _by_new(
    session: AsyncSession, actor: Actor, owner: uuid.UUID, project: Project, new: NewPlaceIn
) -> Place:
    """The owner's place of that name, untouched, or a new one. Coordinates are never guessed."""
    if found := await _named(session, actor, owner, new.name):
        return found
    data = PlaceIn(
        name=new.name, setting=new.setting, timezone=await _timezone_for(session, project)
    )
    try:
        return await _insert(session, actor, owner, data)
    except ConflictError:  # created meanwhile from another project
        if found := await _named(session, actor, owner, new.name):
            return found
        raise


async def _location_for(
    session: AsyncSession, actor: Actor, project: Project, place: Place
) -> tuple[Location, bool]:
    """The project's location of this place: the one already linked, else the one of the same
    name (linked now if it had no place; its data is never overwritten), else a copy. The flag
    says it is a copy made now."""
    rows = list(
        (
            await session.execute(
                select(Location)
                .where(Location.project_id == project.id)
                .order_by(Location.created_at, Location.id)
            )
        ).scalars()
    )
    if linked := next((x for x in rows if x.place_id == place.id), None):
        return linked, False
    wanted = place.name.lower()
    named = sorted(
        (x for x in rows if x.name.lower() == wanted),
        key=lambda x: (x.name != place.name, x.place_id is not None),
    )
    if named:
        loc = named[0]
        if loc.place_id is None:
            # `updated_at` is kept: nothing a person edits changed
            await session.execute(
                update(Location)
                .where(Location.id == loc.id)
                .values(place_id=place.id, updated_at=Location.updated_at)
            )
            await session.refresh(loc)
        return loc, False
    loc = Location(
        workspace_id=actor.workspace_id,
        project_id=project.id,
        place_id=place.id,
        **{k: getattr(place, k) for k in COPIED},
    )
    session.add(loc)
    await session.flush()
    # the id is what lets «Undo» tell this copy from a location that was only adopted
    audit(session, actor, "location.created", project.slug, name=loc.name, location_id=loc.id)
    return loc, True


async def use_place_on_shot(
    session: AsyncSession, actor: Actor, ref: str, code: str, data: UsePlaceIn
) -> dict[str, Any]:
    """One shot: `use_place_on_shots` with one code."""
    out = await use_place_on_shots(session, actor, ref, [code], data)
    del out["previous"], out["current"]
    return out


async def use_place_on_shots(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    codes: list[str],
    data: UsePlaceIn | UsePlaceOnShotsIn,
) -> dict[str, Any]:
    """Put one site at many shots: one of the actor's places, a new one or (`location_id`) a
    location the project has. One transaction: an unknown code fails the whole call. Retrying gives
    the same result. One location, one audit entry, one live event.

    Returns the location plus, for the shots it changed only, their links `previous` to the call and
    `current` after it, and `created` when it copied the place into the project:
    `set_shot_locations(items=previous, expected=current, drop=[id] if created)` undoes it."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    location_id = data.location_id if isinstance(data, UsePlaceOnShotsIn) else None
    if sum(x is not None for x in (data.place_id, data.new, location_id)) != 1:
        bulk = isinstance(data, UsePlaceOnShotsIn)
        allowed = "place_id, location_id and new" if bulk else "place_id and new"
        raise ValidationError(f"give exactly one of {allowed}")
    # one at a time per project: two retries must not both find no location and create two
    await session.execute(
        select(Project.id).where(Project.id == project.id).with_for_update(key_share=True)
    )
    shots = await _shots_by_code(session, project, codes)
    created = False

    if location_id is not None:
        loc = (
            await session.execute(
                select(Location).where(
                    Location.id == location_id, Location.project_id == project.id
                )
            )
        ).scalar_one_or_none()
        if loc is None:
            raise NotFoundError("location not found", key=str(location_id))
    else:
        owner = await _owner(session, actor)
        if data.place_id is not None:
            place = await _get(session, actor, owner, data.place_id, lock=True)
        else:
            assert data.new is not None  # exactly one, checked above
            place = await _by_new(session, actor, owner, project, data.new)
        loc, created = await _location_for(session, actor, project, place)

    before = await _links(session, list(shots))
    changed: dict[uuid.UUID, str] = {}
    replaced: set[uuid.UUID] = set()
    for shot_id, code in shots.items():
        links = before[shot_id]
        primary = data.role == LocationRole.PRIMARY
        if primary and links[:1] == [loc.id]:
            continue
        if not primary and (loc.id in links[1:] or links == [loc.id]):
            continue
        if primary and data.replace and links and links[0] != loc.id:
            old = await session.get(ShotLocation, (shot_id, links[0]))
            if old is not None:
                replaced.add(links[0])
                await session.delete(old)
                await session.flush()
        await locations.set_link(session, actor, shot_id, loc.id, data.role)
        changed[shot_id] = code

    if changed:
        audit(
            session,
            actor,
            "location.shot_linked",
            project.slug,
            location=loc.name,
            name=loc.name,
            shot=", ".join(changed.values()),
            **({"replaced": len(replaced)} if replaced else {}),
        )
        await live.emit(session, project.id, live.LOCATIONS, [loc.id, *replaced], actor)
    after = await _links(session, list(changed))
    return {
        **await locations.get_location(session, actor, ref, str(loc.id)),
        "previous": [_shot_links(code, before[i]) for i, code in changed.items()],
        "current": [_shot_links(code, after[i]) for i, code in changed.items()],
        "created": created,
    }


async def set_shot_locations(
    session: AsyncSession, actor: Actor, ref: str, data: SetShotLocationsIn
) -> dict[str, Any]:
    """Make some shots have exactly these locations, in this order (project editor or above): the
    undo of a bulk call. One transaction, all or nothing. A shot that already has them is left
    alone; a shot that has neither them nor what `expected` says fails the call as stale.

    `drop` then removes the project copies the undone call made (`_drop`), so that a private site
    does not stay where the rest of the project reads it. No snapshot is taken: it would keep the
    very data that is being taken back. Locations are never created."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    await session.execute(
        select(Project.id).where(Project.id == project.id).with_for_update(key_share=True)
    )
    shots = await _shots_by_code(session, project, [item.code for item in data.items])
    wanted = {
        shot_id: [link.location_id for link in item.links]
        for shot_id, item in zip(shots, data.items, strict=True)
    }
    ids = {location_id for links in wanted.values() for location_id in links}
    known = set(
        (
            await session.execute(
                select(Location.id).where(Location.project_id == project.id, Location.id.in_(ids))
            )
        ).scalars()
    )
    if missing := ids - known:
        raise NotFoundError("location not found", key=str(min(missing)))

    now = await _links(session, list(shots))
    changed = {shot_id: code for shot_id, code in shots.items() if now[shot_id] != wanted[shot_id]}
    if data.expected is not None:
        expected = {x.code: [link.location_id for link in x.links] for x in data.expected}
        stale = [code for i, code in changed.items() if now[i] != expected[code]]
        if stale:
            current = [_shot_links(code, now[i]) for i, code in changed.items() if code in stale]
            raise StaleError(
                "the locations of these shots changed meanwhile", current={"items": current}
            )
    if changed:
        await session.execute(delete(ShotLocation).where(ShotLocation.shot_id.in_(changed)))
        for shot_id in changed:
            for order, location_id in enumerate(wanted[shot_id]):
                session.add(
                    ShotLocation(
                        workspace_id=actor.workspace_id,
                        shot_id=shot_id,
                        location_id=location_id,
                        role=_role(order),
                        order=order,
                    )
                )
        await session.flush()
        audit(
            session,
            actor,
            "location.shot_links_set",
            project.slug,
            shot=", ".join(changed.values()),
        )
        touched = {x for i in changed for x in (*now[i], *wanted[i])}
        await live.emit(session, project.id, live.LOCATIONS, list(touched), actor)
    dropped: list[str] = []
    kept: list[dict[str, str]] = []
    for location_id in dict.fromkeys(data.drop):
        if reason := await _drop(session, actor, project, location_id):
            kept.append({"location_id": str(location_id), "reason": reason})
        else:
            dropped.append(str(location_id))
    return {"changed": list(changed.values()), "dropped": dropped, "kept": kept}


async def _drop(
    session: AsyncSession, actor: Actor, project: Project, location_id: uuid.UUID
) -> str | None:
    """Removes the copy the actor made from one of their places, if nobody has done anything with
    it. None = the project has no such location now; else why it stays. When in doubt it stays."""
    # locked first: a new link or card waits on this row, so what is counted below stays true
    loc = (
        await session.execute(
            select(Location)
            .where(Location.id == location_id, Location.project_id == project.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if loc is None:
        return None
    if not await _copied_by(session, actor, loc):
        return "not_created"
    if loc.updated_at != loc.created_at:
        return "edited"
    if await session.scalar(
        select(func.count()).select_from(ShotLocation).where(ShotLocation.location_id == loc.id)
    ):
        return "linked"
    if await _referenced(session, project, loc):
        return "referenced"
    name = loc.name
    await session.delete(loc)
    await session.flush()
    audit(session, actor, "location.deleted", project.slug, names=name)
    await live.emit(session, project.id, live.LOCATIONS, None, actor)
    return None


async def _copied_by(session: AsyncSession, actor: Actor, loc: Location) -> bool:
    """True when the actor made this location by copying one of their own places. `place_id` alone
    does not say so (a location that already existed gets it too): the audit entry does."""
    owner = await access.member_id(session, actor)
    if owner is None or loc.place_id is None:
        return False
    mine = await session.scalar(
        select(Place.id).where(Place.id == loc.place_id, *_mine(actor, owner))
    )
    if mine is None:
        return False
    made_by = await session.scalars(
        select(AuditEntry.actor).where(
            AuditEntry.workspace_id == actor.workspace_id,
            AuditEntry.action == "location.created",
            AuditEntry.detail["location_id"].astext == str(loc.id),
        )
    )
    return any(who.split(":", 1)[-1] == actor.user_id for who in made_by)


async def _referenced(session: AsyncSession, project: Project, loc: Location) -> bool:
    """Anything but a shot that points at the location: a canvas card, a comment thread (archived
    ones too), a scouting photo, or a pending proposal that names it."""
    if await session.scalar(
        select(func.count()).select_from(CanvasNode).where(CanvasNode.location_id == loc.id)
    ):
        return True
    if await session.scalar(
        select(func.count())
        .select_from(CommentThread)
        .where(
            CommentThread.project_id == project.id,
            CommentThread.anchor_kind == "location",
            CommentThread.target_id == loc.id,
        )
    ):
        return True
    if await session.scalar(
        select(func.count())
        .select_from(Asset)
        .where(
            Asset.project_id == project.id,
            func.strpos(cast(Asset.exif, Text), str(loc.id)) > 0,
        )
    ):
        return True
    proposals = await session.scalars(
        select(Proposal.changes).where(
            Proposal.project_id == project.id, Proposal.status == ProposalStatus.PENDING
        )
    )
    quoted = json.dumps(loc.name, ensure_ascii=False)
    return any(quoted in json.dumps(changes, ensure_ascii=False) for changes in proposals)


async def _links(
    session: AsyncSession, shot_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[uuid.UUID]]:
    """The location ids of each shot, in order."""
    out: dict[uuid.UUID, list[uuid.UUID]] = {shot_id: [] for shot_id in shot_ids}
    rows = await session.execute(
        select(ShotLocation.shot_id, ShotLocation.location_id)
        .where(ShotLocation.shot_id.in_(shot_ids))
        .order_by(ShotLocation.order, ShotLocation.location_id)
    )
    for shot_id, location_id in rows:
        out[shot_id].append(location_id)
    return out


def _role(position: int) -> LocationRole:
    return LocationRole.PRIMARY if position == 0 else LocationRole.ALTERNATIVE


def _shot_links(code: str, location_ids: list[uuid.UUID]) -> dict[str, Any]:
    links = [{"location_id": str(x), "role": _role(i)} for i, x in enumerate(location_ids)]
    return {"code": code, "links": links}


async def _shots_by_code(
    session: AsyncSession, project: Project, codes: list[str]
) -> dict[uuid.UUID, str]:
    """Shot id to code, in the order asked. The first code the project lacks fails the call."""
    rows = await session.execute(
        select(Part.order, Shot.order, Shot.id)
        .join(Shot, Shot.part_id == Part.id)
        .where(Shot.project_id == project.id)
    )
    by_position = {(part, order): shot_id for part, order, shot_id in rows}
    found: dict[uuid.UUID, str] = {}
    for code in codes:
        shot_id = by_position.get(parse_shot_code(code))
        if shot_id is None:
            raise NotFoundError("shot not found", code=code)
        if shot_id in found:  # «1.1» and «01.1»
            raise ValidationError("a shot is named twice", code=code)
        found[shot_id] = code
    return found
