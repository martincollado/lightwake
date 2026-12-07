# SPDX-License-Identifier: AGPL-3.0-or-later
"""E24 · Frame batches: one budget for N shots, one approval, an explicit run. E18 · the same
three steps for a set of a project's generations picked by id (voices and music have no batch).

Budgeting estimates only. Approving is the single explicit yes for the batch (or for its first
image, the «try with 1» test) and respects the monthly cap for all of it or none of it. Running
is a separate call, refused unless the instance allows the network, and never happens by itself:
it QUEUES one worker job per approved generation and answers at once (202, E2E-08). The worker
paces the calls per provider and model and retries what the provider refused without doing it
(429, 5xx); the page follows each row's `run` state. «Reintentar» (`/generations/retry`) is the
owner's explicit yes again for failed rows, with the same cap and metering as an approval.
"""

from decimal import Decimal
from typing import Any
import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field

from lightwake_api.deps import CurrentActor, Db
from lightwake_api.providers import AppSettings, GeneratorFactoryDep
from lightwake_api.routes.ai import _gen
from lightwake_domain.enums import Role
from lightwake_domain.errors import ConflictError
from lightwake_domain.persistence.models import Generation
from lightwake_domain.services import generation_runs, generations
from lightwake_domain.services.common import get_project

router = APIRouter(prefix="/v1", tags=["batch"])


class BatchIn(BaseModel):
    shots: list[str]
    reference_asset_ids: list[uuid.UUID] = Field(default_factory=list)
    provider: str = "gemini"
    aspect_ratio: str = "16:9"


class ApproveIn(BaseModel):
    first_only: bool = False


def _with_runs(
    members: list[Generation], runs: dict[uuid.UUID, generation_runs.RunState]
) -> list[dict[str, Any]]:
    return [{**_gen(g), "run": runs[g.id].as_dict() if g.id in runs else None} for g in members]


def _queued(q: generation_runs.Queued) -> dict[str, Any]:
    return {
        "run_id": str(q.run_id) if q.run_id else None,
        "queued": [str(i) for i in q.queued],
        "already": [str(i) for i in q.already],
    }


async def _batch_view(db: Db, actor: CurrentActor, batch_id: uuid.UUID, ref: str) -> dict:
    members = await generations.get_batch(db, actor, batch_id, ref)
    return _batch(batch_id, members, await generation_runs.run_states(db, actor, members))


def _batch(
    batch_id: uuid.UUID,
    members: list[Generation],
    runs: dict[uuid.UUID, generation_runs.RunState] | None = None,
) -> dict[str, Any]:
    counts: dict[str, int] = {}
    total = Decimal(0)
    for g in members:
        counts[g.status] = counts.get(g.status, 0) + 1
        if g.status != "discarded":
            total += g.estimated_cost or Decimal(0)
    first = members[0]
    return {
        "batch_id": str(batch_id),
        "count": len(members),
        "provider": first.provider,
        "model": first.model,
        "unit": first.cost_unit,
        "per_image": float(first.estimated_cost) if first.estimated_cost is not None else None,
        "estimated_total": float(total),
        "references": (first.params or {}).get("reference_asset_ids", []),
        "counts": counts,
        "items": _with_runs(members, runs or {}),
    }


@router.post("/projects/{ref}/generations/batch", status_code=201)
async def budget_batch(
    ref: str, data: BatchIn, actor: CurrentActor, db: Db, factory: GeneratorFactoryDep
) -> dict:
    """Estimates only: nothing is sent to any provider and nothing is spent."""
    members = await generations.budget_batch(
        db,
        actor,
        ref,
        data.shots,
        factory(data.provider, "image", None),
        data.reference_asset_ids,
        data.aspect_ratio,
    )
    return _batch(uuid.UUID(members[0].target["batch_id"]), members)


@router.get("/projects/{ref}/generations/batch/{batch_id}")
async def get_batch(ref: str, batch_id: uuid.UUID, actor: CurrentActor, db: Db) -> dict:
    return await _batch_view(db, actor, batch_id, ref)


@router.post("/projects/{ref}/generations/batch/{batch_id}/approve")
async def approve_batch(
    ref: str,
    batch_id: uuid.UUID,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    data: ApproveIn | None = None,
) -> dict:
    """The one explicit yes. 402 (and nothing approved) when the whole batch would pass the cap."""
    await generations.approve_batch(
        db,
        actor,
        batch_id,
        ref,
        first_only=bool(data and data.first_only),
        managed=settings.managed_providers,
    )
    return await _batch_view(db, actor, batch_id, ref)


@router.post("/projects/{ref}/generations/batch/{batch_id}/discard")
async def discard_batch(
    ref: str, batch_id: uuid.UUID, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    await generations.discard_batch(db, actor, batch_id, ref, managed=settings.managed_providers)
    return await _batch_view(db, actor, batch_id, ref)


@router.post("/projects/{ref}/generations/batch/{batch_id}/run", status_code=202)
async def run_batch(
    ref: str,
    batch_id: uuid.UUID,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
) -> dict:
    """Queues the approved images (one worker job each) and answers at once. Refused (409) unless
    the instance allows the network. Approves nothing."""
    await get_project(db, actor, ref, Role.EDITOR)  # first: who may not see the project gets 404
    if not settings.ai_network_enabled:
        raise ConflictError("AI network access is disabled on this instance")
    queued = await generation_runs.enqueue_batch(db, actor, batch_id, ref)
    return {**_queued(queued), "batch": await _batch_view(db, actor, batch_id, ref)}


# ── Sets of generations (E18 · «Aprobar y generar todo») ────────────────────


class SetIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=generations.MAX_SET)


async def _set(db: Db, actor: CurrentActor, ref: str, ids: list[uuid.UUID]) -> list[dict]:
    members = await generations.get_set(db, actor, ref, ids, Role.VIEWER)
    return _with_runs(members, await generation_runs.run_states(db, actor, members))


@router.post("/projects/{ref}/generations/approve")
async def approve_set(
    ref: str, data: SetIn, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    """The one explicit yes for the budgeted ones among `ids`. 402 (and nothing approved) when
    the set would pass the cap; 403 `spend_owner_only` when only the owner may approve. Running
    is a separate call."""
    approved = await generations.approve_set(
        db, actor, ref, data.ids, managed=settings.managed_providers
    )
    return {
        "approved": [str(g.id) for g in approved],
        "items": await _set(db, actor, ref, data.ids),
    }


@router.post("/projects/{ref}/generations/discard")
async def discard_set(
    ref: str, data: SetIn, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    discarded = await generations.discard_set(
        db, actor, ref, data.ids, managed=settings.managed_providers
    )
    return {
        "discarded": [str(g.id) for g in discarded],
        "items": await _set(db, actor, ref, data.ids),
    }


@router.post("/projects/{ref}/generations/run", status_code=202)
async def run_set(
    ref: str, data: SetIn, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    """Queues the approved ones among `ids` (one worker job each, in the order given) and answers
    at once; `items` carry each row's `run` state. Refused (409) unless the instance allows the
    network. Approves nothing."""
    await get_project(db, actor, ref, Role.EDITOR)  # first: who may not see the project gets 404
    if not settings.ai_network_enabled:
        raise ConflictError("AI network access is disabled on this instance")
    queued = await generation_runs.enqueue_set(db, actor, ref, data.ids)
    return {**_queued(queued), "items": await _set(db, actor, ref, data.ids)}


@router.post("/projects/{ref}/generations/retry", status_code=202)
async def retry_set(
    ref: str, data: SetIn, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    """«Reintentar»: the explicit yes again for the FAILED ones among `ids`, nothing budgeted again.
    The same rule, monthly cap (402, nothing approved) and metering as an approval, then queued.
    Refused (409) unless the instance allows the network."""
    await get_project(db, actor, ref, Role.EDITOR)
    if not settings.ai_network_enabled:
        raise ConflictError("AI network access is disabled on this instance")
    queued = await generation_runs.retry_failed(
        db, actor, ref, data.ids, managed=settings.managed_providers
    )
    return {**_queued(queued), "items": await _set(db, actor, ref, data.ids)}
