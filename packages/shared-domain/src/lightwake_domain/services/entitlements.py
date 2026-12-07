# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where the base asks the extension points before it ADDS something (ADR-046).

One module, so the services stay thin: a limit or a capability is asked here, usage is measured
here, and the answer becomes an `EntitlementDeniedError` (HTTP 402 in the API, a clear tool error in
the MCP). Community answers "unlimited" and "allowed" without a query or a lock.

Rules that hold for every check below:

- Only additions are refused (a new project, a reactivated one, a new upload, a new paid
  generation). What a workspace already holds is never removed or blocked, even when it is over a
  limit after a downgrade.
- An older plugin without one of the newer `Entitlements` methods is answered as unlimited /
  allowed, here and nowhere else, so extending the contract never breaks an installed edition.
  One exception, on purpose: `account_deletion_blockers` fails closed (deletion is irreversible
  and a subscription left behind would keep billing). Not even an inherited answer counts.
- Usage is counted as the app role inside the caller's workspace scope (RLS), never by a plugin.
"""

from collections.abc import Collection, Iterable, Sequence
from decimal import Decimal
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
import structlog

from lightwake_domain.ai.endpoints import serves
from lightwake_domain.ai.gateway_scope import GatewayCall
from lightwake_domain.auth import Actor
from lightwake_domain.enums import ProjectStatus
from lightwake_domain.errors import EntitlementDeniedError
from lightwake_domain.extensions import get_extensions
from lightwake_domain.extensions.protocols import (
    PERMITTED,
    UNLIMITED,
    AIUsage,
    Capability,
    DeletionBlocker,
    Limit,
)
from lightwake_domain.integrations import REGISTRY, Origin
from lightwake_domain.persistence.models import Asset, Project, Workspace

CREDITS_INSUFFICIENT = "credits_insufficient"
_log = structlog.get_logger(__name__)


async def _limit(name: str, workspace_id: uuid.UUID) -> Limit:
    ask = getattr(get_extensions().entitlements, name, None)
    return UNLIMITED if ask is None else await ask(workspace_id)


async def require_project_slot(session: AsyncSession, actor: Actor) -> None:
    """Refuses creating (or reactivating) an active project over the workspace's limit
    (`project_limit`). Archived projects do not count. Serialised on the workspace row, so two
    concurrent creations cannot both take the last slot."""
    limit = await _limit("active_project_limit", actor.workspace_id)
    if limit.value is None:
        return
    await session.execute(
        # FOR NO KEY UPDATE: serialises per workspace without blocking the FOR KEY SHARE that a foreign
        # key to workspaces takes (an extension writing its own rows from another connection).
        select(Workspace.id)
        .where(Workspace.id == actor.workspace_id)
        .with_for_update(key_share=True)
    )
    used = (
        await session.execute(
            select(func.count())
            .select_from(Project)
            .where(
                Project.workspace_id == actor.workspace_id,
                Project.status != ProjectStatus.ARCHIVED.value,
            )
        )
    ).scalar_one()
    if used >= limit.value:
        raise EntitlementDeniedError(
            "this workspace has reached its limit of active projects",
            code="project_limit",
            upgradable=limit.upgradable,
            limit=limit.value,
            used=used,
        )


async def space_key_monthly_limit(workspace_id: uuid.UUID) -> Limit:
    """Projects a month all the workspace's space keys may create together (`UNLIMITED` in
    Community and for a plugin that does not answer). The caller counts and refuses."""
    return await _limit("space_key_monthly_limit", workspace_id)


async def require_storage(session: AsyncSession, actor: Actor, incoming_bytes: int) -> None:
    """Refuses an upload that would take the workspace over its storage limit (`storage_limit`).
    Call it BEFORE the bytes are written. Not serialised: concurrent uploads may overshoot by one
    file, which is fine for a plan limit (the seats and projects are the hard ones)."""
    limit = await _limit("storage_limit_bytes", actor.workspace_id)
    if limit.value is None or incoming_bytes <= 0:
        return
    used = (
        await session.execute(
            select(func.coalesce(func.sum(Asset.bytes), 0)).where(
                Asset.workspace_id == actor.workspace_id
            )
        )
    ).scalar_one() or 0
    if used + incoming_bytes > limit.value:
        raise EntitlementDeniedError(
            "this workspace has no storage left for this file",
            code="storage_limit",
            upgradable=limit.upgradable,
            limit=limit.value,
            used=used,
            incoming=incoming_bytes,
        )


async def require_capability(workspace_id: uuid.UUID, capability: str) -> None:
    """Refuses using a capability (`protocols.MCP`, `protocols.ANIMATIC`) the workspace does not
    have (`feature_unavailable`)."""
    ask = getattr(get_extensions().entitlements, "capability", None)
    answer: Capability = PERMITTED if ask is None else await ask(workspace_id, capability)
    if not answer.allowed:
        raise EntitlementDeniedError(
            f"{capability} is not available on this workspace's plan",
            code="feature_unavailable",
            upgradable=answer.upgradable,
            feature=capability,
        )


async def account_deletion_blockers(
    session: AsyncSession, user_id: str, owned_workspace_ids: Sequence[uuid.UUID]
) -> list[DeletionBlocker]:
    """What the edition needs settled before this account goes. A plugin without the question is
    NOT taken as "nothing": the deletion is refused (`billing_unchecked`). Nor is one that only
    inherits it: Community and `ee/` answer "nothing is billed", which a billing edition built on
    them must not take over by accident, so the class registered has to define the method."""
    asked = get_extensions().entitlements
    if "account_deletion_blockers" not in vars(type(asked)):
        _log.error("account_deletion_hook_missing", edition=get_extensions().edition.name)
        return [DeletionBlocker("billing_unchecked")]
    return list(await asked.account_deletion_blockers(session, user_id, owned_workspace_ids))


# -- AI usage (the metering point) ---------------------------------------------------------------


def origin_of(provider: str, managed: Collection[str], kind: str | None = None) -> Origin:
    """Who serves the AI of this generation: the instance when it serves `provider` itself (the
    `managed` set the API layer knows, as in `integrations._origin`) or serves it for this `kind`
    (ElevenLabs voice through LiteLLM, ADR-053), else the workspace's own key.
    """
    known = REGISTRY.get(provider)
    served = provider in managed and (known is None or Origin.INSTANCE in known.origins)
    if not served and kind is not None:
        served = serves(managed, provider, kind)
    return Origin.INSTANCE if served else Origin.WORKSPACE


def _reference(generation_id: uuid.UUID) -> str:
    return f"generation:{generation_id}"


async def charge_generation(
    *,
    workspace_id: uuid.UUID,
    generation_id: uuid.UUID,
    provider: str,
    kind: str,
    estimated_cost: Decimal,
    cost_unit: str,
    managed: Collection[str],
) -> None:
    """Asks the metering to charge one paid generation that is being approved. Raises
    `EntitlementDeniedError` (`credits_insufficient` / `credits_cap_reached`) when it refuses.
    A refusal for the workspace's own key is not enforced."""
    origin = origin_of(provider, managed, kind)
    result = await get_extensions().metering.charge(
        AIUsage(
            workspace_id=workspace_id,
            reference=_reference(generation_id),
            estimated_cost=estimated_cost,
            cost_unit=cost_unit,
            origin=origin,
            provider=provider,
            kind=kind,
        )
    )
    if result.allowed or origin is Origin.WORKSPACE:
        return
    raise EntitlementDeniedError(
        "not enough AI credits for this generation",
        code=result.code or CREDITS_INSUFFICIENT,
        upgradable=result.upgradable,
        estimated_cost=estimated_cost,
    )


async def refund_generation(
    workspace_id: uuid.UUID, generation_id: uuid.UUID, *, best_effort: bool = False
) -> None:
    """Gives back what approving the generation charged (it was discarded or it failed).
    Idempotent and harmless for a generation that was never charged. `best_effort`: a metering that
    raises is logged and ignored, for the callers that must not lose their own outcome to it (a
    failed run must still be recorded, a refused batch must still raise its own error); the others
    let it propagate, so the transaction rolls back and the caller can retry.
    """
    try:
        await get_extensions().metering.refund(workspace_id, _reference(generation_id))
    except Exception:
        if not best_effort:
            raise
        _log.exception(
            "ai_refund_failed", workspace_id=str(workspace_id), generation_id=str(generation_id)
        )


async def meter_settled_usage(
    *,
    workspace_id: uuid.UUID,
    generation_id: uuid.UUID,
    provider: str,
    model: str | None,
    kind: str,
    cost: Decimal,
    cost_unit: str,
    input_tokens: int,
    output_tokens: int,
    actor: str,
    managed: Collection[str],
) -> None:
    """Reports AI that was ALREADY spent (an assistant turn: the model has answered, the tokens are
    real) to the metering, once per `generations` row (`generation:<id>`, the reference `refund`
    and the spend panel use). Unlike `charge_generation` it never raises: the answer exists and
    losing it would not give the money back, so a refusal or a broken metering is logged
    (`ai_usage_refused`, `ai_metering_failed`) and the turn stays. Idempotent for the metering."""
    if cost <= Decimal(0):
        return
    origin = origin_of(provider, managed, kind)
    try:
        result = await get_extensions().metering.charge(
            AIUsage(
                workspace_id=workspace_id,
                reference=_reference(generation_id),
                estimated_cost=cost,
                cost_unit=cost_unit,
                origin=origin,
                provider=provider,
                kind=kind,
                settled=True,
                model=model,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                actor=actor,
            )
        )
    except Exception:
        _log.exception(
            "ai_metering_failed", workspace_id=str(workspace_id), generation_id=str(generation_id)
        )
        return
    if not result.allowed and origin is Origin.INSTANCE:
        _log.warning(
            "ai_usage_refused",
            workspace_id=str(workspace_id),
            generation_id=str(generation_id),
            code=result.code,
        )


async def gateway_call(workspace_id: uuid.UUID, user: str | None = None) -> GatewayCall:
    """The gateway scope of one unit of AI work for `workspace_id` (enter it with
    `ai.gateway_scope.use_gateway`). The key is the edition's per-workspace one when its metering
    has the optional `gateway_key(workspace_id)` companion and answers one; otherwise None, so the
    instance key is used (Community, or Cloud without an issuer). A failing companion is logged and
    the instance key is used: the metering still charges the work, only the gateway's per-workspace
    cap and figures are lost for it."""
    ask = getattr(get_extensions().metering, "gateway_key", None)
    key: str | None = None
    if ask is not None:
        try:
            key = await ask(workspace_id) or None
        except Exception:
            _log.exception("ai_gateway_key_failed", workspace_id=str(workspace_id))
    return GatewayCall(workspace_id=workspace_id, key=key, user=user)


async def revoke_gateway_keys(workspace_ids: Iterable[uuid.UUID]) -> None:
    """Revokes the gateway virtual key of each workspace that was just deleted, when the edition's
    metering has the optional `revoke_gateway_key(workspace_id) -> bool` companion (Community has
    none). Call it AFTER the deletion committed, never inside the transaction. Best effort: it
    never raises, so it can never fail the deletion. A refusal (False) is logged as
    `ai_gateway_revoke_pending` (the edition prunes and retries); an exception as
    `ai_gateway_revoke_failed`."""
    revoke = getattr(get_extensions().metering, "revoke_gateway_key", None)
    if revoke is None:
        return
    for workspace_id in workspace_ids:
        try:
            done = await revoke(workspace_id)
        except Exception:
            _log.exception("ai_gateway_revoke_failed", workspace_id=str(workspace_id))
            continue
        if not done:
            _log.warning("ai_gateway_revoke_pending", workspace_id=str(workspace_id))


async def settle_generation(
    *,
    workspace_id: uuid.UUID,
    generation_id: uuid.UUID,
    actual_cost: Decimal,
    cost_unit: str,
    request_id: str | None,
) -> None:
    """Tells the metering the real cost of a generation charged at approval, when its metering has
    the optional `settle` companion (Community has none: nothing to settle). Best effort: the
    outcome of the run is already recorded, so a failure is logged and the estimate stays charged.
    """
    settle = getattr(get_extensions().metering, "settle", None)
    if settle is None:
        return
    try:
        await settle(workspace_id, _reference(generation_id), actual_cost, cost_unit, request_id)
    except Exception:
        _log.exception(
            "ai_settle_failed", workspace_id=str(workspace_id), generation_id=str(generation_id)
        )
