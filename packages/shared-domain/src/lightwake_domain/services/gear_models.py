# SPDX-License-Identifier: AGPL-3.0-or-later
"""The instance's catalogue of spec sheets and the AI search that fills it (ADR-031 §6 bis).

Free first: `lookup` searches the seed and the accepted sheets of the instance. Only when nothing
matches does `request_enrichment` BUDGET a `gear_specs` generation (it never approves). The owner's
approval (`approve_enrichment`) enqueues the `enrich_gear` job; `run_enrichment` is what the worker
runs: claim (committed) -> provider -> outcome (committed) -> a `proposed` sheet. Nothing reaches
the catalogue until `review` accepts it, and regulatory fields without an official source need an
explicit yes.
"""

from collections.abc import Collection
from datetime import UTC, datetime
from decimal import Decimal
from typing import TYPE_CHECKING, Any
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
import structlog

from lightwake_domain import gear as rules
from lightwake_domain import gear_catalog, gear_enrich
from lightwake_domain.ai import tracing
from lightwake_domain.ai.gateway_scope import GatewayCall, use_gateway
from lightwake_domain.ai.generators import GenerationResult
from lightwake_domain.auth import Actor
from lightwake_domain.db import workspace_scope
from lightwake_domain.enums import GenerationKind, GenerationStatus
from lightwake_domain.errors import ConflictError, DomainError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import GearModel, Generation, ProviderKey, Workspace
from lightwake_domain.schemas import (
    GearEnrichIn,
    GearItemIn,
    GearModelProposalIn,
    GearModelReviewIn,
)
from lightwake_domain.services import entitlements, generations, jobs, provider_keys
from lightwake_domain.services.common import audit
from lightwake_domain.services.provider_keys import SecretsKey

if TYPE_CHECKING:  # a runtime import would be circular (specs_researchers -> assistant -> exchange)
    from lightwake_domain.ai.specs_researchers import SpecsResearcher, SpecsResearcherFactory

log = structlog.get_logger()
KIND = GenerationKind.GEAR_SPECS.value

JOB_KIND = "enrich_gear"
PROVIDER_ORDER = ("anthropic", "gemini")
MODEL_KEY_PREFIX = "model:"
STATUSES = ("proposed", "accepted", "rejected")


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _who(actor: Actor) -> str:
    return f"{actor.via}:{actor.user_id}"


# ── Output ──────────────────────────────────────────────────────────────────


def model_out(m: GearModel) -> dict[str, Any]:
    fields = dict(m.fields or {})
    return {
        "id": str(m.id),
        "brand": m.brand,
        "model": m.model,
        "name": f"{m.brand} {m.model}".strip(),
        "category": m.category,
        "status": m.status,
        "specs": dict(m.specs or {}),
        "weight_g": m.weight_g,
        "drone_class": m.drone_class,
        "fields": fields,
        "flags": gear_enrich.flags(fields),
        "sources": list(m.sources or []),
        "query": m.query,
        "origin": m.origin,
        "mode": m.mode,
        "searched_at": _iso(m.searched_at),
        "accepted_at": _iso(m.accepted_at),
        "generation_id": str(m.generation_id) if m.generation_id else None,
        "created_at": _iso(m.created_at),
        "updated_at": _iso(m.updated_at),
        "summary": rules.summary(m.category, dict(m.specs or {}), m.drone_class, m.weight_g),
    }


def generation_out(g: Generation) -> dict[str, Any]:
    return {
        "id": str(g.id),
        "provider": g.provider,
        "model": g.model,
        "kind": g.kind,
        "target": g.target,
        "status": g.status,
        "estimated_cost": float(g.estimated_cost) if g.estimated_cost is not None else None,
        "actual_cost": float(g.actual_cost) if g.actual_cost is not None else None,
        "cost_unit": g.cost_unit,
        "approved_at": _iso(g.approved_at),
        "error": g.error,
    }


# ── Reads ───────────────────────────────────────────────────────────────────


async def _get(session: AsyncSession, actor: Actor, model_id: uuid.UUID | str) -> GearModel:
    try:
        key = model_id if isinstance(model_id, uuid.UUID) else uuid.UUID(str(model_id))
    except ValueError as exc:
        raise NotFoundError("gear model not found") from exc
    m = await session.get(GearModel, key)
    if m is None or m.workspace_id != actor.workspace_id:
        raise NotFoundError("gear model not found")
    return m


async def get_model(session: AsyncSession, actor: Actor, model_id: uuid.UUID | str) -> GearModel:
    actor.read()
    return await _get(session, actor, model_id)


async def list_models(
    session: AsyncSession, actor: Actor, status: str | None = None
) -> list[GearModel]:
    actor.read()
    if status is not None and status not in STATUSES:
        raise ValidationError("unknown status", status=status)
    stmt = select(GearModel).where(GearModel.workspace_id == actor.workspace_id)
    if status:
        stmt = stmt.where(GearModel.status == status)
    rows = await session.execute(
        stmt.order_by(GearModel.created_at.desc()).execution_options(populate_existing=True)
    )
    return list(rows.scalars())


async def _accepted(session: AsyncSession, actor: Actor) -> list[GearModel]:
    rows = await session.execute(
        select(GearModel)
        .where(GearModel.workspace_id == actor.workspace_id, GearModel.status == "accepted")
        .order_by(GearModel.brand, GearModel.model)
    )
    return list(rows.scalars())


def _instance_entry(m: GearModel) -> dict[str, Any]:
    specs = dict(m.specs or {})
    return {
        "key": f"{MODEL_KEY_PREFIX}{m.id}",
        "brand": m.brand,
        "model": m.model,
        "name": f"{m.brand} {m.model}".strip(),
        "category": m.category,
        "specs": specs,
        "weight_g": m.weight_g,
        "drone_class": m.drone_class,
        "source_url": next(
            (e.get("source_url") for e in (m.fields or {}).values() if e.get("official")), None
        ),
        "summary": rules.summary(m.category, specs, m.drone_class, m.weight_g),
        "origin": "instance",
        "model_id": str(m.id),
        "searched_at": _iso(m.searched_at),
    }


def _seed_entry(m: gear_catalog.CatalogModel) -> dict[str, Any]:
    return {
        "key": m.key,
        "brand": m.brand,
        "model": m.model,
        "name": m.name,
        "category": m.category,
        "specs": dict(m.specs),
        "weight_g": m.weight_g,
        "drone_class": m.drone_class,
        "source_url": m.source_url,
        "summary": rules.summary(m.category, dict(m.specs), m.drone_class, m.weight_g),
        "origin": "seed",
        "model_id": None,
        "searched_at": None,
    }


async def search_catalog(
    session: AsyncSession,
    actor: Actor,
    q: str = "",
    category: str | None = None,
    limit: int = 30,
) -> list[dict[str, Any]]:
    """The seed plus the accepted sheets of the instance, instance first. Free, no provider."""
    actor.read()
    words = rules.normalize(q).split()
    mine: list[dict[str, Any]] = []
    for m in await _accepted(session, actor):
        if category and m.category != category:
            continue
        hay = rules.normalize(f"{m.brand} {m.model}")
        if all(w in hay for w in words):
            mine.append(_instance_entry(m))
    taken = {(e["brand"].casefold(), e["model"].casefold()) for e in mine}
    seed = [
        _seed_entry(m)
        for m in gear_catalog.search(q, category, limit)
        if (m.brand.casefold(), m.model.casefold()) not in taken
    ]
    return [*mine, *seed][: max(limit, 0)]


async def lookup(
    session: AsyncSession, actor: Actor, query: str, category: str | None = None
) -> list[dict[str, Any]]:
    """What the seed and the instance already know about `query` (free)."""
    if not query.strip():
        return []
    return await search_catalog(session, actor, query, category)


def item_in_from_model(m: GearModel) -> GearItemIn:
    """A piece to create from an accepted sheet (`catalog_key` = `model:<id>`)."""
    return GearItemIn.model_validate(
        {
            "category": m.category,
            "name": f"{m.brand} {m.model}".strip(),
            "brand": m.brand or None,
            "model": m.model or None,
            "catalog_key": f"{MODEL_KEY_PREFIX}{m.id}",
            "specs": {k: v for k, v in (m.specs or {}).items() if k != "latest_firmware"},
            "drone_class": m.drone_class,
            "weight_g": m.weight_g,
        }
    )


async def accepted_by_key(session: AsyncSession, actor: Actor, key: str) -> GearModel | None:
    """The accepted sheet behind a `model:<id>` catalogue key, None when the key is another kind."""
    if not key.startswith(MODEL_KEY_PREFIX):
        return None
    try:
        m = await _get(session, actor, key[len(MODEL_KEY_PREFIX) :])
    except NotFoundError:
        return None
    return m if m.status == "accepted" else None


async def latest_firmware_index(session: AsyncSession, actor: Actor) -> dict[str, str]:
    """{"model:<id>" | "<brand>|<model>" (lower): latest firmware} of the accepted sheets that have
    one, for the `firmware_outdated` alert."""
    out: dict[str, str] = {}
    for m in await _accepted(session, actor):
        latest = (m.specs or {}).get("latest_firmware")
        value = latest.get("value") if isinstance(latest, dict) else None
        if value:
            out[f"{MODEL_KEY_PREFIX}{m.id}"] = str(value)
            out[f"{m.brand.casefold()}|{m.model.casefold()}"] = str(value)
    return out


# ── Availability and budgeting ──────────────────────────────────────────────


async def _key_providers(session: AsyncSession, actor: Actor) -> list[str]:
    """Which providers have a key (names only), readable by any member."""
    rows = await session.execute(
        select(ProviderKey.provider).where(ProviderKey.workspace_id == actor.workspace_id)
    )
    return list(rows.scalars())


def _model(provider: str, research_model: str | None) -> str | None:
    """The Gemini model that prices the search (Vertex only); Claude has its own constants."""
    return research_model if provider == "gemini" else None


async def availability(
    session: AsyncSession,
    actor: Actor,
    *,
    network_enabled: bool,
    category: str | None = None,
    now: datetime | None = None,
    managed_providers: frozenset[str] = frozenset(),
    research_model: str | None = None,
) -> dict[str, Any]:
    """{available, reason, provider, estimate, unit}. reason: network_off | no_key | cap_reached.
    Anthropic when the workspace has its key, else Gemini."""
    actor.read()
    keys = await _key_providers(session, actor)
    if managed_providers:  # a Vertex instance: Gemini by identity, Claude and its keys not used
        keys = [*(k for k in keys if k not in ("anthropic", "gemini")), *managed_providers]
    provider = next((p for p in PROVIDER_ORDER if p in keys), None)
    estimate = (
        float(gear_enrich.estimate(provider, _model(provider, research_model)))
        if provider
        else None
    )
    out: dict[str, Any] = {
        "available": False,
        "reason": None,
        "provider": provider,
        "estimate": estimate,
        "unit": generations.CAP_UNIT,
        "category": category,
    }
    if not network_enabled:
        out["reason"] = "network_off"
        return out
    if provider is None:
        out["reason"] = "no_key"
        return out
    ws = await session.get(Workspace, actor.workspace_id)
    cap = ((ws.settings if ws else None) or {}).get("monthly_cap_usd")
    if cap is not None:
        spent = await generations.monthly_spend(session, actor, now)
        if spent + gear_enrich.estimate(provider, _model(provider, research_model)) > Decimal(
            str(cap)
        ):
            out["reason"] = "cap_reached"
            return out
    out["available"] = True
    return out


async def request_enrichment(
    session: AsyncSession,
    actor: Actor,
    data: GearEnrichIn,
    *,
    make_researcher: SpecsResearcherFactory,
    network_enabled: bool,
    managed_providers: frozenset[str] = frozenset(),
    research_model: str | None = None,
) -> dict[str, Any]:
    """Looks first (free); only when nothing matches budgets a `gear_specs` generation.

    Returns {"found": [...]} when the seed or the instance knows it, else {"found": [],
    "generation": Generation, "estimate": float, "provider": str}. It NEVER approves anything.
    Raises ConflictError(reason=...) when the search is unavailable."""
    actor.write()
    query = data.query.strip()
    category = data.category.value if data.category else None
    model_row: GearModel | None = None
    if data.mode == "firmware":
        if data.model_id is None:
            raise ValidationError("firmware mode needs the accepted model to check")
        model_row = await _get(session, actor, data.model_id)
        if model_row.status != "accepted":
            raise ConflictError("only an accepted model can be checked for firmware")
        query = f"{model_row.brand} {model_row.model}".strip() or query
        category = model_row.category
    elif not data.force:
        found = await lookup(session, actor, query, category)
        if found:
            return {"found": found}
    avail = await availability(
        session,
        actor,
        network_enabled=network_enabled,
        category=category,
        managed_providers=managed_providers,
        research_model=research_model,
    )
    if not avail["available"]:
        raise ConflictError("the AI spec search is unavailable", reason=avail["reason"])
    researcher = make_researcher(avail["provider"], None)
    params = {"query": query, "category": category, "mode": data.mode}
    target = {
        "gear_model_query": query,
        "category": category,
        "mode": data.mode,
        "model_id": str(model_row.id) if model_row else None,
    }
    gen = await generations.budget(
        session, actor, GenerationKind.GEAR_SPECS, target, params, researcher
    )
    await session.refresh(gen)
    return {
        "found": [],
        "generation": gen,
        "estimate": float(gen.estimated_cost or 0),
        "provider": gen.provider,
    }


async def _gear_generation(
    session: AsyncSession, actor: Actor, generation_id: uuid.UUID
) -> Generation:
    gen = await generations.get_generation(session, actor, generation_id)
    if gen.kind != KIND:
        raise NotFoundError("generation not found")
    return gen


async def approve_enrichment(
    session: AsyncSession,
    actor: Actor,
    generation_id: uuid.UUID,
    now: datetime | None = None,
    *,
    managed: Collection[str],
) -> Generation:
    """The explicit yes (cap-checked) and the job that runs it, in one transaction."""
    actor.write()
    await _gear_generation(session, actor, generation_id)
    gen = await generations.approve(session, actor, generation_id, now, managed=managed)
    await jobs.enqueue(session, actor, JOB_KIND, {"generation_id": str(gen.id)})
    return gen


async def discard_enrichment(
    session: AsyncSession, actor: Actor, generation_id: uuid.UUID
) -> Generation:
    actor.write()
    await _gear_generation(session, actor, generation_id)
    return await generations.discard(session, actor, generation_id)


async def enrichment_status(
    session: AsyncSession, actor: Actor, generation_id: uuid.UUID
) -> dict[str, Any]:
    """For polling: the generation and the sheet it produced (when it has)."""
    actor.read()
    gen = await _gear_generation(session, actor, generation_id)
    await session.refresh(gen)
    model = (
        await session.execute(
            select(GearModel)
            .where(GearModel.workspace_id == actor.workspace_id, GearModel.generation_id == gen.id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    return {
        "generation": generation_out(gen),
        "model_id": str(model.id) if model else None,
        "model": model_out(model) if model else None,
    }


# ── The worker's side ───────────────────────────────────────────────────────


def _result_of(r: Any, call: GatewayCall | None = None) -> GenerationResult:
    """The generation's result. When the gateway priced every response of the call, its total is
    the actual cost (so `finish_run` settles it) and its call id the external id; otherwise the
    researcher's own estimate stays."""
    cost, ids = r.actual_cost, {}
    if call is not None and (total := call.total()) is not None:
        cost = total
        if call.call_ids:
            ids["litellm_call_id"] = call.call_ids[0]
    return GenerationResult(
        content=b"", mime="application/json", actual_cost=cost, model=r.model, external_ids=ids
    )


async def run_enrichment(
    session: AsyncSession,
    scope: async_sessionmaker[AsyncSession],
    actor: Actor,
    generation_id: uuid.UUID,
    make_researcher: SpecsResearcherFactory,
    *,
    secrets_key: SecretsKey,
    network_enabled: bool,
    managed_providers: frozenset[str] = frozenset(),
) -> dict[str, Any]:
    """Runs one APPROVED `gear_specs` generation. Never double-spends:

    * the claim (`running`) is committed in its own transaction BEFORE the provider is called;
    * after the claim nothing raises: a provider or parse failure is recorded as failed/completed
      and returned, so a retried job finds a generation that is no longer `approved` and skips;
    * the outcome (and so the real cost) is committed before the sheet is stored."""
    actor.write()
    gen = await session.get(Generation, generation_id)
    if gen is None or gen.workspace_id != actor.workspace_id or gen.kind != KIND:
        return {"skipped": "generation not found"}
    if gen.status != GenerationStatus.APPROVED:
        return {"skipped": str(gen.status)}
    params = dict(gen.params or {})
    target = dict(gen.target or {})
    provider_name = gen.provider
    researcher: SpecsResearcher | None = None
    refusal: str | None = None
    if not network_enabled:
        refusal = "AI network access is disabled on this instance"
    elif managed_providers and provider_name not in managed_providers:
        refusal = f"{provider_name} is not used on this instance"
    else:
        try:
            key = (
                None
                if provider_name in managed_providers
                else await provider_keys.load_for_adapter(
                    session, actor, provider_name, secrets_key=secrets_key
                )
            )
            researcher = make_researcher(provider_name, key)
        except DomainError as exc:
            refusal = f"{type(exc).__name__}: {exc}"
    async with workspace_scope(scope, actor.workspace_id) as s:
        await generations.claim_run(s, actor, generation_id)  # committed on exit
    if researcher is None:
        async with workspace_scope(scope, actor.workspace_id) as s:
            await generations.finish_run(s, actor, generation_id, None, refusal)
        return {"failed": refusal}

    result = None
    error: str | None = None
    with tracing.generation_span(
        provider=gen.provider,
        model=gen.model or "",
        kind=str(gen.kind),
        generation_id=str(gen.id),
        project_id=str(gen.project_id or ""),
        person_id=str(actor.user_id),
        estimated_cost=gen.estimated_cost,
        cost_unit=gen.cost_unit,
    ) as span:
        # the workspace's own gateway key, if the edition gives one; the instance key otherwise
        call = await entitlements.gateway_call(actor.workspace_id, str(actor.user_id))
        try:
            with use_gateway(call):
                result = await researcher.research(
                    str(params.get("query", "")),
                    params.get("category"),
                    str(params.get("mode", "specs")),
                )
        except Exception as exc:  # recorded, not raised: the failure must survive the transaction
            error = f"{type(exc).__name__}: {exc}"
            span.set(**{"error.type": type(exc).__name__})
    async with workspace_scope(scope, actor.workspace_id) as s:
        await generations.finish_run(
            s,
            actor,
            generation_id,
            _result_of(result, call) if result else None,
            error,
            span.trace_id,
        )
    if result is None:
        return {"failed": error}

    try:
        async with workspace_scope(scope, actor.workspace_id) as s:
            stored = await _store_result(s, actor, generation_id, target, result)
    except Exception as exc:  # the cost is recorded; the sheet could not be
        log.warning("gear.enrich.store_failed", generation_id=str(generation_id), error=str(exc))
        return {"failed_to_store": f"{type(exc).__name__}: {exc}"}
    return stored


async def _store_result(
    s: AsyncSession,
    actor: Actor,
    generation_id: uuid.UUID,
    target: dict[str, Any],
    result: Any,
) -> dict[str, Any]:
    gen = await s.get(Generation, generation_id)
    assert gen is not None
    now = datetime.now(UTC)
    sources = list(result.sources)
    if target.get("mode") == "firmware":
        fw = gear_enrich.parse_firmware(result.fields_json)
        if fw is None or not target.get("model_id"):
            gen.error = "no_fields"
            return {"fields": 0}
        model = await _get(s, actor, str(target["model_id"]))
        entry = {
            "value": fw.value,
            "source_url": fw.source_url,
            "searched_at": now.isoformat(),
        }
        model.specs = {**(model.specs or {}), "latest_firmware": entry}
        audit(s, actor, "gear_model.firmware", str(model.id), version=fw.value)
        return {"model_id": str(model.id), "latest_firmware": fw.value}

    brand, name, found_category = gear_enrich.parse_identity(result.fields_json)
    category = found_category or target.get("category") or "accessory"
    fields = gear_enrich.apply_sources(
        gear_enrich.parse_research(result.fields_json, brand=brand, category=category), sources
    )
    if not fields:
        gen.error = "no_fields"
        return {"fields": 0}
    row = GearModel(
        workspace_id=actor.workspace_id,
        brand=brand,
        model=name or str(target.get("gear_model_query") or ""),
        category=category,
        status="proposed",
        fields=gear_enrich.as_fields(fields),
        sources=sources,
        query=str(target.get("gear_model_query") or ""),
        origin="ai_search",
        mode="specs",
        searched_at=now,
        generation_id=generation_id,
    )
    s.add(row)
    await s.flush()
    audit(s, actor, "gear_model.proposed", str(row.id), fields=len(fields), origin="ai_search")
    return {"model_id": str(row.id), "fields": len(fields)}


# ── Review ──────────────────────────────────────────────────────────────────


def _materialise(
    fields: dict[str, dict[str, Any]],
) -> tuple[dict[str, Any], int | None, str | None]:
    specs = {n: e["value"] for n, e in fields.items() if n not in gear_enrich.COLUMN_FIELDS}
    weight = fields.get("weight_g", {}).get("value")
    cls = fields.get("drone_class", {}).get("value")
    return specs, int(weight) if weight is not None else None, str(cls) if cls else None


async def review(
    session: AsyncSession, actor: Actor, model_id: uuid.UUID | str, data: GearModelReviewIn
) -> GearModel:
    """Accepts a proposed sheet, with the owner's corrections. A regulatory field (weight, MTOM,
    class) that is not from an official source is refused unless `accept_unofficial_regulatory`;
    accepting it then leaves `accepted_unofficial: true` on the field."""
    actor.write()
    m = await _get(session, actor, model_id)
    if m.status != "proposed":
        raise ConflictError("only a proposed sheet can be reviewed", status=m.status)
    allowed = gear_enrich.allowed_fields(m.category)
    fields: dict[str, dict[str, Any]] = {n: dict(e) for n, e in (m.fields or {}).items()}
    for name, raw in data.fields.items():
        if name not in allowed:
            raise ValidationError("field not allowed for this category", field=name)
        if raw is None:
            fields.pop(name, None)
            continue
        try:
            value = gear_enrich.validate_value(name, raw)
        except ValueError as exc:
            raise ValidationError(str(exc), field=name) from exc
        old = fields.get(name)
        if old is not None and old.get("value") == value:
            continue  # unchanged: it keeps its source
        fields[name] = {
            "value": value,
            "source_url": None,
            "official": False,
            "confidence": "low",
            "edited": True,
        }
    if not fields:
        raise ValidationError("a sheet needs at least one field")
    red = sorted(gear_enrich.flags(fields))
    if red:
        if not data.accept_unofficial_regulatory:
            raise ValidationError(
                "regulatory fields without an official source need explicit acceptance",
                fields=red,
            )
        for name in red:
            fields[name]["accepted_unofficial"] = True
    brand = (data.brand if data.brand is not None else m.brand).strip()
    name_ = (data.model if data.model is not None else m.model).strip()
    if not brand or not name_:
        raise ValidationError("a sheet needs a brand and a model")
    clash = (
        await session.execute(
            select(GearModel.id).where(
                GearModel.workspace_id == actor.workspace_id,
                GearModel.status == "accepted",
                GearModel.id != m.id,
                GearModel.brand.ilike(brand),
                GearModel.model.ilike(name_),
            )
        )
    ).first()
    if clash is not None:
        raise ConflictError("this model is already in the catalogue", brand=brand, model=name_)
    m.brand, m.model = brand, name_
    m.fields = fields
    m.specs, m.weight_g, m.drone_class = _materialise(fields)
    m.status = "accepted"
    m.accepted_at = datetime.now(UTC)
    m.accepted_by = _who(actor)
    await session.flush()
    audit(session, actor, "gear_model.accepted", str(m.id), unofficial=",".join(red))
    return m


async def reject(session: AsyncSession, actor: Actor, model_id: uuid.UUID | str) -> GearModel:
    actor.write()
    m = await _get(session, actor, model_id)
    if m.status != "proposed":
        raise ConflictError("only a proposed sheet can be rejected", status=m.status)
    m.status = "rejected"
    await session.flush()
    audit(session, actor, "gear_model.rejected", str(m.id))
    return m


async def propose_from_mcp(
    session: AsyncSession, actor: Actor, data: GearModelProposalIn
) -> GearModel:
    """A sheet Claude researched with its own connectors: stored `proposed`, origin `mcp`, no
    generation and no spend. Repeating the same brand + model replaces the open proposal."""
    actor.write()
    category = data.category.value
    allowed = gear_enrich.allowed_fields(category)
    brand = data.brand.strip()
    fields: dict[str, dict[str, Any]] = {}
    sources: list[dict[str, str]] = []
    for name, entry in data.fields.items():
        if name not in allowed:
            raise ValidationError("field not allowed for this category", field=name)
        try:
            value = gear_enrich.validate_value(name, entry.value)
        except ValueError as exc:
            raise ValidationError(str(exc), field=name) from exc
        url = entry.source_url
        official = gear_enrich.is_official(url, brand)
        fields[name] = {
            "value": value,
            "source_url": url,
            "official": official,
            "confidence": entry.confidence,
        }
        if url and all(s["url"] != url for s in sources):
            sources.append({"url": url, "title": ""})
    existing = (
        await session.execute(
            select(GearModel).where(
                GearModel.workspace_id == actor.workspace_id,
                GearModel.status == "proposed",
                GearModel.origin == "mcp",
                GearModel.brand.ilike(brand),
                GearModel.model.ilike(data.model.strip()),
            )
        )
    ).scalar_one_or_none()
    now = datetime.now(UTC)
    if existing is None:
        existing = GearModel(
            workspace_id=actor.workspace_id,
            brand=brand,
            model=data.model.strip(),
            origin="mcp",
            status="proposed",
        )
        session.add(existing)
    existing.category = category
    existing.fields = fields
    existing.sources = sources
    existing.query = data.query
    existing.mode = "specs"
    existing.searched_at = now
    await session.flush()
    await session.refresh(existing)
    audit(session, actor, "gear_model.proposed", str(existing.id), origin="mcp")
    return existing
