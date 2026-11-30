# SPDX-License-Identifier: AGPL-3.0-or-later
"""Promoting a free canvas note into a shot (README §3: «una nota libre puede promoverse a plano»)."""

from typing import Any
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import NodeKind, Role
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.models import Canvas, CanvasNode, Shot
from lightwake_domain.schemas import ShotIn
from lightwake_domain.services import projects as projects_svc
from lightwake_domain.services.common import audit, get_part, get_project


def _note_text(content: Any) -> str:
    """The canvas stores a note as a plain string; a `{"text"}` object is accepted too."""
    if isinstance(content, str):
        return content.strip()
    if isinstance(content, dict):
        return str(content.get("text") or content.get("title") or "").strip()
    return ""


async def promote_note(
    session: AsyncSession, actor: Actor, ref: str, node_id: uuid.UUID, part: str
) -> Shot:
    """Turns a free note into a new shot at the end of an existing part (the note's text becomes
    the shot's `what`; reality stays to check) and re-points the node at that shot, keeping its
    place on the canvas. Repeating the call on a promoted node returns the same shot."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    node = await session.get(CanvasNode, node_id)
    canvas = await session.get(Canvas, node.canvas_id) if node is not None else None
    if node is None or canvas is None or canvas.project_id != project.id:
        raise NotFoundError("node not found", id=str(node_id))
    if node.proposal_id is not None:
        raise ValidationError("accept the proposal first: this note is only a suggestion")
    if node.kind == NodeKind.SHOT and node.shot_id is not None:
        shot = await session.get(Shot, node.shot_id)
        if shot is not None:
            return shot
    if node.kind != NodeKind.NOTE:
        raise ValidationError("only a free note can be promoted", kind=node.kind)
    text = _note_text(node.content)
    if not text:
        raise ValidationError("the note is empty")
    try:
        order = int(part)
    except ValueError as exc:
        raise ValidationError("part must be the part's number", part=part) from exc
    await get_part(session, project, order)  # a missing part is a clear not-found, never created
    (shot,) = await projects_svc.upsert_shots(session, actor, ref, [ShotIn(part=order, what=text)])
    node.kind = NodeKind.SHOT
    node.shot_id = shot.id
    node.content = None
    await session.flush()
    audit(session, actor, "canvas.note_promoted", project.slug, node=node_id, shot=shot.id)
    await live.emit(session, project.id, live.CANVAS, [node.id], actor)
    return shot
