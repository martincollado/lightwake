# SPDX-License-Identifier: AGPL-3.0-or-later
"""Queued runs of approved generations (E2E-08): the worker runs them, the browser only watches.

Running a set or a frame batch used to be a loop in the browser, one request per image. 23 frames
launched every 3 s hit the provider's per-minute quota (HTTP 429) and 17 failed for good. Now:

- `enqueue_set` / `enqueue_batch` queue ONE `run_generation` job per APPROVED generation and return
  at once. Only rows the owner approved in the app (status `approved`) are queued; anything else is
  left alone. They approve nothing, and a generation with a live job is not queued twice (checked
  under the workspace lock, so two clicks cannot race).
- `retry_failed` («Reintentar») is the owner's explicit yes again for rows that FAILED: the same
  spend rule, monthly cap and metering as an approval, under the same lock, then queued. Nothing
  is budgeted again.
- `run_job` is what the worker does for one job: pacing (`pacing.reserve`), the claim (committed
  before the call, and noted on the job), the call, then one of:
  * completed: the outcome is committed, then the bytes are kept as an asset (and a frame);
  * HTTP 429 or 5xx: the provider did not do the work, so the row goes back to `approved` with
    its approval and its charge intact (`generations.release_run`: no refund, no new charge) and
    the same job waits with a growing backoff. The last attempt fails the row (which refunds it);
  * 401/403/404 (a key or a model the instance may not use): the row fails and the rest of the run
    is stopped (left `approved`), since every sibling would get the same answer;
  * no HTTP status (a timeout, a dropped connection) or anything else: the outcome is unknown, so
    the row fails and is never sent again by itself. «Reintentar» is the owner's call.
- A job that finds its OWN earlier claim still `running` (the worker died mid-call and the job was
  requeued) fails the row as interrupted instead of calling again: the provider may have done it.
- A job that is no longer its generation's latest (a «Reintentar» queued a new one) does nothing,
  and a job whose run was stopped by a sibling's refusal stops before its claim.
- A completed row and its asset are committed together: no poll sees `done` without the file.

No job queues another paid job: a retry is the same job waiting again, for the same approval.
"""

from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime, timedelta
from typing import Any, Literal
import uuid

from sqlalchemy import exists, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
import structlog

from lightwake_domain import audit_events
from lightwake_domain.ai.generators import Generator
from lightwake_domain.auth import Actor
from lightwake_domain.db import owner_scope, workspace_scope
from lightwake_domain.enums import GenerationStatus, JobStatus, Role
from lightwake_domain.errors import ConflictError, DomainError, ForbiddenError, ValidationError
from lightwake_domain.logsafe import redact
from lightwake_domain.persistence.models import Generation, Job
from lightwake_domain.services import generations, jobs, pacing
from lightwake_domain.services.common import audit
from lightwake_domain.storage import Storage as Store

_log = structlog.get_logger(__name__)

RUN_JOB = "run_generation"
_ACTIVE = (JobStatus.PENDING, JobStatus.RUNNING)
#: provider answers that mean "not now, the work was not done": tried again, same approval.
#: Any 5xx but the two that say the request itself will never be served.
_NEVER_SERVED = frozenset({501, 505})


def is_retryable(status: int | None) -> bool:
    return status is not None and (
        status in (408, 429) or (500 <= status < 600 and status not in _NEVER_SERVED)
    )


#: answers every sibling would get too (the key, the permission, the model): the run stops
SYSTEMATIC_STATUSES = frozenset({401, 403, 404})
DEFAULT_MAX_ATTEMPTS = 6
BACKOFF_BASE = timedelta(seconds=20)
BACKOFF_MAX = timedelta(minutes=5)
#: what a row says when its worker died during the call (the web turns the code into words)
INTERRUPTED = "interrupted: the worker stopped during the call; not sent again by itself"


def backoff(attempt: int) -> timedelta:
    """20 s, 40 s, 80 s, 160 s, then every 5 min, after the 1st, 2nd, 3rd... refused attempt."""
    return min(BACKOFF_BASE * 2 ** max(attempt - 1, 0), BACKOFF_MAX)


def _refuse_agents(actor: Actor) -> None:
    if actor.via == "mcp":
        raise ForbiddenError("paid generations are run from the app, never by an agent")


# ── Queueing (API) ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Queued:
    run_id: uuid.UUID | None  # None when everything asked for was already queued
    queued: list[uuid.UUID]
    already: list[uuid.UUID]  # approved but with a live job: left as they are


async def _active_jobs(session: AsyncSession, ids: Sequence[uuid.UUID]) -> set[uuid.UUID]:
    if not ids:
        return set()
    rows = await session.execute(
        select(Job.payload["generation_id"].astext).where(
            Job.kind == RUN_JOB,
            Job.payload["generation_id"].astext.in_([str(i) for i in ids]),
            Job.status.in_([s.value for s in _ACTIVE]),
        )
    )
    return {uuid.UUID(v) for v in rows.scalars()}


async def _enqueue(
    session: AsyncSession,
    actor: Actor,
    members: Sequence[Generation],
    empty: str,
    *,
    fresh: bool = False,
) -> Queued:
    """Queues the approved ones among `members` (the caller holds the workspace lock). `fresh`:
    queue them even beside a job that is still live, for rows that just failed (that job has
    already recorded its outcome and only waits to be marked done; once a newer job exists it
    stands down, see `run_job`)."""
    ready = [
        g
        for g in members
        if g.status == GenerationStatus.APPROVED
        and g.approved_at is not None
        and g.kind in generations.RUNNABLE
    ]
    if not ready:
        raise ConflictError(empty)
    live = set() if fresh else await _active_jobs(session, [g.id for g in ready])
    todo = [g for g in ready if g.id not in live]
    if not todo:
        return Queued(None, [], [g.id for g in ready])
    run_id = uuid.uuid4()
    for index, gen in enumerate(todo):
        await jobs.enqueue(
            session,
            actor,
            RUN_JOB,
            {
                "generation_id": str(gen.id),
                "run_id": str(run_id),
                "run_index": index,
                "run_size": len(todo),
                "requested_by": f"{actor.via}:{actor.user_id}",
            },
            priority=50,
        )
    audit(session, actor, "generation.run_queued", str(todo[0].id), run=run_id, count=len(todo))
    return Queued(run_id, [g.id for g in todo], [g.id for g in ready if g.id in live])


async def enqueue_set(
    session: AsyncSession, actor: Actor, project_ref: str, ids: Sequence[uuid.UUID]
) -> Queued:
    """Queues the APPROVED generations among `ids`, in the order given. Approves nothing."""
    actor.write()
    _refuse_agents(actor)
    await generations.get_set(session, actor, project_ref, ids)  # 404 before taking the lock
    await generations._lock_workspace(session, actor)
    members = await generations.get_set(session, actor, project_ref, ids)
    if any(g.kind not in generations.RUNNABLE for g in members):  # a gear sheet: its own runner
        raise ValidationError("this kind of generation is not run here")
    return await _enqueue(session, actor, members, "nothing here is approved to run")


async def enqueue_batch(
    session: AsyncSession, actor: Actor, batch_id: uuid.UUID, project_ref: str | None = None
) -> Queued:
    """Queues the batch's APPROVED images in order. Approves nothing."""
    actor.write()
    _refuse_agents(actor)
    await generations.get_batch(session, actor, batch_id, project_ref, Role.EDITOR)
    await generations._lock_workspace(session, actor)
    members = await generations.get_batch(session, actor, batch_id, project_ref, Role.EDITOR)
    return await _enqueue(session, actor, members, "nothing in this batch is approved to run")


async def retry_failed(
    session: AsyncSession,
    actor: Actor,
    project_ref: str,
    ids: Sequence[uuid.UUID],
    *,
    now: datetime | None = None,
    managed: Collection[str],
) -> Queued:
    """«Reintentar»: the owner's explicit yes again for the FAILED generations among `ids`.

    A failed run was refunded and stopped counting toward the month, so trying again is a new
    approval: the spend rule, the monthly cap and the metering, for all of them or none, under the
    workspace lock like any approval; then they are queued. Nothing is budgeted again. Only rows
    that delivered nothing (`actual_cost` unset) of a kind the app runs."""
    actor.write()
    _refuse_agents(actor)
    await generations.get_set(session, actor, project_ref, ids)  # 404 before taking the lock
    ws = await generations._lock_workspace(session, actor)
    members = await generations.get_set(session, actor, project_ref, ids)
    if any(g.kind not in generations.RUNNABLE for g in members):
        raise ValidationError("this kind of generation is not run here")
    failed = [
        g
        for g in members
        if g.status == GenerationStatus.FAILED
        and g.actual_cost is None
        and g.kind in generations.RUNNABLE
    ]
    if not failed:
        raise ConflictError("nothing here failed to try again")
    total = await generations._approve_waiting(session, actor, ws, failed, now, managed)
    for gen in failed:
        gen.error = None
    audit(session, actor, "generation.retried", str(failed[0].id), count=len(failed), cost=total)
    await generations._announce(session, actor, failed)
    return await _enqueue(session, actor, failed, "nothing here failed to try again", fresh=True)


# ── Progress (API) ──────────────────────────────────────────────────────────

RunStateName = Literal["queued", "generating", "retrying", "stopped", "done", "failed"]


@dataclass(frozen=True)
class RunState:
    run_id: str | None
    state: RunStateName
    attempts: int = 0
    retry_at: datetime | None = None
    error: str | None = None
    index: int | None = None
    size: int | None = None
    asset_id: str | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "run_id": self.run_id,
            "state": self.state,
            "attempts": self.attempts,
            "retry_at": self.retry_at.isoformat() if self.retry_at else None,
            "error": self.error,
            "index": self.index,
            "size": self.size,
            "asset_id": self.asset_id,
        }


def _state(gen: Generation, job: Job) -> RunStateName | None:
    if gen.status == GenerationStatus.RUNNING:
        return "generating"
    if gen.status == GenerationStatus.COMPLETED:
        return "done"
    if gen.status == GenerationStatus.FAILED:
        return "failed"
    if gen.status != GenerationStatus.APPROVED:
        return None  # discarded while queued: the job will skip it
    if job.status == JobStatus.PENDING:
        # a provider asked to slow down; a worker that died is not the provider's doing
        return "retrying" if job.error and job.error != jobs.STALE_ERROR else "queued"
    if job.status == JobStatus.RUNNING:
        return "queued"  # picked up, waiting for its pacing slot or about to claim
    if job.status == JobStatus.FAILED:
        return "stopped"
    return None


async def run_states(
    session: AsyncSession, actor: Actor, gens: Sequence[Generation]
) -> dict[uuid.UUID, RunState]:
    """The queued run of each generation (its latest `run_generation` job), for the ones that have
    one. RLS keeps the jobs to the actor's workspace; the generations were already filtered."""
    actor.read()
    by_id = {g.id: g for g in gens}
    if not by_id:
        return {}
    rows = await session.execute(
        select(Job)
        .where(
            Job.kind == RUN_JOB,
            Job.payload["generation_id"].astext.in_([str(i) for i in by_id]),
        )
        .order_by(Job.created_at.desc())
    )
    out: dict[uuid.UUID, RunState] = {}
    for job in rows.scalars():
        gen_id = uuid.UUID(str(job.payload["generation_id"]))
        if gen_id in out:
            continue  # an older run of the same generation
        gen = by_id[gen_id]
        state = _state(gen, job)
        if state is None:
            continue
        retrying = state == "retrying"
        out[gen_id] = RunState(
            run_id=job.payload.get("run_id"),
            state=state,
            attempts=job.attempts,
            retry_at=job.run_after if retrying else None,
            error=job.error if state in ("retrying", "stopped") else gen.error,
            index=job.payload.get("run_index"),
            size=job.payload.get("run_size"),
            asset_id=(job.result or {}).get("asset_id") if state == "done" else None,
        )
    return out


# ── The worker's side ───────────────────────────────────────────────────────


@dataclass(frozen=True)
class JobOutcome:
    """What the worker does with the job: `done` (finished, the row is completed or failed),
    `skipped` (nothing to do), `wait` (ask again at `at`, not an attempt), `retry` (an attempt the
    provider refused: again at `at`), `stopped` (fail the job for good, the row stays approved)."""

    kind: Literal["done", "skipped", "wait", "retry", "stopped"]
    at: datetime | None = None
    error: str | None = None
    result: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class RunConfig:
    network_enabled: bool
    managed: frozenset[str]
    rules: pacing.Rules
    max_attempts: int = DEFAULT_MAX_ATTEMPTS


async def _note_claim(s: AsyncSession, job_id: uuid.UUID, claimed: bool) -> None:
    """The job remembers that it holds the claim, so a requeue after a crash can tell its own dead
    call from someone else's run."""
    await s.execute(
        update(Job).where(Job.id == job_id).values(result={"claimed": True} if claimed else None)
    )


async def _stop_siblings(
    s: AsyncSession, job_id: uuid.UUID, run_id: str | None, reason: str
) -> int:
    """Fails the run's other WAITING jobs: their rows stay approved, to run again or discard. The
    ones another lane already picked up keep their status but carry the reason, so they stop
    before their claim (`_run_stopped`)."""
    if not run_id:
        return 0
    await s.execute(
        update(Job)
        .where(
            Job.kind == RUN_JOB,
            Job.status == JobStatus.RUNNING,
            Job.payload["run_id"].astext == run_id,
            Job.id != job_id,
        )
        .values(error=reason[:4000])
    )
    result = await s.execute(
        update(Job)
        .where(
            Job.kind == RUN_JOB,
            Job.status == JobStatus.PENDING,
            Job.payload["run_id"].astext == run_id,
            Job.id != job_id,
        )
        .values(status=JobStatus.FAILED, error=redact(reason)[:4000], run_after=None)
    )
    return result.rowcount or 0  # ty: ignore[missing-attribute]


async def _superseded(s: AsyncSession, job: Job) -> bool:
    """A newer `run_generation` job exists for the same generation: this one stands down."""
    gen_id = str(job.payload["generation_id"])
    return bool(
        await s.scalar(
            select(
                exists().where(
                    Job.kind == RUN_JOB,
                    Job.payload["generation_id"].astext == gen_id,
                    Job.id != job.id,
                    Job.created_at > job.created_at,
                )
            )
        )
    )


async def _run_stopped(s: AsyncSession, job_id: uuid.UUID, run_id: str | None) -> str | None:
    """The reason the run was stopped by a sibling's refusal (`stopped: ...` on this job, or on a
    sibling failed for good), if it was."""
    if not run_id:
        return None
    reason = await s.scalar(
        select(Job.error)
        .where(
            Job.kind == RUN_JOB,
            Job.payload["run_id"].astext == run_id,
            Job.error.like("stopped: %"),
            or_(
                Job.id == job_id,
                Job.status == JobStatus.FAILED,
            ),
        )
        .limit(1)
    )
    return reason.removeprefix("stopped: ") if reason else None


def _requester(actor: Actor, requested_by: object) -> Actor:
    """The worker's actor, named after the person who queued the job (`via:user_id`), for the
    provider call only: authorisation and the records stay the worker's."""
    if not isinstance(requested_by, str) or ":" not in requested_by:
        return actor
    user_id = requested_by.split(":", 1)[1]
    return replace(actor, user_id=user_id) if user_id else actor


async def run_job(
    session: AsyncSession,
    scope: async_sessionmaker[AsyncSession],
    owner: async_sessionmaker[AsyncSession],
    actor: Actor,
    storage: Store,
    *,
    job_id: uuid.UUID,
    attempt: int,
    payload: dict[str, Any],
    make_provider: Callable[[Generation], Awaitable[Generator]],
    config: RunConfig,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
) -> JobOutcome:
    """One `run_generation` job (see the module docs). `session` is the job's app-role session (it
    keeps the asset); claim, release and outcome are committed in their own transactions from
    `scope`, so nothing after the call can un-record the spend. After the claim nothing raises."""
    actor.write()
    gen_id = uuid.UUID(str(payload["generation_id"]))
    run_id = payload.get("run_id")
    gen = await session.get(Generation, gen_id, populate_existing=True)
    if gen is None or gen.workspace_id != actor.workspace_id:
        return JobOutcome("skipped", result={"skipped": "generation not found"})
    job = await session.get(Job, job_id, populate_existing=True)
    if (
        gen.status == GenerationStatus.RUNNING
        and job is not None
        and (job.result or {}).get("claimed")
    ):
        async with workspace_scope(scope, actor.workspace_id) as s:
            await generations.finish_run(s, actor, gen_id, None, INTERRUPTED)
            await _note_claim(s, job_id, claimed=False)
        return JobOutcome("done", result={"failed": "interrupted"})
    if gen.status != GenerationStatus.APPROVED:
        return JobOutcome("skipped", result={"skipped": str(gen.status)})  # discarded, ran...
    if job is not None and await _superseded(session, job):
        return JobOutcome("skipped", result={"skipped": "a newer run of this generation"})
    if not config.network_enabled:
        return JobOutcome("stopped", error="AI network access is disabled on this instance")

    try:  # nothing is spent yet: a deleted shot or reference concerns this row only
        prepared = await generations.prepare_run(session, actor, storage, gen)
    except DomainError as exc:
        return JobOutcome("stopped", error=f"{type(exc).__name__}: {exc}")
    try:  # no key, a provider the instance does not use: every sibling would fail the same way
        provider = await make_provider(gen)
        generations._check_provider(gen, provider)
    except DomainError as exc:
        reason = f"{type(exc).__name__}: {exc}"
        async with workspace_scope(scope, actor.workspace_id) as s:
            await _stop_siblings(s, job_id, run_id, f"stopped: {reason}")
        return JobOutcome("stopped", error=reason)

    async with owner_scope(owner) as o:
        wait = await pacing.reserve(
            o,
            config.rules.rule_for(gen.provider, gen.model),
            provider=gen.provider,
            model=gen.model,
            workspace_id=actor.workspace_id,
            managed=config.managed,
            now=now(),
        )
    if wait is not None:
        return JobOutcome("wait", at=wait)

    try:
        async with workspace_scope(scope, actor.workspace_id) as s:
            # a sibling's refusal may have stopped the run while this job was already picked up
            reason = await _run_stopped(s, job_id, run_id)
            if reason is not None:
                return JobOutcome("stopped", error=reason)
            claimed = await generations.claim_run(s, actor, gen_id)
            params = prepared.params(claimed)
            await _note_claim(s, job_id, claimed=True)
    except DomainError as exc:  # taken in between (discarded, or another run): nothing spent
        return JobOutcome("skipped", result={"skipped": f"{type(exc).__name__}: {exc}"})
    # committed: whatever happens now, this approval cannot be paid for twice

    # the gateway's spend log names who queued it, not the worker
    caller = _requester(actor, payload.get("requested_by"))
    call = await generations.call_provider(provider, params, gen, caller)
    if call.result is None:
        error = call.error or "unknown error"
        await audit_events.record_detached(
            "ai.call_failed",
            category="system",
            outcome="failure",
            actor_type="worker",
            workspace_id=actor.workspace_id,
            target_type="generation",
            target_id=str(gen_id),
            metadata={
                "model": gen.model,
                "provider": gen.provider,
                "status": call.status,
                "gateway_trace_id": call.trace_id,
                "attempt": attempt,
                "retryable": is_retryable(call.status),
                "error": error[:300],
            },
            request=audit_events.RequestInfo(request_id=f"job:{job_id}"),
        )
        if is_retryable(call.status) and attempt < config.max_attempts:
            async with workspace_scope(scope, actor.workspace_id) as s:
                await generations.release_run(s, actor, gen_id, call.trace_id)
                await _note_claim(s, job_id, claimed=False)
            return JobOutcome("retry", at=now() + backoff(attempt), error=error)
        async with workspace_scope(scope, actor.workspace_id) as s:
            await generations.finish_run(s, actor, gen_id, None, error, call.trace_id)
            await _note_claim(s, job_id, claimed=False)
            stopped = 0
            if call.status in SYSTEMATIC_STATUSES:
                stopped = await _stop_siblings(s, job_id, run_id, f"stopped: {error}")
        return JobOutcome("done", result={"failed": error, "stopped_siblings": stopped})

    try:  # the outcome and its asset in one transaction: no poll sees `done` without the file.
        # The file first: if storing fails, nothing of this attempt was settled yet
        async with workspace_scope(scope, actor.workspace_id) as s:
            running = await s.get(Generation, gen_id)
            if running is None:  # not ours any more (it cannot be: the claim is committed)
                raise ConflictError("generation vanished after its claim")
            asset = await generations.keep_result(s, actor, storage, running, prepared, call.result)
            asset_id = str(asset.id)
            await generations.finish_run(s, actor, gen_id, call.result, None, call.trace_id)
            await _note_claim(s, job_id, claimed=False)
    except Exception as exc:  # storing failed: the spend is real, so it is recorded without a file
        _log.exception("generation_asset_failed", generation_id=str(gen_id))
        async with workspace_scope(scope, actor.workspace_id) as s:
            await generations.finish_run(s, actor, gen_id, call.result, None, call.trace_id)
            await _note_claim(s, job_id, claimed=False)
        return JobOutcome(
            "done",
            result={"completed": str(gen_id), "asset_error": f"{type(exc).__name__}: {exc}"},
        )
    return JobOutcome("done", result={"completed": str(gen_id), "asset_id": asset_id})
