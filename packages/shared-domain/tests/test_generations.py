# SPDX-License-Identifier: AGPL-3.0-or-later
import asyncio
import base64
from datetime import UTC, datetime
from decimal import Decimal

import pytest
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lightwake_domain.ai.generators import (
    ElevenLabs,
    FakeGenerator,
    GeminiImage,
    GenerationResult,
)
from lightwake_domain.ai.transport import HttpResponse, no_network
from lightwake_domain.auth import Actor
from lightwake_domain.db import bind_workspace
from lightwake_domain.enums import Role
from lightwake_domain.errors import BudgetError, ConflictError, ForbiddenError, ValidationError
from lightwake_domain.persistence.models import Workspace
from lightwake_domain.services import generations as g
from lightwake_domain.storage import LocalStorage


async def set_cap(s, owner, cap):
    ws = await s.get(Workspace, owner.workspace_id)
    ws.settings = {"monthly_cap_usd": cap}
    await s.flush()


async def test_budget_does_not_run_and_run_needs_approval(scope, owner):
    gen_fake = FakeGenerator()
    async with scope(owner) as s:
        gen = await g.budget(s, owner, "image", {"shot": "1.1"}, {"prompt": "a quay"}, gen_fake)
        assert gen.status == "budgeted" and gen.estimated_cost == Decimal("0.05")
        with pytest.raises(BudgetError):
            await g.run(s, owner, gen.id, gen_fake)
        assert gen_fake.calls == 0
        await g.approve(s, owner, gen.id, managed=())
        with pytest.raises(ConflictError):
            await g.approve(s, owner, gen.id, managed=())
        done, result = await g.run(s, owner, gen.id, gen_fake)
        assert done.status == "completed" and done.actual_cost == Decimal("0.05")
        assert result.mime == "image/png" and gen_fake.calls == 1
        with pytest.raises(BudgetError):
            await g.run(s, owner, gen.id, gen_fake)


async def test_failure_is_recorded_not_raised(scope, owner):
    bad = FakeGenerator(fail=True)
    async with scope(owner) as s:
        gen = await g.budget(s, owner, "image", {}, {"prompt": "x"}, bad)
        await g.approve(s, owner, gen.id, managed=())
        done, result = await g.run(s, owner, gen.id, bad)
        assert done.status == "failed" and "fake provider failure" in done.error
        assert result is None


async def test_the_provider_call_is_traced_and_the_trace_id_is_kept_even_on_failure(scope, owner):
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

    from lightwake_domain.ai import tracing

    exporter = InMemorySpanExporter()
    tracing.reset_for_tests()
    tracing.configure(
        tracing.TracingConfig(endpoint="http://gateway.invalid:4000", api_key="sk-x"),
        SimpleSpanProcessor(exporter),
    )
    try:
        async with scope(owner) as s:
            ok = FakeGenerator()
            gen = await g.budget(s, owner, "image", {}, {"prompt": "x"}, ok)
            await g.approve(s, owner, gen.id, managed=())
            done, _ = await g.run(s, owner, gen.id, ok)
            bad = FakeGenerator(fail=True)
            gen2 = await g.budget(s, owner, "image", {}, {"prompt": "x"}, bad)
            await g.approve(s, owner, gen2.id, managed=())
            failed, _ = await g.run(s, owner, gen2.id, bad)
        first, second = exporter.get_finished_spans()
        assert done.trace_id == format(first.context.trace_id, "032x")
        assert failed.status == "failed" and failed.trace_id == format(
            second.context.trace_id, "032x"
        )
        assert first.attributes["lightwake.generation.id"] == str(gen.id)
        assert first.attributes["gen_ai.operation.name"] == "generate_content"
        assert second.status.status_code.name == "ERROR" or "error.type" in second.attributes
    finally:
        tracing.reset_for_tests()


async def test_without_tracing_the_generation_has_no_trace_id(scope, owner):
    async with scope(owner) as s:
        fake = FakeGenerator()
        gen = await g.budget(s, owner, "image", {}, {"prompt": "x"}, fake)
        await g.approve(s, owner, gen.id, managed=())
        done, _ = await g.run(s, owner, gen.id, fake)
        assert done.trace_id is None


async def test_monthly_cap(scope, owner):
    fake = FakeGenerator(cost_per_unit=Decimal(6))
    async with scope(owner) as s:
        await set_cap(s, owner, 10)
        a = await g.budget(s, owner, "image", {}, {"prompt": "a"}, fake)
        b = await g.budget(s, owner, "image", {}, {"prompt": "b"}, fake)
        await g.approve(s, owner, a.id, managed=())
        with pytest.raises(BudgetError) as err:
            await g.approve(s, owner, b.id, managed=())
        assert Decimal(err.value.context["spent"]) == 6
        assert b.status == "budgeted"
        # a new month starts from zero
        nxt = datetime(2099, 1, 5, tzinfo=UTC)
        await g.approve(s, owner, b.id, now=nxt, managed=())
        assert await g.monthly_spend(s, owner, nxt) == Decimal(6)


async def test_external_registration_counts_and_cap_blocks(scope, owner):
    fake = FakeGenerator()
    async with scope(owner) as s:
        await set_cap(s, owner, 0.06)
        ext = await g.register_external(
            s,
            owner,
            kind="voice",
            provider="elevenlabs",
            cost=Decimal("0.05"),
            external_ids={"history_item_id": "abc"},
            model="eleven_v3",
        )
        assert ext.status == "completed" and ext.actual_cost == Decimal("0.05")
        gen = await g.budget(s, owner, "image", {}, {"prompt": "x"}, fake)
        with pytest.raises(BudgetError):
            await g.approve(s, owner, gen.id, managed=())


async def test_roles_and_isolation(scope, owner, stranger):
    viewer = Actor(workspace_id=owner.workspace_id, user_id="v", role=Role.VIEWER)
    editor = Actor(workspace_id=owner.workspace_id, user_id="e", role=Role.EDITOR)
    fake = FakeGenerator()
    async with scope(owner) as s:
        gen = await g.budget(s, owner, "image", {}, {"prompt": "x"}, fake)
    async with scope(viewer) as s:
        with pytest.raises(ForbiddenError):
            await g.approve(s, viewer, gen.id, managed=())
    async with scope(editor) as s:
        approved = await g.approve(s, editor, gen.id, managed=())
        assert approved.approved_by == "web:e"
    async with scope(stranger) as s:
        assert await g.list_generations(s, stranger) == []


def test_adapters_build_requests_without_network():
    gem = GeminiImage("AIza-secret-key", no_network)
    req = gem.build_request({"prompt": "quay at dawn", "aspect_ratio": "16:9"})
    assert ":generateContent" in req.url and "AIza" not in req.url
    assert req.redacted()["headers"]["x-goog-api-key"] == "***"
    assert gem.estimate({"n": 3}).cost == Decimal("0.12")
    el = ElevenLabs("xi-secret-key", no_network)
    r = el.build_request({"text": "Hola", "voice_id": "v1"})
    assert r.url.endswith("/text-to-speech/v1") and r.json_body["model_id"] == el.model
    assert el.estimate({"text": "x" * 1000}).cost == Decimal("0.18")


def test_gemini_attaches_reference_images_as_inline_parts():
    gem = GeminiImage("AIza-secret-key", no_network)
    data = base64.b64encode(b"REF").decode()
    req = gem.build_request(
        {"prompt": "quay", "reference_images": [{"mime": "image/png", "data": data}]}
    )
    assert req.json_body is not None
    parts = req.json_body["contents"][0]["parts"]
    assert parts[0] == {"text": "quay"}
    assert parts[1] == {"inlineData": {"mimeType": "image/png", "data": data}}
    # without references the request is exactly what it was
    plain = gem.build_request({"prompt": "quay"})
    assert plain.json_body is not None and len(plain.json_body["contents"][0]["parts"]) == 1
    with pytest.raises(ValidationError):
        gem.build_request(
            {"prompt": "quay", "reference_images": [{"mime": "text/plain", "data": "x"}]}
        )


async def test_adapters_parse_canned_responses():
    async def gem_transport(req):
        data = base64.b64encode(b"IMG").decode()
        part = {"inlineData": {"mimeType": "image/jpeg", "data": data}}
        return HttpResponse.of_json(
            {"candidates": [{"content": {"parts": [{"text": "ok"}, part]}}]}
        )

    out = await GeminiImage("k" * 10, gem_transport).generate({"prompt": "p"})
    assert out.content == b"IMG" and out.mime == "image/jpeg"

    async def el_transport(req):
        return HttpResponse(200, b"MP3")

    res = await ElevenLabs("k" * 10, el_transport).generate({"text": "t", "voice_id": "v"})
    assert res.content == b"MP3"


# ── audit regressions: double paid call, negative cost, cap units ───────────────────────────


class _Slow(FakeGenerator):
    """Holds the provider call open so a concurrent caller arrives while it is in flight."""

    async def generate(self, params):
        await asyncio.sleep(0.4)
        return await super().generate(params)


class _HtmlResult(FakeGenerator):
    async def generate(self, params):
        result = await super().generate(params)
        return GenerationResult(
            content=b"<script>1</script>", mime="text/html", actual_cost=result.actual_cost
        )


async def _approved(scope, owner, provider):
    async with scope(owner) as s:
        gen = await g.budget(s, owner, "image", {}, {"prompt": "x"}, provider)
        await g.approve(s, owner, gen.id, managed=())
        return gen.id


async def _execute(engines, owner, gid, provider, tmp_path):
    _, app = engines
    factory = async_sessionmaker(app, expire_on_commit=False)

    async def make(_gen):
        return provider

    async with AsyncSession(app, expire_on_commit=False) as s, s.begin():
        await bind_workspace(s, owner.workspace_id)
        return await g.execute(s, owner, LocalStorage(tmp_path), gid, make, factory)


async def test_concurrent_execute_calls_the_provider_once(scope, owner, engines, tmp_path):
    slow = _Slow()
    gid = await _approved(scope, owner, slow)
    results = await asyncio.gather(
        _execute(engines, owner, gid, slow, tmp_path),
        _execute(engines, owner, gid, slow, tmp_path),
        return_exceptions=True,
    )
    assert slow.calls == 1
    assert sum(isinstance(r, BudgetError) for r in results) == 1


async def test_a_rollback_after_the_paid_call_cannot_allow_a_second_one(
    scope, owner, engines, tmp_path
):
    bad = _HtmlResult()
    gid = await _approved(scope, owner, bad)
    with pytest.raises(ValidationError):  # storing the asset is refused (text/html)
        await _execute(engines, owner, gid, bad, tmp_path)
    async with scope(owner) as s:
        gen = (await g.list_generations(s, owner))[0]
        assert gen.status == "completed" and gen.actual_cost is not None  # spend is on record
    with pytest.raises(BudgetError):
        await _execute(engines, owner, gid, bad, tmp_path)
    assert bad.calls == 1


async def test_claim_run_has_one_winner(scope, owner):
    gid = await _approved(scope, owner, FakeGenerator())
    async with scope(owner) as s:
        await g.claim_run(s, owner, gid)
        with pytest.raises(BudgetError):
            await g.claim_run(s, owner, gid)


async def test_concurrent_approvals_of_one_generation_conflict(scope, owner):
    async with scope(owner) as s:
        gen = await g.budget(s, owner, "image", {}, {"prompt": "x"}, FakeGenerator())
    started = asyncio.Event()

    async def first():
        async with scope(owner) as s:
            await g.approve(s, owner, gen.id, managed=())
            started.set()
            await asyncio.sleep(0.3)  # the workspace lock stays held while the other arrives

    async def second():
        await started.wait()
        async with scope(owner) as s:
            await g.approve(s, owner, gen.id, managed=())

    results = await asyncio.gather(first(), second(), return_exceptions=True)
    assert results[0] is None and isinstance(results[1], ConflictError)


async def test_register_external_rejects_negative_cost(scope, owner):
    async with scope(owner) as s:
        with pytest.raises(ValidationError):
            await g.register_external(
                s, owner, kind="voice", provider="elevenlabs", cost=Decimal("-5"), external_ids={}
            )


async def test_monthly_cap_only_counts_the_cap_unit(scope, owner):
    fake = FakeGenerator()
    async with scope(owner) as s:
        await set_cap(s, owner, 0.06)
        await g.register_external(
            s,
            owner,
            kind="voice",
            provider="x",
            cost=Decimal("500"),
            cost_unit="credits",
            external_ids={},
        )
        assert await g.monthly_spend(s, owner) == 0  # credits are not dollars
        gen = await g.budget(s, owner, "image", {}, {"prompt": "x"}, fake)
        approved = await g.approve(s, owner, gen.id, managed=())
        assert approved.status == "approved"


@pytest.mark.parametrize(
    "voice", ["../v1/user", "abc/def", "a?b", "a b", "x" * 65, "ok\n", "%2e%2e"]
)
def test_elevenlabs_voice_id_cannot_alter_the_url_path(voice):
    with pytest.raises(ValidationError):
        ElevenLabs("k" * 10, no_network).build_request({"text": "Hola", "voice_id": voice})
