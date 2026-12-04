# SPDX-License-Identifier: AGPL-3.0-or-later
"""Weather over the API with a fake transport and fixture JSON: the network is never touched."""

from datetime import UTC, datetime, timedelta
import json

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_domain.ai.transport import HttpRequest, HttpResponse

from .conftest import OWNER, ROOT

BODY = json.loads((ROOT / "fixtures/weather/open_meteo_forecast.json").read_text())
FIXTURE_DAY = datetime(2026, 11, 22, tzinfo=UTC)


class Fake:
    def __init__(self):
        self.calls: list[HttpRequest] = []

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        """The fixture, shifted so its first hour is today 00:00 UTC (the API reads the clock)."""
        self.calls.append(request)
        today = datetime.now(UTC).replace(hour=0, minute=0, second=0, microsecond=0)
        delta = int((today - FIXTURE_DAY).total_seconds())
        body = json.loads(json.dumps(BODY))
        body["hourly"]["time"] = [t + delta for t in body["hourly"]["time"]]
        for key in ("time", "sunrise", "sunset"):
            body["daily"][key] = [t + delta for t in body["daily"][key]]
        return HttpResponse.of_json(body)


@pytest.fixture(scope="module")
def app(client):
    from lightwake_api.main import app

    return app


@pytest.fixture
def fake(app):
    from lightwake_api.providers import get_transport

    f = Fake()
    app.dependency_overrides[get_transport] = lambda: f
    yield f
    app.dependency_overrides.pop(get_transport, None)


@pytest.fixture
def network(app):
    # the fake answers with an Open-Meteo body: the instance asks Open-Meteo here
    app.state.settings.weather_network_enabled = True
    app.state.settings.weather_provider = "openmeteo"
    yield
    app.state.settings.weather_network_enabled = False
    app.state.settings.weather_provider = None


@pytest.fixture
async def project(client):
    """A project shooting inside the fixture's window (today + 2), one located place."""
    shoot = (datetime.now(UTC) + timedelta(days=2)).date().isoformat()
    slug = (await client.post("/v1/projects", json={"title": "Faro", "shoot_from": shoot})).json()[
        "slug"
    ]
    await client.put(
        f"/v1/projects/{slug}/locations",
        json=[{"name": "Faro", "lat": 43.76, "lon": -3.80}, {"name": "Almacen"}],
    )
    await client.put(
        f"/v1/projects/{slug}/shots",
        json=[{"code": "1.1", "what": "Atardecer", "locations": ["Faro"]}],
    )
    return slug, shoot


async def _location_id(client, slug: str, name: str) -> str:
    engine = create_async_engine(OWNER)
    async with engine.connect() as conn:
        row = (
            await conn.execute(
                text(
                    "SELECT l.id FROM locations l JOIN projects p ON p.id = l.project_id "
                    "WHERE l.name = :n AND p.slug = :s"
                ),
                {"n": name, "s": slug},
            )
        ).first()
    await engine.dispose()
    return str(row[0])


async def test_disabled_network_answers_offline_and_never_calls(client, fake, project):
    slug, shoot = project
    r = await client.get(f"/v1/projects/{slug}/weather")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["network_enabled"] is False and body["days"][0]["date"] == shoot
    blocks = {b["location"]["name"]: b["status"] for b in body["days"][0]["locations"]}
    assert blocks == {"Faro": "offline", "Almacen": "no_coordinates"}
    assert not fake.calls


async def test_enabled_network_returns_summaries_with_provenance(client, fake, network, project):
    slug, shoot = project
    r = await client.get(f"/v1/projects/{slug}/weather", params={"date": shoot})
    body = r.json()
    faro = next(b for b in body["days"][0]["locations"] if b["location"]["name"] == "Faro")
    assert faro["status"] == "ok" and faro["provenance"]["model"] == "best_match"
    assert faro["attribution"].startswith("Weather data by Open-Meteo.com")
    assert faro["shots"][0]["code"] == "1.1" and faro["shots"][0]["basis"] == "daylight"
    assert body["units"]["wind"] == "m/s"
    r2 = await client.get(f"/v1/projects/{slug}/weather", params={"date": shoot})
    assert r2.status_code == 200 and len(fake.calls) == 1  # the second read is a cache hit


async def test_location_endpoint_and_errors(client, fake, network, project):
    slug, shoot = project
    lid = await _location_id(client, slug, "Faro")
    r = await client.get(f"/v1/projects/{slug}/locations/{lid}/weather")
    assert r.status_code == 200
    assert r.json()["date"] == shoot and len(r.json()["day"]["hours"]) == 24
    missing = await client.get(
        f"/v1/projects/{slug}/locations/00000000-0000-0000-0000-000000000000/weather"
    )
    assert missing.status_code == 404
    assert (await client.get("/v1/projects/nope/weather")).status_code == 404
    assert (
        await client.get(f"/v1/projects/{slug}/weather", params={"date": "x"})
    ).status_code == 422


async def test_beyond_the_horizon_is_no_forecast_yet(client, fake, network, project):
    slug, _ = project
    far = (datetime.now(UTC) + timedelta(days=30)).date().isoformat()
    r = await client.get(f"/v1/projects/{slug}/weather", params={"date": far})
    blocks = {b["location"]["name"]: b["status"] for b in r.json()["days"][0]["locations"]}
    assert blocks["Faro"] == "no_forecast_yet"
    assert not fake.calls


async def test_refresh_enqueues_a_job_for_editors_only(client, make_member, project):
    slug, _ = project
    r = await client.post("/v1/weather/refresh", json={"project": slug})
    assert r.status_code == 202 and r.json()["status"] == "queued"
    viewer = await make_member("viewer")
    denied = await client.post("/v1/weather/refresh", json={}, headers=viewer)
    assert denied.status_code == 403
    unknown = await client.post("/v1/weather/refresh", json={"project": "nope"})
    assert unknown.status_code == 404
    engine = create_async_engine(OWNER)
    async with engine.connect() as conn:
        n = (
            await conn.execute(text("SELECT count(*) FROM jobs WHERE kind = 'refresh_weather'"))
        ).scalar_one()
    await engine.dispose()
    assert n == 1
