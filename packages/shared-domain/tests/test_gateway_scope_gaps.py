# SPDX-License-Identifier: AGPL-3.0-or-later
"""The calls that ran outside a gateway scope (aerset#608, wave 1): the canvas assistant and the
gear spec research now use the workspace's own key, and the research settles the gateway's cost.
`revoke_gateway_keys` is best effort. Fakes only: no network."""

from decimal import Decimal
import uuid

import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker

from lightwake_domain import exchange
from lightwake_domain.ai.assistant import AssistantInput, FakeAssistant, ask_canvas
from lightwake_domain.ai.gateway_scope import COST_HEADER, GatewayCall, current_call
from lightwake_domain.ai.specs_researchers import FakeSpecsResearcher, ResearchResult
from lightwake_domain.byok import BYOK_TERMS_VERSION
from lightwake_domain.extensions import get_extensions, reset_extensions
from lightwake_domain.persistence.models import Generation
from lightwake_domain.schemas import GearEnrichIn
from lightwake_domain.services import entitlements, provider_keys
from lightwake_domain.services import gear_models as svc
from lightwake_domain.testing_entitlements import RecordingMetering

WS_KEY = "sk-workspace"


@pytest.fixture(autouse=True)
def _fresh_registry():
    reset_extensions()
    yield
    reset_extensions()


class KeyedMetering(RecordingMetering):
    def __init__(self) -> None:
        super().__init__()
        self.settled: list[tuple] = []
        self.revoked: list[uuid.UUID] = []
        self.revoke_answers: dict[uuid.UUID, bool | Exception] = {}

    async def gateway_key(self, workspace_id):
        return WS_KEY

    async def settle(self, workspace_id, reference, actual_cost, cost_unit, request_id) -> None:
        self.settled.append((workspace_id, reference, actual_cost, cost_unit, request_id))

    async def revoke_gateway_key(self, workspace_id) -> bool:
        self.revoked.append(workspace_id)
        answer = self.revoke_answers.get(workspace_id, True)
        if isinstance(answer, Exception):
            raise answer
        return answer


# -- canvas assistant -------------------------------------------------------------------------


class KeySpy(FakeAssistant):
    def __init__(self) -> None:
        self.seen: list[GatewayCall | None] = []

    async def propose(self, data: AssistantInput):
        self.seen.append(current_call())
        return await super().propose(data)


async def test_the_canvas_assistant_runs_under_the_workspace_key(scope, owner, example_v0):
    get_extensions().metering = KeyedMetering()
    spy = KeySpy()
    async with scope(owner) as s:
        p = await exchange.import_v0(s, owner, example_v0)
        await ask_canvas(s, owner, p.slug, "add 1 shot to part 1", None, spy)
    (call,) = spy.seen
    assert call is not None and call.key == WS_KEY
    assert call.workspace_id == owner.workspace_id and call.user == str(owner.user_id)
    assert current_call() is None  # the scope does not leak


async def test_the_canvas_assistant_keeps_the_instance_key_in_community(scope, owner, example_v0):
    spy = KeySpy()
    async with scope(owner) as s:
        p = await exchange.import_v0(s, owner, example_v0)
        await ask_canvas(s, owner, p.slug, "add 1 shot to part 1", None, spy)
    assert spy.seen[0] is not None and spy.seen[0].key is None


# -- gear spec research -----------------------------------------------------------------------


class PricedResearcher(FakeSpecsResearcher):
    """Answers as if the gateway answered: it tallies a response on the current call."""

    def __init__(self, sheet, *, header: str | None, **kw) -> None:
        super().__init__(sheet, **kw)
        self.header, self.keys = header, []

    async def research(self, query, category, mode) -> ResearchResult:
        call = current_call()
        assert call is not None
        self.keys.append(call.key)
        headers = {"x-litellm-call-id": "call-9"}
        if self.header is not None:
            headers[COST_HEADER] = self.header
        call.record(headers)
        return await super().research(query, category, mode)


SHEET = {
    "brand": "DJI",
    "model": "Testcopter X1",
    "category": "drone",
    "fields": {
        "sensor": {
            "value": "1/1.3-inch",
            "source_url": "https://www.dji.com/x",
            "confidence": "high",
        }
    },
}


async def _enrich(scope, owner, engines, researcher):
    sessions = async_sessionmaker(engines[1], expire_on_commit=False)
    factory = lambda provider, key: researcher  # noqa: E731
    async with scope(owner) as s:
        await provider_keys.set_key(
            s,
            owner,
            "anthropic",
            "sk-test-key-0123456789",
            secrets_key="k",
            accepted_terms_version=BYOK_TERMS_VERSION,
        )
    async with scope(owner) as s:
        out = await svc.request_enrichment(
            s,
            owner,
            GearEnrichIn(query="Testcopter X1", category="drone", force=True),
            make_researcher=factory,
            network_enabled=True,
        )
    gen_id = out["generation"].id
    async with scope(owner) as s:
        await svc.approve_enrichment(s, owner, gen_id, managed=())
    async with scope(owner) as s:
        await svc.run_enrichment(
            s, sessions, owner, gen_id, factory, secrets_key="k", network_enabled=True
        )
    async with scope(owner) as s:
        return {"generation": await s.get(Generation, gen_id)}


async def test_the_research_settles_the_gateway_cost_and_call_id(scope, owner, engines):
    meter = get_extensions().metering = KeyedMetering()
    r = PricedResearcher(SHEET, header="0.0123", cost=Decimal("0.0900"))
    status = await _enrich(scope, owner, engines, r)
    assert r.keys == [WS_KEY]
    gen = status["generation"]
    assert gen.status == "completed" and gen.actual_cost == Decimal("0.0123")
    assert gen.external_ids["litellm_call_id"] == "call-9"
    assert [(w, c, rid) for w, _, c, _, rid in meter.settled] == [
        (owner.workspace_id, Decimal("0.0123"), "call-9")
    ]


async def test_an_unpriced_research_keeps_the_estimate(scope, owner, engines):
    meter = get_extensions().metering = KeyedMetering()
    r = PricedResearcher(SHEET, header=None, cost=Decimal("0.0900"))
    status = await _enrich(scope, owner, engines, r)
    gen = status["generation"]
    assert gen.actual_cost == Decimal("0.0900") and "litellm_call_id" not in (
        gen.external_ids or {}
    )
    assert [c for _, _, c, _, rid in meter.settled] == [Decimal("0.0900")] and meter.settled[0][
        4
    ] is None


# -- revoking keys of deleted workspaces ------------------------------------------------------


async def test_revoke_calls_each_workspace_and_survives_failures():
    a, b, c = (uuid.uuid4() for _ in range(3))
    meter = get_extensions().metering = KeyedMetering()
    meter.revoke_answers = {a: RuntimeError("down"), b: False}
    await entitlements.revoke_gateway_keys([a, b, c])
    assert meter.revoked == [a, b, c]


async def test_revoke_without_the_companion_is_a_no_op():
    await entitlements.revoke_gateway_keys([uuid.uuid4()])
