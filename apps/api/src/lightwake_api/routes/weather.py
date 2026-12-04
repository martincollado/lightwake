# SPDX-License-Identifier: AGPL-3.0-or-later
"""Forecast for the shoot. Thin layer over `lightwake_domain.services.weather`.

The GETs never enqueue anything; the POST asks the worker to refresh (an external scheduler
calls it, there is no cron inside the app). Without `WEATHER_NETWORK_ENABLED` the answer is
`offline`, honestly, and nothing leaves the instance.
"""

from datetime import date
from typing import Annotated, Any
import uuid

from fastapi import APIRouter, Query
from pydantic import BaseModel

from lightwake_api.deps import CurrentActor, Db
from lightwake_api.providers import AppSettings, TransportDep
from lightwake_domain.services import jobs
from lightwake_domain.services import weather as svc
from lightwake_domain.services.common import get_project

router = APIRouter(prefix="/v1", tags=["weather"])

OnDate = Annotated[date | None, Query(alias="date", description="ISO date; default shoot days")]


def _source(settings: AppSettings, transport: TransportDep) -> svc.WeatherSource:
    return svc.configured_source(
        transport,
        network_enabled=settings.weather_network_enabled,
        provider=settings.weather_provider,
        base_url=settings.weather_base_url,
        api_key=settings.weather_api_key,
        user_agent=settings.weather_user_agent,
    )


@router.get("/projects/{ref}/weather")
async def project_weather(
    ref: str,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    transport: TransportDep,
    on: OnDate = None,
    next_only: Annotated[bool, Query(alias="next", description="only the next shoot day")] = False,
) -> dict[str, Any]:
    """Every location of the project on the given date, or on its shoot days."""
    return await svc.project_weather(
        db, actor, ref, _source(settings, transport), on=on, next_only=next_only
    )


@router.get("/projects/{ref}/locations/{location_id}/weather")
async def location_weather(
    ref: str,
    location_id: uuid.UUID,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    transport: TransportDep,
    on: OnDate = None,
) -> dict[str, Any]:
    """One location on one day, with the hour by hour series and the per-shot windows."""
    return await svc.location_weather(
        db, actor, ref, location_id, _source(settings, transport), on=on
    )


class RefreshIn(BaseModel):
    project: str | None = None


@router.post("/weather/refresh", status_code=202)
async def refresh(data: RefreshIn, actor: CurrentActor, db: Db) -> dict[str, str]:
    """Enqueues a `refresh_weather` job: projects shooting in the next 16 days (or one project)."""
    payload: dict[str, Any] = {}
    if data.project:
        await get_project(db, actor, data.project)
        payload["project"] = data.project
    job = await jobs.enqueue(db, actor, "refresh_weather", payload)
    return {"job_id": str(job.id), "status": "queued"}
