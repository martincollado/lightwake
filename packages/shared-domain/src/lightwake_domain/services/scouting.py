# SPDX-License-Identifier: AGPL-3.0-or-later
"""Scouting photos (README §4.3, E12): upload, read the EXIF, propose a site, show the sun.

- A photo is an `Asset` of kind `scouting_photo`. Its `exif` column holds two namespaces: `photo`
  (what the file said, from `scouting.extract`) and `scouting` (what the user decided: the
  location it belongs to, the time zone they picked, the proposal born from it).
- A site is never created here. A photo with GPS and no project location within 150 m produces a
  proposal (`origin="scouting"`, the closed vocabulary's `create_location`), applied only when the
  user accepts it. A location near the photo is only suggested: attaching is the user's click.
- The sun at the photo and on the shoot day is computed on read and never stored.
"""

from dataclasses import dataclass
from datetime import date, datetime
from typing import Any
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live, scouting
from lightwake_domain.auth import Actor
from lightwake_domain.enums import AssetKind, ProposalStatus, Role
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.models import Asset, Location, Proposal
from lightwake_domain.schemas import ChangeIn, ProposalIn
from lightwake_domain.services import locations as locations_svc
from lightwake_domain.services import media, proposals
from lightwake_domain.services.common import audit, get_project
from lightwake_domain.storage import Storage as Store

SCOUTING_IMAGES = {"image/jpeg", "image/png", "image/webp"}
ORIGIN = "scouting"
KEY_PREFIX = "scouting:"


@dataclass
class PhotoResult:
    """One file of an upload: the stored photo, or why it was refused."""

    name: str | None
    asset: Asset | None = None
    error: str | None = None
    duplicate: bool = False


def _state(asset: Asset) -> dict[str, Any]:
    return asset.exif or {}


def _set(asset: Asset, photo: dict[str, Any] | None = None, **decided: Any) -> None:
    """Rewrites the JSONB whole: SQLAlchemy does not see in-place changes."""
    state = dict(_state(asset))
    if photo is not None:
        state["photo"] = photo
    mine = dict(state.get("scouting") or {})
    mine.update(decided)
    state["scouting"] = {k: v for k, v in mine.items() if v is not None}
    asset.exif = state


async def _project_places(
    session: AsyncSession, project_id: uuid.UUID
) -> list[tuple[str, float, float]]:
    rows = await session.execute(
        select(Location.id, Location.lat, Location.lon).where(
            Location.project_id == project_id, Location.lat.is_not(None), Location.lon.is_not(None)
        )
    )
    return [(str(i), float(a), float(o)) for i, a, o in rows if a is not None and o is not None]


async def _pending_sites(
    session: AsyncSession, project_id: uuid.UUID
) -> list[tuple[str, float, float]]:
    """Sites already proposed by earlier scouting photos and still undecided: (proposal id, lat, lon)."""
    rows = await session.execute(
        select(Proposal).where(
            Proposal.project_id == project_id,
            Proposal.origin == ORIGIN,
            Proposal.status == ProposalStatus.PENDING,
        )
    )
    out = []
    for proposal in rows.scalars():
        data = proposal.changes[0]["data"] if proposal.changes else {}
        if data.get("lat") is not None and data.get("lon") is not None:
            out.append((str(proposal.id), float(data["lat"]), float(data["lon"])))
    return out


async def _site_name(session: AsyncSession, project_id: uuid.UUID, facts: dict[str, Any]) -> str:
    """«Sitio de la foto <date time>», unique: `upsert_locations` matches by name, so a repeated
    name would overwrite the coordinates of an existing place."""
    taken = facts.get("taken_local")
    stamp = datetime.fromisoformat(taken).strftime("%Y-%m-%d %H:%M") if taken else "sin fecha"
    taken_names = set(
        (await session.execute(select(Location.name).where(Location.project_id == project_id)))
        .scalars()
        .all()
    )
    pending = await session.execute(
        select(Proposal.changes).where(
            Proposal.project_id == project_id,
            Proposal.origin == ORIGIN,
            Proposal.status == ProposalStatus.PENDING,
        )
    )
    for changes in pending.scalars():
        taken_names.update(
            c["data"].get("name") for c in changes if c.get("op") == "create_location"
        )
    base = f"Sitio de la foto {stamp}"
    name, n = base, 2
    while name in taken_names:
        name, n = f"{base} ({n})", n + 1
    return name


async def add_photo(
    session: AsyncSession,
    actor: Actor,
    storage: Store,
    ref: str,
    data: bytes,
    *,
    mime: str,
    name: str | None = None,
    canvas_at: tuple[float, float] | None = None,
) -> PhotoResult:
    """Stores one photo and, when it has GPS and no project location within 150 m, proposes a site.

    Metadata is read before anything is written, so a refused file leaves no trace."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    try:
        if mime.lower().startswith(("image/heic", "image/heif", "image/avif")):
            scouting.reject_heic()
        clean = media.normalize_mime(mime)
        if clean not in SCOUTING_IMAGES:
            raise ValidationError("scouting photos must be JPEG, PNG or WebP", mime=clean)
        facts = scouting.extract(data).as_dict()
    except ValidationError as exc:
        return PhotoResult(name=name, error=str(exc))

    try:  # size and emptiness are checked here too: a refused file must not sink the batch
        asset = await media.store_asset(
            session,
            actor,
            storage,
            data,
            kind=AssetKind.SCOUTING_PHOTO,
            mime=clean,
            project=project,
            original_name=name,
        )
    except ValidationError as exc:
        return PhotoResult(name=name, error=str(exc))
    twin = (
        await session.execute(
            select(Asset)
            .where(
                Asset.project_id == project.id,
                Asset.kind == AssetKind.SCOUTING_PHOTO,
                Asset.sha256 == asset.sha256,
                Asset.id != asset.id,
            )
            .limit(1)
        )
    ).scalar_one_or_none()
    if twin is not None:
        await session.delete(asset)
        await session.flush()
        # a photo whose proposal was discarded may be dropped again to get a new one
        await _repropose_if_orphan(session, actor, project.slug, twin, canvas_at)
        return PhotoResult(name=name, asset=twin, duplicate=True)

    _set(asset, photo=facts)
    if facts["lat"] is not None and not await _suggest_exists(session, project.id, facts):
        await _propose_site(session, actor, project.slug, asset, facts, canvas_at)
    audit(session, actor, "scouting.photo_added", project.slug, gps=facts["lat"] is not None)
    await session.flush()
    await live.emit(session, project.id, live.LOCATIONS, [asset.id], actor)
    return PhotoResult(name=name, asset=asset)


async def _repropose_if_orphan(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    asset: Asset,
    canvas_at: tuple[float, float] | None,
) -> None:
    """A GPS photo with no site, no nearby location and no live proposal gets a fresh proposal."""
    state = _state(asset)
    facts = state.get("photo") or {}
    mine = state.get("scouting") or {}
    if facts.get("lat") is None or mine.get("location_id"):
        return
    current = (
        await session.get(Proposal, uuid.UUID(mine["proposal_id"]))
        if mine.get("proposal_id")
        else None
    )
    if current is not None and current.status != ProposalStatus.DISCARDED:
        return  # pending: still waiting; accepted: the site exists
    project = await get_project(session, actor, ref)
    if await _suggest_exists(session, project.id, facts):
        return
    await _propose_site(session, actor, ref, asset, facts, canvas_at)
    await session.flush()


async def _suggest_exists(
    session: AsyncSession, project_id: uuid.UUID, facts: dict[str, Any]
) -> bool:
    """True when a location (or an earlier pending proposal) already covers this point."""
    places = await _project_places(session, project_id)
    return scouting.nearest(facts["lat"], facts["lon"], places) is not None


async def _propose_site(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    asset: Asset,
    facts: dict[str, Any],
    canvas_at: tuple[float, float] | None,
) -> None:
    project = await get_project(session, actor, ref)
    pending = await _pending_sites(session, project.id)
    group = scouting.nearest(facts["lat"], facts["lon"], pending)
    if group is not None:  # same spot as a proposal still waiting: share it, do not duplicate
        _set(asset, proposal_id=group[0])
        return
    name = await _site_name(session, project.id, facts)
    site = {
        "name": name,
        "lat": facts["lat"],
        "lon": facts["lon"],
        "external_key": f"{KEY_PREFIX}{asset.id}",
    }
    if canvas_at is not None:
        site["_canvas"] = {"x": canvas_at[0], "y": canvas_at[1]}
    proposal = await proposals.propose(
        session,
        actor,
        ref,
        ProposalIn(
            request=f"Scouting photo {asset.original_name or asset.id}",
            summary=name,
            changes=[
                ChangeIn(
                    op="create_location",
                    data=site,
                    why="Position read from the GPS of a scouting photo. Not verified on site.",
                )
            ],
            context={"asset_id": str(asset.id), "site_key": f"{KEY_PREFIX}{asset.id}"},
        ),
        origin=ORIGIN,
    )
    _set(asset, proposal_id=str(proposal.id))


async def upload(
    session: AsyncSession,
    actor: Actor,
    storage: Store,
    ref: str,
    files: list[tuple[str | None, str, bytes]],
    *,
    canvas_at: tuple[float, float] | None = None,
) -> list[PhotoResult]:
    """Several photos; one bad file does not stop the others. `files`: (name, mime, bytes)."""
    results = []
    for i, (name, mime, data) in enumerate(files):
        at = (canvas_at[0] + 40 * i, canvas_at[1] + 40 * i) if canvas_at else None
        results.append(
            await add_photo(session, actor, storage, ref, data, mime=mime, name=name, canvas_at=at)
        )
    return results


async def set_photo(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    asset_id: uuid.UUID,
    *,
    location_id: uuid.UUID | None = None,
    timezone: str | None = None,
    clear_location: bool = False,
) -> Asset:
    """The user's decisions on a photo: which location it belongs to, which zone its clock was in."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    asset = await _photo(session, project.id, asset_id)
    decided: dict[str, Any] = {}
    if clear_location:
        decided["location_id"] = None
    elif location_id is not None:
        loc = await session.get(Location, location_id)
        if loc is None or loc.project_id != project.id:
            raise NotFoundError("location not found")
        decided["location_id"] = str(loc.id)
    if timezone is not None:
        try:
            ZoneInfo(timezone)
        except (ZoneInfoNotFoundError, ValueError, OSError) as exc:
            raise ValidationError("unknown time zone", timezone=timezone) from exc
        decided["timezone"] = timezone
    _set(asset, **decided)
    audit(session, actor, "scouting.photo_updated", project.slug)
    await session.flush()
    await live.emit(session, project.id, live.LOCATIONS, [asset.id], actor)
    return asset


async def _photo(session: AsyncSession, project_id: uuid.UUID, asset_id: uuid.UUID) -> Asset:
    asset = await session.get(Asset, asset_id)
    if asset is None or asset.project_id != project_id or asset.kind != AssetKind.SCOUTING_PHOTO:
        raise NotFoundError("photo not found")
    return asset


def _span(start: datetime, end: datetime) -> dict[str, str]:
    return {"start": start.isoformat(), "end": end.isoformat()}


def _view(
    asset: Asset,
    places: dict[str, dict[str, Any]],
    proposal_rows: dict[str, Proposal],
    sites: dict[str, str],
    shoot_day: date | None,
) -> dict[str, Any]:
    state = _state(asset)
    facts = state.get("photo") or {}
    mine = state.get("scouting") or {}
    has_gps = facts.get("lat") is not None

    # which location is it? the user's choice, else the site born from its accepted proposal
    linked_id = mine.get("location_id")
    proposal = proposal_rows.get(mine.get("proposal_id", ""))
    if linked_id is None and proposal is not None:
        key = (proposal.context or {}).get("site_key")
        linked_id = sites.get(key) if key else None
    location = places.get(linked_id) if linked_id else None
    distance = None
    if location and has_gps and location["lat"] is not None:
        distance = scouting.distance_m(facts["lat"], facts["lon"], location["lat"], location["lon"])

    suggestion = None
    if location is None and has_gps:
        coords = [(i, p["lat"], p["lon"]) for i, p in places.items() if p["lat"] is not None]
        near = scouting.nearest(facts["lat"], facts["lon"], coords)
        if near is not None:
            suggestion = (places[near[0]], near[1])

    zone_place = location or (suggestion[0] if suggestion else None)
    tz = mine.get("timezone")
    tz_source = "user" if tz else None
    if tz is None and zone_place is not None:
        tz, tz_source = zone_place["timezone"], "location"
    needs_zone = (
        facts.get("taken_local") is not None and facts.get("utc_offset") is None and tz is None
    )
    sun_info = scouting.sun_at_photo(facts, tz) if has_gps else None

    shoot = None
    if shoot_day and has_gps and tz:
        spans = scouting.behind_camera_on(facts, shoot_day, tz)
        if spans is not None:
            shoot = {"date": shoot_day.isoformat(), "behind_camera": [_span(*s) for s in spans]}

    def brief(place: dict[str, Any], metres: float | None) -> dict[str, Any]:
        return {
            "id": place["id"],
            "slug": place["slug"],
            "name": place["name"],
            "distance_m": round(metres) if metres is not None else None,
            "shots": [{"code": s["code"], "what": s["what"]} for s in place["shots"][:5]],
        }

    instant = scouting.instant(facts, tz) if facts.get("taken_local") else None
    return {
        "id": str(asset.id),
        "name": asset.original_name,
        "mime": asset.mime,
        "bytes": asset.bytes,
        "url": f"/v1/assets/{asset.id}",
        "created_at": asset.created_at.isoformat() if asset.created_at else None,
        "has_gps": has_gps,
        "facts": facts,
        "taken": {
            "local": facts.get("taken_local"),
            "utc_offset": facts.get("utc_offset"),
            "offset_source": facts.get("offset_source"),
            "instant": instant.isoformat() if instant else None,
            "needs_zone": needs_zone,
            "timezone": tz,
            "timezone_source": tz_source,
        },
        "sun": sun_info,
        "shoot_day": shoot,
        "location": brief(location, distance) if location else None,
        "suggestion": brief(*suggestion) if suggestion else None,
        "proposal": (
            {"id": str(proposal.id), "status": proposal.status, "name": proposal.summary}
            if proposal
            else None
        ),
    }


async def list_photos(session: AsyncSession, actor: Actor, ref: str) -> list[dict[str, Any]]:
    """Photos of the project, newest first, each with its EXIF summary and computed sun."""
    project = await get_project(session, actor, ref)
    assets = list(
        (
            await session.execute(
                select(Asset)
                .where(Asset.project_id == project.id, Asset.kind == AssetKind.SCOUTING_PHOTO)
                .order_by(Asset.created_at.desc(), Asset.id)
            )
        ).scalars()
    )
    if not assets:
        return []
    places = {p["id"]: p for p in await locations_svc.list_locations(session, actor, ref)}
    wanted = {
        (_state(a).get("scouting") or {}).get("proposal_id")
        for a in assets
        if (_state(a).get("scouting") or {}).get("proposal_id")
    }
    proposal_rows = {
        str(p.id): p
        for p in (
            await session.execute(
                select(Proposal).where(Proposal.id.in_([uuid.UUID(w) for w in wanted]))
            )
        ).scalars()
    }
    sites: dict[str, str] = {}
    keys = [(p.context or {}).get("site_key") for p in proposal_rows.values()]
    keys = [k for k in keys if k]
    if keys:
        rows = await session.execute(
            select(Location.external_key, Location.id).where(
                Location.project_id == project.id, Location.external_key.in_(keys)
            )
        )
        sites = {k: str(i) for k, i in rows if k is not None}
    return [_view(a, places, proposal_rows, sites, project.shoot_from) for a in assets]


async def location_photos(
    session: AsyncSession, actor: Actor, location_id: uuid.UUID
) -> list[dict[str, Any]]:
    """Photos that belong to one location (linked by the user or through an accepted proposal)."""
    actor.read()
    loc = await session.get(Location, location_id)
    if loc is None:
        raise NotFoundError("location not found")
    return [
        p
        for p in await list_photos(session, actor, str(loc.project_id))
        if p["location"] and p["location"]["id"] == str(loc.id)
    ]
