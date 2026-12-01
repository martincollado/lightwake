# SPDX-License-Identifier: AGPL-3.0-or-later
"""Assistant turns reach `UsageMetering` (issue #51): once per turn, with the tokens of every round,
the same cost the spend panel sums, and without ever losing the answer to a metering problem."""

import asyncio
from decimal import Decimal

from pydantic_ai.messages import TextPart
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from lightwake_domain import exchange
from lightwake_domain.assistant import service
from lightwake_domain.assistant.model import ModelReply
from lightwake_domain.assistant.service import Runtime
from lightwake_domain.extensions import get_extensions, reset_extensions
from lightwake_domain.extensions.protocols import Charge
from lightwake_domain.integrations import Origin
from lightwake_domain.persistence.models import AssistantMessage, Generation
from lightwake_domain.services import spend
from lightwake_domain.testing_entitlements import RecordingMetering

from .test_assistant_chat import Brain, agent_specialist, answer, call
from .test_assistant_service import Scripted, model_for, set_settings

PRICE = [10, 20]  # per million tokens; a test number, not a price of the product
MANAGED = Runtime(network_enabled=True, managed_providers=frozenset({"gemini"}))


@pytest.fixture(autouse=True)
def _fresh_registry():
    reset_extensions()
    yield
    reset_extensions()


@pytest.fixture
def factory(engines):
    return async_sessionmaker(engines[1], expire_on_commit=False)


@pytest.fixture
async def project(scope, owner, example_v0):
    async with scope(owner) as s:
        return (await exchange.import_v0(s, owner, example_v0)).slug


async def turn(factory, owner, project, brain, *, runtime=MANAGED, text="dime"):
    events = []
    async for ev in service.send_message(
        factory,
        owner,
        project,
        "director",
        text,
        runtime=runtime,
        model_for=model_for(agent_specialist(brain)),
    ):
        events.append(ev)
    return events


async def generations_of(scope, owner):
    async with scope(owner) as s:
        return list((await s.execute(select(Generation))).scalars())


async def test_a_tool_loop_turn_is_metered_once_with_every_round(scope, factory, owner, project):
    await set_settings(scope, owner, assistant_price_per_mtok=PRICE)
    meter = get_extensions().metering = RecordingMetering()
    brain = Brain(
        [
            answer(call("list_shots", limit=1), tokens=(1000, 100)),
            answer(TextPart("Vale."), tokens=(2000, 200)),
        ]
    )
    events = await turn(factory, owner, project, brain)
    assert events[-1]["event"] == "final"
    (gen,) = await generations_of(scope, owner)
    (usage,) = meter.charges
    assert usage.reference == f"generation:{gen.id}"  # the row of the spend panel
    assert (usage.input_tokens, usage.output_tokens) == (3000, 300)  # both rounds
    assert usage.estimated_cost == gen.actual_cost == Decimal("0.0360")  # 3000*10 + 300*20, per M
    assert usage.cost_unit == "USD" and usage.kind == "assistant" and usage.settled is True
    assert usage.workspace_id == owner.workspace_id and usage.origin is Origin.INSTANCE
    assert usage.provider == "gemini" and usage.model == "fm-1"
    assert usage.actor == f"{owner.via}:{owner.user_id}" == gen.approved_by
    async with scope(owner) as s:
        # what the metering was told is exactly what the panel counts: no second record of it
        summary = await spend.summary(s, owner)
    assert summary["committed"] == pytest.approx(float(usage.estimated_cost))
    assert [p["count"] for p in summary["by_provider"]] == [1]


async def test_every_turn_and_retry_is_its_own_reference(scope, factory, owner, project):
    await set_settings(scope, owner, assistant_price_per_mtok=PRICE)
    meter = get_extensions().metering = RecordingMetering()
    brain = Brain([], repeat=answer(TextPart("Vale."), tokens=(100, 10)))
    await turn(factory, owner, project, brain, text="uno")
    await turn(factory, owner, project, brain, text="dos")
    gens = await generations_of(scope, owner)
    refs = [c.reference for c in meter.charges]
    assert len(refs) == len(set(refs)) == 2
    assert {f"generation:{g.id}" for g in gens} == set(refs)
    # a repeated report of the same reference (a retried persist) is charged once by the metering
    again = await get_extensions().metering.charge(meter.charges[0])
    assert again == Charge(True, 0) and len(meter.active) == 2


async def test_an_own_key_is_reported_as_the_workspaces(scope, factory, owner, project):
    await set_settings(scope, owner, assistant_price_per_mtok=PRICE)
    meter = get_extensions().metering = RecordingMetering()
    brain = Brain([], repeat=answer(TextPart("Vale."), tokens=(100, 10)))
    await turn(factory, owner, project, brain, runtime=Runtime(network_enabled=True))
    assert [c.origin for c in meter.charges] == [Origin.WORKSPACE]


async def test_an_unpriced_turn_is_not_reported(scope, factory, owner, project):
    """No price means no cost and no `Generation`: nothing for the metering to charge."""
    meter = get_extensions().metering = RecordingMetering()
    reply = ModelReply(text="Vale.", model="m", input_tokens=100, output_tokens=10)
    async for _ in service.send_message(
        factory,
        owner,
        project,
        "director",
        "hola",
        runtime=MANAGED,
        model_for=model_for(Scripted(reply)),
    ):
        pass
    assert meter.charges == [] and await generations_of(scope, owner) == []


async def test_a_stopped_turn_meters_the_rounds_that_finished(scope, factory, owner, project):
    await set_settings(scope, owner, assistant_price_per_mtok=PRICE)
    meter = get_extensions().metering = RecordingMetering()
    waiting = asyncio.Event()

    async def brain(messages_, info):
        if len(messages_) == 1:
            return answer(call("list_shots", limit=1), tokens=(100, 50))
        waiting.set()
        await asyncio.sleep(30)

    events: list[dict] = []

    async def consume():
        async for ev in service.send_message(
            factory,
            owner,
            project,
            "director",
            "dime",
            runtime=MANAGED,
            model_for=model_for(agent_specialist(brain)),
        ):
            events.append(ev)

    task = asyncio.create_task(consume())
    await asyncio.wait_for(waiting.wait(), 10)
    assert await service.cancel_turn(owner, events[0]["turn_id"]) is True
    await asyncio.wait_for(task, 10)
    assert events[-1]["event"] == "stopped"
    (usage,) = meter.charges
    assert (usage.input_tokens, usage.output_tokens) == (100, 50)


async def test_a_failure_after_paid_rounds_is_metered(scope, factory, owner, project):
    from lightwake_domain.ai.transport import ProviderError

    class Dies:
        name = "gemini"
        paid = False

        async def reply(self, request):
            request.tally.add(1000, 100)
            raise ProviderError("later round failed")

    await set_settings(scope, owner, assistant_price_per_mtok=PRICE)
    meter = get_extensions().metering = RecordingMetering()
    events = []
    async for ev in service.send_message(
        factory, owner, project, "director", "dime", runtime=MANAGED, model_for=model_for(Dies())
    ):
        events.append(ev)
    assert events[-1]["event"] == "error"
    (usage,) = meter.charges
    assert (usage.input_tokens, usage.output_tokens) == (1000, 100)


class Exploding:
    async def charge(self, usage):
        raise RuntimeError("billing store is down")

    async def refund(self, workspace_id, reference):
        return None


@pytest.mark.parametrize("metering", ["refuses", "explodes"])
async def test_a_refusing_or_broken_metering_never_loses_the_answer(
    scope, factory, owner, project, metering
):
    await set_settings(scope, owner, assistant_price_per_mtok=PRICE)
    get_extensions().metering = (
        RecordingMetering(refuse="credits_insufficient") if metering == "refuses" else Exploding()
    )
    brain = Brain([], repeat=answer(TextPart("Vale."), tokens=(100, 10)))
    events = await turn(factory, owner, project, brain)
    assert events[-1]["event"] == "final" and events[-1]["message"]["content"] == "Vale."
    assert len(await generations_of(scope, owner)) == 1  # still in the month's spend
    async with scope(owner) as s:
        assert (
            await s.execute(select(AssistantMessage).where(AssistantMessage.role == "assistant"))
        ).scalar_one().status == "ok"
