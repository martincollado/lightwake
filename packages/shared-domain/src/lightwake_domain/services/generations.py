# SPDX-License-Identifier: AGPL-3.0-or-later
"""Paid generations (ADR-013, ADR-024): budgeted -> approved -> running -> completed/failed.

- `budget` records an estimate; it spends nothing and calls nothing.
- `approve` is the explicit yes (editor and above) and enforces the workspace monthly cap
  (`workspace.settings["monthly_cap_usd"]`; absent means no cap, 0 blocks everything).
- `claim_run` / `finish_run` bracket the provider call. The claim is a conditional UPDATE
  (`approved -> running ... RETURNING`), so only one caller can win, and the caller MUST commit
  it before calling the provider: a rollback after a paid call would otherwise put the row back
  to `approved` and allow a second paid call. `execute` does this with its own transactions.
- `run` is the single-transaction convenience (claim + provider + finish in one session). It is
  safe against concurrent callers (the claim takes the row lock) but NOT against a later
  rollback of the caller's transaction; use `execute` wherever a request can fail afterwards.
  A provider failure is recorded, not raised, so the record survives the transaction.
- Batches (E24): `budget_batch` makes N budgeted generations that share a `batch_id` (kept in
  each row's `target` with `batch_index` and `batch_size`). `approve_batch` is ONE explicit yes
  for the batch (or just its first image, the test), cap-checked for all of it or none.
  Running what is approved is queued: `generation_runs` (one worker job per generation, E2E-08);
  it never approves anything. Nothing here runs by itself.
- Sets (E18): `approve_set` / `discard_set` do the same for any generations of one project picked
  by id (voices and music budgeted one by one have no batch). Same rules: one yes for the set, all
  of it or none; running (queued, `generation_runs.enqueue_set`) approves nothing.
- `register_external` stores what Claude generated with its own connectors (ADR-006).
- Metering (ADR-046): `approve` / `approve_batch` hand the estimate to `get_extensions().metering`
  (Community charges nothing; Cloud takes credits for AI the instance serves, never for the
  workspace's own key). `managed` is the set of providers the instance serves, which only the API
  layer knows, so it is required: forgetting it would hand out free AI. A denial raises
  `EntitlementDeniedError` and approves nothing; discarding what was approved, or a run that fails,
  refunds it (idempotent).
"""

import base64
from collections.abc import Awaitable, Callable, Collection, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
import structlog

from lightwake_domain import frame_styles, live
from lightwake_domain.ai import tracing
from lightwake_domain.ai.gateway_scope import use_gateway
from lightwake_domain.ai.generators import GenerationResult, Generator
from lightwake_domain.auth import Actor
from lightwake_domain.db import workspace_scope
from lightwake_domain.enums import AssetKind, AssetOrigin, GenerationKind, GenerationStatus, Role
from lightwake_domain.errors import (
    BudgetError,
    ConflictError,
    DomainError,
    NotFoundError,
    ValidationError,
)
from lightwake_domain.logsafe import redact
from lightwake_domain.persistence.models import Asset, Generation, Project, Shot, Workspace
from lightwake_domain.services import access, audio, entitlements, media, notifications, spend
from lightwake_domain.services.common import audit, get_project, get_shot_by_code
from lightwake_domain.storage import Storage as Store

_log = structlog.get_logger(__name__)

_ASSET_KIND = {
    GenerationKind.IMAGE: AssetKind.FRAME,
    GenerationKind.VOICE: AssetKind.VOICE,
    GenerationKind.MUSIC: AssetKind.MUSIC,
    GenerationKind.SFX: AssetKind.SFX,
}
_COUNTED = (GenerationStatus.APPROVED, GenerationStatus.RUNNING, GenerationStatus.COMPLETED)
MAX_BATCH_SHOTS = 24
MAX_STYLE_REFERENCES = 3  # what the image model accepts alongside the prompt
CAP_UNIT = "USD"  # the unit `monthly_cap_usd` is expressed in


def _month_start(now: datetime) -> datetime:
    return now.astimezone(UTC).replace(day=1, hour=0, minute=0, second=0, microsecond=0)


def _who(actor: Actor) -> str:
    return f"{actor.via}:{actor.user_id}"


async def _announce(session: AsyncSession, actor: Actor, gens: Sequence[Generation]) -> None:
    """One live event per project the generations belong to (a generation may have none)."""
    by_project: dict[uuid.UUID, list[uuid.UUID]] = {}
    for gen in gens:
        if gen.project_id is not None:
            by_project.setdefault(gen.project_id, []).append(gen.id)
    for project_id, ids in by_project.items():
        await live.emit(session, project_id, live.GENERATIONS, ids, actor)


async def _get(
    session: AsyncSession, actor: Actor, generation_id: uuid.UUID, need: Role = Role.EDITOR
) -> Generation:
    """The row, if the actor sees its project (a generation with no project, a gear sheet, is the
    workspace's). Every caller but `get_generation` writes, so the default is `editor`."""
    gen = await session.get(Generation, generation_id)
    if gen is None or gen.workspace_id != actor.workspace_id:
        raise NotFoundError("generation not found")
    await access.require_row(session, actor, gen.project_id, need, what="generation")
    return gen


async def get_generation(
    session: AsyncSession, actor: Actor, generation_id: uuid.UUID
) -> Generation:
    actor.read()
    return await _get(session, actor, generation_id, Role.VIEWER)


async def monthly_spend(
    session: AsyncSession, actor: Actor, now: datetime | None = None
) -> Decimal:
    """Actual cost where known, else the estimate, of everything approved this month."""
    actor.read()
    start = _month_start(now or datetime.now(UTC))
    spent = (
        await session.execute(
            select(
                func.coalesce(
                    func.sum(func.coalesce(Generation.actual_cost, Generation.estimated_cost)), 0
                )
            ).where(
                Generation.workspace_id == actor.workspace_id,
                Generation.cost_unit == CAP_UNIT,  # other units are not comparable to the cap
                Generation.approved_at >= start,
                (Generation.status.in_([s.value for s in _COUNTED]))
                | (
                    (Generation.status == GenerationStatus.FAILED)
                    & Generation.actual_cost.is_not(None)
                ),
            )
        )
    ).scalar_one()
    return Decimal(spent)


async def budget(
    session: AsyncSession,
    actor: Actor,
    kind: str,
    target: dict[str, Any],
    params: dict[str, Any],
    provider: Generator,
    project_ref: str | None = None,
) -> Generation:
    """Estimates and records. Status `budgeted`; nothing is spent or sent."""
    actor.write()
    kind = GenerationKind(kind).value
    if provider.kind != kind:
        raise ValidationError("generator does not make this kind", kind=kind)
    project = (
        await get_project(session, actor, project_ref, need=Role.EDITOR) if project_ref else None
    )
    project_id = project.id if project else None
    await audio.check_generation_target(session, project_id, kind, target)
    if project is not None and kind == GenerationKind.IMAGE.value and target.get("shot"):
        params = _styled(project, params)
    est = provider.estimate(params)
    gen = Generation(
        workspace_id=actor.workspace_id,
        project_id=project_id,
        provider=provider.provider,
        # an adapter that lets the params pick the model says which one it priced
        model=str(est.detail.get("model") or provider.model),
        kind=kind,
        target=target,
        params=params,
        estimated_cost=est.cost,
        cost_unit=est.unit,
        status=GenerationStatus.BUDGETED,
    )
    session.add(gen)
    await session.flush()
    audit(session, actor, "generation.budgeted", str(gen.id), cost=est.cost, provider=gen.provider)
    await _announce(session, actor, [gen])
    return gen


async def _lock_workspace(session: AsyncSession, actor: Actor) -> Workspace:
    """Serialises approvals per workspace so two yeses cannot both squeeze under the cap."""
    return (
        await session.execute(
            # FOR NO KEY UPDATE, not FOR UPDATE: a metering extension charges from its own connection
            # into tables with a foreign key to workspaces, which needs FOR KEY SHARE on this row.
            select(Workspace)
            .where(Workspace.id == actor.workspace_id)
            .with_for_update(key_share=True)
        )
    ).scalar_one()


async def _check_cap(
    session: AsyncSession,
    actor: Actor,
    ws: Workspace,
    unit: str,
    estimate: Decimal,
    now: datetime | None,
) -> None:
    """BudgetError when approving `estimate` more would pass the monthly cap."""
    cap = (ws.settings or {}).get("monthly_cap_usd")
    if cap is None:
        return
    if unit != CAP_UNIT:
        raise BudgetError("cannot check the monthly cap against a non-USD estimate", unit=unit)
    spent = await monthly_spend(session, actor, now)
    if spent + estimate > Decimal(str(cap)):
        raise BudgetError(
            "monthly cap exceeded", cap=str(cap), spent=str(spent), estimate=str(estimate)
        )


async def _charge(gen: Generation, actor: Actor, managed: Collection[str]) -> None:
    assert gen.estimated_cost is not None
    await entitlements.charge_generation(
        workspace_id=actor.workspace_id,
        generation_id=gen.id,
        provider=gen.provider,
        kind=str(gen.kind),
        estimated_cost=gen.estimated_cost,
        cost_unit=gen.cost_unit,
        managed=managed,
    )


async def approve(
    session: AsyncSession,
    actor: Actor,
    generation_id: uuid.UUID,
    now: datetime | None = None,
    *,
    managed: Collection[str],
) -> Generation:
    """The explicit yes. Fails with BudgetError over the monthly cap or without an estimate, and
    with EntitlementDeniedError when the metering refuses (no credits)."""
    actor.write()
    gen = await _get(session, actor, generation_id)
    if gen.status != GenerationStatus.BUDGETED:
        raise ConflictError("generation is not waiting for approval", status=gen.status)
    if gen.estimated_cost is None:
        raise BudgetError("cannot approve a generation without an estimate")
    ws = await _lock_workspace(session, actor)
    # the status was read before the lock: another approve/discard may have won in between
    await session.refresh(gen)
    if gen.status != GenerationStatus.BUDGETED:
        raise ConflictError("generation is not waiting for approval", status=gen.status)
    await spend.check_may_spend(session, actor, ws, gen.estimated_cost, now=now)
    await _check_cap(session, actor, ws, gen.cost_unit, gen.estimated_cost, now)
    await _charge(gen, actor, managed)  # last gate: nothing below can refuse
    gen.status = GenerationStatus.APPROVED
    gen.approved_at = now or datetime.now(UTC)
    gen.approved_by = _who(actor)
    audit(session, actor, "generation.approved", str(gen.id), cost=gen.estimated_cost)
    await notifications.settle_requests(session, actor, gen.id, "approved")
    await _announce(session, actor, [gen])
    return gen


async def discard(session: AsyncSession, actor: Actor, generation_id: uuid.UUID) -> Generation:
    actor.write()
    await _get(session, actor, generation_id)  # NotFoundError first, outside the lock
    # read again FOR UPDATE: a worker's claim_run (a conditional update) waits for this, or this
    # waits for it and sees `running`; never a refund for a call the provider is making
    gen = (
        await session.execute(
            select(Generation)
            .where(Generation.id == generation_id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one()
    if gen.status not in (GenerationStatus.BUDGETED, GenerationStatus.APPROVED):
        raise ConflictError("generation can no longer be discarded", status=gen.status)
    if gen.status == GenerationStatus.APPROVED:  # it was charged when approved
        await entitlements.refund_generation(actor.workspace_id, gen.id)
    gen.status = GenerationStatus.DISCARDED
    audit(session, actor, "generation.discarded", str(gen.id))
    await notifications.settle_requests(session, actor, gen.id, "rejected")
    await _announce(session, actor, [gen])
    return gen


async def claim_run(session: AsyncSession, actor: Actor, generation_id: uuid.UUID) -> Generation:
    """Atomically moves an approved generation to `running`; exactly one caller can win.

    The caller must COMMIT this transaction before calling the provider (see module docs).
    Raises BudgetError when the generation is not (or no longer) approved.
    """
    actor.write()
    claimed = (
        await session.execute(
            update(Generation)
            .where(
                Generation.id == generation_id,
                Generation.workspace_id == actor.workspace_id,
                Generation.status == GenerationStatus.APPROVED,
                Generation.approved_at.is_not(None),
            )
            .values(status=GenerationStatus.RUNNING)
            .returning(Generation.id)
        )
    ).scalar_one_or_none()
    if claimed is None:
        gen = await _get(session, actor, generation_id)  # NotFoundError if it is not ours
        raise BudgetError("only approved generations can run", status=gen.status)
    gen = await _get(session, actor, generation_id)
    await session.refresh(gen)
    audit(session, actor, "generation.running", str(gen.id))
    await _announce(session, actor, [gen])
    return gen


async def finish_run(
    session: AsyncSession,
    actor: Actor,
    generation_id: uuid.UUID,
    result: GenerationResult | None,
    error: str | None = None,
    trace_id: str | None = None,
) -> Generation:
    """Records the outcome of a claimed generation (completed, or failed with the error).
    `trace_id` is the call's trace in Lens (failures too), when tracing is on."""
    actor.write()
    gen = await _get(session, actor, generation_id)
    await session.refresh(gen)
    if gen.status != GenerationStatus.RUNNING:
        raise ConflictError("generation is not running", status=gen.status)
    gen.trace_id = trace_id or None
    if result is None:
        gen.status = GenerationStatus.FAILED
        gen.error = redact(error or "unknown error")[:500]
        # nothing was delivered. Best effort: the failure below must be recorded whatever happens
        await entitlements.refund_generation(actor.workspace_id, gen.id, best_effort=True)
        audit(session, actor, "generation.failed", str(gen.id))
        await _announce(session, actor, [gen])
        return gen
    gen.status = GenerationStatus.COMPLETED
    gen.external_ids = result.external_ids
    gen.actual_cost = result.actual_cost if result.actual_cost is not None else gen.estimated_cost
    gen.model = result.model or gen.model
    audit(session, actor, "generation.completed", str(gen.id), cost=gen.actual_cost)
    if result.actual_cost is not None:
        # the real cost replaces the estimate charged at approval (a no-op where nothing was charged)
        await entitlements.settle_generation(
            workspace_id=actor.workspace_id,
            generation_id=gen.id,
            actual_cost=result.actual_cost,
            cost_unit=gen.cost_unit,
            request_id=(result.external_ids or {}).get("litellm_call_id"),
        )
    await _announce(session, actor, [gen])
    return gen


async def release_run(
    session: AsyncSession, actor: Actor, generation_id: uuid.UUID, trace_id: str | None = None
) -> bool:
    """Puts a claimed generation back to `approved` after a call the provider refused WITHOUT doing
    the work (HTTP 429 or 5xx), so the queue can try again later (E2E-08). Nothing is refunded and
    nothing is charged: the approval and its reservation under the monthly cap stand, and the next
    claim pays nothing more. False when the row is no longer `running`."""
    actor.write()
    released = (
        await session.execute(
            update(Generation)
            .where(
                Generation.id == generation_id,
                Generation.workspace_id == actor.workspace_id,
                Generation.status == GenerationStatus.RUNNING,
            )
            .values(status=GenerationStatus.APPROVED, trace_id=trace_id or None)
            .returning(Generation.id)
        )
    ).scalar_one_or_none()
    if released is None:
        return False
    gen = await _get(session, actor, generation_id)
    audit(session, actor, "generation.released", str(gen.id))
    await _announce(session, actor, [gen])
    return True


@dataclass(frozen=True)
class ProviderCall:
    """What one call to a provider gave: the result, or the error and the HTTP status the provider
    answered with (None when it never answered: a timeout or a dropped connection, whose outcome is
    unknown)."""

    result: GenerationResult | None
    error: str | None
    trace_id: str
    status: int | None = None


def provider_status(exc: BaseException) -> int | None:
    """The HTTP status a provider error carries (`ProviderError(..., status=...)`), if any."""
    status = getattr(exc, "context", {}).get("status") if isinstance(exc, DomainError) else None
    return status if isinstance(status, int) else None


async def call_provider(
    provider: Generator, params: dict[str, Any], gen: Generation, actor: Actor
) -> ProviderCall:
    result, error, trace_id, status = await _call_provider_raw(provider, params, gen, actor)
    return ProviderCall(result, error, trace_id, status)


async def _call_provider(
    provider: Generator, params: dict[str, Any], gen: Generation, actor: Actor
) -> tuple[GenerationResult | None, str | None, str]:
    """Calls the provider inside a `generate_content` span (a no-op with tracing off). Returns the
    result, the error and the trace id."""
    result, error, trace_id, _ = await _call_provider_raw(provider, params, gen, actor)
    return result, error, trace_id


async def _call_provider_raw(
    provider: Generator, params: dict[str, Any], gen: Generation, actor: Actor
) -> tuple[GenerationResult | None, str | None, str, int | None]:
    with tracing.generation_span(
        provider=gen.provider,
        # the model the generation was budgeted with (a voice picks its own), else the adapter's
        model=gen.model or provider.model or "",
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
                result = await provider.generate(params)
        except Exception as exc:  # recorded, not raised: the failure must survive the transaction
            span.set(**{"error.type": type(exc).__name__})
            return None, f"{type(exc).__name__}: {exc}", span.trace_id, provider_status(exc)
        span.set(
            **{
                "lightwake.cost.actual": float(result.actual_cost)
                if result.actual_cost is not None
                else None,
                "gen_ai.response.model": result.model,
            }
        )
        return result, None, span.trace_id, None


def _check_provider(gen: Generation, provider: Generator) -> None:
    if provider.provider != gen.provider or provider.kind != gen.kind:
        raise ValidationError("generator does not match the budgeted generation")


async def run(
    session: AsyncSession, actor: Actor, generation_id: uuid.UUID, provider: Generator
) -> tuple[Generation, GenerationResult | None]:
    """Claim, call the provider and record, all in the caller's transaction.

    Concurrent callers are serialised by the claim, but if the caller's transaction later rolls
    back the row returns to `approved`. Prefer `execute`, which commits the claim first."""
    gen = await _get(session, actor, generation_id)
    _check_provider(gen, provider)
    gen = await claim_run(session, actor, generation_id)
    result, error, trace_id = await _call_provider(provider, gen.params, gen, actor)
    gen = await finish_run(session, actor, generation_id, result, error, trace_id)
    return gen, result


async def execute(
    session: AsyncSession,
    actor: Actor,
    storage: Store,
    generation_id: uuid.UUID,
    make_provider: Callable[[Generation], Awaitable[Generator]],
    scope: async_sessionmaker[AsyncSession],
) -> tuple[Generation, Asset | None]:
    """Runs an approved generation and keeps the bytes as an asset (provider URLs expire).

    The claim (`running`) and the outcome are committed in their own short transactions taken
    from `scope` (app role, bound to the actor's workspace), so neither a concurrent request nor
    a failure while storing the asset can lead to a second paid call. `session` is only used for
    what follows (asset and frame), and may roll back without un-recording the spend.

    An image with `target.shot` also becomes a new frame version of that shot."""
    actor.write()
    gen = await _get(session, actor, generation_id)
    if gen.status != GenerationStatus.APPROVED:
        raise BudgetError("only approved generations can run", status=gen.status)
    prepared = await prepare_run(session, actor, storage, gen)
    provider = await make_provider(gen)
    _check_provider(gen, provider)

    async with workspace_scope(scope, actor.workspace_id) as s:
        claimed = await claim_run(s, actor, generation_id)
        params = prepared.params(claimed)
    # committed: from here on a second caller is refused, whatever happens to this request
    result, error, trace_id = await _call_provider(provider, params, gen, actor)
    async with workspace_scope(scope, actor.workspace_id) as s:
        await finish_run(s, actor, generation_id, result, error, trace_id)

    await session.refresh(gen)
    if result is None:
        return gen, None
    return gen, await keep_result(session, actor, storage, gen, prepared, result)


@dataclass(frozen=True)
class PreparedRun:
    """What a run checked and read BEFORE the claim, so a bad target or a missing reference fails
    while nothing is spent yet."""

    project: Project | None
    shot: str | None
    reference_images: list[dict[str, str]]

    def params(self, claimed: Generation) -> dict[str, Any]:
        params = dict(claimed.params or {})
        if self.reference_images:
            params["reference_images"] = self.reference_images  # in memory only, never stored
        return params


async def prepare_run(
    session: AsyncSession, actor: Actor, storage: Store, gen: Generation
) -> PreparedRun:
    """The pre-spend checks of a run: a kind the app runs, the shot or the audio target still
    there, and the style references readable by the actor."""
    if gen.kind not in _ASSET_KIND:  # e.g. gear_specs: it has its own runner and makes no asset
        raise ValidationError("this kind of generation is not run here", kind=gen.kind)
    project = await session.get(Project, gen.project_id) if gen.project_id else None
    shot = (gen.target or {}).get("shot")
    if shot and project is not None and gen.kind == GenerationKind.IMAGE:
        await get_shot_by_code(session, project, str(shot))  # ValidationError/NotFound, pre-spend
    await audio.check_generation_target(session, gen.project_id, gen.kind, gen.target)
    # read before the claim: a missing reference fails here, before anything is spent
    reference_images = await _load_reference_images(session, actor, storage, gen.params)
    return PreparedRun(project, str(shot) if shot else None, reference_images)


async def keep_result(
    session: AsyncSession,
    actor: Actor,
    storage: Store,
    gen: Generation,
    prepared: PreparedRun,
    result: GenerationResult,
) -> Asset:
    """Stores the bytes as an asset (provider URLs expire); an image with `target.shot` also
    becomes a new frame version of that shot, and a voice or music piece is linked."""
    project, shot = prepared.project, prepared.shot
    asset = await media.store_asset(
        session,
        actor,
        storage,
        result.content,
        kind=_ASSET_KIND[GenerationKind(gen.kind)],
        mime=result.mime,
        project=project,
        origin=AssetOrigin.GENERATED,
        generation_id=gen.id,
    )
    if shot and project is not None and gen.kind == GenerationKind.IMAGE:
        await media.add_frame(
            session, actor, str(project.id), str(shot), asset.id, generation_id=gen.id
        )
    await audio.link_generated(session, actor, gen, asset)
    return asset


async def register_external(
    session: AsyncSession,
    actor: Actor,
    *,
    kind: str,
    provider: str,
    cost: Decimal | None,
    external_ids: dict[str, Any],
    target: dict[str, Any] | None = None,
    params: dict[str, Any] | None = None,
    model: str | None = None,
    project_ref: str | None = None,
    cost_unit: str = "USD",
) -> Generation:
    """Records a generation Claude made with its own connectors (ADR-006). Already spent, so it
    is stored as completed and counts toward the month; it is never blocked by the cap."""
    actor.write()
    if cost is not None and cost < 0:
        raise ValidationError("cost cannot be negative", cost=str(cost))
    kind = GenerationKind(kind).value
    project_id = (
        (await get_project(session, actor, project_ref, need=Role.EDITOR)).id
        if project_ref
        else None
    )
    now = datetime.now(UTC)
    gen = Generation(
        workspace_id=actor.workspace_id,
        project_id=project_id,
        provider=provider,
        model=model,
        kind=kind,
        target=target or {},
        params=params or {},
        external_ids=external_ids,
        estimated_cost=cost,
        actual_cost=cost,
        cost_unit=cost_unit,
        status=GenerationStatus.COMPLETED,
        approved_at=now,
        approved_by=_who(actor),
    )
    session.add(gen)
    await session.flush()
    audit(session, actor, "generation.registered", str(gen.id), provider=provider, cost=cost)
    await _announce(session, actor, [gen])
    return gen


async def list_generations(
    session: AsyncSession, actor: Actor, status: str | None = None
) -> list[Generation]:
    actor.read()
    stmt = select(Generation).where(
        Generation.workspace_id == actor.workspace_id,
        access.project_filter(actor, Generation.project_id, workspace_level=True),
    )
    if status:
        stmt = stmt.where(Generation.status == status)
    return list((await session.execute(stmt.order_by(Generation.created_at.desc()))).scalars())


# ── Batches (E24) ───────────────────────────────────────────────────────────


async def _load_reference_images(
    session: AsyncSession, actor: Actor, storage: Store, params: dict[str, Any] | None
) -> list[dict[str, str]]:
    """The style references of a generation as inline image inputs (mime + base64). Only images
    the actor sees: a project they are not on does not lend its pictures (ADR-038)."""
    images: list[dict[str, str]] = []
    for raw in (params or {}).get("reference_asset_ids") or []:
        asset = await session.get(Asset, uuid.UUID(str(raw)))
        if asset is None:
            raise NotFoundError("reference image not found")
        await access.require_row(
            session, actor, asset.project_id, Role.VIEWER, what="reference image"
        )
        data = await storage.get(asset.key)
        images.append({"mime": asset.mime, "data": base64.b64encode(data).decode("ascii")})
    return images


def _shot_prompt(shot: Shot, style: str) -> str:
    own = (shot.frame_prompt or "").strip() or (shot.what or "").strip()
    return frame_styles.with_style(own, style) if own else ""


def _styled(project: Project, params: dict[str, Any]) -> dict[str, Any]:
    """A frame's params with the project's style in the prompt (E101), whoever composed it: the
    web previews the whole prompt, the MCP may send only the shot's part. Added once, never
    twice; the preset is kept beside it so the spend page can say which look it was."""
    style = frame_styles.style_text(project.frame_style_preset, project.frame_style)
    out = dict(params)
    if str(out.get("prompt", "")).strip():
        out["prompt"] = frame_styles.with_style(str(out["prompt"]), style)
    out["style_preset"] = project.frame_style_preset
    return out


async def budget_batch(
    session: AsyncSession,
    actor: Actor,
    project_ref: str,
    shot_codes: list[str],
    provider: Generator,
    reference_asset_ids: list[uuid.UUID] | None = None,
    aspect_ratio: str = "16:9",
) -> list[Generation]:
    """Budgets one image per shot, all sharing a `batch_id`. Spends and sends nothing.

    Prompt = the shot's frame prompt + the project style; the style references travel as asset
    ids and are attached as image inputs only when an approved image runs. Everything is
    validated before the first row is written, so a bad shot or reference budgets nothing."""
    actor.write()
    if provider.kind != GenerationKind.IMAGE:
        raise ValidationError("a frame batch needs an image generator", kind=provider.kind)
    codes = list(dict.fromkeys(c.strip() for c in shot_codes if c.strip()))
    if not codes:
        raise ValidationError("a batch needs at least one shot")
    if len(codes) > MAX_BATCH_SHOTS:
        raise ValidationError("too many shots in one batch", max=MAX_BATCH_SHOTS)
    refs = list(dict.fromkeys(reference_asset_ids or []))
    if len(refs) > MAX_STYLE_REFERENCES:
        raise ValidationError("too many style references", max=MAX_STYLE_REFERENCES)
    for asset_id in refs:
        asset = await session.get(Asset, asset_id)
        if asset is None or asset.workspace_id != actor.workspace_id:
            raise NotFoundError("reference image not found")
        await access.require_row(
            session, actor, asset.project_id, Role.VIEWER, what="reference image"
        )
        if asset.mime not in media.IMAGE_MIMES:
            raise ValidationError("a style reference must be an image", mime=asset.mime)
    project = await get_project(session, actor, project_ref, need=Role.EDITOR)
    prompts: list[tuple[str, str]] = []
    for code in codes:
        shot = await get_shot_by_code(session, project, code)
        prompt = _shot_prompt(
            shot, frame_styles.style_text(project.frame_style_preset, project.frame_style)
        )
        if not prompt:
            raise ValidationError("the shot has nothing to base a prompt on", shot=code)
        if refs:
            prompt += "\n\nMatch the light, colour and mood of the attached reference images."
        prompts.append((code, prompt))

    batch_id = uuid.uuid4()
    rows: list[Generation] = []
    for index, (code, prompt) in enumerate(prompts):
        params: dict[str, Any] = {"prompt": prompt, "aspect_ratio": aspect_ratio}
        if refs:
            params["reference_asset_ids"] = [str(a) for a in refs]
        target = {
            "shot": code,
            "batch_id": str(batch_id),
            "batch_index": index,
            "batch_size": len(prompts),
        }
        rows.append(
            await budget(
                session,
                actor,
                GenerationKind.IMAGE,
                target,
                params,
                provider,
                project_ref=project_ref,
            )
        )
    audit(
        session,
        actor,
        "generation.batch_budgeted",
        str(rows[0].id),  # an entry follows its generations (see activity._scope)
        batch=batch_id,
        shots=len(rows),
    )
    await _announce(session, actor, rows)
    return rows


async def get_batch(
    session: AsyncSession,
    actor: Actor,
    batch_id: uuid.UUID,
    project_ref: str | None = None,
    need: Role = Role.VIEWER,
    *,
    lock: bool = False,
) -> list[Generation]:
    """The members of a batch in order. NotFoundError when it is not (in) this project. `lock`
    takes their rows FOR UPDATE, so a concurrent claim, approval or discard waits for this one."""
    actor.read()
    stmt = select(Generation).where(
        Generation.workspace_id == actor.workspace_id,
        Generation.target["batch_id"].astext == str(batch_id),
        access.project_filter(actor, Generation.project_id, need, workspace_level=True),
    )
    if project_ref is not None:
        project = await get_project(session, actor, project_ref, need)
        stmt = stmt.where(Generation.project_id == project.id)
    if lock:
        stmt = stmt.with_for_update(of=Generation)
    result = await session.execute(stmt.execution_options(populate_existing=True))
    rows = list(result.scalars())
    if not rows:
        raise NotFoundError("batch not found")
    return sorted(rows, key=lambda g: int((g.target or {}).get("batch_index", 0)))


async def _approve_waiting(
    session: AsyncSession,
    actor: Actor,
    ws: Workspace,
    waiting: list[Generation],
    now: datetime | None,
    managed: Collection[str],
) -> Decimal:
    """The core of a grouped yes, under the workspace lock: the spend rule and the monthly cap for
    the whole set, then the metering, all of it or none (a refused charge refunds the ones taken).
    Returns the total. Callers audit, settle requests and announce."""
    if any(g.estimated_cost is None for g in waiting):
        raise BudgetError("cannot approve a generation without an estimate")
    units = {g.cost_unit for g in waiting}
    total = sum((g.estimated_cost for g in waiting if g.estimated_cost is not None), Decimal(0))
    await spend.check_may_spend(session, actor, ws, total, now=now)
    await _check_cap(session, actor, ws, units.pop() if len(units) == 1 else "mixed", total, now)
    charged: list[Generation] = []
    try:
        for gen in waiting:
            await _charge(gen, actor, managed)
            charged.append(gen)
    except Exception:
        for gen in charged:  # all or none: give back what this call already took
            await entitlements.refund_generation(actor.workspace_id, gen.id, best_effort=True)
        raise
    stamp = now or datetime.now(UTC)
    for gen in waiting:
        gen.status = GenerationStatus.APPROVED
        gen.approved_at = stamp
        gen.approved_by = _who(actor)
    for gen in waiting:  # a request for one of them is answered too
        await notifications.settle_requests(session, actor, gen.id, "approved")
    return total


async def approve_batch(
    session: AsyncSession,
    actor: Actor,
    batch_id: uuid.UUID,
    project_ref: str | None = None,
    *,
    first_only: bool = False,
    now: datetime | None = None,
    managed: Collection[str],
) -> list[Generation]:
    """ONE explicit yes for a batch, cap-checked and metered for all of it or none of it.

    `first_only` approves just the first image (the test run); a later call without it approves
    whatever is still waiting. Returns the members that this call approved."""
    actor.write()
    await get_batch(
        session, actor, batch_id, project_ref, Role.EDITOR
    )  # 404 before taking the lock
    ws = await _lock_workspace(session, actor)
    members = await get_batch(
        session, actor, batch_id, project_ref, Role.EDITOR, lock=True
    )  # fresh and row-locked, after the workspace lock
    if first_only:
        waiting = members[:1] if members[0].status == GenerationStatus.BUDGETED else []
    else:
        waiting = [g for g in members if g.status == GenerationStatus.BUDGETED]
    if not waiting:
        raise ConflictError("nothing in this batch is waiting for approval")
    total = await _approve_waiting(session, actor, ws, waiting, now, managed)
    audit(
        session,
        actor,
        "generation.batch_approved",
        str(waiting[0].id),
        batch=batch_id,
        count=len(waiting),
        cost=total,
    )
    await _announce(session, actor, waiting)
    return waiting


def _still_open(members: Sequence[Generation]) -> list[Generation]:
    """What has not run yet (budgeted or approved): what a discard can still take back."""
    return [
        g for g in members if g.status in (GenerationStatus.BUDGETED, GenerationStatus.APPROVED)
    ]


async def _discard_all(
    session: AsyncSession, actor: Actor, open_: list[Generation], managed: Collection[str]
) -> None:
    """Discards them, refunding what was charged at approval, and answers open requests. All or
    none, like the approval: a refund that fails charges back the ones this call already gave
    back, so no row is left approved with its charge returned (the transaction rolls back)."""
    refunded: list[Generation] = []
    try:
        for gen in open_:
            if gen.status == GenerationStatus.APPROVED:  # it was charged when approved
                await entitlements.refund_generation(actor.workspace_id, gen.id)
                refunded.append(gen)
    except Exception:
        for gen in refunded:
            try:
                await _charge(gen, actor, managed)
            except Exception:  # logged: the metering and the rows may disagree for this one
                _log.exception("ai_recharge_failed", generation_id=str(gen.id))
        raise
    for gen in open_:
        gen.status = GenerationStatus.DISCARDED
    for gen in open_:
        await notifications.settle_requests(session, actor, gen.id, "rejected")
    await _announce(session, actor, open_)


async def discard_batch(
    session: AsyncSession,
    actor: Actor,
    batch_id: uuid.UUID,
    project_ref: str | None = None,
    *,
    managed: Collection[str],
) -> list[Generation]:
    """Discards what has not run (budgeted or approved); running and finished images stay. The
    rows are read again under the workspace lock and FOR UPDATE, so a run claimed or an approval
    given meanwhile is seen as it is now (never discarded or refunded from a stale status)."""
    actor.write()
    await get_batch(session, actor, batch_id, project_ref, Role.EDITOR)  # 404 before the lock
    await _lock_workspace(session, actor)
    members = await get_batch(session, actor, batch_id, project_ref, Role.EDITOR, lock=True)
    open_ = _still_open(members)
    if not open_:
        raise ConflictError("nothing in this batch can be discarded")
    audit(
        session,
        actor,
        "generation.batch_discarded",
        str(open_[0].id),
        batch=batch_id,
        count=len(open_),
    )
    await _discard_all(session, actor, open_, managed)
    return open_


# ── Sets of generations (E18 · «Aprobar y generar todo») ────────────────────
# The same three steps as a batch, for any generations of ONE project picked by id: voices and
# music budgeted one by one have no batch_id. Approving is still ONE explicit yes for the set
# (cap and metering for all of it or none); running still approves nothing.

MAX_SET = 200
_RUNNABLE = frozenset(k.value for k in _ASSET_KIND)
RUNNABLE = _RUNNABLE  # the kinds the app runs (and the queue, E2E-08)


async def get_set(
    session: AsyncSession,
    actor: Actor,
    project_ref: str,
    ids: Sequence[uuid.UUID],
    need: Role = Role.EDITOR,
    *,
    lock: bool = False,
) -> list[Generation]:
    """The generations, in the order given. NotFoundError when any of them is not in the project
    (or not seen by the actor), so a set never reaches outside the project it names. `lock` takes
    their rows FOR UPDATE (see `get_batch`)."""
    actor.read()
    wanted = list(dict.fromkeys(ids))
    if not wanted:
        raise ValidationError("no generations given")
    if len(wanted) > MAX_SET:
        raise ValidationError("too many generations at once", max=MAX_SET)
    project = await get_project(session, actor, project_ref, need)
    stmt = select(Generation).where(
        Generation.workspace_id == actor.workspace_id,
        Generation.project_id == project.id,
        Generation.id.in_(wanted),
    )
    if lock:
        stmt = stmt.with_for_update(of=Generation)
    result = await session.execute(stmt.execution_options(populate_existing=True))
    found = {g.id: g for g in result.scalars()}
    if len(found) != len(wanted):
        raise NotFoundError("generation not found")
    return [found[i] for i in wanted]


def _runnable_only(members: Sequence[Generation]) -> None:
    """Sets carry only kinds the app runs: a gear sheet has its own runner and its own yes."""
    if any(g.kind not in _RUNNABLE for g in members):
        raise ValidationError("this kind of generation is not handled here")


async def approve_set(
    session: AsyncSession,
    actor: Actor,
    project_ref: str,
    ids: Sequence[uuid.UUID],
    *,
    now: datetime | None = None,
    managed: Collection[str],
) -> list[Generation]:
    """ONE explicit yes for the budgeted generations among `ids`. Those already approved, running
    or finished are left as they are, so a second click after a stopped run just goes on. Only
    kinds the app runs are accepted (a gear sheet has its own runner)."""
    actor.write()
    await get_set(session, actor, project_ref, ids)  # 404 before taking the lock
    ws = await _lock_workspace(session, actor)
    members = await get_set(session, actor, project_ref, ids, lock=True)  # fresh, after the lock
    _runnable_only(members)
    waiting = [g for g in members if g.status == GenerationStatus.BUDGETED]
    if not waiting:
        raise ConflictError("nothing here is waiting for approval")
    total = await _approve_waiting(session, actor, ws, waiting, now, managed)
    audit(
        session,
        actor,
        "generation.set_approved",
        str(waiting[0].id),
        count=len(waiting),
        cost=total,
    )
    await _announce(session, actor, waiting)
    return waiting


async def discard_set(
    session: AsyncSession,
    actor: Actor,
    project_ref: str,
    ids: Sequence[uuid.UUID],
    *,
    managed: Collection[str],
) -> list[Generation]:
    """Discards what has not run among `ids`; running and finished generations stay. Read again
    under the workspace lock and FOR UPDATE, as `discard_batch` does."""
    actor.write()
    _runnable_only(await get_set(session, actor, project_ref, ids))  # 404 / 422 before the lock
    await _lock_workspace(session, actor)
    open_ = _still_open(await get_set(session, actor, project_ref, ids, lock=True))
    if not open_:
        raise ConflictError("nothing here can be discarded")
    audit(session, actor, "generation.set_discarded", str(open_[0].id), count=len(open_))
    await _discard_all(session, actor, open_, managed)
    return open_
