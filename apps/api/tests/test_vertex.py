# SPDX-License-Identifier: AGPL-3.0-or-later
"""AI_BACKEND=vertex on the API (ADR-033): Gemini by the instance identity, Claude not used."""

from pydantic import SecretStr
import pytest

from lightwake_api import providers
from lightwake_api.main import app
from lightwake_api.settings import Settings
from lightwake_domain.ai.agents import AgentAssistant
from lightwake_domain.ai.generators import GeminiImage
from lightwake_domain.ai.transport import HttpRequest, HttpResponse
from lightwake_domain.assistant.model import AgentSpecialist

from .conftest import ACCEPT

TOKEN = "ya29.never-echoed"


class FakeAuth:
    async def token(self) -> str:
        return TOKEN


@pytest.fixture
def vertex_mode(monkeypatch):
    monkeypatch.setattr("lightwake_domain.ai.endpoints.default_auth", lambda: FakeAuth())
    s = app.state.settings
    before = (s.ai_backend, s.vertex_project, s.vertex_location, s.ai_network_enabled)
    s.ai_backend, s.vertex_project, s.vertex_location = "vertex", "my-project", "global"
    s.ai_network_enabled = True
    yield s
    s.ai_backend, s.vertex_project, s.vertex_location, s.ai_network_enabled = before


def test_vertex_settings_need_a_project_and_default_to_keys():
    assert Settings().ai_backend == "keys" and Settings().vertex is None
    with pytest.raises(ValueError, match="VERTEX_PROJECT"):
        Settings(ai_backend="vertex", vertex_project="")
    with pytest.raises(ValueError):
        Settings(gemini_model_assistant=" ")
    s = Settings(ai_backend="vertex", vertex_project="p", vertex_location="europe-west4")
    assert s.vertex.location == "europe-west4" and s.managed_providers == {"gemini"}
    assert s.gemini_model_assistant == s.gemini_model_research == "gemini-4-argon"


async def test_settings_say_where_ai_runs(client, vertex_mode):
    got = (await client.get("/v1/settings")).json()["ai_backend"]
    assert got == {
        "backend": "vertex",
        "gateway": None,
        "vertex": {"project": "my-project", "location": "global"},
        "providers": {"gemini": "vertex", "anthropic": "not_used"},
        "instance_kinds": {},
    }
    vertex_mode.ai_backend = "keys"
    assert (await client.get("/v1/settings")).json()["ai_backend"]["backend"] == "keys"


@pytest.mark.parametrize("provider", ["gemini", "anthropic"])
async def test_keys_are_refused_on_a_vertex_instance(client, vertex_mode, provider):
    put = await client.put(
        f"/v1/settings/provider-keys/{provider}", json={**ACCEPT, "api_key": "k" * 20}
    )
    assert put.status_code == 409 and put.json()["code"] == "vertex_managed"
    assert (await client.delete(f"/v1/settings/provider-keys/{provider}")).status_code == 409
    if provider == "anthropic":  # Gemini's test is the free Vertex call (next test)
        test = await client.post(f"/v1/settings/provider-keys/{provider}/test")
        assert test.status_code == 409 and test.json()["code"] == "vertex_managed"
    # the other providers keep their keys
    ok = await client.put("/v1/settings/provider-keys/pexels", json={**ACCEPT, "api_key": "k" * 20})
    assert ok.status_code == 200
    await client.delete("/v1/settings/provider-keys/pexels")


async def test_the_gemini_test_is_a_free_count_tokens_call(client, vertex_mode):
    seen: list[HttpRequest] = []
    answer = {"status": 200}

    async def fake(request: HttpRequest) -> HttpResponse:
        seen.append(request)
        return HttpResponse.of_json({"totalTokens": 1}, answer["status"])

    app.dependency_overrides[providers.get_transport] = lambda: fake
    try:
        ok = await client.post("/v1/settings/provider-keys/gemini/test")
        assert ok.json() == {"provider": "gemini", "result": "ok", "status": 200}
        sent = seen[-1]
        assert sent.url.startswith("https://aiplatform.googleapis.com/v1/projects/my-project/")
        assert sent.url.endswith(":countTokens") and "gemini-4-argon" in sent.url
        assert sent.headers["Authorization"] == f"Bearer {TOKEN}"
        assert "x-goog-api-key" not in sent.headers and TOKEN not in ok.text
        for status, code in [
            (403, "vertex_permission"),
            (404, "vertex_model_unavailable"),
            (429, "vertex_quota"),
            (503, "unreachable"),
        ]:
            answer["status"] = status
            assert (await client.post("/v1/settings/provider-keys/gemini/test")).json()[
                "result"
            ] == code
        vertex_mode.ai_network_enabled = False
        n = len(seen)
        off = await client.post("/v1/settings/provider-keys/gemini/test")
        assert off.json()["result"] == "network_off" and len(seen) == n
    finally:
        app.dependency_overrides.pop(providers.get_transport, None)


async def test_vertex_factories_pick_gemini(vertex_mode):
    vertex_mode.gemini_model_assistant = "gemini-4-neon"
    vertex_mode.gemini_model_writer = "gemini-4-argon"
    transport = providers.HttpxTransport()
    assistant = await providers.assistant_for(None, None, vertex_mode, transport)
    assert isinstance(assistant, AgentAssistant) and assistant.model == "gemini-4-neon"
    specialist = await providers.specialist_model_for(vertex_mode, transport)(None, None)
    assert isinstance(specialist, AgentSpecialist)
    assert (specialist.choice.label, specialist.writer.label) == ("gemini-4-neon", "gemini-4-argon")
    image = providers.default_generator_factory("gemini", "image", None, vertex=vertex_mode.vertex)
    assert isinstance(image, GeminiImage) and image.model == "gemini-3.1-flash-image"
    researcher = providers.default_researcher(
        "gemini", None, transport, vertex=vertex_mode.vertex, gemini_model="gemini-4-carbon"
    )
    assert researcher.model == "gemini-4-carbon"
    vertex_mode.gemini_model_assistant = vertex_mode.gemini_model_writer = "gemini-3.8-flash"


def test_litellm_settings_need_a_gateway_and_its_key():
    base = {"ai_backend": "litellm", "vertex_project": "gw-project", "vertex_location": "eu"}
    with pytest.raises(ValueError, match="LITELLM_BASE_URL and LITELLM_API_KEY"):
        Settings(**base, litellm_base_url="http://gw:4000")
    with pytest.raises(ValueError, match="LITELLM_BASE_URL and LITELLM_API_KEY"):
        Settings(**base, litellm_api_key="sk-x")
    with pytest.raises(ValueError, match="VERTEX_PROJECT"):
        Settings(ai_backend="litellm", litellm_base_url="http://gw:4000", litellm_api_key="sk-x")
    s = Settings(**base, litellm_base_url="http://gw:4000", litellm_api_key="sk-secret")
    assert s.managed_providers == {"gemini"} and s.research_model == "gemini-4-argon"
    assert s.vertex.gateway.base_url == "http://gw:4000" and s.vertex.location == "eu"
    assert "sk-secret" not in repr(s)


async def test_settings_say_ai_runs_through_the_gateway(client):
    s = app.state.settings
    before = (
        s.ai_backend,
        s.vertex_project,
        s.vertex_location,
        s.litellm_base_url,
        s.litellm_api_key,
    )
    s.ai_backend, s.vertex_project, s.vertex_location = "litellm", "gw-project", "eu"
    s.litellm_base_url, s.litellm_api_key = "http://gw:4000", SecretStr("sk-x")
    try:
        got = (await client.get("/v1/settings")).json()["ai_backend"]
        assert got["backend"] == "vertex" and got["gateway"] == "litellm"
        assert got["providers"] == {"gemini": "vertex", "anthropic": "not_used"}
        put = await client.put(
            "/v1/settings/provider-keys/gemini", json={**ACCEPT, "api_key": "k" * 20}
        )
        assert put.status_code == 409 and put.json()["code"] == "vertex_managed"
    finally:
        s.ai_backend, s.vertex_project, s.vertex_location = before[:3]
        s.litellm_base_url, s.litellm_api_key = before[3:]


async def test_litellm_factories_speak_openai_to_the_gateway():
    s = Settings(
        ai_backend="litellm",
        vertex_project="gw-project",
        vertex_location="eu",
        litellm_base_url="http://gw:4000",
        litellm_api_key="sk-secret",
        ai_network_enabled=True,
        gemini_model_assistant="gemini-4-neon",
        gemini_model_writer="gemini-4-argon",
    )
    transport = providers.HttpxTransport()
    specialist = await providers.specialist_model_for(s, transport)(None, None)
    assert isinstance(specialist, AgentSpecialist) and specialist.choice.gateway
    assert specialist.choice.label == "vertex_ai/gemini-4-neon"
    assert specialist.writer.label == "vertex_ai/gemini-4-argon"
    assistant = await providers.assistant_for(None, None, s, transport)
    assert isinstance(assistant, AgentAssistant) and assistant.model == "vertex_ai/gemini-4-neon"
    assert "sk-secret" not in repr(specialist.choice)


def test_lens_tracing_only_on_the_gateway_backend():
    base = {"vertex_project": "p", "litellm_base_url": "http://gw:4000", "litellm_api_key": "k"}
    assert Settings(**base, ai_backend="litellm").lens_config() is None  # off by default
    on = Settings(
        **base,
        ai_backend="litellm",
        lens_tracing_enabled=True,
        environment="stg",
        secrets_key="s" * 40,  # outside development the instance secret must be a real one
    ).lens_config("1.2.3")
    assert on is not None and on.traces_url() == "http://gw:4000/v1/traces"
    assert on.api_key == "k" and on.include_content and on.environment == "stg"
    assert on.version == "1.2.3"
    # the flag alone does nothing on a backend that is not the gateway
    assert Settings(lens_tracing_enabled=True).lens_config() is None
    off = Settings(
        **base, ai_backend="litellm", lens_tracing_enabled=True, lens_include_content=False
    )
    assert off.lens_config() is not None and not off.lens_config().include_content
