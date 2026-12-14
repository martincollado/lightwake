# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Normativa de dron (Aerset)» over the API with a fake transport: the network is never touched."""

from datetime import UTC, datetime, timedelta
import json
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_domain.ai.transport import HttpRequest, HttpResponse

from .conftest import ACCEPT, OWNER, ROOT

RAW = json.loads((ROOT / "fixtures/aerset/briefing_santander.json").read_text())
KEY = "aek_" + "a" * 43


class Fake:
    def __init__(self):
        self.calls: list[HttpRequest] = []
        self.status = 200

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        self.calls.append(request)
        if self.status != 200:
            return HttpResponse(status=self.status)
        return HttpResponse.of_json(RAW)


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
    app.state.settings.drones_network_enabled = True
    app.state.settings.aerset_base_url = "https://aerset.example"
    yield
    app.state.settings.drones_network_enabled = False


@pytest.fixture
async def project(client):
    shoot = (datetime.now(UTC) + timedelta(days=3)).date().isoformat()
    slug = (
        await client.post("/v1/projects", json={"title": "Esperanza", "shoot_from": shoot})
    ).json()["slug"]
    await client.put(
        f"/v1/projects/{slug}/locations",
        json=[{"name": "Plaza", "lat": 43.469312, "lon": -3.765887}],
    )
    engine = create_async_engine(OWNER)
    async with engine.connect() as conn:
        lid = (
            await conn.execute(
                text(
                    "SELECT l.id FROM locations l JOIN projects p ON p.id = l.project_id "
                    "WHERE p.slug = :s"
                ),
                {"s": slug},
            )
        ).scalar_one()
    await engine.dispose()
    yield slug, str(lid), shoot


@pytest.fixture
async def aerset_on(client):
    await client.put("/v1/integrations/aerset/credential", json={**ACCEPT, "secret": KEY})
    await client.put("/v1/integrations/aerset/state", json={"enabled": True})
    yield
    await client.put("/v1/integrations/aerset/state", json={"enabled": False})
    await client.delete("/v1/integrations/aerset/credential")


async def test_off_by_default_nothing_leaves(client, fake, project):
    slug, lid, _ = project
    r = await client.get(f"/v1/projects/{slug}/locations/{lid}/drone-briefing")
    assert r.status_code == 200 and r.json()["status"] == "not_enabled" and not fake.calls


async def test_switched_on_but_instance_off_nothing_leaves(client, fake, project, aerset_on):
    slug, lid, _ = project
    r = await client.get(f"/v1/projects/{slug}/locations/{lid}/drone-briefing")
    assert r.json()["status"] == "not_enabled" and not fake.calls


async def test_on_asks_aerset_once_with_only_coordinates_and_date(
    client, fake, network, project, aerset_on
):
    slug, lid, shoot = project
    r = await client.get(f"/v1/projects/{slug}/locations/{lid}/drone-briefing")
    body = r.json()
    assert r.status_code == 200 and body["status"] == "ok" and body["date"] == shoot
    assert body["briefing"]["disclaimer"] and body["briefing"]["sources"]
    (req,) = fake.calls
    parts = urlsplit(req.url)
    assert parts.netloc == "aerset.example"
    assert set(parse_qs(parts.query)) == {"lat", "lon", "date"}
    assert req.headers["Authorization"] == f"Bearer {KEY}"
    again = await client.get(f"/v1/projects/{slug}/locations/{lid}/drone-briefing")
    assert again.json()["briefing"] == body["briefing"] and len(fake.calls) == 1
    refreshed = await client.post(f"/v1/projects/{slug}/locations/{lid}/drone-briefing/refresh")
    assert refreshed.status_code == 200 and len(fake.calls) == 2


async def test_a_refused_key_is_a_state(client, fake, network, project, aerset_on):
    slug, lid, _ = project
    fake.status = 401
    # the refresh asks even when an earlier test left a fresh answer for this point and day
    r = await client.post(f"/v1/projects/{slug}/locations/{lid}/drone-briefing/refresh")
    assert r.json()["status"] == "key_rejected" and r.json()["briefing"] is None


async def test_errors(client, fake, project):
    slug, _, _ = project
    missing = await client.get(
        f"/v1/projects/{slug}/locations/00000000-0000-0000-0000-000000000000/drone-briefing"
    )
    assert missing.status_code == 404
