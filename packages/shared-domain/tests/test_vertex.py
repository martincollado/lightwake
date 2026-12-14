# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gemini on Vertex AI with the instance identity (ADR-033). No network, no google-auth: a fake
token source stands in for the federated credentials."""

from datetime import date
from decimal import Decimal
import json

import pytest

from lightwake_domain.ai import gemini_models
from lightwake_domain.ai.agents import gemini_choice, litellm_choice
from lightwake_domain.ai.endpoints import (
    GeminiEndpoint,
    LiteLLMGateway,
    VertexConfig,
    managed_providers,
    refused_providers,
    vertex_config,
)
from lightwake_domain.ai.generators import GeminiImage
from lightwake_domain.ai.specs_researchers import GeminiSpecsResearcher, default_researcher
from lightwake_domain.ai.transport import HttpRequest, HttpResponse
from lightwake_domain.errors import ValidationError

SECRET = "ya29.never-logged"
MODEL = gemini_models.DEFAULT_MODEL


class FakeAuth:
    async def token(self) -> str:
        return SECRET


class Recorder:
    def __init__(self, body=None, status=200):
        self.body, self.status, self.requests = body or {}, status, []

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(request)
        return HttpResponse.of_json(self.body, self.status)


def vertex(location="global") -> VertexConfig:
    return VertexConfig("my-project", location, auth=FakeAuth())


def call(fn, **args):
    return {"functionCall": {"name": fn, "args": args}}


def reply_body(*parts, finish="STOP"):
    return {
        "candidates": [
            {"content": {"role": "model", "parts": list(parts)}, "finishReason": finish}
        ],
        "usageMetadata": {
            "promptTokenCount": 1000,
            "candidatesTokenCount": 200,
            "thoughtsTokenCount": 50,
        },
        "modelVersion": MODEL,
    }


def test_vertex_needs_a_project_and_keys_is_the_default():
    with pytest.raises(ValidationError):
        VertexConfig("")
    assert vertex_config("keys", "", "global") is None
    assert managed_providers("keys") == frozenset() == refused_providers("keys")
    assert managed_providers("vertex") == {"gemini"}
    assert refused_providers("vertex") == {"gemini", "anthropic"}


def test_urls_global_and_regional():
    g = GeminiEndpoint(vertex=vertex()).request(MODEL, {})
    assert g.url == (
        "https://aiplatform.googleapis.com/v1/projects/my-project/locations/global"
        f"/publishers/google/models/{MODEL}:generateContent"
    )
    r = GeminiEndpoint(vertex=vertex("europe-west4")).request(MODEL, {}, method="countTokens")
    assert r.url == (
        "https://europe-west4-aiplatform.googleapis.com/v1/projects/my-project/locations/"
        f"europe-west4/publishers/google/models/{MODEL}:countTokens"
    )


async def test_vertex_sends_bearer_and_no_key_header():
    transport = Recorder()
    ep = GeminiEndpoint(vertex=vertex())
    built = ep.request(MODEL, {"contents": []})
    assert set(built.headers) == {"content-type"}  # the token is added right before sending
    await ep.bind(transport)(built)
    sent = transport.requests[0]
    assert sent.headers["Authorization"] == f"Bearer {SECRET}"
    assert "x-goog-api-key" not in sent.headers and "x-api-key" not in sent.headers
    assert SECRET not in json.dumps(sent.redacted())


def test_keys_mode_is_unchanged():
    req = GeminiEndpoint("AIza-key").request("gemini-2.5-flash", {"a": 1})
    assert req.url == (
        "https://generativelanguage.googleapis.com/v1beta/models/gemini-2.5-flash:generateContent"
    )
    assert req.headers["x-goog-api-key"] == "AIza-key" and "Authorization" not in req.headers


def test_prices_by_date_and_unknown_models_cost_the_most():
    """Regional prices (the gateway calls Vertex at `eu`): 10 % over the global table."""
    intro = gemini_models.price_for("gemini-3.8-flash", date(2026, 12, 31))
    later = gemini_models.price_for("gemini-3.8-flash", date(2027, 1, 1))
    assert (intro.input, intro.output, intro.cached) == (
        Decimal("0.825"),
        Decimal("4.125"),
        Decimal("0.04125"),
    )
    assert (later.input, later.output) == (Decimal("1.65"), Decimal("8.25"))
    assert gemini_models.price_for("gemini-4-neon").output == Decimal("16.50")
    dearest = gemini_models.price_for("gemini-9-unknown")
    assert dearest == gemini_models.price_for("gemini-4-argon")
    assert gemini_models.tokens_cost("gemini-4-neon", 1_000_000, 1_000_000) == Decimal("19.80")


def test_argon_is_estimated_at_the_regional_rate_google_bills_not_below():
    """The gateway's Vertex calls go to the `eu` multi-region, billed 10 % above the global SKU:
    Argon is USD 4.40 / 22.00 per 1M input / output tokens there. An estimate at the global 4 / 20
    came out below the bill, and the cap and the Cloud credits are charged on the estimate."""
    p = gemini_models.price_for("gemini-4-argon")
    assert (p.input, p.output, p.cached) == (Decimal("4.40"), Decimal("22.00"), Decimal("0.22"))
    # an assistant turn of two rounds: about 10k input and 840 output tokens
    cost = gemini_models.tokens_cost("gemini-4-argon", 10_414, 838)
    assert cost >= Decimal("0.0642")


def test_the_gateway_choice_is_openai_format_with_prefixed_models():
    gw = LiteLLMGateway("http://gw:4000/", "sk-gateway", "vertex_ai/")
    choice = litellm_choice(gw, "gemini-4-neon")
    assert choice.label == "vertex_ai/gemini-4-neon" and choice.price_id == "gemini-4-neon"
    assert choice.provider == "gemini" and choice.gateway is True
    assert str(choice.model.client.base_url) == "http://gw:4000/v1/"  # type: ignore[attr-defined]
    assert choice.model.client.max_retries == 0  # type: ignore[attr-defined]  # a retry is a second charge
    assert "sk-gateway" not in repr(choice) and "sk-gateway" not in repr(choice.model)
    # `gemini_choice` follows the instance: gateway, else Vertex direct
    assert gemini_choice(VertexConfig("p", "eu", gateway=gw), "gemini-4-neon").gateway is True
    direct = gemini_choice(vertex(), "gemini-4-neon")
    assert direct.gateway is False and direct.label == "gemini-4-neon"


async def test_gear_search_and_image_over_vertex():
    ep = GeminiEndpoint(vertex=vertex())
    answer = '{"fields": {}}'
    body = {
        **reply_body({"text": answer}),
        "usageMetadata": {"promptTokenCount": 1_000_000, "candidatesTokenCount": 0},
    }
    transport = Recorder(body)
    r = default_researcher("gemini", None, transport, vertex=vertex(), gemini_model="gemini-4-neon")
    assert isinstance(r, GeminiSpecsResearcher) and r.model == "gemini-4-neon"
    result = await r.research("Testcopter X1", None, "specs")
    sent = transport.requests[0]
    assert sent.json_body["tools"] == [{"google_search": {}}]
    assert sent.headers["Authorization"] == f"Bearer {SECRET}"
    assert result.actual_cost == Decimal(
        "3.3000"
    )  # 1M input tokens at the regional neon list price, no grounding metadata
    assert default_researcher("gemini", None, transport, vertex=vertex()).model == MODEL
    img_transport = Recorder({})
    img = GeminiImage("", img_transport, model=gemini_models.VERTEX_IMAGE_MODEL, endpoint=ep)
    req = img.build_request({"prompt": "quay"})
    assert req.url.endswith(
        f"/publishers/google/models/{gemini_models.VERTEX_IMAGE_MODEL}:generateContent"
    )
    assert "x-goog-api-key" not in req.headers


async def test_grounding_redirects_become_the_real_page_without_the_token():
    redirect = "https://vertexaisearch.cloud.google.com/grounding-api-redirect/AbC-123_x=="
    real = "https://www.dji.com/mini-3-pro/specs"
    sheet = json.dumps(
        {"brand": "DJI", "fields": {"weight_g": {"value": 249, "source_url": redirect}}}
    )
    answer = {
        "candidates": [
            {
                "content": {"parts": [{"text": sheet}]},
                "groundingMetadata": {
                    "webSearchQueries": ["mini 3 pro specs"],
                    "groundingChunks": [{"web": {"uri": redirect, "title": "dji.com"}}],
                },
            }
        ],
        "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 10},
    }

    class Net:
        def __init__(self):
            self.requests = []

        async def __call__(self, request: HttpRequest) -> HttpResponse:
            self.requests.append(request)
            if request.url == redirect:
                return HttpResponse(status=302, body=b"", headers={"Location": real})
            return HttpResponse.of_json(answer)

    net = Net()
    r = GeminiSpecsResearcher(
        "", net, model="gemini-4-argon", endpoint=GeminiEndpoint(vertex=vertex())
    )
    result = await r.research("DJI Mini 3 Pro", "drone", "specs")
    assert redirect not in result.fields_json and real in result.fields_json
    assert result.sources == [{"url": real, "title": "dji.com"}]
    followed = [q for q in net.requests if q.url == redirect]
    assert len(followed) == 1 and "Authorization" not in followed[0].headers


def test_a_vertex_image_is_estimated_at_its_measured_price_not_below():
    """The estimate (what the cap and the Cloud credits are charged on) must not come out below
    the bill: gemini-3.1-flash-image about USD 0.074 per image, Nano Banana 3 at most ~0.051 seen
    (its reasoning tokens vary), so 0.06."""
    from decimal import Decimal

    from lightwake_domain.ai.gemini_models import IMAGE_PRICES, VERTEX_IMAGE_MODEL, image_price
    from lightwake_domain.ai.generators import GeminiImage

    assert VERTEX_IMAGE_MODEL == "gemini-nano-banana-3"
    image = GeminiImage("", None, model=VERTEX_IMAGE_MODEL)  # type: ignore[arg-type]
    assert image.estimate({"n": 2}).cost == Decimal("0.120")
    older = GeminiImage("", None, model="gemini-3.1-flash-image")  # type: ignore[arg-type]
    assert older.estimate({"n": 2}).cost == Decimal("0.150")
    # an unknown model costs as the dearest row, so an estimate never comes out low
    assert image_price("gemini-9-unknown-image") == max(IMAGE_PRICES.values()) == Decimal("0.075")


def test_a_reasoning_models_draft_image_is_skipped():
    """A thinking image model may send draft images flagged `thought` before the answer."""
    import base64
    import json

    from lightwake_domain.ai.generators import GeminiImage

    def part(data: bytes, **extra) -> dict:
        return {
            "inlineData": {"mimeType": "image/png", "data": base64.b64encode(data).decode()}
        } | extra

    body = {
        "candidates": [
            {
                "content": {
                    "parts": [
                        {"text": "planning", "thought": True},
                        part(b"draft", thought=True),
                        part(b"final"),
                    ]
                }
            }
        ]
    }
    image = GeminiImage("", None, model="gemini-nano-banana-3")  # type: ignore[arg-type]
    assert image.parse(json.dumps(body).encode(), 200).content == b"final"


def test_a_direct_regional_vertex_still_sends_images_to_global():
    """Nano Banana 3 exists only on `global`: a regional VERTEX_LOCATION must not 404 frames."""
    from lightwake_domain.ai.endpoints import VertexConfig
    from lightwake_domain.ai.factory import default_generator_factory

    regional = VertexConfig("demo-project", "europe-west4")
    image = default_generator_factory("gemini", "image", None, Recorder({}), vertex=regional)
    url = image.build_request({"prompt": "quay"}).url
    assert url.startswith(
        "https://aiplatform.googleapis.com/v1/projects/demo-project/locations/global/"
    )
