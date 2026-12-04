# SPDX-License-Identifier: AGPL-3.0-or-later
"""`refresh_weather`: refetches forecasts (and warms the tide cache) for projects shooting in the next 16 days.

Enqueued on demand (`POST /v1/weather/refresh`); the app has no cron. To keep forecasts warm,
schedule that POST externally (a Kubernetes CronJob, systemd timer or plain cron calling the
API with the instance's key, every 3 hours or so). The only network access is the weather
provider's public API, and only when `WEATHER_NETWORK_ENABLED` is on: otherwise the job
finishes as `offline`, calling nothing. It never spends money: the provider is free.
"""

from collections.abc import Callable
from typing import Any

import httpx

from lightwake_domain.ai.transport import HttpRequest, HttpResponse, ProviderError, Transport
from lightwake_domain.services import tides, weather
from lightwake_worker.runner import Context
from lightwake_worker.settings import Settings


def _httpx_transport(client: httpx.AsyncClient) -> Transport:
    async def transport(request: HttpRequest) -> HttpResponse:
        try:
            r = await client.request(
                request.method, request.url, headers=request.headers, timeout=request.timeout_s
            )
        except httpx.HTTPError as exc:
            raise ProviderError("provider unreachable", error=type(exc).__name__) from exc
        return HttpResponse(status=r.status_code, body=r.content, headers=dict(r.headers))

    return transport


def default_source(ctx: Context) -> weather.WeatherSource:
    settings = Settings()
    return weather.configured_source(
        _httpx_transport(ctx.http),
        network_enabled=settings.weather_network_enabled,
        provider=settings.weather_provider,
        base_url=settings.weather_base_url,
        api_key=settings.weather_api_key,
        user_agent=settings.weather_user_agent,
    )


#: Replaced in tests with a fake transport; the worker never builds one anywhere else.
SOURCE_FACTORY: Callable[[Context], weather.WeatherSource] = default_source


def default_tide_source(ctx: Context) -> tides.TideSource:
    settings = Settings()
    return tides.TideSource(
        transport=_httpx_transport(ctx.http),
        network_enabled=settings.tides_network_enabled,
        base_url=settings.tides_base_url,
        user_agent=settings.tides_user_agent,
    )


#: Replaced in tests with a fake transport, like `SOURCE_FACTORY`.
TIDE_SOURCE_FACTORY: Callable[[Context], tides.TideSource] = default_tide_source


async def refresh_weather(ctx: Context) -> dict[str, Any]:
    """payload: {project?: slug or id}. Result: counts and `status` (ok, partial, offline), with
    the tide cache refreshed alongside under `tides` (same statuses)."""
    result = await weather.refresh_forecasts(
        ctx.session,
        ctx.actor,
        SOURCE_FACTORY(ctx),
        project_ref=ctx.payload.get("project"),
    )
    result["tides"] = await tides.refresh_tides(
        ctx.session,
        ctx.actor,
        TIDE_SOURCE_FACTORY(ctx),
        project_ref=ctx.payload.get("project"),
    )
    return result
