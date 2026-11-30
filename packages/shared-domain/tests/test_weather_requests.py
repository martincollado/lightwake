# SPDX-License-Identifier: AGPL-3.0-or-later
"""One request never asks the provider twice for a cell, and a down provider costs one attempt."""

from datetime import date

from lightwake_domain.ai.transport import HttpResponse
from lightwake_domain.schemas import LocationIn, ProjectIn
from lightwake_domain.services import projects as svc
from lightwake_domain.services import weather as svc_weather

from .test_weather_service import NOW, FakeTransport, _source


async def _three_day_project(s, owner, places):
    project = await svc.create_project(
        s,
        owner,
        ProjectIn(title="Tres", shoot_from=date(2026, 11, 25), shoot_to=date(2026, 11, 27)),
    )
    await svc.upsert_locations(s, owner, project.slug, places)
    return project.slug


async def test_a_down_provider_costs_one_call_not_one_per_location_and_day(scope, owner):
    places = [
        LocationIn(name="A", lat=43.76, lon=-3.80),
        LocationIn(name="B", lat=40.41, lon=-3.70),
        LocationIn(name="C", lat=41.38, lon=2.17),
    ]
    failing = FakeTransport(HttpResponse(status=503))
    async with scope(owner) as s:
        slug = await _three_day_project(s, owner, places)
        out = await svc_weather.project_weather(s, owner, slug, _source(failing), now=NOW)
    statuses = {b["status"] for d in out["days"] for b in d["locations"]}
    assert statuses == {"unavailable"} and len(out["days"]) == 3
    assert len(failing.calls) == 1  # 3 places x 3 days, one attempt


async def test_one_cell_is_asked_once_per_request_even_for_many_days(scope, owner):
    ok = FakeTransport()
    async with scope(owner) as s:
        slug = await _three_day_project(s, owner, [LocationIn(name="A", lat=43.76, lon=-3.80)])
        await svc_weather.project_weather(s, owner, slug, _source(ok), now=NOW)
    assert len(ok.calls) == 1
