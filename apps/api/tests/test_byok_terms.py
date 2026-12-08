# SPDX-License-Identifier: AGPL-3.0-or-later
"""The BYOK notice (lightwake_domain.byok): a provider key or integration credential is stored only
with the current version, which is recorded with the key and in the audit entry; the owner alone
stores, and a test with a pasted key refuses before it calls the provider."""

from pydantic import SecretStr
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_domain.byok import BYOK_TERMS_VERSION

from .conftest import ACCEPT, OWNER

KEY = "sk-ant-test-1234567890"


@pytest.fixture(scope="module")
async def editor(make_member):
    return await make_member("editor")


async def _audit(sql: str):
    engine = create_async_engine(OWNER)
    try:
        async with engine.connect() as conn:
            return (await conn.execute(text(sql))).all()
    finally:
        await engine.dispose()


@pytest.mark.parametrize("body", [{}, {"accepted_terms_version": "byok-2020-01-01"}])
async def test_a_provider_key_without_the_current_notice_is_a_422_and_stores_nothing(client, body):
    r = await client.put("/v1/settings/provider-keys/anthropic", json={"api_key": KEY, **body})
    assert r.status_code == 422 and r.json()["code"] == "byok_terms_required"
    assert KEY not in r.text
    assert (await client.get("/v1/settings/provider-keys")).json() == []


async def test_the_accepted_version_is_recorded_and_read_back(client):
    put = await client.put("/v1/settings/provider-keys/anthropic", json={**ACCEPT, "api_key": KEY})
    assert put.status_code == 200
    try:
        got = (await client.get("/v1/settings/provider-keys")).json()[0]
        assert got["terms_version"] == BYOK_TERMS_VERSION
        assert got["terms_current"] == BYOK_TERMS_VERSION
        assert got["terms_accepted_at"] is not None
        assert KEY not in str(got)
        rows = await _audit(
            "select detail from audit_log where action = 'provider_key.set' and target = 'anthropic'"
        )
        assert [r[0]["terms_version"] for r in rows] == [BYOK_TERMS_VERSION]
        who = await _audit("select terms_accepted_by from provider_keys")
        assert who and who[0][0] is not None
    finally:
        await client.delete("/v1/settings/provider-keys/anthropic")


async def test_an_editor_cannot_store_a_key_even_with_the_version(client, editor):
    r = await client.put(
        "/v1/settings/provider-keys/anthropic", json={**ACCEPT, "api_key": KEY}, headers=editor
    )
    assert r.status_code == 403
    assert (await client.get("/v1/settings/provider-keys")).json() == []


async def test_an_integration_credential_needs_the_notice_too(client, editor):
    path = "/v1/integrations/elevenlabs/credential"
    no = await client.put(path, json={"secret": KEY})
    assert no.status_code == 422 and no.json()["code"] == "byok_terms_required"
    assert (
        await client.put(path, json={"secret": KEY, **ACCEPT}, headers=editor)
    ).status_code == 403
    ok = await client.put(path, json={"secret": KEY, **ACCEPT})
    assert ok.status_code == 200
    try:
        assert ok.json()["terms_version"] == BYOK_TERMS_VERSION
    finally:
        await client.delete(path)


async def test_testing_a_pasted_key_asks_for_the_notice_before_any_provider_call(client):
    from lightwake_api.main import app
    from lightwake_api.providers import get_transport
    from lightwake_domain.ai.transport import HttpRequest, HttpResponse

    seen: list[HttpRequest] = []

    async def fake(request: HttpRequest) -> HttpResponse:
        seen.append(request)
        return HttpResponse(status=200)

    app.dependency_overrides[get_transport] = lambda: fake
    app.state.settings.ai_network_enabled = True
    try:
        r = await client.post("/v1/integrations/elevenlabs/test", json={"secret": KEY})
        assert r.status_code == 422 and r.json()["code"] == "byok_terms_required"
        assert seen == []  # the provider was not called with an unaccepted key
    finally:
        app.state.settings.ai_network_enabled = False
        app.dependency_overrides.pop(get_transport, None)


@pytest.fixture
def fake_transport():
    from lightwake_api.main import app
    from lightwake_api.providers import get_transport
    from lightwake_domain.ai.transport import HttpRequest, HttpResponse

    seen: list[HttpRequest] = []

    async def fake(request: HttpRequest) -> HttpResponse:
        seen.append(request)
        return HttpResponse(status=200)

    app.dependency_overrides[get_transport] = lambda: fake
    app.state.settings.ai_network_enabled = True
    try:
        yield seen
    finally:
        app.state.settings.ai_network_enabled = False
        app.dependency_overrides.pop(get_transport, None)


async def test_the_routes_pass_the_keyring_so_a_key_stored_before_a_rotation_still_reads(
    client, fake_transport
):
    """A key encrypted with the PREVIOUS secret opens through the routes during the rotation
    window (they hand over `settings.keyring`, not the bare current secret), and a key stored
    during the window is encrypted with the new one."""
    from lightwake_api.main import app

    stored = "xi-stored-before-the-rotation-0001"
    assert (
        await client.put(
            "/v1/integrations/elevenlabs/credential", json={**ACCEPT, "secret": stored}
        )
    ).status_code == 200
    try:
        s = app.state.settings
        old = s.secrets_key
        s.secrets_key, s.secrets_key_previous = SecretStr("rotated-in-" + "n" * 30), old
        try:
            # stored key, encrypted with the previous secret: the test route decrypts it
            r = await client.post("/v1/integrations/elevenlabs/test")
            assert r.status_code == 200 and r.json()["result"] == "ok"
            assert stored in str(fake_transport[-1].headers)  # the adapter got the real key
            # a replacement written inside the window is readable with the new secret alone
            newer = "xi-stored-inside-the-window-0002"
            put = await client.put(
                "/v1/integrations/elevenlabs/credential", json={**ACCEPT, "secret": newer}
            )
            assert put.status_code == 200
            s.secrets_key_previous = SecretStr("")  # rotation finished: the old secret is gone
            r = await client.post("/v1/integrations/elevenlabs/test")
            assert r.status_code == 200 and r.json()["result"] == "ok"
            assert newer in str(fake_transport[-1].headers)
        finally:
            s.secrets_key, s.secrets_key_previous = old, SecretStr("")
    finally:
        await client.delete("/v1/integrations/elevenlabs/credential")


async def test_a_request_without_the_notice_does_not_spend_the_rate_limit_budget(
    client, monkeypatch, fake_transport
):
    from lightwake_api import ratelimit

    monkeypatch.setitem(ratelimit.LIMITS, "credential_write", (2, 60.0))
    monkeypatch.setitem(ratelimit.LIMITS, "credential_test", (2, 60.0))
    ratelimit.reset()
    try:
        for _ in range(4):  # more than the budget
            put = await client.put("/v1/settings/provider-keys/anthropic", json={"api_key": KEY})
            cred = await client.put("/v1/integrations/elevenlabs/credential", json={"secret": KEY})
            test = await client.post("/v1/integrations/elevenlabs/test", json={"secret": KEY})
            assert {put.status_code, cred.status_code, test.status_code} == {422}
        assert fake_transport == []
        # the budget is intact: accepted requests still go through
        ok = await client.put(
            "/v1/settings/provider-keys/anthropic", json={**ACCEPT, "api_key": KEY}
        )
        assert ok.status_code == 200
        ok = await client.post("/v1/integrations/elevenlabs/test", json={**ACCEPT, "secret": KEY})
        assert ok.status_code == 200
    finally:
        await client.delete("/v1/settings/provider-keys/anthropic")
        await client.delete("/v1/integrations/elevenlabs/credential")
        ratelimit.reset()
