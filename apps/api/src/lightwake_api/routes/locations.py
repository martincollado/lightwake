# SPDX-License-Identifier: AGPL-3.0-or-later
"""Locations as the map (E10) and the location sheet (E11) read them. Thin over the services."""

import datetime as dt

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from lightwake_api.deps import CurrentActor, Db
from lightwake_api.providers import AppSettings, TransportDep
from lightwake_domain.enums import LocationRole
from lightwake_domain.schemas import LocationIn
from lightwake_domain.services import locations as svc
from lightwake_domain.services import tides as tides_svc

router = APIRouter(prefix="/v1", tags=["locations"])


class LinkShotIn(BaseModel):
    """`primary` makes the place the shot's first (the old first moves to plan B)."""

    model_config = ConfigDict(extra="forbid")
    role: LocationRole = LocationRole.PRIMARY


@router.get("/projects/{ref}/locations")
async def list_locations(ref: str, actor: CurrentActor, db: Db) -> list[dict]:
    return await svc.list_locations(db, actor, ref)


@router.get("/projects/{ref}/locations/{key}")
async def get_location(ref: str, key: str, actor: CurrentActor, db: Db) -> dict:
    return await svc.get_location(db, actor, ref, key)


@router.get("/projects/{ref}/locations/{key}/sun")
async def location_sun(
    ref: str, key: str, actor: CurrentActor, db: Db, date: dt.date | None = None
) -> dict:
    """Sun of a day (default: today in the place's zone) for a location with coordinates."""
    return await svc.location_sun(db, actor, ref, key, date)


@router.get("/projects/{ref}/locations/{key}/tides")
async def location_tides(
    ref: str,
    key: str,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    transport: TransportDep,
    date: dt.date | None = None,
    locale: str = "es",
) -> dict:
    """Predicted high and low tides of one local day (default: today in the place's zone), the
    same answer as the MCP `tides` tool. Without a figure the status says why and `check_it` is
    true: «compruébalo», never an invented time."""
    source = tides_svc.TideSource(
        transport=transport,
        network_enabled=settings.tides_network_enabled,
        base_url=settings.tides_base_url,
        user_agent=settings.tides_user_agent,
    )
    return await tides_svc.location_tides_view(
        db, actor, ref, key, date, locale if locale in ("es", "en") else "es", source
    )


@router.post("/projects/{ref}/locations", status_code=201)
async def create_location(ref: str, data: LocationIn, actor: CurrentActor, db: Db) -> dict:
    """One new place (editor or above). A repeated name is a 409, unlike the MCP's name-keyed PUT."""
    return await svc.create_location(db, actor, ref, data)


@router.patch("/projects/{ref}/locations/{key}")
async def update_location(
    ref: str, key: str, data: svc.LocationPatch, actor: CurrentActor, db: Db
) -> dict:
    """Patch by id or slug: absent keeps, null clears. The name can change (the slug follows)."""
    return await svc.update_location(db, actor, ref, key, data)


@router.delete("/projects/{ref}/locations/{key}")
async def delete_location(
    ref: str, key: str, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    """ADR-036: an automatic snapshot first; the shots stay, detached."""
    result = await svc.delete_location(db, actor, ref, key, keep_auto=settings.auto_snapshots_keep)
    return result.to_dict()


@router.put("/projects/{ref}/locations/{key}/shots/{code}")
async def link_shot(
    ref: str, key: str, code: str, data: LinkShotIn, actor: CurrentActor, db: Db
) -> dict:
    """Put the shot at this place (primary or plan B); linking again moves the link."""
    return await svc.link_shot(db, actor, ref, key, code, data.role)


@router.delete("/projects/{ref}/locations/{key}/shots/{code}")
async def unlink_shot(ref: str, key: str, code: str, actor: CurrentActor, db: Db) -> dict:
    return await svc.unlink_shot(db, actor, ref, key, code)
