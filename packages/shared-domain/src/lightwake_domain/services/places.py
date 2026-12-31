# SPDX-License-Identifier: AGPL-3.0-or-later
"""A member's own reusable places («Mis sitios», ADR-057).

A place belongs to ONE member. Row level security only isolates the workspace, so every statement
here also filters by the owner: to anybody else (the workspace owner included) a place does not
exist. No audit entry and no live event names one, since the rest of the workspace reads those.

A project location made from a place is a COPY linked by `Location.place_id`: editing either one
never changes the other.
"""

from typing import Any
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import delete, func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import LocationRole, Role
from lightwake_domain.errors import ConflictError, ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import (
    Location,
    Place,
    Project,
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
from lightwake_domain.services import access, deletes, locations, site_copies
from lightwake_domain.services.common import audit, get_project, shots_by_code
from lightwake_domain.services.concurrency import StaleError, require_fresh

DEFAULT_TIMEZONE = "Europe/Madrid"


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
    session: AsyncSession,
    actor: Actor,
    project: Project,
    place: Place,
    *,
    location_id: uuid.UUID | None = None,
) -> tuple[Location, bool]:
    """The project's location of this place: the one already linked, else the one of the same
    name (linked now if it had no place; its data is never overwritten), else a copy. The flag
    says it is a copy made now,
    which takes `location_id` when given (an undo bringing one back)."""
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
        **{k: getattr(place, k) for k in site_copies.COPIED},
    )
    if location_id is not None:
        loc.id = location_id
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

    A site that `replace` leaves at no shot also leaves the project when it is an untouched copy of
    the actor's (`site_copies.drop_unused`); `dropped_sites` names them.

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
    shots = await shots_by_code(session, project, codes)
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

    before = await site_copies.links(session, list(shots))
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
    # once every shot has moved: a replaced copy may still be at another one
    dropped_sites = await site_copies.drop_unused(session, actor, project, sorted(replaced))
    after = await site_copies.links(session, list(changed))
    return {
        **await locations.get_location(session, actor, ref, str(loc.id)),
        "previous": [site_copies.shot_links(code, before[i]) for i, code in changed.items()],
        "current": [site_copies.shot_links(code, after[i]) for i, code in changed.items()],
        "created": created,
        "dropped_sites": dropped_sites,
    }


async def set_shot_locations(
    session: AsyncSession, actor: Actor, ref: str, data: SetShotLocationsIn
) -> dict[str, Any]:
    """Make some shots have exactly these locations, in this order (project editor or above): the
    undo of a bulk call. One transaction, all or nothing. A shot that already has them is left
    alone; a shot that has neither them nor what `expected` says fails the call as stale.

    `drop` then removes the project copies the undone call made (`site_copies.drop`), so that a
    private site does not stay where the rest of the project reads it. No snapshot is taken: it
    would keep the very data that is being taken back. The only locations ever created here are
    copies the actor's own change had removed (`_restore`), under their old id."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    await session.execute(
        select(Project.id).where(Project.id == project.id).with_for_update(key_share=True)
    )
    shots = await shots_by_code(session, project, [item.code for item in data.items])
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
    for missing in sorted(ids - known):
        restored = await _restore(session, actor, project, missing)
        if restored != missing:  # the project has this site again under another id
            wanted = {
                shot_id: list(dict.fromkeys(restored if x == missing else x for x in links))
                for shot_id, links in wanted.items()
            }

    now = await site_copies.links(session, list(shots))
    changed = {shot_id: code for shot_id, code in shots.items() if now[shot_id] != wanted[shot_id]}
    if data.expected is not None:
        expected = {x.code: [link.location_id for link in x.links] for x in data.expected}
        stale = [code for i, code in changed.items() if now[i] != expected[code]]
        if stale:
            current = [
                site_copies.shot_links(code, now[i]) for i, code in changed.items() if code in stale
            ]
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
                        role=site_copies.role_at(order),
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
        if reason := await site_copies.drop(session, actor, project, location_id):
            kept.append({"location_id": str(location_id), "reason": reason})
        else:
            dropped.append(str(location_id))
    return {"changed": list(changed.values()), "dropped": dropped, "kept": kept}


async def _restore(
    session: AsyncSession, actor: Actor, project: Project, location_id: uuid.UUID
) -> uuid.UUID:
    """Brings back, from the actor's own place, a copy that their own change removed from this
    project: nothing else can be re-created. It takes its old id. A place edited since would not
    give the same copy (and could show the project something written later): that is refused."""
    removed = await site_copies.removal(session, actor, project, location_id)
    owner = await access.member_id(session, actor)
    place = None
    if removed is not None and owner is not None:
        place = await _named(session, actor, owner, removed[0])
    if removed is None or place is None:
        raise NotFoundError("location not found", key=str(location_id))
    if place.updated_at > removed[1]:
        raise StaleError("your site changed since it left the project", current={"items": []})
    # the caller's link change names this id in its audit entry and live event
    loc, _ = await _location_for(session, actor, project, place, location_id=location_id)
    return loc.id
