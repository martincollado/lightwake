# SPDX-License-Identifier: AGPL-3.0-or-later
"""`enrich_gear` (ADR-031 §6 bis): runs one approved `gear_specs` generation and stores the proposed
spec sheet. The only handler that calls a paid provider, and only for a generation the owner
approved: the claim is committed before the call, so a retry or a requeue never pays twice."""

from typing import Any
import uuid

from lightwake_domain.services import gear_models
from lightwake_worker.runner import Context


async def enrich_gear(ctx: Context) -> dict[str, Any]:
    """payload: {generation_id}"""
    if ctx.scope is None or ctx.ai is None or ctx.ai.researcher is None:
        raise RuntimeError("the worker has no AI configuration for enrich_gear")
    return await gear_models.run_enrichment(
        ctx.session,
        ctx.scope,
        ctx.actor,
        uuid.UUID(str(ctx.payload["generation_id"])),
        ctx.ai.researcher,
        secrets_key=ctx.ai.secrets_key,
        network_enabled=ctx.ai.network_enabled,
        managed_providers=ctx.ai.managed_providers,
    )
