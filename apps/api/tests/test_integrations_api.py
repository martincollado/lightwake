# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-047 integrations routes: list, switch, credential, capabilities; owner only; never the key."""

import pytest

from .conftest import ACCEPT

KEY = "xi-abcdefghijklmnopqrstuvw-9876"


@pytest.fixture(scope="module")
async def editor(make_member):
    return await make_member("editor")


@pytest.fixture(scope="module")
async def viewer(make_member):
    return await make_member("viewer")


def _by_id(rows):
    return {r["id"]: r for r in rows}


async def test_catalogue_lists_every_integration_with_its_fields_and_capabilities(client, viewer):
    rows = _by_id((await client.get("/v1/integrations", headers=viewer)).json())
    assert {"elevenlabs", "gemini", "anthropic", "pexels", "unsplash", "aerset"} <= set(rows)
    el = rows["elevenlabs"]
    assert el["capabilities"] == ["music", "sfx", "tts"]
    assert el["fields"] == [{"name": "api_key", "kind": "secret", "required": True}]
    assert el["origin"] == "workspace" and not el["active"] and el["network_allowed"] is False
    aerset = rows["aerset"]
    assert aerset["capabilities"] == ["drones.briefing"]
    assert aerset["available"] and not aerset["enabled"] and not aerset["active"]
    assert (await client.get("/v1/integrations/nope")).status_code == 404


async def test_credential_roundtrip_never_returns_the_secret(client, editor):
    r = await client.put("/v1/integrations/elevenlabs/credential", json={**ACCEPT, "secret": KEY})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["configured"] and body["enabled"] and body["active"] and body["last4"] == "9876"
    assert KEY not in r.text
    for path in ("/v1/integrations", "/v1/integrations/elevenlabs", "/v1/settings"):
        assert KEY not in (await client.get(path)).text
    seen = (await client.get("/v1/integrations/elevenlabs", headers=editor)).json()
    assert seen["configured"] and seen["last4"] is None  # members see the state, not the ending
    assert (
        "elevenlabs" in (await client.get("/v1/settings/provider-keys")).text
    )  # the old route sees the same key
    short = await client.put(
        "/v1/integrations/elevenlabs/credential", json={**ACCEPT, "secret": "x"}
    )
    assert short.status_code == 422


async def test_switch_off_keeps_the_key_and_remove_is_separate(client, editor):
    off = await client.put("/v1/integrations/elevenlabs/state", json={"enabled": False})
    assert off.status_code == 200 and not off.json()["enabled"] and off.json()["configured"]
    assert not off.json()["active"]
    keys = (await client.get("/v1/settings/provider-keys")).json()
    assert [k["provider"] for k in keys] == ["elevenlabs"]  # still stored
    on = await client.put("/v1/integrations/elevenlabs/state", json={"enabled": True})
    assert on.json()["active"]
    gone = await client.delete("/v1/integrations/elevenlabs/credential")
    assert gone.status_code == 200 and not gone.json()["configured"] and gone.json()["enabled"]
    assert (await client.delete("/v1/integrations/elevenlabs/credential")).status_code == 404
    assert (await client.get("/v1/settings/provider-keys")).json() == []


async def test_only_the_owner_writes(client, editor, viewer):
    for headers in (editor, viewer):
        assert (
            await client.put(
                "/v1/integrations/pexels/state", json={"enabled": True}, headers=headers
            )
        ).status_code == 403
        assert (
            await client.put(
                "/v1/integrations/pexels/credential",
                json={**ACCEPT, "secret": KEY},
                headers=headers,
            )
        ).status_code == 403
        assert (
            await client.put("/v1/integrations/pexels/config", json={"config": {}}, headers=headers)
        ).status_code == 403
        assert (
            await client.delete("/v1/integrations/pexels/credential", headers=headers)
        ).status_code == 403


async def test_capabilities_follow_switches_and_the_instance_network(client, viewer):
    await client.put("/v1/integrations/pexels/credential", json={**ACCEPT, "secret": KEY})
    # tests run with REFERENCES_NETWORK_ENABLED off: the integration is active, the network is not
    p = (await client.get("/v1/integrations/pexels", headers=viewer)).json()
    assert p["active"] and p["network_allowed"] is False
    caps = (await client.get("/v1/integrations/capabilities", headers=viewer)).json()
    assert "stock-references" not in caps["capabilities"]
    await client.delete("/v1/integrations/pexels/credential")


async def test_aerset_is_off_until_switched_on_and_the_instance_switch_silences_it(client):
    a = (await client.get("/v1/integrations/aerset")).json()
    assert not a["enabled"] and not a["active"]
    r = await client.put(
        "/v1/integrations/aerset/credential", json={**ACCEPT, "secret": "aek_" + "x" * 43}
    )
    assert r.status_code == 200 and not r.json()["active"]  # a key alone does not switch it on
    r = await client.put("/v1/integrations/aerset/state", json={"enabled": True})
    assert r.status_code == 200 and r.json()["active"]
    # DRONES_NETWORK_ENABLED is off in the tests: nothing can leave the instance
    assert r.json()["network_allowed"] is False
    caps = (await client.get("/v1/integrations/capabilities")).json()["capabilities"]
    assert "drones.briefing" not in caps
    await client.put("/v1/integrations/aerset/state", json={"enabled": False})
    await client.delete("/v1/integrations/aerset/credential")


async def test_unknown_integration_and_config_validation(client):
    assert (
        await client.put("/v1/integrations/nope/state", json={"enabled": True})
    ).status_code == 404
    bad = await client.put("/v1/integrations/pexels/config", json={"config": {"x": "y"}})
    assert bad.status_code == 422
    ok = await client.put("/v1/integrations/pexels/config", json={"config": {}})
    assert ok.status_code == 200 and ok.json()["config"] == {}


async def test_a_switched_off_integration_refuses_the_adapter_key(client):
    """`key_for` (the generation path) honours the switch, with the key left stored."""
    from sqlalchemy import text
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from lightwake_api.providers import key_for
    from lightwake_api.settings import get_settings
    from lightwake_domain.auth import Actor
    from lightwake_domain.db import bind_workspace
    from lightwake_domain.enums import Role
    from lightwake_domain.errors import ConflictError
    from tests.conftest import APP, OWNER

    await client.put("/v1/integrations/unsplash/credential", json={**ACCEPT, "secret": KEY})
    owner_engine, app_engine = create_async_engine(OWNER), create_async_engine(APP)
    try:
        async with owner_engine.connect() as c:
            ws = (await c.execute(text("select id from workspaces limit 1"))).scalar_one()
        actor = Actor(workspace_id=ws, user_id="u", role=Role.OWNER)
        settings = get_settings()

        async def ask() -> str | None:
            async with AsyncSession(app_engine) as s, s.begin():
                await bind_workspace(s, ws)
                return await key_for(s, actor, settings, "unsplash", "references")

        assert await ask() == KEY
        await client.put("/v1/integrations/unsplash/state", json={"enabled": False})
        with pytest.raises(ConflictError):
            await ask()
        assert (await client.get("/v1/integrations/unsplash")).json()["configured"]
    finally:
        await owner_engine.dispose()
        await app_engine.dispose()
        await client.delete("/v1/integrations/unsplash/credential")


@pytest.fixture
def fake_provider():
    """Every outgoing call answers with `answer["status"]`; the references network is on."""
    from lightwake_api.main import app
    from lightwake_api.providers import get_transport
    from lightwake_domain.ai.transport import HttpRequest, HttpResponse

    seen: list[HttpRequest] = []
    answer = {"status": 200}

    async def fake(request: HttpRequest) -> HttpResponse:
        seen.append(request)
        return HttpResponse(status=answer["status"])

    app.dependency_overrides[get_transport] = lambda: fake
    app.state.settings.references_network_enabled = True
    yield seen, answer
    app.state.settings.references_network_enabled = False
    app.dependency_overrides.pop(get_transport, None)


async def test_a_pasted_key_is_stored_only_when_the_provider_accepts_it(
    client, viewer, fake_provider
):
    seen, answer = fake_provider
    await client.delete("/v1/integrations/unsplash/credential")
    await client.put("/v1/integrations/unsplash/state", json={"enabled": True})
    answer["status"] = 401
    bad = await client.post(
        "/v1/integrations/unsplash/test", json={**ACCEPT, "secret": "uns-rejected-0001"}
    )
    assert bad.status_code == 200, bad.text
    body = bad.json()
    assert body["result"] == "invalid" and body["status"] == 401 and body["saved"] is False
    assert not body["integration"]["configured"] and body["integration"]["last_test"] is None
    assert seen[-1].headers["authorization"] == "Client-ID uns-rejected-0001"
    assert "uns-rejected" not in bad.text
    answer["status"] = 429
    busy = await client.post(
        "/v1/integrations/unsplash/test", json={**ACCEPT, "secret": "uns-busy-0000000000002"}
    )
    assert busy.json()["result"] == "unreachable" and busy.json()["status"] == 429
    assert not busy.json()["saved"]
    answer["status"] = 200
    ok = await client.post(
        "/v1/integrations/unsplash/test", json={**ACCEPT, "secret": "uns-good-0000000000003"}
    )
    got = ok.json()
    assert got["result"] == "ok" and got["saved"] is True
    integ = got["integration"]
    assert integ["configured"] and integ["enabled"] and integ["last4"] == "0003"
    assert integ["last_test"]["result"] == "ok" and integ["last_test"]["at"]
    short = await client.post("/v1/integrations/unsplash/test", json={**ACCEPT, "secret": "x"})
    assert short.status_code == 422
    forbidden = await client.post("/v1/integrations/unsplash/test", headers=viewer)
    assert forbidden.status_code == 403


async def test_the_stored_key_test_is_kept_and_a_new_key_forgets_it(client, fake_provider):
    seen, answer = fake_provider
    await client.put(
        "/v1/integrations/pexels/credential", json={**ACCEPT, "secret": "pexels-key-000000000001"}
    )
    first = (await client.get("/v1/integrations/pexels")).json()
    assert first["last_test"] is None  # never tested
    answer["status"] = 503
    r = await client.post("/v1/integrations/pexels/test")
    assert r.json()["result"] == "unreachable" and r.json()["status"] == 503
    kept = (await client.get("/v1/integrations/pexels")).json()["last_test"]
    assert kept["result"] == "unreachable" and kept["status"] == 503
    await client.put(
        "/v1/integrations/pexels/credential", json={**ACCEPT, "secret": "pexels-key-000000000002"}
    )
    assert (await client.get("/v1/integrations/pexels")).json()["last_test"] is None


async def test_network_off_tries_nothing_and_keeps_the_last_outcome(client, fake_provider):
    from lightwake_api.main import app

    seen, answer = fake_provider
    await client.put(
        "/v1/integrations/pexels/credential", json={**ACCEPT, "secret": "pexels-key-000000000003"}
    )
    answer["status"] = 200
    assert (await client.post("/v1/integrations/pexels/test")).json()["result"] == "ok"
    app.state.settings.references_network_enabled = False
    calls = len(seen)
    off = await client.post("/v1/integrations/pexels/test")
    assert off.json()["result"] == "network_off" and len(seen) == calls
    assert off.json()["integration"]["last_test"]["result"] == "ok"
    pasted = await client.post(
        "/v1/integrations/pexels/test", json={**ACCEPT, "secret": "pexels-key-000000000004"}
    )
    assert pasted.json()["result"] == "network_off" and not pasted.json()["saved"]


async def test_an_aerset_key_is_proven_without_spending_the_allowance(client):
    """Aerset refuses a past date after checking the key and before counting the allowance, so the
    test asks for 2000-01-01: 422 with that code proves the key, 401 refuses it (ADR-047, lightwake-private-history#49)."""
    from lightwake_api.main import app
    from lightwake_api.providers import get_transport
    from lightwake_domain.ai.transport import HttpRequest, HttpResponse

    seen: list[HttpRequest] = []
    answer: dict = {"status": 401, "body": b'{"code":"api_key.invalid"}'}

    async def fake(request: HttpRequest) -> HttpResponse:
        seen.append(request)
        return HttpResponse(status=answer["status"], body=answer["body"])

    settings = app.state.settings
    app.dependency_overrides[get_transport] = lambda: fake
    try:
        await client.delete("/v1/integrations/aerset/credential")
        settings.drones_network_enabled = False
        off = await client.post(
            "/v1/integrations/aerset/test", json={**ACCEPT, "secret": "aek_off_0000000000001"}
        )
        assert off.json()["result"] == "network_off" and not seen
        settings.drones_network_enabled = True
        bad = await client.post(
            "/v1/integrations/aerset/test", json={**ACCEPT, "secret": "aek_bad_0000000000002"}
        )
        assert bad.json()["result"] == "invalid" and bad.json()["saved"] is False
        req = seen[-1]
        assert req.url.startswith(settings.aerset_base_url.rstrip("/") + "/v1/drones/briefing?")
        assert "date=2000-01-01" in req.url and "aek_" not in req.url
        assert req.headers["Authorization"] == "Bearer aek_bad_0000000000002"
        answer.update(status=422, body=b'{"code":"briefing.date_out_of_range"}')
        ok = await client.post(
            "/v1/integrations/aerset/test", json={**ACCEPT, "secret": "aek_good_0000000000003"}
        )
        assert ok.json()["result"] == "ok" and ok.json()["saved"] is True
        # any other 422 (or a 200, which would mean a briefing was spent) proves nothing
        answer.update(status=422, body=b'{"code":"something.else"}')
        other = await client.post("/v1/integrations/aerset/test")
        assert other.json()["result"] == "unreachable"
    finally:
        settings.drones_network_enabled = False
        app.dependency_overrides.pop(get_transport, None)
        await client.delete("/v1/integrations/aerset/credential")


async def test_the_forecast_is_the_instances_and_only_one_provider_is_in_use(client, viewer):
    """The forecast has no workspace credential: listed as the instance's, locked on, gated by
    WEATHER_NETWORK_ENABLED. MET Norway is the default; Open-Meteo is listed as unused until the
    instance picks it (or keeps it through an Open-Meteo key set before). Keys never come back."""
    from lightwake_api.main import app

    settings = app.state.settings
    met = (await client.get("/v1/integrations/metno", headers=viewer)).json()
    om = (await client.get("/v1/integrations/openmeteo", headers=viewer)).json()
    assert met["category"] == "weather" and met["capabilities"] == ["weather.forecast"]
    assert met["fields"] == [] and met["origin"] == "instance"
    assert met["in_use"] and met["enabled"] and met["active"] and met["plan"] == "free_any_use"
    assert not om["in_use"] and not om["active"] and om["origin"] == "instance"
    assert met["network_allowed"] is False  # tests run offline
    assert (await client.get("/v1/integrations/elevenlabs")).json()["plan"] is None
    caps = (await client.get("/v1/integrations/capabilities")).json()["capabilities"]
    assert "weather.forecast" not in caps
    off = await client.put("/v1/integrations/metno/state", json={"enabled": False})
    assert off.status_code == 409  # not the workspace's to switch
    put = await client.put("/v1/integrations/metno/credential", json={**ACCEPT, "secret": "x" * 12})
    assert put.status_code >= 400
    try:
        settings.weather_network_enabled = True
        caps = (await client.get("/v1/integrations/capabilities")).json()["capabilities"]
        assert "weather.forecast" in caps
        settings.weather_api_key = "om-commercial-key"  # set before MET Norway existed
        listed = {i["id"]: i for i in (await client.get("/v1/integrations")).json()}
        assert listed["openmeteo"]["in_use"] and listed["openmeteo"]["plan"] == "commercial"
        assert not listed["metno"]["in_use"] and not listed["metno"]["active"]
        assert "om-commercial-key" not in str(listed)
        caps = (await client.get("/v1/integrations/capabilities")).json()["capabilities"]
        assert "weather.forecast" in caps
    finally:
        settings.weather_network_enabled = False
        settings.weather_api_key = None


async def test_the_forecast_test_asks_once_per_expiry_and_only_the_provider_in_use(client):
    from lightwake_api import providers
    from lightwake_api.main import app
    from lightwake_api.providers import get_transport
    from lightwake_domain import weather
    from lightwake_domain.ai.transport import HttpRequest, HttpResponse

    seen: list[HttpRequest] = []
    answer: dict = {"status": 200, "headers": {}}

    async def fake(request: HttpRequest) -> HttpResponse:
        seen.append(request)
        return HttpResponse(status=answer["status"], body=b"{}", headers=answer["headers"])

    settings = app.state.settings
    app.dependency_overrides[get_transport] = lambda: fake
    providers._WEATHER_CHECKS.clear()
    try:
        unused = await client.post("/v1/integrations/openmeteo/test")
        assert unused.status_code == 409 and not seen  # the instance does not ask it
        off = await client.post("/v1/integrations/metno/test")
        assert off.json()["result"] == "network_off" and not seen
        settings.weather_network_enabled = True
        settings.weather_user_agent = "Studio/1 (+https://studio.example)"
        answer["headers"] = {"Expires": "Fri, 01 Jan 2100 00:00:00 GMT"}
        ok = await client.post("/v1/integrations/metno/test")
        assert ok.json()["result"] == "ok" and not ok.json()["saved"]
        assert seen[-1].url.startswith("https://api.met.no/weatherapi/locationforecast/2.0/")
        assert seen[-1].headers["User-Agent"] == "Studio/1 (+https://studio.example)"
        assert ok.json()["integration"]["last_test"]["result"] == "ok"
        again = await client.post("/v1/integrations/metno/test")
        assert again.json()["result"] == "ok" and len(seen) == 1  # same forecast, not expired
        settings.weather_user_agent = "Studio/2 (+https://studio.example)"
        renamed = await client.post("/v1/integrations/metno/test")
        assert renamed.json()["result"] == "ok" and len(seen) == 2  # a new identity is a new test
        assert seen[-1].headers["User-Agent"] == "Studio/2 (+https://studio.example)"
        settings.weather_user_agent = "   "
        answer["headers"] = {"Expires": "Thu, 01 Jan 1970 00:00:00 GMT"}  # already past
        blank = await client.post("/v1/integrations/metno/test")
        assert seen[-1].headers["User-Agent"] == weather.DEFAULT_USER_AGENT  # blank: the default
        await client.post("/v1/integrations/metno/test")
        assert blank.json()["result"] == "ok" and len(seen) == 4  # an expired answer is not kept
        settings.weather_provider = "openmeteo"
        settings.weather_base_url = "https://customer-api.open-meteo.com/v1/forecast"
        settings.weather_api_key = "om-bad-key"
        answer.update(status=401, headers={})
        bad = await client.post("/v1/integrations/openmeteo/test")
        assert bad.json()["result"] == "invalid"
        assert seen[-1].url.startswith("https://customer-api.open-meteo.com/v1/forecast?")
        assert "apikey=om-bad-key" in seen[-1].url
        refused = await client.post(
            "/v1/integrations/openmeteo/test", json={**ACCEPT, "secret": "x" * 12}
        )
        assert refused.status_code >= 400  # nothing to paste for an instance integration
    finally:
        settings.weather_network_enabled = False
        settings.weather_provider = None
        settings.weather_api_key = None
        settings.weather_base_url = None
        settings.weather_user_agent = None
        providers._WEATHER_CHECKS.clear()
        app.dependency_overrides.pop(get_transport, None)
