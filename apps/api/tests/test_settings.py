# SPDX-License-Identifier: AGPL-3.0-or-later
"""E20 settings routes: owner-only sections, templates, and the caller's own MCP tokens.

Run against its own database:
    TEST_OWNER_DATABASE_URL=postgresql+asyncpg://lightwake:lightwake@localhost:5440/lightwake_test_settings
    TEST_DATABASE_URL=postgresql+asyncpg://lightwake_app:lightwake_app@localhost:5440/lightwake_test_settings
"""

import pytest

from .conftest import ACCEPT


@pytest.fixture(scope="module")
async def editor(make_member):
    return await make_member("editor")


@pytest.fixture(scope="module")
async def viewer(make_member):
    return await make_member("viewer")


async def test_defaults_and_owner_only_writes(client, editor, viewer):
    first = (await client.get("/v1/settings")).json()
    assert first["sun"] == {"night": -6.0, "blue": -4.0, "golden": 6.0, "low": 10.0}
    assert first["tides"] == {"provider": None}
    assert first["checklists"] == {"before_leaving": [], "sounds": [], "permits": []}
    assert first["assistant"] == {"caps": {}}
    assert "writer" in first["specialists"]

    sun = {"night": -7, "blue": -4, "golden": 7, "low": 12}
    assert (await client.put("/v1/settings/sun", json=sun)).status_code == 200
    assert (await client.put("/v1/settings/sun", json=sun, headers=editor)).status_code == 403
    assert (await client.put("/v1/settings/sun", json=sun, headers=viewer)).status_code == 403
    assert (await client.get("/v1/settings", headers=viewer)).json()["sun"]["night"] == -7
    bad = await client.put("/v1/settings/sun", json={"night": 5, "blue": 1})
    assert bad.status_code == 422
    assert (await client.put("/v1/settings/sun", json={})).status_code == 200  # back to defaults


async def test_a_section_put_keeps_the_monthly_cap_and_the_cap_route_still_works(client):
    assert (
        await client.put("/v1/settings/monthly-cap", json={"monthly_cap_usd": 25})
    ).status_code == 200
    r = await client.put("/v1/settings/assistant", json={"caps": {"director": 4, "default": 9}})
    assert r.status_code == 200 and r.json() == {"caps": {"director": 4, "default": 9}}
    assert (
        await client.put("/v1/settings/weather", json={"thresholds": {"wind_limit_ms": 14}})
    ).status_code == 200
    got = (await client.get("/v1/settings")).json()
    assert got["monthly_cap_usd"] == 25
    assert got["assistant"]["caps"] == {"director": 4, "default": 9}
    assert got["weather"] == {"thresholds": {"wind_limit_ms": 14}}
    bad = await client.put("/v1/settings/assistant", json={"caps": {"intern": 1}})
    assert bad.status_code == 422
    await client.put("/v1/settings/monthly-cap", json={"monthly_cap_usd": None})
    await client.put("/v1/settings/assistant", json={"caps": {}})
    await client.put("/v1/settings/weather", json={"thresholds": {}})


async def test_sun_route_uses_the_workspace_thresholds(client):
    query = "/v1/sun?lat=51.4769&lon=-0.0005&date=2026-06-21&tz=Europe/London"
    before = (await client.get(query)).json()
    await client.put("/v1/settings/sun", json={"night": -12, "blue": -8, "golden": 12, "low": 20})
    after = (await client.get(query)).json()
    await client.put("/v1/settings/sun", json={})
    assert before["sunrise"] == after["sunrise"]
    assert before["windows"] != after["windows"]
    assert (await client.get(query)).json() == before


async def test_templates_apply_on_create_and_on_demand(client, editor):
    await client.put(
        "/v1/settings/checklists",
        json={"before_leaving": ["Charge batteries"], "permits": ["Print permits"]},
    )
    slug = (await client.post("/v1/projects", json={"title": "Templated"})).json()["slug"]
    doc = (await client.get(f"/v1/projects/{slug}")).json()
    lists = {c["list"]: [] for c in doc["checklists"]}
    for c in doc["checklists"]:
        lists[c["list"]].append(c["text"])
    assert lists == {"before_leaving": ["Charge batteries"], "permits": ["Print permits"]}

    await client.put(
        "/v1/settings/checklists",
        json={"before_leaving": ["Charge batteries", "Format cards"], "sounds": ["Wind"]},
    )
    r = await client.post(f"/v1/projects/{slug}/checklists/apply-template", headers=editor)
    assert r.status_code == 200
    assert r.json() == {"added": {"before_leaving": 1, "sounds": 1, "permits": 0}}
    again = await client.post(f"/v1/projects/{slug}/checklists/apply-template", json={})
    assert again.json() == {"added": {"before_leaving": 0, "sounds": 0, "permits": 0}}
    await client.put("/v1/settings/checklists", json={})


async def test_tokens_create_once_list_and_revoke_own_only(client, editor):
    made = await client.post("/v1/settings/mcp-tokens", json={"name": "Claude Code"})
    assert made.status_code == 201
    body = made.json()
    assert body["token"].startswith("rdj_") and body["prefix"] in body["token"]

    listed = (await client.get("/v1/settings/mcp-tokens")).json()
    assert [t["name"] for t in listed] == ["Claude Code"]
    assert "token" not in listed[0] and listed[0]["last_used_at"] is None
    assert (await client.get("/v1/settings/mcp-tokens", headers=editor)).json() == []

    other = await client.delete(f"/v1/settings/mcp-tokens/{body['id']}", headers=editor)
    assert other.status_code == 404
    assert (await client.post("/v1/settings/mcp-tokens", json={"name": " "})).status_code == 422
    assert (await client.delete(f"/v1/settings/mcp-tokens/{body['id']}")).status_code == 204
    assert (await client.get("/v1/settings/mcp-tokens")).json() == []

    mine = await client.post("/v1/settings/mcp-tokens", json={"name": "Editor"}, headers=editor)
    assert mine.status_code == 201


async def test_assistant_switch_and_price_are_owner_only_and_validated(client, editor):
    first = (await client.get("/v1/settings")).json()
    assert first["assistant_enabled"] == {"enabled": True}
    assert first["assistant_price"] == {"price_per_mtok": None}

    on = "/v1/settings/assistant-enabled"
    price = "/v1/settings/assistant-price"
    assert (await client.put(on, json={"enabled": False})).json() == {"enabled": False}
    assert (await client.put(on, json={"enabled": True}, headers=editor)).status_code == 403
    assert (await client.put(on, json={"enabled": "maybe"})).status_code == 422
    assert (await client.put(price, json={"price_per_mtok": [3, 15]})).json() == {
        "price_per_mtok": [3.0, 15.0]
    }
    denied = await client.put(price, json={"price_per_mtok": [3, 15]}, headers=editor)
    assert denied.status_code == 403
    for bad in ([1], [1, 2, 3], [-1, 2], [1, 99999]):
        assert (await client.put(price, json={"price_per_mtok": bad})).status_code == 422, bad
    got = (await client.get("/v1/settings")).json()
    assert got["assistant_enabled"] == {"enabled": False}
    assert got["assistant_price"] == {"price_per_mtok": [3.0, 15.0]}
    # the stored keys are the ones the assistant reads
    assert (await client.get("/v1/assistant/status")).json()["state"] == "off"
    cleared = await client.put(price, json={"price_per_mtok": None})
    assert cleared.json() == {"price_per_mtok": None}
    await client.put(on, json={"enabled": True})
    assert (await client.get("/v1/assistant/status")).json()["priced"] is False


async def test_settings_say_which_providers_have_a_key_and_whether_ai_can_leave(client, viewer):
    first = (await client.get("/v1/settings", headers=viewer)).json()
    assert first["provider_keys"] == []
    assert isinstance(first["ai_network_enabled"], bool)
    put = await client.put(
        "/v1/settings/provider-keys/anthropic",
        json={**ACCEPT, "api_key": "sk-ant-test-0000000003456"},
    )
    assert put.status_code == 200 and put.json()["last4"] == "3456"
    got = (await client.get("/v1/settings", headers=viewer)).json()
    assert got["provider_keys"] == ["anthropic"]
    assert "3456" not in str(got)  # members see names, never the key ending
    assert (await client.get("/v1/settings/provider-keys", headers=viewer)).status_code == 403
    assert (await client.delete("/v1/settings/provider-keys/anthropic")).status_code == 204
    assert (await client.get("/v1/settings")).json()["provider_keys"] == []


async def test_a_stored_key_is_checked_with_one_free_call_and_never_echoed(client, viewer):
    from lightwake_api.main import app
    from lightwake_api.providers import get_transport
    from lightwake_domain.ai.transport import HttpRequest, HttpResponse

    seen: list[HttpRequest] = []
    answer = {"status": 401}

    async def fake(request: HttpRequest) -> HttpResponse:
        seen.append(request)
        return HttpResponse(status=answer["status"])

    await client.put(
        "/v1/settings/provider-keys/elevenlabs",
        json={**ACCEPT, "api_key": "sk-fake-0000000000000000"},
    )
    app.dependency_overrides[get_transport] = lambda: fake
    try:
        off = await client.post("/v1/settings/provider-keys/elevenlabs/test")
        assert off.json()["result"] == "network_off" and seen == []  # no call with the switch off
        app.state.settings.ai_network_enabled = True
        bad = await client.post("/v1/settings/provider-keys/elevenlabs/test")
        assert bad.status_code == 200 and bad.json() == {
            "provider": "elevenlabs",
            "result": "invalid",
            "status": 401,
        }
        assert seen[-1].method == "GET" and seen[-1].url.endswith("/v1/user")
        assert seen[-1].headers["xi-api-key"] == "sk-fake-0000000000000000"
        assert "sk-fake" not in bad.text
        answer["status"] = 200
        assert (await client.post("/v1/settings/provider-keys/elevenlabs/test")).json()[
            "result"
        ] == "ok"
        answer["status"] = 503
        assert (await client.post("/v1/settings/provider-keys/elevenlabs/test")).json()[
            "result"
        ] == "unreachable"
        forbidden = await client.post("/v1/settings/provider-keys/elevenlabs/test", headers=viewer)
        assert forbidden.status_code == 403
        missing = await client.post("/v1/settings/provider-keys/gemini/test")
        assert missing.status_code == 404
    finally:
        app.state.settings.ai_network_enabled = False
        app.dependency_overrides.pop(get_transport, None)
        await client.delete("/v1/settings/provider-keys/elevenlabs")


async def test_settings_say_which_providers_can_generate_now(client, viewer):
    """`generation_providers` follows the rule a run applies: a stored key the owner has not
    switched off, or a provider the instance serves itself (Vertex). Every member reads it."""
    from lightwake_api.main import app

    def ready(headers=None):
        return client.get("/v1/settings", headers=headers or {})

    assert (await ready(viewer)).status_code == 200
    assert "elevenlabs" not in (await ready(viewer)).json()["generation_providers"]
    await client.put(
        "/v1/settings/provider-keys/elevenlabs", json={**ACCEPT, "api_key": "sk-el-test-123456"}
    )
    try:
        assert "elevenlabs" in (await ready(viewer)).json()["generation_providers"]
        off = await client.put("/v1/integrations/elevenlabs/state", json={"enabled": False})
        assert off.status_code == 200, off.text
        got = (await ready(viewer)).json()
        assert "elevenlabs" in got["provider_keys"]  # the key stays stored
        assert "elevenlabs" not in got["generation_providers"]  # but nothing may run with it
        await client.put("/v1/integrations/elevenlabs/state", json={"enabled": True})
        assert "elevenlabs" in (await ready(viewer)).json()["generation_providers"]
    finally:
        await client.delete("/v1/settings/provider-keys/elevenlabs")

    s = app.state.settings
    before = (s.ai_backend, s.vertex_project, s.vertex_location)
    s.ai_backend, s.vertex_project, s.vertex_location = "vertex", "lightwake", "global"
    try:
        assert "gemini" in (await ready(viewer)).json()["generation_providers"]  # no key needed
    finally:
        s.ai_backend, s.vertex_project, s.vertex_location = before
