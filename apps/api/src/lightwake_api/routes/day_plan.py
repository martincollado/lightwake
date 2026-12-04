# SPDX-License-Identifier: AGPL-3.0-or-later
"""Day plan (M6) and the guide's progress import. Thin layer over `services.day_plan`."""

from datetime import date
from typing import Annotated, Any

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from lightwake_api.deps import CurrentActor, Db
from lightwake_api.providers import AppSettings, TransportDep
from lightwake_domain.services import day_plan as svc
from lightwake_domain.services import tides as tides_svc
from lightwake_domain.services import weather as weather_svc

router = APIRouter(prefix="/v1", tags=["day-plan"])


@router.get("/projects/{ref}/day-plan")
async def get_day_plan(
    ref: str,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    transport: TransportDep,
    on: Annotated[
        date | None, Query(alias="date", description="ISO date; default next shoot day")
    ] = None,
) -> dict[str, Any]:
    """The shots of a date in proposed order, with sun, weather, permits, people and conflicts."""
    source = weather_svc.configured_source(
        transport,
        network_enabled=settings.weather_network_enabled,
        provider=settings.weather_provider,
        base_url=settings.weather_base_url,
        api_key=settings.weather_api_key,
        user_agent=settings.weather_user_agent,
    )
    tide_source = tides_svc.TideSource(
        transport=transport,
        network_enabled=settings.tides_network_enabled,
        base_url=settings.tides_base_url,
        user_agent=settings.tides_user_agent,
    )
    return await svc.day_plan(db, actor, ref, source, on=on, tide_source=tide_source)


class ProgressIn(BaseModel):
    """The JSON the guide's «export progress» button writes (`lightwake-progress/2`)."""

    model_config = ConfigDict(extra="ignore")

    format: str
    project: dict[str, Any] = Field(default_factory=dict)
    shot: list[str] = Field(max_length=5000)


@router.post("/projects/{ref}/guide-progress")
async def import_guide_progress(
    ref: str, data: ProgressIn, actor: CurrentActor, db: Db
) -> dict[str, Any]:
    """Marks the shots the crew ticked in the guide as shot. Additive and idempotent."""
    return await svc.import_progress(db, actor, ref, data.model_dump())
