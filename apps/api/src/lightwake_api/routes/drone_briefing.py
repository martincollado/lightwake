# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Normativa de dron (Aerset)» of a location. Thin layer over `services.drone_briefing`.

Any member reads; only an editor or above spends the studio's Aerset allowance (a GET with no
fresh stored answer, or the POST that refreshes). Without the `aerset` integration switched on or
without `DRONES_NETWORK_ENABLED` the answer is `not_enabled` and nothing leaves the instance.
"""

from datetime import date
from typing import Annotated, Any
import uuid

from fastapi import APIRouter, Query

from lightwake_api.deps import CurrentActor, Db
from lightwake_api.providers import AppSettings, TransportDep
from lightwake_api.settings import Settings
from lightwake_domain.ai.transport import Transport
from lightwake_domain.services import drone_briefing as svc

router = APIRouter(prefix="/v1", tags=["drone-briefing"])

OnDate = Annotated[date | None, Query(alias="date", description="ISO date; default next shoot day")]


def source(settings: Settings, transport: Transport) -> svc.DroneSource:
    return svc.DroneSource(
        transport=transport,
        network_enabled=settings.drones_network_enabled,
        base_url=settings.aerset_base_url,
        secrets_key=settings.secrets_key,
        managed=settings.managed_providers,
    )


@router.get("/projects/{ref}/locations/{location_id}/drone-briefing")
async def location_drone_briefing(
    ref: str,
    location_id: uuid.UUID,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    transport: TransportDep,
    on: OnDate = None,
) -> dict[str, Any]:
    return await svc.location_briefing(
        db, actor, ref, location_id, source(settings, transport), on=on
    )


@router.post("/projects/{ref}/locations/{location_id}/drone-briefing/refresh")
async def refresh_location_drone_briefing(
    ref: str,
    location_id: uuid.UUID,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    transport: TransportDep,
    on: OnDate = None,
) -> dict[str, Any]:
    """Asks Aerset again even with a fresh stored answer (one briefing of the allowance)."""
    actor.write()
    return await svc.location_briefing(
        db, actor, ref, location_id, source(settings, transport), on=on, refresh=True
    )
