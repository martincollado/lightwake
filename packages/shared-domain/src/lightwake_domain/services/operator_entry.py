# SPDX-License-Identifier: AGPL-3.0-or-later
"""Entry points for an edition's operator console (ADR-055): approving a generation and deleting an
account on somebody's behalf. Cloud calls them; the base exposes no HTTP route for them.

The rules are those of `suspension` (ADR-054):

- The session BYPASSES RLS (the owner role) and the caller commits. Every statement below names a
  workspace or a person, so nothing relies on row-level security.
- The operator is a label `<via>:<id>` (`operator:ana@example.com`, cut to the 64 characters of
  `audit_log.actor`). The operator acts as the workspace OWNER, as `suspension` does: the same
  spend rules, the same monthly cap and the same metering as the owner's own yes.
- There is NO free-text reason argument: audit rows are readable by every member of the workspace
  and by the Enterprise SIEM. The operator's reason lives in the console's own action log.
"""

from decimal import Decimal, InvalidOperation
from typing import Any, get_args
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.ai.endpoints import AiBackendName, instance_managed
from lightwake_domain.enums import GenerationStatus
from lightwake_domain.errors import (
    CostMismatchError,
    GenerationNotBudgetedError,
    GenerationNotRunnableError,
    NotFoundError,
    ValidationError,
)
from lightwake_domain.persistence.models import Generation
from lightwake_domain.services import accounts, generation_runs, generations, suspension
from lightwake_domain.services.common import audit

_BACKENDS = frozenset(get_args(AiBackendName))
_MONEY = Decimal("0.0001")  # generations.estimated_cost is NUMERIC(12, 4)


def _cost(value: object) -> Decimal:
    try:
        cost = Decimal(str(value))
    except InvalidOperation, ValueError:
        raise ValidationError("expected_cost is not a number") from None
    if not cost.is_finite():
        raise ValidationError("expected_cost is not a number")
    return cost.quantize(_MONEY)


async def approve_generation_as_operator(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID,
    generation_id: uuid.UUID,
    operator: str,
    expected_cost: Decimal | str,
    ai_backend: str,
    gateway_voice: bool,
) -> dict[str, Any]:
    """The operator's yes for ONE budgeted generation, and its run queued.

    `ai_backend` (`keys`, `vertex` or `litellm`; anything else is a `ValidationError`, not an
    uncharged generation) and `gateway_voice` (no default: leaving it out would read as «not
    served») are the instance's `AI_BACKEND` and `LITELLM_ELEVENLABS_VOICE`: the same two settings
    the API reads, turned into the provider set by the same function
    (`ai.endpoints.instance_managed`), so the metering sees the origin it would for the owner's own
    approval. `expected_cost` is what the operator saw; it must equal the generation's estimate.

    It is `generations.approve` (workspace lock, spend rule, monthly cap, metering, then the
    `generation.approved` audit row with `approved_by = operator:<id>`) followed by
    `generation_runs.enqueue_set` (the `run_generation` job, the `generation.run_queued` row).
    Refused, in this order, with `ValidationError` (`validation_error`: label or cost malformed),
    `WorkspaceSuspendedError` (`workspace_suspended`), `NotFoundError` (`not_found`: no such generation in that workspace),
    `GenerationNotRunnableError` (`generation_not_runnable`), `GenerationNotBudgetedError`
    (`generation_not_budgeted`), `CostMismatchError` (`cost_mismatch`, context `expected` and
    `estimated`); and what the approval itself raises: `BudgetError` (`budget`, monthly cap),
    `EntitlementDeniedError` (credits). Nothing is changed when it raises: roll the transaction back.
    Returns `{generation_id, status, approved_by, estimated_cost, cost_unit, run_id, job_queued}`.
    """
    actor = suspension.operator_actor(workspace_id, operator)
    if ai_backend not in _BACKENDS or not isinstance(gateway_voice, bool):
        # an unknown backend would compute an empty `managed` set and the metering would take the
        # approval for the workspace's own key: never charged
        raise ValidationError(
            "ai_backend must be one of keys, vertex, litellm; gateway_voice a bool"
        )
    expected = _cost(expected_cost)
    await suspension.ensure_active(session, workspace_id=workspace_id)
    gen = await session.get(Generation, generation_id)
    if gen is None or gen.workspace_id != workspace_id:
        raise NotFoundError("generation not found")
    if gen.project_id is None or gen.kind not in generations.RUNNABLE:
        raise GenerationNotRunnableError("this kind of generation is not run here", kind=gen.kind)
    # everything below is read under the workspace lock: another approval may have won meanwhile
    await generations._lock_workspace(session, actor)
    await session.refresh(gen)
    if gen.status != GenerationStatus.BUDGETED or gen.estimated_cost is None:
        raise GenerationNotBudgetedError(
            "generation is not waiting for approval", status=gen.status
        )
    if gen.estimated_cost != expected:
        raise CostMismatchError(
            "the cost the operator saw is not the estimate",
            expected=str(expected),
            estimated=str(gen.estimated_cost),
        )
    approved = await generations.approve(
        session, actor, generation_id, managed=instance_managed(ai_backend, gateway_voice)
    )
    queued = await generation_runs.enqueue_set(session, actor, str(gen.project_id), [generation_id])
    return {
        "generation_id": str(approved.id),
        "status": str(approved.status),
        "approved_by": approved.approved_by,
        "estimated_cost": str(approved.estimated_cost),
        "cost_unit": approved.cost_unit,
        "run_id": str(queued.run_id) if queued.run_id else None,
        "job_queued": bool(queued.queued),
    }


async def delete_account_as_operator(
    session: AsyncSession, *, user_id: str, operator: str, confirm_email: str
) -> dict[str, Any]:
    """Deletes a person's account at their request (a GDPR erasure received by email): exactly
    `accounts.delete_account`, the same blockers (sole owner with other people, the instance's own
    workspace, the edition's `account_deletion_blockers`), the same scrubbing, `storage_purges` for
    the workspaces that go with them, and the same `USER_COLUMNS` inventory.

    `confirm_email` is the address the operator typed from the request; it must be the account's
    (case-insensitive), else `ConfirmationMismatchError` (`confirmation_mismatch`). A blocker raises
    `AccountDeletionBlockedError` (`account_deletion_blocked`, `.blockers`). An unknown person is
    `NotFoundError`. A SUSPENDED person can be deleted (they cannot do it themselves: ADR-054).

    One `account.delete_by_operator` row is written in each workspace the person only LEAVES (the
    ones that go with them take their log along), with the OPAQUE user id as target: never the
    email, which the deletion has just removed from the log. After the COMMIT the caller must call
    `accounts.forget_after_deletion(user_id, <the plan>)`; to make that possible the result carries
    `deleted_workspace_ids`, and `forget_after_deletion_of(result)` does it from the result.
    """
    suspension.parse_operator(operator)
    plan = await accounts.delete_account(session, user_id, confirm_email)
    for ref in plan.leaves:
        audit(
            session,
            suspension.operator_actor(ref.id, operator),
            "account.delete_by_operator",
            user_id[:120],
        )
    return {
        "deleted": True,
        "workspaces_deleted": len(plan.deletes),
        "workspaces_left": len(plan.leaves),
        "workspaces_audited": len(plan.leaves),
        "deleted_workspace_ids": [str(ref.id) for ref in plan.deletes],
    }


async def forget_after_deletion_of(user_id: str, result: dict[str, Any]) -> None:
    """The post-commit half of `delete_account_as_operator`, from its result: revokes the deleted
    workspaces' gateway keys and has the support desk forget the person (best effort). Call it
    AFTER the commit; the access event of the commit already makes the API replicas drop their
    cached actors."""
    await accounts.forget_after_deletion(
        user_id, [uuid.UUID(w) for w in result.get("deleted_workspace_ids", [])]
    )
