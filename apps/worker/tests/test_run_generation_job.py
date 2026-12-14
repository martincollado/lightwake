# SPDX-License-Identifier: AGPL-3.0-or-later
"""`run_generation` (E2E-08) through the real job loop: one job per approved generation, paced per
provider and model in the database, retried after 429/5xx with the same approval (never charged or
refunded in between), failed for good on an unknown outcome, the run stopped on a refused key, a
dead call never re-sent, and nothing at all without the AI configuration or the network. The
providers are `FakeGenerator`s: nothing here reaches the network."""

from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import Any
import uuid

import pytest
from sqlalchemy import select, update

from lightwake_domain import frame_styles
from lightwake_domain.ai.endpoints import ManagedAI
from lightwake_domain.ai.generators import FakeGenerator
from lightwake_domain.ai.transport import ProviderError
from lightwake_domain.auth import Actor
from lightwake_domain.byok import BYOK_TERMS_VERSION
from lightwake_domain.errors import ConflictError, ForbiddenError
from lightwake_domain.persistence.models import Frame, Generation, GenerationPacing, Job
from lightwake_domain.schemas import ProjectIn, ShotIn
from lightwake_domain.services import generation_runs, generations, jobs, projects, provider_keys
from lightwake_domain.services.pacing import Rule, Rules
from lightwake_worker.handlers import GENERATION_KINDS, HANDLERS
from lightwake_worker.runner import AIConfig, process_one

SECRETS = "test-secrets-key"
UNPACED = Rules(default=Rule(concurrency=100, per_minute=10**9))


class Provider(FakeGenerator):
    """An image fake that answers each call from `script`: None = an image, an int = that HTTP
    status, "drop" = no answer at all (the outcome is unknown)."""

    def __init__(self, script: list[Any], calls: list[dict[str, Any]]) -> None:
        super().__init__(kind="image", provider="gemini", cost_per_unit=Decimal("0.05"))
        self.script, self.seen = script, calls

    async def generate(self, params):
        self.seen.append(params)
        step = self.script.pop(0) if self.script else None
        if step == "drop":
            raise ProviderError("provider unreachable", error="ReadTimeout")
        if isinstance(step, int):
            raise ProviderError(f"generation provider error (HTTP {step})", status=step)
        return await super().generate(params)


def _ai(script: list[Any], calls: list[dict[str, Any]], **kw: Any) -> AIConfig:
    keys: list[str | None] = []

    def factory(provider: str, kind: str, key: str | None):
        keys.append(key)
        return Provider(script, calls)

    base: dict[str, Any] = {
        "network_enabled": True,
        "secrets_key": SECRETS,
        "generators": factory,
        "pacing": UNPACED,
    }
    return AIConfig(**{**base, **kw})


async def _approved_frames(scope, owner: Actor, n: int) -> tuple[str, list[uuid.UUID]]:
    """A project with n shots, a gemini key, and n budgeted then approved images (no run yet)."""
    async with scope(owner) as s:
        await provider_keys.set_key(
            s,
            owner,
            "gemini",
            "gm-test-key-0123456789",
            secrets_key=SECRETS,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )
        project = await projects.create_project(s, owner, ProjectIn(title="Queued run"))
        slug = project.slug
    async with scope(owner) as s:
        await projects.upsert_shots(
            s, owner, slug, [ShotIn(code=f"1.{i}", what=f"Shot {i}") for i in range(1, n + 1)]
        )
    ids: list[uuid.UUID] = []
    async with scope(owner) as s:
        for i in range(1, n + 1):
            gen = await generations.budget(
                s,
                owner,
                "image",
                {"shot": f"1.{i}"},
                {"prompt": f"Frame {i}"},
                Provider([], []),
                project_ref=slug,
            )
            ids.append(gen.id)
    async with scope(owner) as s:
        await generations.approve_set(s, owner, slug, ids, managed=())
    return slug, ids


async def _queue(scope, owner: Actor, slug: str, ids: list[uuid.UUID]) -> uuid.UUID:
    async with scope(owner) as s:
        queued = await generation_runs.enqueue_set(s, owner, slug, ids)
    assert queued.run_id is not None and queued.queued == ids
    return queued.run_id


async def _work(owner_factory, app_factory, storage, make_http, ai, now=None) -> int:
    """The generation lane until nothing is due; returns how many picks it made."""
    picks = 0
    async with make_http(lambda r: None) as http:
        while await process_one(
            owner_factory, app_factory, storage, http, HANDLERS, now, ai=ai, kinds=GENERATION_KINDS
        ):
            picks += 1
            assert picks < 100, "the lane never ran dry"
    return picks


async def _rows(scope, owner, ids) -> list[Generation]:
    async with scope(owner) as s:
        found = {
            g.id: g
            for g in (await s.execute(select(Generation).where(Generation.id.in_(ids)))).scalars()
        }
    return [found[i] for i in ids]


async def _jobs(owner_factory) -> list[Job]:
    async with owner_factory() as s:
        return list(
            (
                await s.execute(
                    select(Job)
                    .where(Job.kind == "run_generation")  # a stored frame queues derive_asset too
                    .order_by(Job.payload["run_index"].astext)
                )
            ).scalars()
        )


async def test_a_queued_run_makes_every_frame_once_with_the_workspace_key(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    slug, ids = await _approved_frames(scope, owner, 3)
    await _queue(scope, owner, slug, ids)
    calls: list[dict[str, Any]] = []
    await _work(owner_factory, app_factory, storage, make_http, _ai([], calls))
    # The project's frame style (cinematic by default) is appended to every shot prompt.
    style = frame_styles.FRAGMENTS[frame_styles.DEFAULT]
    assert [c["prompt"] for c in calls] == [f"Frame {n}\n\n{style}" for n in (1, 2, 3)]
    assert [g.status for g in await _rows(scope, owner, ids)] == ["completed"] * 3
    async with scope(owner) as s:
        assert len(list((await s.execute(select(Frame))).scalars())) == 3
    assert {j.status for j in await _jobs(owner_factory)} == {"done"}
    # another lane, another worker: nothing approved is left, nothing is paid twice
    async with scope(owner) as s:
        for gen_id in ids:
            await jobs.enqueue(s, owner, "run_generation", {"generation_id": str(gen_id)})
    await _work(owner_factory, app_factory, storage, make_http, _ai([], calls))
    assert len(calls) == 3


async def test_429_and_5xx_are_retried_later_with_the_same_approval(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    slug, ids = await _approved_frames(scope, owner, 1)
    await _queue(scope, owner, slug, ids)
    approved_at = (await _rows(scope, owner, ids))[0].approved_at
    calls: list[dict[str, Any]] = []
    script: list[Any] = [429, 503]
    ai = _ai(script, calls)
    t0 = datetime.now(UTC)
    await _work(owner_factory, app_factory, storage, make_http, ai, t0)
    (gen,) = await _rows(scope, owner, ids)
    (job,) = await _jobs(owner_factory)
    # back to approved, same approval; the job waits ~20 s with the provider's answer
    assert gen.status == "approved" and gen.approved_at == approved_at and len(calls) == 1
    assert job.status == "pending" and "HTTP 429" in job.error and job.attempts == 1
    assert job.run_after is not None and job.run_after - t0 >= timedelta(seconds=19)
    assert job.result is None  # the claim it held was given back
    async with scope(owner) as s:
        (state,) = (await generation_runs.run_states(s, owner, [gen])).values()
    assert state.state == "retrying" and state.retry_at == job.run_after

    # nothing happens before the backoff
    assert await _work(owner_factory, app_factory, storage, make_http, ai, t0) == 0
    await _work(owner_factory, app_factory, storage, make_http, ai, t0 + timedelta(seconds=30))
    (job,) = await _jobs(owner_factory)
    assert "HTTP 503" in job.error and job.attempts == 2  # second backoff: 40 s
    await _work(owner_factory, app_factory, storage, make_http, ai, t0 + timedelta(seconds=90))
    (gen,) = await _rows(scope, owner, ids)
    assert gen.status == "completed" and len(calls) == 3 and gen.approved_at == approved_at
    assert (await _jobs(owner_factory))[0].status == "done"


async def test_the_last_attempt_fails_the_row_and_a_drop_is_never_sent_again(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    slug, ids = await _approved_frames(scope, owner, 2)
    await _queue(scope, owner, slug, ids)
    calls: list[dict[str, Any]] = []
    ai = _ai([429, "drop"], calls, max_attempts=1)
    await _work(owner_factory, app_factory, storage, make_http, ai)
    first, second = await _rows(scope, owner, ids)
    assert first.status == "failed" and "HTTP 429" in first.error
    assert second.status == "failed" and "unreachable" in second.error
    assert len(calls) == 2  # each tried once: one was out of attempts, the other unknown
    assert await _work(owner_factory, app_factory, storage, make_http, ai) == 0


async def test_a_refused_key_stops_the_run_and_the_rest_stay_approved(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    slug, ids = await _approved_frames(scope, owner, 3)
    await _queue(scope, owner, slug, ids)
    calls: list[dict[str, Any]] = []
    await _work(owner_factory, app_factory, storage, make_http, _ai([403], calls))
    assert [g.status for g in await _rows(scope, owner, ids)] == ["failed", "approved", "approved"]
    assert len(calls) == 1
    first, *rest = await _jobs(owner_factory)
    assert first.status == "done"
    assert all(j.status == "failed" and "HTTP 403" in j.error for j in rest)


async def test_the_reason_a_run_is_stopped_is_censored_before_it_is_stored(
    scope, owner, owner_factory
):
    slug, ids = await _approved_frames(scope, owner, 3)
    await _queue(scope, owner, slug, ids)
    first, *rest = await _jobs(owner_factory)
    key = "sk-ant-api03-ZQ7K2WX9PL4MN8RT5VB1cd34"
    async with scope(owner) as s:
        stopped = await generation_runs._stop_siblings(
            s, first.id, first.payload["run_id"], f"stopped: HTTP 403 for {key} at ?apikey={key}"
        )
    assert stopped == len(rest)
    for job in (await _jobs(owner_factory))[1:]:
        assert job.status == "failed" and "HTTP 403" in job.error
        assert key not in job.error and key[:8] not in job.error


async def test_pacing_spaces_the_calls_per_bucket_in_the_queue_not_in_the_worker(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    """1 call at a time, 2 a minute: the second job waits in the queue (not an attempt)."""
    slug, ids = await _approved_frames(scope, owner, 2)
    await _queue(scope, owner, slug, ids)
    calls: list[dict[str, Any]] = []
    ai = _ai([], calls, pacing=Rules.parse("gemini=1/2"))
    t0 = datetime.now(UTC)
    await _work(owner_factory, app_factory, storage, make_http, ai, t0)
    assert len(calls) == 1
    _, waiting = await _jobs(owner_factory)
    assert waiting.status == "pending" and waiting.attempts == 0 and waiting.error is None
    assert waiting.run_after is not None
    assert timedelta(seconds=29) <= waiting.run_after - t0 <= timedelta(seconds=31)
    async with owner_factory() as s:
        (row,) = (await s.execute(select(GenerationPacing))).scalars()
    assert row.bucket == f"ws:{owner.workspace_id}/gemini/fake-1"  # the workspace's own key
    async with scope(owner) as s:
        states = await generation_runs.run_states(s, owner, await _rows(scope, owner, ids))
    assert states[ids[1]].state == "queued"  # a wait for a slot is not a retry
    await _work(owner_factory, app_factory, storage, make_http, ai, t0 + timedelta(seconds=31))
    assert len(calls) == 2


async def test_a_provider_the_instance_serves_shares_one_bucket_and_needs_no_key(
    scope, owner, stranger, owner_factory, app_factory, storage, make_http
):
    slug, ids = await _approved_frames(scope, owner, 1)
    await _queue(scope, owner, slug, ids)
    keys: list[str | None] = []
    calls: list[dict[str, Any]] = []

    def factory(provider, kind, key):
        keys.append(key)
        return Provider([], calls)

    ai = AIConfig(
        network_enabled=True,
        secrets_key=SECRETS,
        generators=factory,
        managed_providers=frozenset({"gemini"}),
        pacing=UNPACED,
    )
    await _work(owner_factory, app_factory, storage, make_http, ai)
    assert keys == [None] and len(calls) == 1
    async with owner_factory() as s:
        (row,) = (await s.execute(select(GenerationPacing))).scalars()
    assert row.bucket == "gemini/fake-1"


@pytest.mark.parametrize(
    ("served", "expect_key"), [(("gemini", "image"), False), (("gemini", "music"), True)]
)
async def test_a_kind_the_instance_serves_runs_without_the_workspace_key(
    scope, owner, owner_factory, app_factory, storage, make_http, served, expect_key
):
    """ADR-053: the instance may serve one kind of a provider (ElevenLabs voice through LiteLLM).
    That kind runs with no workspace key even when one is stored; other kinds keep the key."""
    slug, ids = await _approved_frames(scope, owner, 1)
    await _queue(scope, owner, slug, ids)
    keys: list[str | None] = []
    calls: list[dict[str, Any]] = []

    def factory(provider, kind, key):
        keys.append(key)
        return Provider([], calls)

    ai = AIConfig(
        network_enabled=True,
        secrets_key=SECRETS,
        generators=factory,
        managed_providers=ManagedAI((), kinds={served}),
        pacing=UNPACED,
    )
    await _work(owner_factory, app_factory, storage, make_http, ai)
    assert len(calls) == 1 and (keys[0] is not None) is expect_key


async def test_a_call_cut_by_a_dead_worker_is_failed_as_interrupted_not_sent_again(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    """The worker died during the call: the job is requeued as stale and finds its OWN claim still
    running. The provider may have done it, so the row fails (refunded), nothing is sent again."""
    slug, ids = await _approved_frames(scope, owner, 1)
    await _queue(scope, owner, slug, ids)
    async with scope(owner) as s:  # what the dead attempt left: the claim, noted on its job
        await generations.claim_run(s, owner, ids[0])
        await s.execute(
            update(Job).where(Job.kind == "run_generation").values(result={"claimed": True})
        )
    calls: list[dict[str, Any]] = []
    await _work(owner_factory, app_factory, storage, make_http, _ai([], calls))
    (gen,) = await _rows(scope, owner, ids)
    assert gen.status == "failed" and gen.error.startswith("interrupted") and calls == []


async def test_a_row_discarded_while_queued_is_skipped_and_one_running_elsewhere_too(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    slug, ids = await _approved_frames(scope, owner, 2)
    await _queue(scope, owner, slug, ids)
    async with scope(owner) as s:
        await generations.discard(s, owner, ids[0])  # «Descartar» stops it before it runs
        await generations.claim_run(s, owner, ids[1])  # the API's single run took this one
    calls: list[dict[str, Any]] = []
    await _work(owner_factory, app_factory, storage, make_http, _ai([], calls))
    assert calls == []
    assert [g.status for g in await _rows(scope, owner, ids)] == ["discarded", "running"]
    assert [j.result for j in await _jobs(owner_factory)] == [
        {"generation_id": str(ids[0]), "skipped": "discarded"},
        {"generation_id": str(ids[1]), "skipped": "running"},
    ]


async def test_without_ai_configuration_or_network_nothing_is_called(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    slug, ids = await _approved_frames(scope, owner, 1)
    await _queue(scope, owner, slug, ids)
    calls: list[dict[str, Any]] = []
    await _work(owner_factory, app_factory, storage, make_http, None)  # ai=None
    (job,) = await _jobs(owner_factory)
    assert job.status == "pending" and "AI configuration" in job.error
    async with owner_factory() as s, s.begin():
        await s.execute(update(Job).values(run_after=None))
    await _work(
        owner_factory, app_factory, storage, make_http, _ai([], calls, network_enabled=False)
    )
    (job,) = await _jobs(owner_factory)
    assert job.status == "failed" and "disabled" in job.error and calls == []
    assert (await _rows(scope, owner, ids))[0].status == "approved"  # still the owner's to run


async def test_only_approved_rows_are_queued_and_never_by_an_agent(scope, owner):
    slug, ids = await _approved_frames(scope, owner, 1)
    agent = Actor(workspace_id=owner.workspace_id, user_id="mcp-key", role=owner.role, via="mcp")
    async with scope(agent) as s:
        with pytest.raises(ForbiddenError):
            await generation_runs.enqueue_set(s, agent, slug, ids)
    async with scope(agent) as s:
        with pytest.raises(ForbiddenError):
            await jobs.enqueue(s, agent, "run_generation", {"generation_id": str(ids[0])})
    async with scope(agent) as s:
        with pytest.raises(ForbiddenError):
            await generation_runs.retry_failed(s, agent, slug, ids, managed=())
    async with scope(owner) as s:  # budgeted, not approved: nothing to queue
        gen = await generations.budget(
            s, owner, "image", {"shot": "1.1"}, {"prompt": "x"}, Provider([], []), project_ref=slug
        )
    async with scope(owner) as s:
        with pytest.raises(ConflictError):
            await generation_runs.enqueue_set(s, owner, slug, [gen.id])


async def test_a_retry_before_the_old_job_is_marked_done_is_queued_and_runs_once(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    """The row failed but its job is still `running` (the worker has not marked it yet): the
    «Reintentar» must queue a new job, and the old one, given back later, stands down."""
    slug, ids = await _approved_frames(scope, owner, 1)
    await _queue(scope, owner, slug, ids)
    async with scope(owner) as s:  # what the first attempt left: the outcome, its job not settled
        await generations.claim_run(s, owner, ids[0])
        await generations.finish_run(s, owner, ids[0], None, "generation provider error (HTTP 500)")
        await s.execute(update(Job).where(Job.kind == "run_generation").values(status="running"))
    async with scope(owner) as s:
        queued = await generation_runs.retry_failed(s, owner, slug, ids, managed=())
    assert queued.queued == ids and queued.already == []
    async with scope(owner) as s:  # the old job is given back (a stale requeue)
        old = (await s.execute(select(Job).order_by(Job.created_at).limit(1))).scalar_one()
        old.status = "pending"
    calls: list[dict[str, Any]] = []
    await _work(owner_factory, app_factory, storage, make_http, _ai([], calls))
    (gen,) = await _rows(scope, owner, ids)
    assert gen.status == "completed" and len(calls) == 1
    results = [j.result for j in await _jobs(owner_factory)]
    assert {"generation_id": str(ids[0]), "skipped": "a newer run of this generation"} in results


async def test_a_sibling_already_picked_up_stops_before_its_claim(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    """A refusal marks the siblings another lane already holds; they stop before calling."""
    slug, ids = await _approved_frames(scope, owner, 2)
    await _queue(scope, owner, slug, ids)
    async with scope(owner) as s:  # the mark a refused sibling leaves on a job in another lane
        await s.execute(
            update(Job)
            .where(Job.payload["run_index"].astext == "1")
            .values(error="stopped: generation provider error (HTTP 403)")
        )
    calls: list[dict[str, Any]] = []
    await _work(owner_factory, app_factory, storage, make_http, _ai([], calls))
    assert [g.status for g in await _rows(scope, owner, ids)] == ["completed", "approved"]
    assert len(calls) == 1
    second = (await _jobs(owner_factory))[1]
    assert second.status == "failed" and "HTTP 403" in second.error


async def test_a_worker_restart_is_queued_not_rate_limited(scope, owner):
    slug, ids = await _approved_frames(scope, owner, 1)
    await _queue(scope, owner, slug, ids)
    async with scope(owner) as s:
        await s.execute(
            update(Job).where(Job.kind == "run_generation").values(error=jobs.STALE_ERROR)
        )
    (gen,) = await _rows(scope, owner, ids)
    async with scope(owner) as s:
        (state,) = (await generation_runs.run_states(s, owner, [gen])).values()
    assert state.state == "queued"


async def test_a_storage_failure_still_records_the_spend(
    scope, owner, owner_factory, app_factory, storage, make_http, monkeypatch
):
    """The outcome and the asset go in together; if storing fails the call was still paid, so the
    row is completed (with its cost) and the job says why there is no file."""
    slug, ids = await _approved_frames(scope, owner, 1)
    await _queue(scope, owner, slug, ids)

    async def broken(*args: Any, **kwargs: Any):
        raise OSError("disk full")

    monkeypatch.setattr(generations, "keep_result", broken)
    await _work(owner_factory, app_factory, storage, make_http, _ai([], []))
    (gen,) = await _rows(scope, owner, ids)
    assert gen.status == "completed" and gen.actual_cost is not None
    (job,) = await _jobs(owner_factory)
    assert job.status == "done" and "disk full" in job.result["asset_error"]


def test_which_answers_are_tried_again():
    assert all(generation_runs.is_retryable(s) for s in (408, 429, 500, 502, 503, 504, 520, 599))
    assert not any(
        generation_runs.is_retryable(s) for s in (None, 400, 401, 403, 404, 422, 501, 505)
    )


def test_the_provider_call_names_who_queued_it(owner):
    named = generation_runs._requester(owner, "web:user-7")
    assert named.user_id == "user-7" and named.workspace_id == owner.workspace_id
    assert generation_runs._requester(owner, None) is owner
    assert generation_runs._requester(owner, "garbage") is owner


async def test_a_run_the_operator_approved_goes_through_the_worker_and_completes(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    """ADR-055: the job carries `requested_by: operator:<id>`, a label that is nobody's member row;
    the worker still runs it with the fake provider, once, and the row ends up completed."""
    from lightwake_domain.services import operator_entry

    async with scope(owner) as s:
        await provider_keys.set_key(
            s,
            owner,
            "gemini",
            "gm-test-key-0123456789",
            secrets_key=SECRETS,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )
        project = await projects.create_project(s, owner, ProjectIn(title="Operator run"))
        slug = project.slug
    async with scope(owner) as s:
        await projects.upsert_shots(s, owner, slug, [ShotIn(code="1.1", what="Shot 1")])
    async with scope(owner) as s:
        gen = await generations.budget(
            s,
            owner,
            "image",
            {"shot": "1.1"},
            {"prompt": "Frame 1"},
            Provider([], []),
            project_ref=slug,
        )
        gid = gen.id
    async with owner_factory() as s, s.begin():
        out = await operator_entry.approve_generation_as_operator(
            s,
            workspace_id=owner.workspace_id,
            generation_id=gid,
            operator="operator:ops@example.org",
            expected_cost="0.05",
            ai_backend="keys",
            gateway_voice=False,
        )
    assert out["job_queued"] is True
    calls: list[dict[str, Any]] = []
    await _work(owner_factory, app_factory, storage, make_http, _ai([], calls))
    assert len(calls) == 1
    (row,) = await _rows(scope, owner, [gid])
    assert row.status == "completed" and row.approved_by == "operator:ops@example.org"
    assert {j.status for j in await _jobs(owner_factory)} == {"done"}


async def test_a_failed_provider_call_leaves_an_ai_call_failed_event(
    scope, owner, owner_factory, app_factory, storage, make_http, engines
):
    from sqlalchemy import text

    from lightwake_domain import audit_events

    audit_events.configure(env="stg", factory=app_factory)
    try:
        slug, ids = await _approved_frames(scope, owner, 1)
        await _queue(scope, owner, slug, ids)
        await _work(owner_factory, app_factory, storage, make_http, _ai([429], [], max_attempts=1))
    finally:
        audit_events._config.factory = None
    async with engines[0].connect() as c:
        rows = (
            (await c.execute(text("SELECT * FROM audit_events WHERE action = 'ai.call_failed'")))
            .mappings()
            .all()
        )
    (event,) = rows
    assert (event["category"], event["outcome"], event["target_type"]) == (
        "system",
        "failure",
        "generation",
    )
    assert event["metadata"]["status"] == 429 and event["metadata"]["provider"]
    assert event["target_id"] == str(ids[0])
