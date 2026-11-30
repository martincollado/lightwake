# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spend approval requests (ADR-038 §2 and v2, DESIGN.md §6g).

Under the `owner_only` policy an editor cannot approve a paid generation. Instead they ASK: a
notification `approval_request` goes to the owner(s) (always in the app, whatever their
preferences) carrying the generation id and its cost, and the requester keeps their own copy,
read and marked pending, so they see their request without the buttons.

The owner answers from the bell: «Aprobar y generar» is `approve_request` (the existing
`generations.approve`, so the monthly cap and the policy are checked exactly as always; the run
that follows is the existing run route), «Rechazar» is `reject_request` (the generation is
discarded). Whichever way a generation is approved or discarded, `notifications.settle_requests`
closes the open requests and tells the requester.

Nothing here calls a provider or spends: approving only records the yes.
"""

from collections.abc import Collection
from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import GenerationStatus, NotificationKind, Role
from lightwake_domain.errors import ConflictError, ForbiddenError, NotFoundError
from lightwake_domain.persistence.models import Generation, Notification, Project
from lightwake_domain.services import access, generations, notifications
from lightwake_domain.services.common import audit
from lightwake_domain.services.spend import SpendNotAllowedError


def _label(gen: Generation) -> str:
    """What the request is for, as the person who asked named it («Música · parte 2»); the kind of
    generation when the target has no name."""
    target = gen.target or {}
    for key in ("label", "name", "shot", "block", "piece"):
        if target.get(key):
            return str(target[key])[:120]
    return str(gen.kind)


async def request_approval(
    session: AsyncSession, actor: Actor, generation_id: uuid.UUID
) -> dict[str, Any]:
    """«Pedir aprobación»: asks the owner(s) to approve a budgeted generation. Idempotent: asking
    again while a request is pending returns the same one. The owner has nobody to ask."""
    actor.read()
    me = await access.member_of(session, actor)
    if me is None:
        raise ForbiddenError("only a member of the workspace can ask for approval")
    gen = await session.get(Generation, generation_id)
    if gen is None or gen.workspace_id != actor.workspace_id:
        raise NotFoundError("generation not found")
    await access.require_row(session, actor, gen.project_id, Role.EDITOR, what="generation")
    if access.sees_everything(actor):
        raise ConflictError("the owner approves directly: there is nobody to ask")
    if gen.status != GenerationStatus.BUDGETED or gen.estimated_cost is None:
        raise ConflictError("generation is not waiting for approval", status=gen.status)
    mine = (
        await session.execute(
            select(Notification).where(
                Notification.recipient == me.id,
                Notification.kind == NotificationKind.APPROVAL_REQUEST.value,
                Notification.payload["generation_id"].astext == str(gen.id),
                Notification.payload["status"].astext == "pending",
            )
        )
    ).scalar_one_or_none()
    if mine is not None:
        return {"id": str(mine.id), "status": "pending", "already": True}
    project = await session.get(Project, gen.project_id) if gen.project_id else None
    payload = {
        "generation_id": str(gen.id),
        "generation_kind": gen.kind,
        "label": _label(gen),
        "cost": str(gen.estimated_cost),
        "unit": gen.cost_unit,
        "status": "pending",
        "requester": str(me.id),
        "project_title": project.title if project else None,
    }
    owners = [o.id for o in await notifications.owners(session, actor.workspace_id)]
    await notifications.notify(
        session, actor, owners, NotificationKind.APPROVAL_REQUEST, gen.project_id, payload
    )
    own = await notifications.notify(
        session,
        actor,
        [me.id],
        NotificationKind.APPROVAL_REQUEST,
        gen.project_id,
        {**payload, "own": True},
        include_self=True,
    )
    for row in own:  # your own copy is not news to you
        row.read_at = row.created_at
    await session.flush()
    audit(session, actor, "generation.approval_requested", str(gen.id), cost=gen.estimated_cost)
    if gen.project_id:
        await live.emit(session, gen.project_id, live.GENERATIONS, [gen.id], actor)
    return {"id": str(own[0].id) if own else None, "status": "pending", "already": False}


async def approve_or_request(
    session: AsyncSession, actor: Actor, generation_id: uuid.UUID, *, managed: Collection[str]
) -> dict[str, Any]:
    """`generations.approve`, and when the policy says only the owner may, the same call turns
    into a request instead of a bare refusal. Returns `{"approved": gen}` or
    `{"requested": {...}}`; the caller must COMMIT either way (a refusal that raised would roll
    the request back with it)."""
    try:
        return {
            "approved": await generations.approve(session, actor, generation_id, managed=managed)
        }
    except SpendNotAllowedError:
        return {"requested": await request_approval(session, actor, generation_id)}


async def _request_for_owner(
    session: AsyncSession, actor: Actor, notification_id: uuid.UUID
) -> tuple[Notification, uuid.UUID]:
    actor.admin()
    me = await access.member_of(session, actor)
    row = await session.get(Notification, notification_id)
    if (
        me is None
        or row is None
        or row.workspace_id != actor.workspace_id
        or row.recipient != me.id
        or row.kind != NotificationKind.APPROVAL_REQUEST.value
        or (row.payload or {}).get("own")
    ):
        raise NotFoundError("request not found")
    if (row.payload or {}).get("status") != "pending":
        raise ConflictError("the request was already answered", status=row.payload.get("status"))
    return row, uuid.UUID(row.payload["generation_id"])


async def approve_request(
    session: AsyncSession, actor: Actor, notification_id: uuid.UUID, *, managed: Collection[str]
) -> Generation:
    """«Aprobar y generar»: the owner says yes. The monthly cap is checked by `generations.approve`
    (`BudgetError` leaves the request pending). The run is a separate, existing call."""
    _, generation_id = await _request_for_owner(session, actor, notification_id)
    return await generations.approve(session, actor, generation_id, managed=managed)


async def reject_request(
    session: AsyncSession, actor: Actor, notification_id: uuid.UUID
) -> Generation:
    """«Rechazar»: the generation is discarded and the requester is told."""
    _, generation_id = await _request_for_owner(session, actor, notification_id)
    return await generations.discard(session, actor, generation_id)
