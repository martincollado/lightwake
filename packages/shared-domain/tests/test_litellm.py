# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gemini through the team's LiteLLM gateway (ADR-033, amended 2026-11-26): the Vertex pass-through
URL per method, the virtual-key header instead of a token, and the managed providers. No network."""

import pytest

from lightwake_domain.ai.endpoints import (
    GeminiEndpoint,
    LiteLLMGateway,
    VertexConfig,
    managed_providers,
    refused_providers,
    vertex_config,
)
from lightwake_domain.ai.generators import GeminiImage, LyriaMusic
from lightwake_domain.ai.specs_researchers import GeminiSpecsResearcher
from lightwake_domain.ai.transport import HttpRequest, HttpResponse, ProviderError
from lightwake_domain.errors import ValidationError

KEY = "sk-never-logged"
BASE = "http://litellm:4000"
ROOT = f"{BASE}/v1beta/models/vertex_ai"  # native Gemini route, prefixed model names
PASS_THROUGH = f"{BASE}/vertex_ai/v1/projects/my-project/locations/eu/publishers/google/models"


class Recorder:
    def __init__(self, body=None):
        self.body, self.requests = body or {}, []

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(request)
        return HttpResponse.of_json(self.body, 200)


def gateway_vertex(base=BASE) -> VertexConfig:
    return VertexConfig("my-project", "eu", gateway=LiteLLMGateway(base, KEY))


@pytest.mark.parametrize(
    ("method", "model"),
    [
        ("generateContent", "gemini-4-argon"),
        ("streamGenerateContent", "gemini-3.8-flash"),
        ("countTokens", "gemini-4-argon"),
        ("predict", "lyria-002"),
    ],
)
async def test_the_pass_through_url_per_method_and_the_key_header(method, model):
    endpoint = GeminiEndpoint(vertex=gateway_vertex(BASE + "/"))  # a trailing slash is harmless
    request = endpoint.request(model, {"contents": []}, method=method)
    expected = f"{PASS_THROUGH}/{model}" if method == "predict" else f"{ROOT}/{model}"
    assert request.url == f"{expected}:{method}"  # no project or location on the native route
    # nothing credential-like is built into the request: the bound transport adds it at send time
    assert request.headers == {"content-type": "application/json"}
    recorder = Recorder()
    await endpoint.bind(recorder)(request)
    sent = recorder.requests[0]
    assert sent.headers["x-litellm-api-key"] == f"Bearer {KEY}"
    assert "authorization" not in {k.lower() for k in sent.headers}
    assert sent.url == request.url and sent.json_body == {"contents": []}


def test_the_model_prefix_is_configurable():
    vertex = VertexConfig("p", "eu", gateway=LiteLLMGateway(BASE, KEY, model_prefix=""))
    assert GeminiEndpoint(vertex=vertex).request("gemini-4-argon", {}).url == (
        f"{BASE}/v1beta/models/gemini-4-argon:generateContent"
    )


async def test_lyria_says_so_when_the_gateway_refuses_it():
    class Refuse:
        async def __call__(self, request: HttpRequest) -> HttpResponse:
            return HttpResponse.of_json({"error": "key_model_access_denied"}, 403)

    lyria = LyriaMusic(Refuse(), GeminiEndpoint(vertex=gateway_vertex()))
    with pytest.raises(ProviderError, match="LiteLLM gateway refuses lyria-002") as caught:
        await lyria.generate({"prompt": "calm strings"})
    assert caught.value.context["status"] == 403


def test_the_key_never_shows_in_a_repr():
    assert KEY not in repr(LiteLLMGateway(BASE, KEY)) + repr(gateway_vertex())


def test_the_gateway_needs_a_url_and_a_key():
    with pytest.raises(ValidationError):
        LiteLLMGateway("", KEY)
    with pytest.raises(ValidationError):
        LiteLLMGateway(BASE, "")
    with pytest.raises(ValidationError):
        vertex_config("litellm", "my-project", "eu", "", KEY)
    with pytest.raises(ValidationError):
        vertex_config("litellm", "", "eu", BASE, KEY)


def test_litellm_serves_gemini_without_workspace_keys():
    for backend in ("vertex", "litellm"):
        assert managed_providers(backend) == {"gemini"}
        assert refused_providers(backend) == {"gemini", "anthropic"}
    config = vertex_config("litellm", "my-project", "eu", BASE, KEY)
    assert config is not None and config.gateway is not None and config.location == "eu"
    assert vertex_config("vertex", "p", "")  # unchanged: direct Vertex, no gateway
    assert vertex_config("vertex", "p", "").gateway is None  # ty: ignore[possibly-unbound-attribute]
    assert vertex_config("keys", "", "") is None


def test_lyria_stays_in_the_location_the_gateway_maps():
    assert gateway_vertex().in_location("us-central1").location == "eu"
    direct = VertexConfig("p", "global")
    assert direct.in_location("us-central1").location == "us-central1"
    assert direct.in_location(None).location == "global"


def test_the_adapters_build_gateway_urls():
    vertex = gateway_vertex()
    image = GeminiImage(
        "", Recorder(), model="gemini-3.1-flash-image", endpoint=GeminiEndpoint(vertex=vertex)
    )
    assert image.build_request({"prompt": "a cliff at dusk"}).url == (
        f"{ROOT}/gemini-3.1-flash-image:generateContent"
    )
    lyria = LyriaMusic(Recorder(), GeminiEndpoint(vertex=vertex))
    assert (
        lyria.build_request({"prompt": "calm strings"}).url == f"{PASS_THROUGH}/lyria-002:predict"
    )
    researcher = GeminiSpecsResearcher(
        "", Recorder(), model="gemini-4-argon", endpoint=GeminiEndpoint(vertex=vertex)
    )
    assert researcher.build_request("DJI Mini 3 Pro", None, "estimate").url == (
        f"{ROOT}/gemini-4-argon:generateContent"
    )
    assert researcher._price_model() == "gemini-4-argon"  # priced from our dated table


async def test_the_grounding_redirect_is_resolved_without_the_gateway_key():
    seen = Recorder()
    researcher = GeminiSpecsResearcher(
        "", seen, model="gemini-4-argon", endpoint=GeminiEndpoint(vertex=gateway_vertex())
    )
    await researcher._raw_transport(HttpRequest(method="GET", url="https://example.test/x"))
    assert "x-litellm-api-key" not in seen.requests[0].headers
