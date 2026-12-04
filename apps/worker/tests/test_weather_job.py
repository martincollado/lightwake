# SPDX-License-Identifier: AGPL-3.0-or-later
"""`refresh_weather` through the real queue, with a fake transport: no network."""

from datetime import UTC, datetime, timedelta
import json

import httpx
from sqlalchemy import select

from lightwake_domain.ai.transport import HttpRequest, HttpResponse
from lightwake_domain.persistence.models import Job, WeatherCache
from lightwake_domain.schemas import LocationIn, ProjectIn
from lightwake_domain.services import jobs
from lightwake_domain.services import projects as svc
from lightwake_domain.services import weather as svc_weather
from lightwake_worker.handlers import HANDLERS
from lightwake_worker.handlers import weather as handler
from lightwake_worker.runner import process_one

from .conftest import ROOT

BODY = json.loads((ROOT / "fixtures/weather/open_meteo_forecast.json").read_text())


class Fake:
    def __init__(self):
        self.calls: list[HttpRequest] = []

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        self.calls.append(request)
        return HttpResponse.of_json(BODY)


async def _setup(scope, owner, *, shoot_in_days: int = 3) -> None:
    shoot = (datetime.now(UTC) + timedelta(days=shoot_in_days)).date()
    async with scope(owner) as s:
        p = await svc.create_project(s, owner, ProjectIn(title="Faro", shoot_from=shoot))
        await svc.upsert_locations(s, owner, p.slug, [LocationIn(name="Faro", lat=43.76, lon=-3.8)])
        await jobs.enqueue(s, owner, "refresh_weather", {})


async def _run(owner_factory, app_factory, storage, make_http):
    http = make_http(lambda r: httpx.Response(500))
    return await process_one(owner_factory, app_factory, storage, http, HANDLERS)


async def test_job_refreshes_forecasts_into_the_cache(
    scope, owner, owner_factory, app_factory, storage, make_http, monkeypatch
):
    await _setup(scope, owner)
    fake = Fake()
    monkeypatch.setattr(
        handler,
        "SOURCE_FACTORY",
        lambda ctx: svc_weather.WeatherSource(
            transport=fake, network_enabled=True, provider=svc_weather.weather.OPEN_METEO
        ),
    )
    assert await _run(owner_factory, app_factory, storage, make_http)
    async with scope(owner) as s:
        job = (await s.execute(select(Job))).scalar_one()
        rows = (await s.execute(select(WeatherCache))).scalars().all()
    assert job.status == "done" and job.result["status"] == "ok" and job.result["fetched"] == 1
    assert len(fake.calls) == 1 and len(rows) == 1


async def test_job_is_offline_by_default_and_calls_nothing(
    scope, owner, owner_factory, app_factory, storage, make_http, monkeypatch
):
    await _setup(scope, owner)
    monkeypatch.delenv("WEATHER_NETWORK_ENABLED", raising=False)
    assert await _run(owner_factory, app_factory, storage, make_http)  # http answers 500 if used
    async with scope(owner) as s:
        job = (await s.execute(select(Job))).scalar_one()
        rows = (await s.execute(select(WeatherCache))).scalars().all()
    assert job.status == "done" and job.result["status"] == "offline" and not rows


async def test_job_ignores_projects_with_no_shoot_in_the_next_16_days(
    scope, owner, owner_factory, app_factory, storage, make_http, monkeypatch
):
    await _setup(scope, owner, shoot_in_days=40)
    fake = Fake()
    monkeypatch.setattr(
        handler,
        "SOURCE_FACTORY",
        lambda ctx: svc_weather.WeatherSource(
            transport=fake, network_enabled=True, provider=svc_weather.weather.OPEN_METEO
        ),
    )
    assert await _run(owner_factory, app_factory, storage, make_http)
    assert not fake.calls
