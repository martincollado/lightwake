# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-047 integrations routes: list, switch, credential, capabilities; owner only; never the key."""

import pytest

KEY = "xi-abcdefgh-9876"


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
    assert aerset["capabilities"] == ["drone-regulations"]
    assert not aerset["available"] and not aerset["enabled"] and not aerset["active"]
    assert (await client.get("/v1/integrations/nope")).status_code == 404


async def test_credential_roundtrip_never_returns_the_secret(client, editor):
    r = await client.put("/v1/integrations/elevenlabs/credential", json={"secret": KEY})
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
    short = await client.put("/v1/integrations/elevenlabs/credential", json={"secret": "x"})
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
                "/v1/integrations/pexels/credential", json={"secret": KEY}, headers=headers
            )
        ).status_code == 403
        assert (
            await client.put("/v1/integrations/pexels/config", json={"config": {}}, headers=headers)
        ).status_code == 403
        assert (
            await client.delete("/v1/integrations/pexels/credential", headers=headers)
        ).status_code == 403


async def test_capabilities_follow_switches_and_the_instance_network(client, viewer):
    await client.put("/v1/integrations/pexels/credential", json={"secret": KEY})
    # tests run with REFERENCES_NETWORK_ENABLED off: the integration is active, the network is not
    p = (await client.get("/v1/integrations/pexels", headers=viewer)).json()
    assert p["active"] and p["network_allowed"] is False
    caps = (await client.get("/v1/integrations/capabilities", headers=viewer)).json()
    assert "stock-references" not in caps["capabilities"]
    await client.delete("/v1/integrations/pexels/credential")


async def test_aerset_is_declared_off_and_cannot_be_switched_on(client):
    r = await client.put("/v1/integrations/aerset/state", json={"enabled": True})
    assert r.status_code == 409
    a = (await client.get("/v1/integrations/aerset")).json()
    assert not a["enabled"] and not a["active"]
    caps = (await client.get("/v1/integrations/capabilities")).json()["capabilities"]
    assert "drone-regulations" not in caps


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

    await client.put("/v1/integrations/unsplash/credential", json={"secret": KEY})
    owner_engine, app_engine = create_async_engine(OWNER), create_async_engine(APP)
    try:
        async with owner_engine.connect() as c:
            ws = (await c.execute(text("select id from workspaces limit 1"))).scalar_one()
        actor = Actor(workspace_id=ws, user_id="u", role=Role.OWNER)
        settings = get_settings()

        async def ask() -> str | None:
            async with AsyncSession(app_engine) as s, s.begin():
                await bind_workspace(s, ws)
                return await key_for(s, actor, settings, "unsplash")

        assert await ask() == KEY
        await client.put("/v1/integrations/unsplash/state", json={"enabled": False})
        with pytest.raises(ConflictError):
            await ask()
        assert (await client.get("/v1/integrations/unsplash")).json()["configured"]
    finally:
        await owner_engine.dispose()
        await app_engine.dispose()
        await client.delete("/v1/integrations/unsplash/credential")
