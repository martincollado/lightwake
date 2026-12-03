# SPDX-License-Identifier: AGPL-3.0-or-later
"""A gateway key per workspace and the gateway's own cost (wave 1 of the LiteLLM move).

The edition answers the key (`UsageMetering.gateway_key`, optional) and is told the real cost
(`UsageMetering.settle`, optional); without them the base uses the instance key and settles
nothing, as Community. No network: fake transports and an httpx2 mock transport."""

from dataclasses import replace
from decimal import Decimal
import json
import uuid

import httpx2
import pytest

from lightwake_domain.ai import agents
from lightwake_domain.ai.endpoints import GeminiEndpoint, LiteLLMGateway, VertexConfig
from lightwake_domain.ai.gateway_scope import (
    GatewayCall,
    current_call,
    gateway_cost,
    use_gateway,
)
from lightwake_domain.ai.generators import FakeGenerator, GeminiImage, GenerationResult
from lightwake_domain.ai.transport import HttpRequest, HttpResponse
from lightwake_domain.extensions import get_extensions, reset_extensions
from lightwake_domain.services import entitlements
from lightwake_domain.services import generations as g
from lightwake_domain.testing_entitlements import RecordingMetering

INSTANCE_KEY = "sk-instance"
WS_KEY = "sk-workspace"
BASE = "http://litellm:4000"
WS = uuid.UUID("00000000-0000-0000-0000-0000000000aa")
PNG_B64 = "iVBORw0KGgo="


@pytest.fixture(autouse=True)
def _fresh_registry():
    reset_extensions()
    yield
    reset_extensions()


class KeyedMetering(RecordingMetering):
    """A metering with both optional companions."""

    def __init__(self, key: str | None = WS_KEY, fail_key: bool = False) -> None:
        super().__init__()
        self.key, self.fail_key = key, fail_key
        self.asked: list[uuid.UUID] = []
        self.settled: list[tuple[uuid.UUID, str, Decimal, str, str | None]] = []

    async def gateway_key(self, workspace_id: uuid.UUID) -> str | None:
        self.asked.append(workspace_id)
        if self.fail_key:
            raise RuntimeError("issuer is down")
        return self.key

    async def settle(self, workspace_id, reference, actual_cost, cost_unit, request_id) -> None:
        self.settled.append((workspace_id, reference, actual_cost, cost_unit, request_id))


def gateway() -> VertexConfig:
    return VertexConfig("p", "eu", gateway=LiteLLMGateway(BASE, INSTANCE_KEY))


class Recorder:
    def __init__(self, headers: dict[str, str] | None = None, body: dict | None = None) -> None:
        self.headers, self.body, self.requests = headers or {}, body or {}, []

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        self.requests.append(request)
        return HttpResponse(200, json.dumps(self.body).encode(), dict(self.headers))


# -- the cost header -----------------------------------------------------------------------


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("0.07392275", Decimal("0.07392275")),
        ("6.4900000000000005e-06", Decimal("6.4900000000000005e-06")),
        ("0.0", Decimal(0)),  # a cache hit
        ("nan", None),
        ("-1", None),
        ("abc", None),
    ],
)
def test_the_cost_header_is_read_strictly(raw, expected):
    assert gateway_cost({"X-LiteLLM-Response-Cost": raw}) == expected


def test_no_header_is_no_cost():
    assert gateway_cost({"content-type": "application/json"}) is None


def test_a_call_is_priced_only_when_every_response_carried_a_cost():
    call = GatewayCall(WS)
    assert call.total() is None  # nothing answered yet
    call.record({"x-litellm-response-cost": "0.01", "x-litellm-call-id": "a"})
    call.record({"x-litellm-response-cost": "0.02"})
    assert call.total() == Decimal("0.03") and call.call_ids == ["a"]
    call.record({})  # e.g. a streamed response: its cost is not in the headers
    assert call.total() is None


def test_a_streamed_response_is_never_priced_even_with_a_header():
    call = GatewayCall(WS)
    call.record(
        {"content-type": "text/event-stream; charset=utf-8", "x-litellm-response-cost": "0.0"}
    )
    assert call.total() is None and call.responses == 1 and call.priced == 0


def test_an_assistant_turn_is_charged_the_gateway_total_when_complete():
    from lightwake_domain.assistant.model import ModelReply
    from lightwake_domain.assistant.service import _cost

    price = (Decimal(100), Decimal(400))  # USD per million tokens: the table would say 0.0005
    reply = ModelReply(text="ok", input_tokens=1, output_tokens=1)
    assert _cost(price, reply) == Decimal("0.0005")
    call = GatewayCall(WS)
    call.record({"x-litellm-response-cost": "0.00012"})
    call.record({"x-litellm-response-cost": "0.00003"})
    assert _cost(price, reply, call) == Decimal("0.0002")  # the gateway's 0.00015, 4 decimals
    call.record({})  # one unpriced round: back to the table
    assert _cost(price, reply, call) == Decimal("0.0005")


def test_a_brief_is_charged_the_gateway_total_when_complete():
    from lightwake_domain.assistant.brief import Tally, _cost

    price = (Decimal(100), Decimal(400))
    call = GatewayCall(WS)
    call.record({"x-litellm-response-cost": "0.0031"})
    assert _cost(price, Tally(input_tokens=1, output_tokens=1, gateway=call)) == Decimal("0.0031")
    assert _cost(price, Tally(input_tokens=1, output_tokens=1)) == Decimal("0.0005")


def test_the_metadata_never_names_workspace_id():
    """LiteLLM refuses a body field called `workspace_id` (a client-side credential to it)."""
    assert GatewayCall(WS).metadata() == {"lw_workspace": str(WS)}


def test_the_key_is_not_in_the_repr():
    assert WS_KEY not in repr(GatewayCall(WS, key=WS_KEY))


# -- the native routes (VertexConfig.bind) --------------------------------------------------


async def test_without_a_scope_the_instance_key_is_used():
    recorder = Recorder()
    endpoint = GeminiEndpoint(vertex=gateway())
    await endpoint.bind(recorder)(endpoint.request("gemini-x", {}))
    sent = recorder.requests[0].headers
    assert sent["x-litellm-api-key"] == f"Bearer {INSTANCE_KEY}"
    assert "x-litellm-end-user-id" not in sent


async def test_inside_a_scope_the_workspace_key_and_user_go_and_the_cost_is_tallied():
    recorder = Recorder({"x-litellm-response-cost": "0.07", "x-litellm-call-id": "call-1"})
    endpoint = GeminiEndpoint(vertex=gateway())
    call = GatewayCall(WS, key=WS_KEY, user="person-1")
    with use_gateway(call):
        await endpoint.bind(recorder)(endpoint.request("gemini-x", {}))
    sent = recorder.requests[0].headers
    assert sent["x-litellm-api-key"] == f"Bearer {WS_KEY}"
    assert sent["x-litellm-end-user-id"] == "person-1"
    assert sent["x-litellm-tags"] == "lightwake"
    assert call.total() == Decimal("0.07") and call.call_ids == ["call-1"]
    assert current_call() is None  # the scope does not leak


async def test_a_scope_without_a_key_keeps_the_instance_key():
    recorder = Recorder()
    endpoint = GeminiEndpoint(vertex=gateway())
    with use_gateway(GatewayCall(WS)):
        await endpoint.bind(recorder)(endpoint.request("gemini-x", {}))
    assert recorder.requests[0].headers["x-litellm-api-key"] == f"Bearer {INSTANCE_KEY}"


async def test_an_image_through_the_gateway_costs_what_the_gateway_says():
    body = {
        "candidates": [
            {"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": PNG_B64}}]}}
        ]
    }
    recorder = Recorder({"x-litellm-response-cost": "0.0739", "x-litellm-call-id": "c-9"}, body)
    image = GeminiImage(
        "", recorder, model="gemini-3.1-flash-image", endpoint=GeminiEndpoint(vertex=gateway())
    )
    result = await image.generate({"prompt": "a grey square"})
    assert result.actual_cost == Decimal("0.0739")
    assert result.external_ids["litellm_call_id"] == "c-9"


async def test_an_image_without_the_header_keeps_its_own_figure():
    body = {
        "candidates": [
            {"content": {"parts": [{"inlineData": {"mimeType": "image/png", "data": PNG_B64}}]}}
        ]
    }
    image = GeminiImage(
        "",
        Recorder(body=body),
        model="gemini-3.1-flash-image",
        endpoint=GeminiEndpoint(vertex=gateway()),
    )
    plain = await image.generate({"prompt": "a grey square"})
    assert "litellm_call_id" not in plain.external_ids


# -- the OpenAI route (the assistant) -------------------------------------------------------


async def test_the_openai_client_swaps_the_key_and_tallies_the_cost():
    seen: list[str] = []

    def answer(request: httpx2.Request) -> httpx2.Response:
        seen.append(request.headers["authorization"])
        return httpx2.Response(200, json={}, headers={"x-litellm-response-cost": "0.002"})

    client = agents.gateway_http_client()
    client._transport = httpx2.MockTransport(
        answer
    )  # the hooks are the client's, not the transport's
    call = GatewayCall(WS, key=WS_KEY)
    async with client:
        await client.get(f"{BASE}/v1/models", headers={"Authorization": f"Bearer {INSTANCE_KEY}"})
        with use_gateway(call):
            await client.get(
                f"{BASE}/v1/models", headers={"Authorization": f"Bearer {INSTANCE_KEY}"}
            )
    assert seen == [f"Bearer {INSTANCE_KEY}", f"Bearer {WS_KEY}"]
    assert call.total() == Decimal("0.002")


def test_the_assistant_metadata_carries_the_workspace_inside_a_scope():
    choice = agents.ModelChoice(
        model=None, provider="gemini", label="m", price_id="m", gateway=True
    )  # ty: ignore[invalid-argument-type]
    meta = agents.RunMeta("proj", "director", "person")
    with use_gateway(GatewayCall(WS)):
        settings = choice.settings(meta, whole=False, force_tool=False)
    metadata = settings["extra_body"]["metadata"]  # ty: ignore[invalid-key]
    assert metadata["lw_workspace"] == str(WS) and "workspace_id" not in metadata


# -- the edition's companions ---------------------------------------------------------------


async def test_community_has_no_workspace_key():
    call = await entitlements.gateway_call(WS, "person")
    assert call.key is None and call.user == "person"


async def test_the_editions_key_is_used():
    meter = get_extensions().metering = KeyedMetering()
    call = await entitlements.gateway_call(WS)
    assert call.key == WS_KEY and meter.asked == [WS]


async def test_a_failing_key_falls_back_to_the_instance_key():
    get_extensions().metering = KeyedMetering(fail_key=True)
    assert (await entitlements.gateway_call(WS)).key is None


async def test_settling_without_the_companion_is_a_no_op():
    await entitlements.settle_generation(
        workspace_id=WS,
        generation_id=uuid.uuid4(),
        actual_cost=Decimal(1),
        cost_unit="USD",
        request_id=None,
    )


async def test_a_failing_settle_is_swallowed():
    class Broken(KeyedMetering):
        async def settle(self, *args) -> None:
            raise RuntimeError("store down")

    get_extensions().metering = Broken()
    await entitlements.settle_generation(
        workspace_id=WS,
        generation_id=uuid.uuid4(),
        actual_cost=Decimal(1),
        cost_unit="USD",
        request_id=None,
    )


# -- a generation run, end to end in the database --------------------------------------------


class GatewayFake(FakeGenerator):
    """Answers as if the gateway priced it, and remembers which key the call ran under."""

    def __init__(self, cost: Decimal, **kw) -> None:
        super().__init__(provider="gemini", **kw)
        self.cost, self.keys = cost, []

    async def generate(self, params):
        call = current_call()
        self.keys.append(call.key if call else None)
        result: GenerationResult = await super().generate(params)
        return replace(
            result,
            actual_cost=self.cost,
            external_ids={**result.external_ids, "litellm_call_id": "c-1"},
        )


async def test_a_run_uses_the_workspace_key_and_settles_the_real_cost(scope, owner):
    meter = get_extensions().metering = KeyedMetering()
    gen_fake = GatewayFake(Decimal("0.0739"))
    async with scope(owner) as s:
        gen = await g.budget(s, owner, "image", {}, {"prompt": "x"}, gen_fake)
        await g.approve(s, owner, gen.id, managed={"gemini"})
        done, _ = await g.run(s, owner, gen.id, gen_fake)
    assert done.status == "completed" and done.actual_cost == Decimal("0.0739")
    assert gen_fake.keys == [WS_KEY]
    assert meter.settled == [
        (owner.workspace_id, f"generation:{gen.id}", Decimal("0.0739"), "USD", "c-1")
    ]


async def test_a_failed_run_is_refunded_not_settled(scope, owner):
    meter = get_extensions().metering = KeyedMetering()
    bad = FakeGenerator(provider="gemini", fail=True)
    async with scope(owner) as s:
        gen = await g.budget(s, owner, "image", {}, {"prompt": "x"}, bad)
        await g.approve(s, owner, gen.id, managed={"gemini"})
        await g.run(s, owner, gen.id, bad)
    assert meter.settled == [] and meter.refunds == [f"generation:{gen.id}"]
