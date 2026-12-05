# SPDX-License-Identifier: AGPL-3.0-or-later
"""The job queue over PostgreSQL (ADR-004): `FOR UPDATE SKIP LOCKED` plus `LISTEN/NOTIFY`.

Jobs are per workspace. Enqueuing happens inside a normal workspace scope (app role). The worker
claims across workspaces with the OWNER role (which must bypass RLS: FORCE RLS binds an owner
without BYPASSRLS), commits the claim, then runs the job in a `workspace_scope` of the app role
for that job's `workspace_id`. Finishing a job is done with the owner session again, so a handler
that rolled back its own work can still be recorded as failed.
"""

from datetime import UTC, datetime, timedelta
from typing import Any
import uuid

from sqlalchemy import or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.enums import JobStatus, Role
from lightwake_domain.logsafe import redact
from lightwake_domain.persistence.models import Asset, Generation, Job
from lightwake_domain.services import access
from lightwake_domain.services.common import get_project

CHANNEL = "lightwake_jobs"
MAX_ATTEMPTS = 5
BACKOFF_BASE_S = 30


def _now() -> datetime:
    return datetime.now(UTC)


def backoff(attempts: int) -> timedelta:
    """Exponential: 30s, 60s, 120s, 240s... after the 1st, 2nd, 3rd... failed attempt."""
    return timedelta(seconds=BACKOFF_BASE_S * 2 ** max(attempts - 1, 0))


async def _guard_payload(session: AsyncSession, actor: Actor, payload: dict[str, Any]) -> None:
    """A job names rows by id and runs later, as the system, so it must not be queued for a project
    the requester cannot edit (ADR-038 §1): the requester's access is checked here, once, at the
    door. The known keys: a `project` (slug or id), an `asset_id` or a `generation_id`."""
    if actor.via == "system" or access.sees_everything(actor):
        return
    ref = payload.get("project") or payload.get("project_id")
    if ref:
        await get_project(session, actor, str(ref), need=Role.EDITOR)
    asset_id = payload.get("asset_id")
    if asset_id:
        try:
            asset = await session.get(Asset, uuid.UUID(str(asset_id)))
        except ValueError:
            asset = None
        if asset is not None:
            await access.require_row(session, actor, asset.project_id, Role.EDITOR, what="asset")
    generation_id = payload.get("generation_id")
    if generation_id:
        try:
            gen = await session.get(Generation, uuid.UUID(str(generation_id)))
        except ValueError:
            gen = None
        if gen is not None:
            await access.require_row(session, actor, gen.project_id, Role.EDITOR, what="generation")


async def enqueue(
    session: AsyncSession,
    actor: Actor,
    kind: str,
    payload: dict[str, Any] | None = None,
    priority: int = 100,
    run_after: datetime | None = None,
) -> Job:
    """Adds a pending job to the actor's workspace and NOTIFYs the workers on commit."""
    actor.write()
    await _guard_payload(session, actor, payload or {})
    job = Job(
        workspace_id=actor.workspace_id,
        kind=kind,
        payload=payload or {},
        status=JobStatus.PENDING,
        priority=priority,
        run_after=run_after,
    )
    session.add(job)
    await session.flush()
    await session.execute(
        text("SELECT pg_notify(:channel, :payload)"),
        {"channel": CHANNEL, "payload": str(job.id)},
    )
    return job


async def claim_next(session: AsyncSession, now: datetime | None = None) -> Job | None:
    """Locks and marks as running the next due job, across workspaces (owner session).

    Skips rows other claimers hold. The caller must COMMIT for the claim to become visible.
    """
    now = now or _now()
    job = (
        await session.execute(
            select(Job)
            .where(
                Job.status == JobStatus.PENDING,
                or_(Job.run_after.is_(None), Job.run_after <= now),
            )
            .order_by(Job.priority, Job.created_at)
            .limit(1)
            .with_for_update(skip_locked=True)
        )
    ).scalar_one_or_none()
    if job is None:
        return None
    job.status = JobStatus.RUNNING
    job.attempts += 1
    await session.flush()
    return job


async def mark_done(
    session: AsyncSession, job_id: uuid.UUID, result: dict[str, Any] | None = None
) -> None:
    await session.execute(
        update(Job)
        .where(Job.id == job_id)
        .values(status=JobStatus.DONE, result=result, error=None, run_after=None)
    )


async def mark_failed(
    session: AsyncSession,
    job_id: uuid.UUID,
    error: str,
    now: datetime | None = None,
) -> JobStatus:
    """Retries with exponential backoff until MAX_ATTEMPTS, then leaves the job failed."""
    job = (
        await session.execute(select(Job).where(Job.id == job_id).with_for_update())
    ).scalar_one()
    job.error = redact(error)[:4000]
    if job.attempts >= MAX_ATTEMPTS:
        job.status = JobStatus.FAILED
        job.run_after = None
    else:
        job.status = JobStatus.PENDING
        job.run_after = (now or _now()) + backoff(job.attempts)
    await session.flush()
    return JobStatus(job.status)


async def requeue_stale(
    session: AsyncSession, older_than: timedelta, now: datetime | None = None
) -> int:
    """Gives back jobs left `running` by a worker that died (no heartbeat: judged by updated_at)."""
    cutoff = (now or _now()) - older_than
    result = await session.execute(
        update(Job)
        .where(Job.status == JobStatus.RUNNING, Job.updated_at < cutoff)
        .values(status=JobStatus.PENDING, error="requeued after the worker stopped responding")
    )
    return result.rowcount or 0  # ty: ignore[missing-attribute]
