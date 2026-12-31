# SPDX-License-Identifier: AGPL-3.0-or-later
"""Locations as the map and the location sheet read them (README E10, E11), and the per-row writes
the web uses: create, patch by id (a rename included), delete with the automatic snapshot, and
link or unlink a shot (`shot_locations`, primary or plan B).

The bulk, name-keyed write the MCP uses stays `projects.upsert_locations`. Nothing computed here
is stored: the status of a location, the sun and the hourly samples are derived on demand. A
location has no reality of its own: it is the worst of its shots (set per shot with `set_reality`).
"""

from datetime import UTC, date, datetime, timedelta
from decimal import Decimal
from typing import Any
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import Field
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live, sun
from lightwake_domain.auth import Actor
from lightwake_domain.enums import LocationRole, RealityStatus, Role, Setting
from lightwake_domain.errors import ConflictError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import (
    Frame,
    Location,
    Part,
    Place,
    Project,
    Shot,
    ShotLocation,
)
from lightwake_domain.schemas import GUARD_KEYS, Guarded, LocationIn
from lightwake_domain.services import access, deletes, site_copies
from lightwake_domain.services.common import (
    audit,
    get_project,
    get_shot_by_code,
    shot_code,
    slugify,
)
from lightwake_domain.services.concurrency import require_fresh

# Worst first. Nothing is known about a place until somebody checked it, so «to check» is the
# worst; then a place that changed; then one that needs a permit; a checked one is the best.
REALITY_WORST_FIRST: tuple[RealityStatus, ...] = (
    RealityStatus.TO_CHECK,
    RealityStatus.CHANGED,
    RealityStatus.PERMIT,
    RealityStatus.SAFE,
)


def worst_reality(statuses: list[str]) -> str:
    """The status of a place: the worst of its shots. No shots, nothing checked: «to check»."""
    present = set(statuses)
    for status in REALITY_WORST_FIRST:
        if status in present:
            return str(status.value)
    return str(RealityStatus.TO_CHECK.value)


def _num(value: Any) -> float | None:
    return float(value) if value is not None else None


def _slugs(locations: list[Location]) -> dict[uuid.UUID, str]:
    """Slug of the name; a second place with the same slug gets its id's first 8 chars."""
    seen: set[str] = set()
    out: dict[uuid.UUID, str] = {}
    for loc in sorted(locations, key=lambda x: (x.name, str(x.id))):
        slug = slugify(loc.name)
        if slug in seen:
            slug = f"{slug}-{str(loc.id)[:8]}"
        seen.add(slug)
        out[loc.id] = slug
    return out


async def list_locations(session: AsyncSession, actor: Actor, ref: str) -> list[dict[str, Any]]:
    """Every location of the project with its derived status and the shots that use it."""
    project = await get_project(session, actor, ref)
    locations = list(
        (
            await session.execute(
                select(Location).where(Location.project_id == project.id).order_by(Location.name)
            )
        ).scalars()
    )
    rows = (
        await session.execute(
            select(Shot, Part.order, ShotLocation)
            .join(Part, Part.id == Shot.part_id)
            .join(ShotLocation, ShotLocation.shot_id == Shot.id)
            .where(Shot.project_id == project.id)
            .order_by(Part.order, Shot.order)
        )
    ).all()
    frame_rows = await session.execute(
        select(Frame.shot_id, Frame.asset_id)
        .join(Shot, Shot.id == Frame.shot_id)
        .where(Shot.project_id == project.id, Frame.active.is_(True))
    )
    frames = {shot_id: asset_id for shot_id, asset_id in frame_rows}
    by_location: dict[uuid.UUID, list[dict[str, Any]]] = {}
    for shot, part_order, link in rows:
        asset = frames.get(shot.id)
        by_location.setdefault(link.location_id, []).append(
            {
                "code": shot_code(part_order, shot.order),
                "what": shot.what,
                "start_s": _num(shot.start_s),
                "end_s": _num(shot.end_s),
                "reality": shot.reality_status,
                "reality_note": shot.reality_note,
                "reality_checked_on": (
                    shot.reality_checked_on.isoformat() if shot.reality_checked_on else None
                ),
                "role": link.role,
                "frame_asset": str(asset) if asset else None,
            }
        )
    mine = await _own_places(session, actor, {x.place_id for x in locations if x.place_id})
    slugs = _slugs(locations)
    out = []
    for loc in locations:
        shots = by_location.get(loc.id, [])
        out.append(
            {
                "id": str(loc.id),
                "updated_at": loc.updated_at.isoformat(),
                "slug": slugs[loc.id],
                "name": loc.name,
                "map_query": loc.map_query,
                "lat": _num(loc.lat),
                "lon": _num(loc.lon),
                "timezone": loc.timezone,
                "public": loc.public,
                "access": loc.access,
                "has_tide_source": bool(loc.tide_station),
                "setting": loc.setting,
                # only ever says «this is one of YOUR places», never which or whose
                "place_linked": loc.place_id in mine,
                "notes": loc.notes,
                "reality": worst_reality([s["reality"] for s in shots]),
                "shots": shots,
            }
        )
    return out


async def _own_places(session: AsyncSession, actor: Actor, ids: set[uuid.UUID]) -> set[uuid.UUID]:
    """Which of these places are the actor's own."""
    if not ids or (owner := await access.member_id(session, actor)) is None:
        return set()
    stmt = select(Place.id).where(
        Place.workspace_id == actor.workspace_id,
        Place.owner_member_id == owner,
        Place.id.in_(ids),
    )
    return set((await session.execute(stmt)).scalars())


async def get_location(session: AsyncSession, actor: Actor, ref: str, key: str) -> dict[str, Any]:
    """By id or by slug, only inside this project and this workspace."""
    items = await list_locations(session, actor, ref)
    try:
        wanted = str(uuid.UUID(key))
        found = next((i for i in items if i["id"] == wanted), None)
    except ValueError:
        found = next((i for i in items if i["slug"] == key), None)
    if found is None:
        raise NotFoundError("location not found", key=key)
    return found


async def _find_location(session: AsyncSession, actor: Actor, ref: str, key: str) -> dict[str, Any]:
    """By id, by slug, or by exact name (case-insensitive): the keys an agent has at hand.

    The name is only tried when no id or slug matches, and a name two places share is refused."""
    try:
        return await get_location(session, actor, ref, key)
    except NotFoundError:
        named = [
            i for i in await list_locations(session, actor, ref) if i["name"].lower() == key.lower()
        ]
        if len(named) == 1:
            return named[0]
        if named:
            raise ValidationError("several locations have this name; use the id", key=key) from None
        raise


def hourly_samples(on: date, lat: float, lon: float, tz: str) -> list[dict[str, Any]]:
    """One sample per local hour that exists on that day (23 or 25 on a DST change).

    Hours are walked in UTC and shown in the zone, never by adding a fixed offset.
    """
    zone = ZoneInfo(tz)
    start = datetime(on.year, on.month, on.day, tzinfo=zone).astimezone(UTC)
    out: list[dict[str, Any]] = []
    for k in range(26):
        local = (start + timedelta(hours=k)).astimezone(zone)
        if local.date() != on:
            break
        az, el = sun.position(local, lat, lon)
        out.append(
            {
                "time": local.strftime("%H:%M"),
                "hour": local.hour,
                "azimuth": round(az, 1),
                "elevation": round(el, 1),
                "kind": sun._kind(el, sun.Thresholds()),
            }
        )
    return out


def solar_payload(on: date, lat: float, lon: float, tz: str) -> dict[str, Any]:
    """The sun of a day for a place: the keys of `/v1/sun` (instants as ISO with offset)
    plus the hourly samples, each tagged with the light window it falls in."""
    try:
        day = sun.solar_day(on, lat, lon, tz)
        hourly = hourly_samples(on, lat, lon, tz)
    except ZoneInfoNotFoundError as exc:
        raise ValidationError("unknown timezone", timezone=tz) from exc
    iso = lambda d: d.isoformat() if d else None  # noqa: E731
    return {
        "date": on.isoformat(),
        "timezone": tz,
        "sunrise": iso(day.sunrise),
        "sunrise_azimuth": day.sunrise_azimuth,
        "sunset": iso(day.sunset),
        "sunset_azimuth": day.sunset_azimuth,
        "noon": iso(day.noon),
        "noon_elevation": day.noon_elevation,
        "state": day.state,
        "windows": [
            {"kind": w.kind, "start": w.start.isoformat(), "end": w.end.isoformat()}
            for w in day.windows
        ],
        "hourly": hourly,
    }


async def location_sun(
    session: AsyncSession, actor: Actor, ref: str, key: str, on: date | None = None
) -> dict[str, Any]:
    """Sun of `on` (today in the place's zone when omitted). Needs coordinates: never invented."""
    loc = await get_location(session, actor, ref, key)
    if loc["lat"] is None or loc["lon"] is None:
        raise ValidationError("location has no coordinates", location=loc["name"])
    try:
        today = datetime.now(ZoneInfo(loc["timezone"])).date()
    except ZoneInfoNotFoundError as exc:
        raise ValidationError("unknown timezone", timezone=loc["timezone"]) from exc
    return {
        "location": {"id": loc["id"], "name": loc["name"]},
        **solar_payload(on or today, loc["lat"], loc["lon"], loc["timezone"]),
    }


# ── Writes, one row at a time (the web's site screens) ──────────────────────


class LocationPatch(Guarded):
    """What changes. Absent keeps; an explicit null clears the optional fields. Latitude and
    longitude travel together: both numbers or both null."""

    name: str | None = Field(default=None, min_length=1, max_length=300)
    map_query: str | None = None
    lat: Decimal | None = Field(default=None, ge=-90, le=90)
    lon: Decimal | None = Field(default=None, ge=-180, le=180)
    timezone: str | None = None
    public: bool | None = None
    access: str | None = None
    tide_station: str | None = None
    notes: str | None = None
    setting: Setting | None = None


def _check_timezone(name: str) -> None:
    try:
        ZoneInfo(name)
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
        raise ValidationError("unknown timezone", timezone=name) from exc


async def _row(
    session: AsyncSession, actor: Actor, ref: str, key: str, need: Role = Role.VIEWER
) -> tuple[Any, Location]:
    """The project and the ORM row of a location by id or slug (the slug the list derives)."""
    project = await get_project(session, actor, ref, need)
    found = await get_location(session, actor, ref, key)
    loc = await session.get(Location, uuid.UUID(found["id"]))
    if loc is None:  # pragma: no cover - the row was just listed
        raise NotFoundError("location not found", key=key)
    return project, loc


async def _name_taken(
    session: AsyncSession, project_id: uuid.UUID, name: str, *, except_id: uuid.UUID | None = None
) -> bool:
    stmt = select(Location.id).where(Location.project_id == project_id, Location.name == name)
    if except_id is not None:
        stmt = stmt.where(Location.id != except_id)
    return (await session.execute(stmt.limit(1))).first() is not None


async def create_location(
    session: AsyncSession, actor: Actor, ref: str, data: LocationIn
) -> dict[str, Any]:
    """A new place. Unlike the name-keyed upsert, a name that already exists is a conflict."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    if not data.name:
        raise ValidationError("location name is required")
    if (data.lat is None) != (data.lon is None):
        raise ValidationError("latitude and longitude go together")
    _check_timezone(data.timezone)
    if await _name_taken(session, project.id, data.name):
        raise ConflictError("a location with this name already exists", name=data.name)
    loc = Location(workspace_id=actor.workspace_id, project_id=project.id)
    for k, v in data.model_dump(exclude_unset=True, exclude=GUARD_KEYS).items():
        setattr(loc, k, v)
    session.add(loc)
    await session.flush()
    audit(session, actor, "location.created", project.slug, name=loc.name)
    await live.emit(session, project.id, live.LOCATIONS, [loc.id], actor)
    return await get_location(session, actor, ref, str(loc.id))


async def update_location(
    session: AsyncSession, actor: Actor, ref: str, key: str, patch: LocationPatch
) -> dict[str, Any]:
    """Patch by id or slug. Renaming is allowed (the slug follows the name), never to a name the
    project already uses."""
    actor.write()
    project, loc = await _row(session, actor, ref, key, Role.EDITOR)
    await require_fresh(session, loc, patch.expected_updated_at)
    changes = patch.model_dump(exclude_unset=True, exclude=GUARD_KEYS)
    for required in ("name", "timezone", "public"):
        if required in changes and changes[required] is None:
            raise ValidationError(f"{required} cannot be cleared", field=required)
    if (
        "name" in changes
        and changes["name"] != loc.name
        and await _name_taken(session, project.id, changes["name"], except_id=loc.id)
    ):
        raise ConflictError("a location with this name already exists", name=changes["name"])
    if "timezone" in changes:
        _check_timezone(changes["timezone"])
    for k, v in changes.items():
        setattr(loc, k, v)
    if (loc.lat is None) != (loc.lon is None):
        raise ValidationError("latitude and longitude go together")
    await session.flush()
    audit(session, actor, "location.updated", project.slug, name=loc.name, fields=",".join(changes))
    await live.emit(session, project.id, live.LOCATIONS, [loc.id], actor)
    return await get_location(session, actor, ref, str(loc.id))


async def update_location_by_any_key(
    session: AsyncSession, actor: Actor, ref: str, key: str, patch: LocationPatch
) -> dict[str, Any]:
    """`update_location` for a caller who has an id, a slug or the exact name (the MCP). The role
    is checked before the place is looked up, so a viewer learns nothing about what exists."""
    actor.write()
    await get_project(session, actor, ref, Role.EDITOR)
    found = await _find_location(session, actor, ref, key)
    return await update_location(session, actor, ref, found["id"], patch)


async def delete_location(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    key: str,
    *,
    keep_auto: int | None = None,
) -> deletes.DeleteResult:
    """One place, with the same automatic snapshot and cascade as the bulk `delete_locations`."""
    actor.write()
    found = await get_location(session, actor, ref, key)
    extra = {} if keep_auto is None else {"keep_auto": keep_auto}
    return await deletes.delete_locations(session, actor, ref, [found["id"]], **extra)


async def _renumber(session: AsyncSession, shot_id: uuid.UUID) -> None:
    """The first link of a shot is the primary, the rest are plan B (the model's invariant)."""
    links = (
        (
            await session.execute(
                select(ShotLocation)
                .where(ShotLocation.shot_id == shot_id)
                .order_by(ShotLocation.order, ShotLocation.location_id)
            )
        )
        .scalars()
        .all()
    )
    for i, link in enumerate(links):
        link.order = i
        link.role = LocationRole.PRIMARY if i == 0 else LocationRole.ALTERNATIVE
    await session.flush()


async def set_link(
    session: AsyncSession,
    actor: Actor,
    shot_id: uuid.UUID,
    location_id: uuid.UUID,
    role: LocationRole,
) -> None:
    """Writes the link of one shot as `link_shot` describes, without audit or live event: the
    caller has checked access and says what it did."""
    existing = (
        (
            await session.execute(
                select(ShotLocation)
                .where(ShotLocation.shot_id == shot_id)
                .order_by(ShotLocation.order)
            )
        )
        .scalars()
        .all()
    )
    mine = next((link for link in existing if link.location_id == location_id), None)
    if mine is not None:
        await session.delete(mine)
        await session.flush()
    others = [link for link in existing if link is not mine]
    if role == LocationRole.PRIMARY:
        for link in others:
            link.order += 1
        new_order = 0
    else:
        new_order = len(others)
    session.add(
        ShotLocation(
            workspace_id=actor.workspace_id,
            shot_id=shot_id,
            location_id=location_id,
            role=role,
            order=new_order,
        )
    )
    await session.flush()
    await _renumber(session, shot_id)


async def link_shot(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    key: str,
    code: str,
    role: LocationRole = LocationRole.PRIMARY,
) -> dict[str, Any]:
    """Put a shot at this place. As `primary` it becomes the shot's first place and the one that
    was first moves to plan B; as `alternative` it goes last (and is the primary if the shot had
    none). Linking again moves the link."""
    actor.write()
    project, loc = await _row(session, actor, ref, key, Role.EDITOR)
    shot = await get_shot_by_code(session, project, code)
    await set_link(session, actor, shot.id, loc.id, role)
    audit(session, actor, "location.shot_linked", project.slug, location=loc.name, shot=code)
    await live.emit(session, project.id, live.LOCATIONS, [loc.id], actor)
    return await get_location(session, actor, ref, str(loc.id))


async def unlink_shot(
    session: AsyncSession, actor: Actor, ref: str, key: str, code: str
) -> dict[str, Any]:
    """Take a shot off this place (the shot stays); its remaining places are renumbered.

    A site left at no shot also leaves the project when it is an untouched copy of the actor's
    (`site_copies.drop_unused`): `dropped_sites` says so. `previous` and `current` are the shot's
    links around the call, for `set_shot_locations` to undo it. The answer is the location as it
    was left, read before it goes."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    # the same lock as the other writers: two unlinks must not both see the site still in use
    await session.execute(
        select(Project.id).where(Project.id == project.id).with_for_update(key_share=True)
    )
    _, loc = await _row(session, actor, ref, key, Role.EDITOR)
    shot = await get_shot_by_code(session, project, code)
    link = await session.get(ShotLocation, (shot.id, loc.id))
    if link is None:
        raise NotFoundError("the shot is not at this location", code=code, location=loc.name)
    before = (await site_copies.links(session, [shot.id]))[shot.id]
    await session.delete(link)
    await session.flush()
    await _renumber(session, shot.id)
    after = (await site_copies.links(session, [shot.id]))[shot.id]
    audit(session, actor, "location.shot_unlinked", project.slug, location=loc.name, shot=code)
    await live.emit(session, project.id, live.LOCATIONS, [loc.id], actor)
    out = await get_location(session, actor, ref, str(loc.id))
    return {
        **out,
        "previous": [site_copies.shot_links(code, before)],
        "current": [site_copies.shot_links(code, after)],
        "dropped_sites": await site_copies.drop_unused(session, actor, project, [loc.id]),
    }
