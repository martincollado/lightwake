# SPDX-License-Identifier: AGPL-3.0-or-later
"""A canary key goes in through every door; it must not come back out of a response or a log.

The API half of the canary check (the domain and the worker have theirs): store a key, list it,
test it against a provider that refuses it and echoes it, write log lines that carry it, then look
at every response body and at everything that was printed or logged. Neither the canary nor its
first eight characters may appear anywhere. The routes that store and test keys are also capped
per workspace, and the cap is spent only by the owner, before any provider is called.
"""

import json
import logging

import pytest

from lightwake_domain import logsafe

from .conftest import ACCEPT

CANARY = "sk-ant-api03-ZQ7K2WX9PL4MN8RT5VB1cd34"


@pytest.fixture(scope="module")
async def editor(make_member):
    return await make_member("editor")


@pytest.fixture(autouse=True)
def _clean_registry():
    logsafe.forget_secrets()
    yield
    logsafe.forget_secrets()


@pytest.fixture
def provider_that_echoes_the_key():
    """Every provider call is refused (401) with a body that repeats the key it was given."""
    from lightwake_api.main import app
    from lightwake_api.providers import get_transport
    from lightwake_domain.ai.transport import HttpRequest, HttpResponse

    calls: list[HttpRequest] = []

    async def fake(request: HttpRequest) -> HttpResponse:
        calls.append(request)
        return HttpResponse(status=401, body=json.dumps({"error": f"bad key {CANARY}"}).encode())

    app.dependency_overrides[get_transport] = lambda: fake
    app.state.settings.ai_network_enabled = True
    try:
        yield calls
    finally:
        app.state.settings.ai_network_enabled = False
        app.dependency_overrides.pop(get_transport, None)


async def test_the_canary_key_never_comes_back_in_a_response_or_a_log(
    client, provider_that_echoes_the_key, capsys, caplog
):
    import structlog

    bodies: list[str] = []

    async def seen(call):
        r = await call
        bodies.append(r.text)
        return r

    with caplog.at_level(logging.INFO):
        stored = await seen(
            client.put("/v1/settings/provider-keys/elevenlabs", json={**ACCEPT, "api_key": CANARY})
        )
        assert stored.status_code == 200
        await seen(client.get("/v1/settings/provider-keys"))
        await seen(client.get("/v1/settings"))
        await seen(client.get("/v1/integrations"))
        await seen(client.get("/v1/integrations/elevenlabs"))
        tested = await seen(client.post("/v1/settings/provider-keys/elevenlabs/test"))
        assert tested.json()["result"] == "invalid"
        pasted = await seen(
            client.post(
                "/v1/integrations/elevenlabs/test", json={**ACCEPT, "secret": CANARY + "xyz"}
            )
        )
        assert pasted.json()["saved"] is False
        assert provider_that_echoes_the_key  # the provider WAS called, and refused

        # what the services and the servers write: structlog events and stdlib records
        log = structlog.get_logger()
        log.info("probe.event", url=f"https://h.test/v1?apikey={CANARY}", api_key=CANARY)
        log.warning("probe.error", error=f"RuntimeError: refused {CANARY}")
        logging.getLogger("httpx").warning("HTTP Request: GET https://h.test/?key=%s", CANARY)
        logging.getLogger("uvicorn.access").info('"GET /?apikey=%s HTTP/1.1" 200', CANARY)

    out = capsys.readouterr()
    everything = "\n".join([*bodies, out.out, out.err, caplog.text])
    assert CANARY not in everything
    assert CANARY[:8] not in everything
    assert "probe.event" in everything  # the lines were really written, just censored
    for body in bodies[:5]:  # members of the list see at most the ending of a long key
        assert CANARY[8:-4] not in body


async def test_only_the_owner_spends_the_budget_and_the_limit_stops_before_the_provider(
    client, editor, provider_that_echoes_the_key
):
    calls = provider_that_echoes_the_key
    for _ in range(25):  # an editor is refused by the role check and uses up nothing
        assert (
            await client.put(
                "/v1/settings/provider-keys/elevenlabs",
                json={**ACCEPT, "api_key": CANARY},
                headers=editor,
            )
        ).status_code == 403
        assert (
            await client.post("/v1/settings/provider-keys/elevenlabs/test", headers=editor)
        ).status_code == 403
    for _ in range(10):
        ok = await client.put(
            "/v1/settings/provider-keys/elevenlabs", json={**ACCEPT, "api_key": CANARY}
        )
        assert ok.status_code == 200
    capped = await client.put(
        "/v1/settings/provider-keys/elevenlabs", json={**ACCEPT, "api_key": CANARY}
    )
    assert capped.status_code == 429 and capped.headers["retry-after"]
    assert (
        await client.put("/v1/integrations/pexels/credential", json={**ACCEPT, "secret": CANARY})
    ).status_code == 429  # one budget for every way of storing a credential

    for _ in range(10):
        assert (await client.post("/v1/settings/provider-keys/elevenlabs/test")).status_code == 200
    before = len(calls)
    assert (await client.post("/v1/settings/provider-keys/elevenlabs/test")).status_code == 429
    assert (await client.post("/v1/integrations/elevenlabs/test")).status_code == 429
    assert (
        await client.post("/v1/integrations/pexels/test", json={**ACCEPT, "secret": CANARY})
    ).status_code == 429
    assert len(calls) == before  # nothing reached the provider once the cap was hit


async def test_keys_have_a_minimum_length_and_short_ones_show_no_ending(client):
    short = await client.put(
        "/v1/settings/provider-keys/pexels", json={**ACCEPT, "api_key": "k" * 15}
    )
    assert short.status_code == 422
    medium = await client.put(
        "/v1/settings/provider-keys/pexels", json={**ACCEPT, "api_key": "k" * 16}
    )
    assert medium.status_code == 200 and medium.json()["last4"] == "****"
    await client.delete("/v1/settings/provider-keys/pexels")


async def test_a_pasted_key_spends_one_test_attempt_and_stays_out_of_transport_errors(client):
    from lightwake_api import ratelimit
    from lightwake_api.main import app
    from lightwake_api.providers import get_transport
    from lightwake_domain.ai.transport import HttpRequest, HttpResponse

    hexkey = "0123456789abcdef0123456789abcdef"  # no recognisable prefix
    prose = "ProviderError: provider unreachable"
    calls: list[HttpRequest] = []

    async def broken(request: HttpRequest) -> HttpResponse:
        calls.append(request)
        raise ConnectionError(f"cannot reach host with {request.headers['xi-api-key']}")

    app.dependency_overrides[get_transport] = lambda: broken
    app.state.settings.ai_network_enabled = True
    try:
        with pytest.raises(Exception) as caught:
            await client.post("/v1/integrations/elevenlabs/test", json={**ACCEPT, "secret": hexkey})
        assert hexkey not in str(caught.value) and hexkey not in repr(caught.value)
        assert hexkey not in "".join(str(a) for a in caught.value.args)
        assert len(calls) == 1
        # the candidate was masked for its own request only: nothing was registered for everybody
        assert logsafe.redact(f"later: {hexkey}") == f"later: {hexkey}"
        # a submitted sentence does not rewrite anybody's text, whatever its length
        with pytest.raises(RuntimeError):
            await client.post("/v1/integrations/elevenlabs/test", json={**ACCEPT, "secret": prose})
        assert logsafe.redact(f"others see: {prose}") == f"others see: {prose}"

        ratelimit.reset()
        for _ in range(10):  # the write budget is separate: fill it, the test still goes through
            ok = await client.put(
                "/v1/integrations/elevenlabs/credential", json={**ACCEPT, "secret": CANARY}
            )
            assert ok.status_code == 200
        before = len(calls)
        with pytest.raises(RuntimeError):
            await client.post("/v1/integrations/elevenlabs/test", json={**ACCEPT, "secret": hexkey})
        assert len(calls) == before + 1  # not stopped by the write budget
    finally:
        app.state.settings.ai_network_enabled = False
        app.dependency_overrides.pop(get_transport, None)
        ratelimit.reset()


async def test_a_pasted_key_counts_once_and_only_after_it_passes_validation(client):
    from lightwake_api import ratelimit
    from lightwake_api.main import app
    from lightwake_api.providers import get_transport
    from lightwake_domain.ai.transport import HttpRequest, HttpResponse

    calls: list[HttpRequest] = []

    async def refuse(request: HttpRequest) -> HttpResponse:
        calls.append(request)
        return HttpResponse(status=401, body=b"{}")

    app.dependency_overrides[get_transport] = lambda: refuse
    app.state.settings.ai_network_enabled = True
    ratelimit.reset()
    try:
        for bad in ("", "   ", "short"):  # refused as invalid: no budget, no provider call
            r = await client.post(
                "/v1/integrations/elevenlabs/test", json={**ACCEPT, "secret": bad}
            )
            assert r.status_code == 422
        assert not calls
        for _ in range(10):  # ten attempts fit in the budget: each one counted exactly once
            r = await client.post(
                "/v1/integrations/elevenlabs/test", json={**ACCEPT, "secret": CANARY}
            )
            assert r.status_code == 200 and r.json()["saved"] is False
        assert len(calls) == 10
        # the write budget was not spent by any of them
        stored = await client.put(
            "/v1/integrations/elevenlabs/credential", json={**ACCEPT, "secret": CANARY}
        )
        assert stored.status_code == 200
        eleventh = await client.post(
            "/v1/integrations/elevenlabs/test", json={**ACCEPT, "secret": CANARY}
        )
        assert eleventh.status_code == 429 and len(calls) == 10
    finally:
        app.state.settings.ai_network_enabled = False
        app.dependency_overrides.pop(get_transport, None)
        ratelimit.reset()
