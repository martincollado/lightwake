# SPDX-License-Identifier: AGPL-3.0-or-later
"""Test helper: runs the queued `run_generation` jobs the way the worker does (E2E-08), so the API
and MCP suites can check what a queued run leaves behind without importing the worker. The worker's
own suite drives the real runner; this mirrors its outcome mapping and nothing else."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
import uuid

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lightwake_domain.ai.generators import Generator
from lightwake_domain.auth import system_actor
from lightwake_domain.db import owner_scope, workspace_scope
from lightwake_domain.persistence.models import Generation
from lightwake_domain.services import generation_runs, jobs
from lightwake_domain.services.pacing import Rule, Rules
from lightwake_domain.storage import Storage

#: no pacing in tests unless a test asks for it
UNPACED = Rules(default=Rule(concurrency=100, per_minute=10**9))


async def drain_generation_jobs(
    owner: async_sessionmaker[AsyncSession],
    app: async_sessionmaker[AsyncSession],
    storage: Storage,
    make_provider: Callable[[Generation], Awaitable[Generator]],
    *,
    config: generation_runs.RunConfig | None = None,
    now: Callable[[], datetime] = lambda: datetime.now(UTC),
    max_jobs: int = 200,
) -> list[tuple[uuid.UUID, generation_runs.JobOutcome]]:
    """Runs every due `run_generation` job until none is due; returns each pick's outcome."""
    config = config or generation_runs.RunConfig(True, frozenset(), UNPACED)
    picks: list[tuple[uuid.UUID, generation_runs.JobOutcome]] = []
    for _ in range(max_jobs):
        async with owner_scope(owner) as s:
            job = await jobs.claim_next(s, now(), kinds={generation_runs.RUN_JOB})
            if job is None:
                return picks
            job_id, ws, payload, attempts = (
                job.id,
                job.workspace_id,
                dict(job.payload),
                job.attempts,
            )
        async with workspace_scope(app, ws) as session:
            outcome = await generation_runs.run_job(
                session,
                app,
                owner,
                system_actor(ws),
                storage,
                job_id=job_id,
                attempt=attempts,
                payload=payload,
                make_provider=make_provider,
                config=config,
                now=now,
            )
        async with owner_scope(owner) as s:
            if outcome.kind in ("wait", "retry"):
                assert outcome.at is not None
                await jobs.reschedule(
                    s, job_id, outcome.at, error=outcome.error, counted=outcome.kind == "retry"
                )
            elif outcome.kind == "stopped":
                await jobs.mark_stopped(s, job_id, outcome.error or "stopped")
            else:
                await jobs.mark_done(s, job_id, outcome.result)
        picks.append((job_id, outcome))
    raise AssertionError("the generation queue did not drain")
