# SPDX-License-Identifier: AGPL-3.0-or-later
"""AI proposals (ADR-019): what the AI wants to do, stored and shown, applied only on accept.

- A proposal is a list of operations from a small closed vocabulary (`schemas.OpName`).
- Proposing never writes domain rows; it may add ghost nodes (proposal_id set) to the canvas.
- Accepting takes a snapshot, applies the chosen operations through the same services in one
  transaction, and turns ghost nodes into real ones. Paid operations are never applied here:
  generations need their own budget and approval (ADR-013).
"""

from datetime import date
from decimal import Decimal
from typing import Any
import uuid

from sqlalchemy import Integer, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.assistant.structure import vision_text
from lightwake_domain.auth import Actor
from lightwake_domain.enums import ChecklistKind, NodeKind, NodeOrigin, ProposalStatus, Role
from lightwake_domain.errors import ConflictError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import (
    CanvasEdge,
    CanvasNode,
    Location,
    Part,
    Permit,
    Proposal,
    Shot,
)
from lightwake_domain.schemas import (
    ChangeIn,
    GearAssignIn,
    LocationIn,
    NodeIn,
    PartIn,
    PermitIn,
    ProjectPatch,
    ProposalIn,
    RealityIn,
    ShotIn,
    SoundCueIn,
)
from lightwake_domain.services import canvas as canvas_svc
from lightwake_domain.services import gear as gear_svc
from lightwake_domain.services import notifications, snapshots
from lightwake_domain.services import projects as svc
from lightwake_domain.services.common import (
    audit,
    get_part,
    get_project,
    get_shot_by_code,
    parse_shot_code,
    quiet_audit,
    shot_code,
)

GHOST_OPS = {
    "update_project": NodeKind.NOTE,  # the vision: a note that carries the angle and contrasts
    "create_part": NodeKind.PART,
    "upsert_shot": NodeKind.SHOT,
    "create_location": NodeKind.LOCATION,
    "add_note": NodeKind.NOTE,
}


def validate_change(change: ChangeIn) -> None:
    """Fails early with the same schema the operation will use on accept."""
    d = {k: v for k, v in change.data.items() if k != "_canvas"}  # layout hint, not data
    match change.op:
        case "create_part":
            PartIn(**d)
        case "upsert_shot":
            ShotIn(**d)
        case "set_reality":
            RealityIn(**{k: v for k, v in d.items() if k != "code"})
            if "code" not in d:
                raise ValidationError("set_reality needs a shot code")
        case "create_location":
            LocationIn(**d)
        case "create_permit":
            PermitIn(**d)
        case "add_cue":
            SoundCueIn(**d)
        case "add_checklist_item":
            ChecklistKind(d.get("list", ""))
        case "update_project":
            ProjectPatch(**d)
        case "assign_gear":
            gear_in = GearAssignIn(**d)
            if not gear_in.items and not gear_in.kit:
                raise ValidationError("assign_gear needs at least one piece or a kit")
        case "update_location":
            if not str(d.get("name") or "").strip():
                raise ValidationError("update_location needs the name of an existing location")
            LocationIn(**d)
        case "update_permit":
            if not str(d.get("entity") or "").strip():
                raise ValidationError("update_permit needs the entity of an existing permit")
            PermitIn(**d)
        case "reorder_shots":
            _reorder_codes(d)
        case "add_note" | "add_edge":
            pass


def _reorder_codes(d: dict[str, Any]) -> list[str]:
    """The codes of a `reorder_shots` change: at least two, well formed, none repeated."""
    codes = d.get("order")
    if not isinstance(codes, list) or len(codes) < 2:
        raise ValidationError("reorder_shots needs the shot codes in their new order")
    for c in codes:
        parse_shot_code(str(c))
    if len(set(codes)) != len(codes):
        raise ValidationError("reorder_shots lists a code twice")
    return [str(c) for c in codes]


async def propose(
    session: AsyncSession, actor: Actor, ref: str, data: ProposalIn, origin: str = "canvas"
) -> Proposal:
    """Stores the proposal and draws ghost nodes for what it would create. Writes no domain row."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    for change in data.changes:
        validate_change(change)
    cost = sum(
        (Decimal(str(c.data.get("estimated_cost", 0))) for c in data.changes if c.paid), Decimal(0)
    )
    proposal = Proposal(
        workspace_id=actor.workspace_id,
        project_id=project.id,
        canvas_id=data.canvas_id,
        request=data.request,
        summary=data.summary,
        context=data.context or {},
        changes=[c.model_dump() for c in data.changes],
        criteria=data.criteria,
        estimated_cost=cost or None,
        origin=origin,
        created_by=f"{actor.via}:{actor.user_id}",
    )
    session.add(proposal)
    await session.flush()

    ghosts = []
    for i, change in enumerate(data.changes):
        kind = GHOST_OPS.get(change.op)
        if kind is None or (change.op == "update_project" and not vision_text(change.data)):
            continue
        pos = change.data.get("_canvas", {})
        preview = {k: v for k, v in change.data.items() if k != "_canvas"}
        if change.op == "update_project":
            preview = {"text": vision_text(change.data)}
        ghosts.append(
            NodeIn(
                kind=kind,
                x=pos.get("x"),
                y=pos.get("y"),
                width=pos.get("width"),
                height=pos.get("height"),
                content={"change": i, "preview": preview},
            )
        )
    if ghosts:
        await canvas_svc.place_nodes(
            session,
            actor,
            str(project.id),
            ghosts,
            origin=NodeOrigin.AI,
            proposal_id=proposal.id,
            as_block=True,
        )
    audit(session, actor, "proposal.created", project.slug, changes=len(data.changes))
    await live.emit(session, project.id, live.PROPOSALS, [proposal.id], actor)
    return proposal


async def _apply(
    session: AsyncSession, actor: Actor, ref: str, change: dict[str, Any]
) -> str | None:
    """Applies one change; returns the shot code / location name it created, if any. The batch
    writes it calls leave no entries of their own: `proposal.accepted` is the one entry."""
    with quiet_audit():
        return await _apply_change(session, actor, ref, change)


async def _apply_change(
    session: AsyncSession, actor: Actor, ref: str, change: dict[str, Any]
) -> str | None:
    op, d = change["op"], {k: v for k, v in change["data"].items() if k != "_canvas"}
    match op:
        case "create_part":
            await svc.upsert_parts(session, actor, ref, [PartIn(**d)])
        case "upsert_shot":
            shot = (await svc.upsert_shots(session, actor, ref, [ShotIn(**d)]))[0]
            await session.refresh(shot, ["part"])
            return shot_code(shot.part.order, shot.order)
        case "set_reality":
            code = d.pop("code")
            await svc.set_reality(session, actor, ref, code, RealityIn(**d))
        case "create_location":
            return (await svc.upsert_locations(session, actor, ref, [LocationIn(**d)]))[0].name
        case "create_permit":
            await svc.upsert_permits(session, actor, ref, [PermitIn(**d)])
        case "add_cue":
            await svc.add_cues(session, actor, ref, [SoundCueIn(**d)])
        case "add_checklist_item":
            await svc.add_checklist_items(
                session, actor, ref, ChecklistKind(d["list"]), [d["text"]]
            )
        case "update_project":
            await svc.update_project(session, actor, ref, ProjectPatch(**d))
        case "assign_gear":
            gear_in = GearAssignIn(**d)
            await gear_svc.add_to_shot(
                session, actor, ref, gear_in.code, gear_in.items, gear_in.kit
            )
        case "update_location":
            await _require_location(session, actor, ref, str(d["name"]))
            return (await svc.upsert_locations(session, actor, ref, [LocationIn(**d)]))[0].name
        case "update_permit":
            await _require_permit(session, actor, ref, str(d["entity"]))
            await svc.upsert_permits(session, actor, ref, [PermitIn(**d)])
        case "reorder_shots":
            await _reorder(session, actor, ref, _reorder_codes(d))
        case "add_note" | "add_edge":
            pass
    return None


async def _require_location(session: AsyncSession, actor: Actor, ref: str, name: str) -> None:
    """An update never creates: the upsert behind it would."""
    project = await get_project(session, actor, ref)
    found = await session.execute(
        select(Location.id).where(Location.project_id == project.id, Location.name == name)
    )
    if found.first() is None:
        raise NotFoundError("location not found", name=name)


async def _require_permit(session: AsyncSession, actor: Actor, ref: str, entity: str) -> None:
    project = await get_project(session, actor, ref)
    found = await session.execute(
        select(Permit.id).where(Permit.project_id == project.id, Permit.entity == entity)
    )
    if found.first() is None:
        raise NotFoundError("permit not found", entity=entity)


async def _reorder(session: AsyncSession, actor: Actor, ref: str, codes: list[str]) -> None:
    """`move_shots` renumbers inside each part from the list it gets, so the list must name every
    shot of every part it touches, as they are NOW: a stale proposal fails instead of scrambling."""
    project = await get_project(session, actor, ref)
    touched = {parse_shot_code(c)[0] for c in codes}
    current = (
        await session.execute(
            select(Part.order, Shot.order)
            .join(Shot, Shot.part_id == Part.id)
            .where(Shot.project_id == project.id, Part.order.in_(touched))
        )
    ).all()
    expected = {shot_code(p, s) for p, s in current}
    if set(codes) != expected:
        raise ConflictError("the shots changed since this order was proposed")
    await svc.move_shots(session, actor, ref, codes)


async def _location_id(session: AsyncSession, project_id: uuid.UUID, name: str) -> uuid.UUID:
    return (
        await session.execute(
            select(Location.id).where(Location.project_id == project_id, Location.name == name)
        )
    ).scalar_one()


def decided_from(context: dict | None) -> dict[int, str]:
    """Per-change decisions kept in a proposal's context: index -> applied|discarded."""
    raw = (context or {}).get("decided") or {}
    return {int(k): str(v) for k, v in raw.items()}


def decided_of(proposal: Proposal) -> dict[int, str]:
    return decided_from(proposal.context)


def _store_decided(proposal: Proposal, decided: dict[int, str]) -> None:
    # a new dict: JSONB mutation is not tracked in place
    proposal.context = {
        **(proposal.context or {}),
        "decided": {str(k): v for k, v in sorted(decided.items())},
    }


def remaining_of(proposal: Proposal) -> list[int]:
    """Indexes still open to a yes or a no. Paid changes are never open here (ADR-013)."""
    done = decided_of(proposal)
    return [i for i, c in enumerate(proposal.changes) if i not in done and not c.get("paid")]


def _without_unaccepted_places(
    proposal: Proposal, change: dict[str, Any], chosen: set[int], decided: dict[int, str]
) -> dict[str, Any]:
    """A shot that names a place proposed in the same proposal links only to places that were
    accepted: linking creates the row, and a place the user turned down must not appear."""
    names = change["data"].get("locations")
    if change["op"] != "upsert_shot" or not names:
        return change
    proposed = {
        c["data"].get("name"): j
        for j, c in enumerate(proposal.changes)
        if c["op"] == "create_location"
    }
    keep = [
        n
        for n in names
        if n not in proposed
        or decided.get(proposed[n]) == "applied"
        or (proposed[n] in chosen and not proposal.changes[proposed[n]].get("paid"))
    ]
    if keep == names:
        return change
    return {**change, "data": {**change["data"], "locations": keep}}


async def _finish(session: AsyncSession, proposal: Proposal, decided: dict[int, str]) -> None:
    """Closes a card-by-card proposal: leftover ghosts and paid changes go, edges become real."""
    # decided ghosts already left the proposal (real, or deleted): what is left is paid or unopened
    await session.execute(delete(CanvasNode).where(CanvasNode.proposal_id == proposal.id))
    for edge in (
        await session.execute(select(CanvasEdge).where(CanvasEdge.proposal_id == proposal.id))
    ).scalars():
        edge.proposal_id = None
    applied = sum(1 for v in decided.values() if v == "applied")
    if applied == 0:
        proposal.status = ProposalStatus.DISCARDED
    elif applied == len(proposal.changes):
        proposal.status = ProposalStatus.ACCEPTED
    else:
        proposal.status = ProposalStatus.PARTIAL


async def accept(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    proposal_id: uuid.UUID,
    only: list[int] | None = None,
    *,
    incremental: bool = False,
) -> Proposal:
    """Applies the chosen changes (default: all) and closes the proposal.

    With `incremental` the proposal stays pending until every unpaid change has had its yes or
    no: the unchosen ghosts stay on the board and `context["decided"]` remembers each decision.
    `only=None` then means every change still open.
    """
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    proposal = await session.get(Proposal, proposal_id)
    if proposal is None or proposal.project_id != project.id:
        raise NotFoundError("proposal not found")
    if proposal.status != ProposalStatus.PENDING:
        raise ConflictError("proposal already decided", status=proposal.status)

    decided = decided_of(proposal)
    if incremental:
        open_ = remaining_of(proposal)
        chosen = set(open_ if only is None else only)
        if any(not 0 <= i < len(proposal.changes) for i in chosen):
            raise ValidationError("change index out of range")
        if clash := sorted(chosen & set(decided)):
            raise ConflictError("change already decided", index=clash[0], state=decided[clash[0]])
    else:
        chosen = set(range(len(proposal.changes)) if only is None else only)

    if proposal.snapshot_id is None:
        snap = await snapshots.take(
            session,
            actor,
            str(project.id),
            f"before proposal: {proposal.request[:80]}",
            created_by="ai",
        )
        proposal.snapshot_id = snap.id
    ghosts = {
        (n.content or {}).get("change"): n
        for n in (
            await session.execute(select(CanvasNode).where(CanvasNode.proposal_id == proposal.id))
        ).scalars()
    }
    for i, change in enumerate(proposal.changes):
        ghost = ghosts.get(i)
        if i in decided:
            continue
        if i not in chosen or change.get("paid"):
            if ghost is not None and not incremental:
                await session.delete(ghost)
            continue
        created = await _apply(
            session,
            actor,
            str(project.id),
            _without_unaccepted_places(proposal, change, chosen, decided),
        )
        decided[i] = "applied"
        if ghost is not None:
            ghost.proposal_id = None
            ghost.origin = NodeOrigin.AI
            if change["op"] == "upsert_shot" and created:
                ghost.shot_id = (await get_shot_by_code(session, project, created)).id
            elif change["op"] == "create_location" and created:
                ghost.location_id = await _location_id(session, project.id, created)
            elif change["op"] == "create_part":
                ghost.part_id = (await get_part(session, project, int(change["data"]["order"]))).id
            ghost.content = (
                {"text": change["data"].get("text", "")}
                if change["op"] == "add_note"
                else {"text": vision_text(change["data"])}
                if change["op"] == "update_project"
                else None
            )
    _store_decided(proposal, decided)
    if incremental and remaining_of(proposal):
        audit(session, actor, "proposal.accepted", project.slug, applied=len(chosen))
        await session.flush()
        await live.emit(session, project.id, live.PROPOSALS, [proposal.id], actor)
        return proposal
    if incremental:
        await _finish(session, proposal, decided)
    else:
        # proposed edges become real ones once their proposal is decided
        for edge in (
            await session.execute(select(CanvasEdge).where(CanvasEdge.proposal_id == proposal.id))
        ).scalars():
            edge.proposal_id = None
        applied = sum(1 for v in decided.values() if v == "applied")
        proposal.status = (
            ProposalStatus.ACCEPTED if applied == len(proposal.changes) else ProposalStatus.PARTIAL
        )
    audit(
        session,
        actor,
        "proposal.accepted",
        project.slug,
        applied=sum(1 for v in decided.values() if v == "applied"),
        on=date.today(),
    )
    await session.flush()
    await notifications.proposal_accepted(
        session, actor, project, proposal, sum(1 for v in decided.values() if v == "applied")
    )
    await live.emit(session, project.id, live.PROPOSALS, [proposal.id], actor)
    return proposal


async def discard(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    proposal_id: uuid.UUID,
    only: list[int] | None = None,
) -> Proposal:
    """Throws the proposal away, or (with `only`) just those changes, card by card."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    proposal = await session.get(Proposal, proposal_id)
    if proposal is None or proposal.project_id != project.id:
        raise NotFoundError("proposal not found")
    if only is None:
        await session.execute(delete(CanvasNode).where(CanvasNode.proposal_id == proposal.id))
        await session.execute(delete(CanvasEdge).where(CanvasEdge.proposal_id == proposal.id))
        proposal.status = ProposalStatus.DISCARDED
        audit(session, actor, "proposal.discarded", project.slug)
        await live.emit(session, project.id, live.PROPOSALS, [proposal.id], actor)
        return proposal
    if proposal.status != ProposalStatus.PENDING:
        raise ConflictError("proposal already decided", status=proposal.status)
    decided = decided_of(proposal)
    if any(not 0 <= i < len(proposal.changes) for i in only):
        raise ValidationError("change index out of range")
    if clash := sorted(set(only) & set(decided)):
        raise ConflictError("change already decided", index=clash[0], state=decided[clash[0]])
    for i in only:
        await session.execute(
            delete(CanvasNode).where(
                CanvasNode.proposal_id == proposal.id,
                CanvasNode.content["change"].astext.cast(Integer) == i,
            )
        )
        decided[i] = "discarded"
    _store_decided(proposal, decided)
    if not remaining_of(proposal):
        await _finish(session, proposal, decided)
    audit(session, actor, "proposal.discarded", project.slug, changes=len(only))
    await session.flush()
    await live.emit(session, project.id, live.PROPOSALS, [proposal.id], actor)
    return proposal


async def list_pending(session: AsyncSession, actor: Actor, ref: str) -> list[Proposal]:
    project = await get_project(session, actor, ref)
    return list(
        (
            await session.execute(
                select(Proposal)
                .where(Proposal.project_id == project.id, Proposal.status == ProposalStatus.PENDING)
                .order_by(Proposal.created_at)
            )
        ).scalars()
    )
