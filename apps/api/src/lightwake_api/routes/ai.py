# SPDX-License-Identifier: AGPL-3.0-or-later
"""The AI side: ask the canvas, director criteria, paid generations and provider keys."""

from typing import Any
import uuid

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from lightwake_api import ratelimit
from lightwake_api.deps import CurrentActor, Db
from lightwake_api.providers import (
    AppSettings,
    GeneratorFactoryDep,
    TransportDep,
    assistant_for,
    connection_check,
    key_for,
)
from lightwake_api.routes.projects import _proposal
from lightwake_api.settings import Settings
from lightwake_domain import byok, criteria
from lightwake_domain.ai.assistant import ask_canvas
from lightwake_domain.ai.endpoints import kinds_served
from lightwake_domain.byok import BYOK_TERMS_VERSION
from lightwake_domain.enums import Role
from lightwake_domain.errors import ConflictError, VertexManagedError
from lightwake_domain.persistence.models import Generation
from lightwake_domain.services import approvals, generations, provider_keys
from lightwake_domain.services.common import get_project
from lightwake_domain.services.spend import SpendNotAllowedError

router = APIRouter(prefix="/v1", tags=["ai"])


# ── Ask the canvas ──────────────────────────────────────────────────────────


class AskIn(BaseModel):
    request: str
    context: dict[str, Any] | None = None


@router.post("/projects/{ref}/ask", status_code=201)
async def ask(
    ref: str,
    data: AskIn,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    transport: TransportDep,
) -> dict:
    provider = await assistant_for(db, actor, settings, transport)
    return _proposal(await ask_canvas(db, actor, ref, data.request, data.context, provider))


# ── Criteria ────────────────────────────────────────────────────────────────


@router.get("/projects/{ref}/criteria")
async def project_criteria(
    ref: str, actor: CurrentActor, db: Db, locale: str | None = None
) -> dict:
    return await criteria.evaluate_project(db, actor, ref, locale)


# ── Generations ─────────────────────────────────────────────────────────────


class BudgetIn(BaseModel):
    kind: str
    provider: str
    target: dict[str, Any] = {}
    params: dict[str, Any] = {}


def _gen(g: Generation) -> dict:
    return {
        "id": str(g.id),
        "project_id": str(g.project_id) if g.project_id else None,
        "provider": g.provider,
        "model": g.model,
        "kind": g.kind,
        "target": g.target,
        "status": g.status,
        "estimated_cost": float(g.estimated_cost) if g.estimated_cost is not None else None,
        "actual_cost": float(g.actual_cost) if g.actual_cost is not None else None,
        "cost_unit": g.cost_unit,
        "approved_at": g.approved_at.isoformat() if g.approved_at else None,
        "error": g.error,
    }


@router.post("/projects/{ref}/generations", status_code=201)
async def budget_generation(
    ref: str, data: BudgetIn, actor: CurrentActor, db: Db, factory: GeneratorFactoryDep
) -> dict:
    """Estimates only: nothing is sent to any provider and nothing is spent."""
    generator = factory(data.provider, data.kind, None)
    gen = await generations.budget(
        db, actor, data.kind, data.target, data.params, generator, project_ref=ref
    )
    await db.refresh(gen)
    return _gen(gen)


@router.get("/projects/{ref}/generations")
async def list_generations(
    ref: str, actor: CurrentActor, db: Db, status: str | None = None
) -> list[dict]:
    project = await get_project(db, actor, ref)
    return [
        _gen(g)
        for g in await generations.list_generations(db, actor, status)
        if g.project_id == project.id
    ]


@router.post("/projects/{ref}/generations/{gid}/approve")
async def approve_generation(
    ref: str, gid: uuid.UUID, actor: CurrentActor, db: Db, settings: AppSettings
) -> Any:
    """The explicit yes. When the policy says only the owner approves (403 `spend_owner_only`),
    the same call leaves a request for the owner in their bell instead of a bare refusal: the
    answer is still 403, now with `approval_requested: true` (the request is committed)."""
    await get_project(db, actor, ref, Role.EDITOR)
    result = await approvals.approve_or_request(db, actor, gid, managed=settings.managed_providers)
    if "approved" in result:
        return _gen(result["approved"])
    err = SpendNotAllowedError("only the owner approves spend on this workspace")
    return JSONResponse(
        status_code=403,
        media_type="application/problem+json",
        content={
            "type": f"about:blank#{err.code}",
            "title": str(err),
            "status": 403,
            "code": err.code,
            "context": {},
            "approval_requested": True,
            "request": result["requested"],
        },
    )


@router.post("/projects/{ref}/generations/{gid}/request-approval")
async def request_approval(ref: str, gid: uuid.UUID, actor: CurrentActor, db: Db) -> dict:
    """«Pedir aprobación»: asks the owner to approve a budgeted generation."""
    await get_project(db, actor, ref, Role.EDITOR)
    return await approvals.request_approval(db, actor, gid)


@router.post("/projects/{ref}/generations/{gid}/discard")
async def discard_generation(ref: str, gid: uuid.UUID, actor: CurrentActor, db: Db) -> dict:
    await get_project(db, actor, ref, Role.EDITOR)
    return _gen(await generations.discard(db, actor, gid))


@router.post("/projects/{ref}/generations/{gid}/run")
async def run_generation(
    ref: str,
    gid: uuid.UUID,
    request: Request,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    factory: GeneratorFactoryDep,
) -> dict:
    """Runs an approved generation. Refused (409) unless the instance allows the network."""
    await get_project(db, actor, ref, Role.EDITOR)
    if not settings.ai_network_enabled:
        raise ConflictError("AI network access is disabled on this instance")

    async def make_provider(gen: Generation):
        return factory(
            gen.provider, gen.kind, await key_for(db, actor, settings, gen.provider, gen.kind)
        )

    gen, asset = await generations.execute(
        db, actor, request.app.state.storage, gid, make_provider, request.app.state.app_factory
    )
    return {**_gen(gen), "asset_id": str(asset.id) if asset else None}


@router.get("/spend")
async def spend(actor: CurrentActor, db: Db) -> dict:
    total = await generations.monthly_spend(db, actor)
    return {"month_to_date": float(total), "unit": "USD"}


# ── Provider keys (owner only; the key is never returned) ───────────────────


class KeyIn(BaseModel):
    api_key: str
    # The BYOK notice the owner ticked (lightwake_domain.byok.BYOK_TERMS_VERSION); required.
    accepted_terms_version: str | None = None


def _key(k: provider_keys.ProviderKeyInfo) -> dict:
    return {
        "provider": k.provider,
        "last4": k.last4,
        "updated_at": k.updated_at.isoformat() if k.updated_at else None,
        "terms_version": k.terms_version,  # the notice accepted with this key (None: before it)
        "terms_accepted_at": k.terms_accepted_at.isoformat() if k.terms_accepted_at else None,
        "terms_current": BYOK_TERMS_VERSION,
    }


def _refuse_managed(settings: Settings, provider: str) -> None:
    if provider in settings.refused_providers:
        raise VertexManagedError("this provider has no key on a Vertex instance", provider=provider)


def backend_info(settings: Settings) -> dict:
    """What the settings screen shows about where Claude and Gemini are called (ADR-033)."""
    if settings.vertex is None:
        return {"backend": "keys", "vertex": None, "providers": {}, "instance_kinds": {}}
    managed = settings.managed_providers
    return {
        # `litellm` reports as `vertex` (instance-managed AI, no keys: the screen reads that); the
        # gateway is a separate field.
        "backend": "vertex",
        "gateway": "litellm" if settings.ai_backend == "litellm" else None,
        "vertex": {"project": settings.vertex_project, "location": settings.vertex_location},
        # `vertex`: served by the instance identity, no key; `not_used`: switched off (Gemini only)
        "providers": {
            **{p: "vertex" for p in sorted(managed)},
            **{p: "not_used" for p in sorted(settings.refused_providers - managed)},
        },
        # kinds the instance serves for a provider that keeps the workspace key for the rest
        # (ElevenLabs voice through LiteLLM, ADR-053): {"elevenlabs": ["voice"]}
        "instance_kinds": {
            p: list(kinds_served(managed, p)) for p in sorted({p for p, _ in managed.kinds})
        },
    }


@router.get("/settings/provider-keys")
async def list_keys(actor: CurrentActor, db: Db) -> list[dict]:
    return [_key(k) for k in await provider_keys.list_keys(db, actor)]


@router.get("/settings/ai-backend")
async def get_ai_backend(actor: CurrentActor, settings: AppSettings) -> dict:
    actor.read()
    return backend_info(settings)


@router.put("/settings/provider-keys/{provider}")
async def put_key(
    provider: str, data: KeyIn, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    actor.admin()  # before the limiter: somebody who may not do this cannot spend the budget
    byok.require_accepted(data.accepted_terms_version)  # nor can a request without the notice
    ratelimit.hit("credential_write", str(actor.workspace_id))
    _refuse_managed(settings, provider)
    return _key(
        await provider_keys.set_key(
            db,
            actor,
            provider,
            data.api_key,
            secrets_key=settings.keyring,
            accepted_terms_version=data.accepted_terms_version,
        )
    )


@router.delete("/settings/provider-keys/{provider}", status_code=204)
async def delete_key(provider: str, actor: CurrentActor, db: Db, settings: AppSettings) -> None:
    _refuse_managed(settings, provider)
    await provider_keys.delete_key(db, actor, provider)


@router.post("/settings/provider-keys/{provider}/test")
async def check_provider_key(
    provider: str, actor: CurrentActor, db: Db, settings: AppSettings, transport: TransportDep
) -> dict:
    """E20b · Is the stored key accepted? One free read-only call (list models / read the account):
    nothing is generated or billed. Owner only, like the keys themselves. On Vertex there is no key:
    the call is a token count that proves the app's identity may use the model."""
    actor.admin()
    ratelimit.hit("credential_test", str(actor.workspace_id))  # 429 before any provider call
    if provider in settings.refused_providers - settings.managed_providers:  # Claude: not used
        raise VertexManagedError(
            "this provider is not used on a Vertex instance", provider=provider
        )
    if settings.vertex is not None and provider in settings.managed_providers:
        result, status = await connection_check(settings, provider, None, transport)
        return {"provider": provider, "result": result, "status": status}
    key = await provider_keys.load_for_adapter(
        db, actor, provider, secrets_key=settings.keyring, honour_switch=False
    )
    result, status = await connection_check(settings, provider, key, transport)
    return {"provider": provider, "result": result, "status": status}
