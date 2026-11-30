# SPDX-License-Identifier: AGPL-3.0-or-later
"""Operations, read only: the month's AI spend and the forecast (services.spend, services.weather).

Weather follows `day_plan`: the MCP has no HTTP client, so it answers from the forecast cache and
says `offline` or `unavailable` honestly when there is none. Never an invented figure.
"""

from datetime import date
from typing import Any
import uuid

from pydantic_core import to_jsonable_python

from lightwake_domain.services import spend as spend_svc
from lightwake_domain.services import weather as weather_svc
from lightwake_mcp.scopes import READ_ONLY
from lightwake_mcp.tools import Ctx


def register(ctx: Ctx) -> None:
    mcp, scoped = ctx.mcp, ctx.scoped

    @mcp.tool(tags=READ_ONLY)
    async def spend_summary(month: str | None = None) -> dict[str, Any]:
        """The AI spend of a month (`YYYY-MM`, default the current one): totals by provider and
        kind against the monthly cap, and whether this instance lets AI calls leave. Read only; the
        cap is an owner setting."""
        async with scoped() as (s, a):
            return to_jsonable_python(
                {
                    **await spend_svc.summary(s, a, month),
                    "network_enabled": ctx.network_enabled,
                }
            )

    @mcp.tool(tags=READ_ONLY)
    async def spend_generations(month: str | None = None) -> list[dict[str, Any]]:
        """Every generation of a month (`YYYY-MM`) with provider, kind, status and cost."""
        async with scoped() as (s, a):
            return to_jsonable_python(
                [spend_svc.row_dict(r) for r in await spend_svc.list_month(s, a, month)]
            )

    @mcp.tool(tags=READ_ONLY)
    async def project_weather(
        project: str, on: date | None = None, next_only: bool = False
    ) -> dict[str, Any]:
        """The forecast for every location of a project on a date (default: its shoot days; or
        only the next one with next_only). From the cached forecast: status says `offline` or
        `unavailable` when there is none, and no figure is ever invented."""
        async with scoped() as (s, a):
            return to_jsonable_python(
                await weather_svc.project_weather(
                    s, a, project, weather_svc.WeatherSource(), on=on, next_only=next_only
                )
            )

    @mcp.tool(tags=READ_ONLY)
    async def location_weather(
        project: str, location_id: uuid.UUID, on: date | None = None
    ) -> dict[str, Any]:
        """One location of a project on one day, hour by hour, with the per-shot windows. Same
        honesty as project_weather: cached forecast only."""
        async with scoped() as (s, a):
            return to_jsonable_python(
                await weather_svc.location_weather(
                    s, a, project, location_id, weather_svc.WeatherSource(), on=on
                )
            )
