# SPDX-License-Identifier: AGPL-3.0-or-later
"""`run_generation` (E2E-08): runs ONE generation the owner approved in the app, paced per provider
and model, retried when the provider refuses without doing the work (429, 5xx), never paid twice.

The decisions live in `lightwake_domain.services.generation_runs.run_job`; this handler builds the
adapter (the workspace key, or the instance's own identity for a provider it serves) and turns the
outcome into the queue's terms: wait for a pacing slot (not an attempt), try again later (an
attempt), stop for good, or done. It never queues another job.
"""

from datetime import UTC, datetime
from typing import Any
import uuid

from lightwake_domain.ai.endpoints import serves
from lightwake_domain.ai.generators import Generator
from lightwake_domain.persistence.models import Generation
from lightwake_domain.services import generation_runs, provider_keys
from lightwake_worker.runner import Context, JobStoppedError, RetryLaterError


async def run_generation(ctx: Context) -> dict[str, Any]:
    """payload: {generation_id, run_id, run_index, run_size, requested_by}"""
    ai = ctx.ai
    if ctx.scope is None or ctx.owner is None or ai is None or ai.generators is None:
        raise RuntimeError("the worker has no AI configuration for run_generation")
    factory = ai.generators

    async def make_provider(gen: Generation) -> Generator:
        key = (
            None  # the instance serves it, or this kind of it (ElevenLabs voice, ADR-053)
            if serves(ai.managed_providers, gen.provider, str(gen.kind))
            else await provider_keys.load_for_adapter(
                ctx.session, ctx.actor, gen.provider, secrets_key=ai.secrets_key
            )
        )
        return factory(gen.provider, gen.kind, key)

    outcome = await generation_runs.run_job(
        ctx.session,
        ctx.scope,
        ctx.owner,
        ctx.actor,
        ctx.storage,
        job_id=ctx.job_id,
        attempt=ctx.attempts,
        payload=ctx.payload,
        make_provider=make_provider,
        config=generation_runs.RunConfig(
            network_enabled=ai.network_enabled,
            managed=ai.managed_providers,
            rules=ai.pacing,
            max_attempts=ai.max_attempts,
        ),
        now=lambda: ctx.now or datetime.now(UTC),
    )
    if outcome.kind == "wait":
        assert outcome.at is not None
        raise RetryLaterError(outcome.at, counted=False)
    if outcome.kind == "retry":
        assert outcome.at is not None
        raise RetryLaterError(outcome.at, outcome.error)
    if outcome.kind == "stopped":
        raise JobStoppedError(outcome.error or "stopped")
    return {"generation_id": str(uuid.UUID(str(ctx.payload["generation_id"]))), **outcome.result}
