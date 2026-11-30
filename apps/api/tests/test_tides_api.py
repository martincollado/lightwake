# SPDX-License-Identifier: AGPL-3.0-or-later
"""The site sheet's tides route over the API with a fake IHM transport: the network is never touched.

Database: run with TEST_OWNER_DATABASE_URL / TEST_DATABASE_URL of a lane database.
"""

from urllib.parse import parse_qs, urlparse

import pytest

from lightwake_domain.ai.transport import HttpRequest, HttpResponse, ProviderError

from .conftest import ROOT

FIX = ROOT / "fixtures/tides"
DAY = "2026-10-25"  # the clock change day: the local day has 25 hours


class Fake:
    """Answers like the IHM service: the recorded Puerto Norte days, «No existen datos» for the rest."""

    def __init__(self, *, fail: bool = False):
        self.calls: list[HttpRequest] = []
        self.fail = fail

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        self.calls.append(request)
        if self.fail:
            raise ProviderError("provider unreachable")
        q = parse_qs(urlparse(request.url).query)
        if q["request"] == ["getlist"]:
            return HttpResponse(200, (FIX / "ihm_getlist.json").read_bytes())
        path = FIX / f"ihm_port3_{q['date'][0]}.json"
        if q["id"] == ["3"] and path.exists():
            return HttpResponse(200, path.read_bytes())
        return HttpResponse(200, b"No existen datos para esa fecha\n#####")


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
    app.state.settings.tides_network_enabled = True
    yield
    app.state.settings.tides_network_enabled = False


@pytest.fixture
async def slug(client):
    slug = (await client.post("/v1/projects", json={"title": "Tides sheet"})).json()["slug"]
    r = await client.put(
        f"/v1/projects/{slug}/locations",
        json=[{"name": "Faro", "lat": 43.76, "lon": -3.80}, {"name": "Almacen"}],
    )
    assert r.status_code == 200, r.text
    return slug


def url(slug: str, key: str = "faro") -> str:
    return f"/v1/projects/{slug}/locations/{key}/tides"


async def test_ok_gives_local_extremes_the_port_and_the_attribution(client, fake, network, slug):
    r = await client.get(url(slug), params={"date": DAY})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "ok" and body["check_it"] is False and body["is_prediction"] is True
    assert body["date"] == DAY and body["timezone"] == "Europe/Madrid"
    assert body["station"]["name"] == "Puerto Norte" and body["station"]["match"] == "nearest"
    assert body["station"]["distance_km"] is not None
    assert body["source"]["attribution"]
    assert "Instituto Hidrográfico" in body["source"]["attribution"]
    assert body["source"]["official"] is True
    (day,) = body["days"]
    assert day["date"] == DAY and day["status"] == "ok" and len(day["extremes"]) >= 4
    first = day["extremes"][0]
    assert first["type"] in {"high", "low"} and first["tz"] in {"CET", "CEST"}
    assert isinstance(first["height_m"], float) and len(first["time"]) == 5
    times = [e["at"] for e in day["extremes"]]
    assert times == sorted(times)


async def test_a_second_read_is_a_cache_hit(client, fake, network, slug):
    await client.get(url(slug), params={"date": DAY})
    calls = len(fake.calls)
    again = await client.get(url(slug), params={"date": DAY})
    assert again.status_code == 200 and again.json()["status"] == "ok"
    assert len(fake.calls) == calls


async def test_a_place_without_coordinates_says_check_it(client, fake, network, slug):
    r = await client.get(url(slug, "almacen"), params={"date": DAY})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "no_coordinates" and body["check_it"] is True
    assert "days" not in body and body["message"]
    assert not any(c for c in fake.calls if "gettide" in c.url)


async def test_network_off_never_calls_and_is_unconfigured(client, fake, slug):
    # A day nothing cached: with the network off the cache is all there is (and it is empty).
    r = await client.get(url(slug), params={"date": "2026-09-01", "locale": "en"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "unconfigured" and body["check_it"] is True
    assert "check the tide table" in body["message"]
    assert not fake.calls


async def test_a_provider_error_is_unavailable_not_an_exception(client, app, network, slug):
    from lightwake_api.providers import get_transport

    broken = Fake(fail=True)
    app.dependency_overrides[get_transport] = lambda: broken
    try:
        r = await client.get(url(slug), params={"date": "2026-11-02"})
    finally:
        app.dependency_overrides.pop(get_transport, None)
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "unavailable" and body["check_it"] is True
    assert "days" not in body


async def test_no_table_for_the_date_is_no_data(client, fake, network, slug):
    r = await client.get(url(slug), params={"date": "2031-05-01"})
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "no_data" and body["check_it"] is True


async def test_the_day_defaults_to_today_in_the_place_zone(client, fake, slug):
    r = await client.get(url(slug))
    assert r.status_code == 200 and len(r.json()["date"]) == 10


async def test_unknown_location_is_a_problem_404_and_a_bad_date_a_422(client, fake, slug):
    r = await client.get(url(slug, "nowhere"), params={"date": DAY})
    assert r.status_code == 404 and r.json()["code"] == "not_found"
    assert (await client.get(url(slug), params={"date": "x"})).status_code == 422
    missing = await client.get("/v1/projects/nope/locations/faro/tides")
    assert missing.status_code == 404


async def test_a_viewer_can_read_the_tides(client, fake, network, slug, make_member):
    headers = await make_member("viewer")
    r = await client.get(url(slug), params={"date": DAY}, headers=headers)
    assert r.status_code == 200 and r.json()["status"] == "ok"
