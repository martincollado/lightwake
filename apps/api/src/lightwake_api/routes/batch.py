# SPDX-License-Identifier: AGPL-3.0-or-later
"""E24 · Frame batches: one budget for N shots, one approval, an explicit run. E18 · the same
three steps for a set of a project's generations picked by id (voices and music have no batch).

Budgeting estimates only. Approving is the single explicit yes for the batch (or for its first
image, the «try with 1» test) and respects the monthly cap for all of it or none of it. Running
is a separate call, refused unless the instance allows the network, and never happens by itself.
"""

from decimal import Decimal
from typing import Any
import uuid

from fastapi import APIRouter, Request
from pydantic import BaseModel, Field

from lightwake_api.deps import CurrentActor, Db
from lightwake_api.providers import AppSettings, GeneratorFactoryDep, key_for
from lightwake_api.routes.ai import _gen
from lightwake_domain.db import workspace_scope
from lightwake_domain.enums import Role
from lightwake_domain.errors import ConflictError
from lightwake_domain.persistence.models import Generation
from lightwake_domain.services import generations
from lightwake_domain.services.common import get_project

router = APIRouter(prefix="/v1", tags=["batch"])


def _provider_maker(request: Request, actor: CurrentActor, settings: AppSettings, factory):
    """Builds each run's adapter, reading the key in its OWN session: a run that fails must not
    leave the request session in a state that breaks the answer read after it."""

    async def make_provider(gen: Generation):
        async with workspace_scope(request.app.state.app_factory, actor.workspace_id) as s:
            key = await key_for(s, actor, settings, gen.provider, gen.kind)
        return factory(gen.provider, gen.kind, key)

    return make_provider


class BatchIn(BaseModel):
    shots: list[str]
    reference_asset_ids: list[uuid.UUID] = Field(default_factory=list)
    provider: str = "gemini"
    aspect_ratio: str = "16:9"


class ApproveIn(BaseModel):
    first_only: bool = False


class RunIn(BaseModel):
    limit: int | None = Field(default=None, ge=1)


def _batch(batch_id: uuid.UUID, members: list[Generation]) -> dict[str, Any]:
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
        "items": [_gen(g) for g in members],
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
    return _batch(batch_id, await generations.get_batch(db, actor, batch_id, ref))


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
    return _batch(batch_id, await generations.get_batch(db, actor, batch_id, ref))


@router.post("/projects/{ref}/generations/batch/{batch_id}/discard")
async def discard_batch(
    ref: str, batch_id: uuid.UUID, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    await generations.discard_batch(db, actor, batch_id, ref, managed=settings.managed_providers)
    return _batch(batch_id, await generations.get_batch(db, actor, batch_id, ref))


@router.post("/projects/{ref}/generations/batch/{batch_id}/run")
async def run_batch(
    ref: str,
    batch_id: uuid.UUID,
    request: Request,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    factory: GeneratorFactoryDep,
    data: RunIn | None = None,
) -> dict:
    """Runs the approved images, in order. Refused (409) unless the instance allows the network."""
    await get_project(db, actor, ref, Role.EDITOR)  # first: who may not see the project gets 404
    if not settings.ai_network_enabled:
        raise ConflictError("AI network access is disabled on this instance")

    make_provider = _provider_maker(request, actor, settings, factory)

    outcome = await generations.run_batch(
        db,
        actor,
        request.app.state.storage,
        batch_id,
        make_provider,
        request.app.state.app_factory,
        ref,
        data.limit if data else None,
    )
    return {
        "ran": _ran(outcome),
        "batch": _batch(batch_id, await generations.get_batch(db, actor, batch_id, ref)),
    }


# ── Sets of generations (E18 · «Aprobar y generar todo») ────────────────────


class SetIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=generations.MAX_SET)


def _ran(outcome: list[generations.BatchRunItem]) -> list[dict[str, Any]]:
    return [
        {
            "id": str(o.generation_id),
            "status": o.status,
            "asset_id": str(o.asset_id) if o.asset_id else None,
            "error": o.error,
        }
        for o in outcome
    ]


async def _set(db: Db, actor: CurrentActor, ref: str, ids: list[uuid.UUID]) -> list[dict]:
    return [_gen(g) for g in await generations.get_set(db, actor, ref, ids, Role.VIEWER)]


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


@router.post("/projects/{ref}/generations/run")
async def run_set(
    ref: str,
    data: SetIn,
    request: Request,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    factory: GeneratorFactoryDep,
) -> dict:
    """Runs the approved ones among `ids`, in order. Refused (409) unless the instance allows the
    network; stops at the first failure."""
    await get_project(db, actor, ref, Role.EDITOR)  # first: who may not see the project gets 404
    if not settings.ai_network_enabled:
        raise ConflictError("AI network access is disabled on this instance")

    make_provider = _provider_maker(request, actor, settings, factory)

    outcome = await generations.run_set(
        db,
        actor,
        request.app.state.storage,
        ref,
        data.ids,
        make_provider,
        request.app.state.app_factory,
    )
    return {"ran": _ran(outcome), "items": await _set(db, actor, ref, data.ids)}
