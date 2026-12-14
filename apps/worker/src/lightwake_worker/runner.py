# SPDX-License-Identifier: AGPL-3.0-or-later
"""Claim one job, run it in its workspace scope, record the outcome."""

from collections.abc import Awaitable, Callable, Collection, Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any
import uuid

import httpx
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
import structlog

from lightwake_domain import audit_events
from lightwake_domain.ai.factory import GeneratorFactory
from lightwake_domain.ai.specs_researchers import SpecsResearcherFactory
from lightwake_domain.auth import Actor, system_actor
from lightwake_domain.db import owner_scope, workspace_scope
from lightwake_domain.enums import JobStatus
from lightwake_domain.logsafe import redact, sanitize
from lightwake_domain.persistence.models import Export
from lightwake_domain.services import jobs
from lightwake_domain.services.pacing import Rules as PacingRules
from lightwake_domain.services.provider_keys import SecretsKey
from lightwake_domain.storage import Storage

log = structlog.get_logger()


@dataclass(frozen=True)
class AIConfig:
    """What a job needs to call a paid provider. `researcher` builds the adapter for a provider and
    its key (tests inject a fake)."""

    network_enabled: bool = False
    secrets_key: SecretsKey = ""
    researcher: SpecsResearcherFactory | None = None
    # Providers the instance serves without a workspace key (Vertex AI, ADR-033).
    managed_providers: frozenset[str] = frozenset()
    # run_generation (E2E-08): the adapter for a (provider, kind, key), the pacing per provider
    # and model, and how many refused attempts (429/5xx) a generation gets.
    generators: GeneratorFactory | None = None
    pacing: PacingRules = field(default_factory=PacingRules)
    max_attempts: int = 6


@dataclass
class Context:
    session: AsyncSession  # APP role, bound to the job's workspace
    actor: Actor
    job_id: uuid.UUID
    payload: dict[str, Any]
    storage: Storage
    http: httpx.AsyncClient
    # provider -> hosts that result downloads may come from (empty = nothing is fetched)
    download_hosts: Mapping[str, Sequence[str]] = field(default_factory=dict)
    # OWNER role, for the few jobs that write instance-level tables the app role may only read
    # (the cinematography corpus, ADR-030). Everything else stays on `session`.
    owner: async_sessionmaker[AsyncSession] | None = None
    # AI jobs (enrich_gear): the APP-role sessionmaker, to commit the claim before a paid call,
    # and the pieces a provider adapter needs. Off by default: no key is ever read without them.
    scope: async_sessionmaker[AsyncSession] | None = None
    ai: AIConfig | None = None
    attempts: int = 1  # this pick of the job, counted from 1
    now: datetime | None = None  # the loop's clock when it is given one (tests), else the wall


Handler = Callable[[Context], Awaitable[dict[str, Any] | None]]


class RetryLaterError(Exception):
    """Raised by a handler that decided WHEN the job runs again (a provider that asked to slow
    down, a pacing slot not free yet): back to pending until `at`, outside the generic retries.
    `counted=False` gives the attempt back; `error` is shown meanwhile."""

    def __init__(self, at: datetime, error: str | None = None, *, counted: bool = True) -> None:
        super().__init__(error or "retry later")
        self.at, self.error, self.counted = at, error, counted


class JobStoppedError(Exception):
    """Raised by a handler when trying again would give the same answer: failed for good."""


async def _fail_export(
    app: async_sessionmaker[AsyncSession], workspace_id: uuid.UUID, export_id: str, error: str
) -> None:
    try:
        target = uuid.UUID(export_id)
    except ValueError:
        log.warning("job.bad_export_id", export_id=export_id[:80])
        return  # a malformed payload must not kill the worker loop
    async with workspace_scope(app, workspace_id) as s:
        await s.execute(
            update(Export)
            .where(Export.id == target)
            .values(status="failed", error=redact(error)[:2000])
        )


async def _audit_job_failed(
    job_id: uuid.UUID, kind: str, ws: uuid.UUID, attempts: int, error: str, *, stopped: bool
) -> None:
    """`job.failed`: the job ended for good (attempts used up, or stopped). Own connection."""
    await audit_events.record_detached(
        "job.failed",
        category="system",
        outcome="failure",
        actor_type="worker",
        workspace_id=ws,
        target_type="job",
        target_id=str(job_id),
        metadata={"kind": kind, "attempts": attempts, "stopped": stopped, "error": error[:500]},
        request=audit_events.RequestInfo(request_id=f"job:{job_id}"),
    )


async def process_one(
    owner: async_sessionmaker[AsyncSession],
    app: async_sessionmaker[AsyncSession],
    storage: Storage,
    http: httpx.AsyncClient,
    handlers: dict[str, Handler],
    now: datetime | None = None,
    download_hosts: Mapping[str, Sequence[str]] | None = None,
    ai: AIConfig | None = None,
    *,
    kinds: Collection[str] | None = None,
    exclude: Collection[str] = (),
) -> bool:
    """Returns False when nothing was due. `kinds` / `exclude` pick the lane."""
    async with owner_scope(owner) as s:
        job = await jobs.claim_next(s, now, kinds=kinds, exclude=exclude)
        if job is None:
            return False
        job_id, kind, ws, payload, attempts = (
            job.id,
            job.kind,
            job.workspace_id,
            dict(job.payload),
            job.attempts,
        )
    bound = log.bind(job_id=str(job_id), kind=kind, workspace_id=str(ws), attempt=attempts)
    bound.info("job.start")
    try:
        handler = handlers.get(kind)
        if handler is None:
            raise LookupError(f"no handler for job kind {kind!r}")
        async with workspace_scope(app, ws) as session:
            ctx = Context(
                session,
                system_actor(ws),
                job_id,
                payload,
                storage,
                http,
                download_hosts or {},
                owner=owner,
                scope=app,
                ai=ai,
                attempts=attempts,
                now=now,
            )
            result = await handler(ctx)
    except RetryLaterError as later:
        async with owner_scope(owner) as s:
            await jobs.reschedule(s, job_id, later.at, error=later.error, counted=later.counted)
        bound.info("job.later", at=later.at.isoformat(), counted=later.counted, error=later.error)
        return True
    except JobStoppedError as stop:
        async with owner_scope(owner) as s:
            await jobs.mark_stopped(s, job_id, str(stop))
        bound.warning("job.stopped", error=str(stop))
        await _audit_job_failed(job_id, kind, ws, attempts, redact(str(stop)), stopped=True)
        return True
    except Exception as exc:
        error = redact(f"{type(exc).__name__}: {exc}")  # what is stored, logged and shown
        async with owner_scope(owner) as s:
            status = await jobs.mark_failed(s, job_id, error, now)
        bound.warning("job.failed", error=error, final=status == JobStatus.FAILED)
        if status == JobStatus.FAILED:
            await _audit_job_failed(job_id, kind, ws, attempts, error, stopped=False)
        if status == JobStatus.FAILED and payload.get("export_id"):
            await _fail_export(app, ws, str(payload["export_id"]), error)
        return True
    async with owner_scope(owner) as s:
        # a handler may return a failure result that carries the text of an exception
        await jobs.mark_done(s, job_id, sanitize(result))
    bound.info("job.done")
    return True
