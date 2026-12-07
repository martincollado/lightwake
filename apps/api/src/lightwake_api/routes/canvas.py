# SPDX-License-Identifier: AGPL-3.0-or-later
"""The canvas layer and live project events (SSE)."""

import asyncio
from collections.abc import AsyncGenerator
import json
import uuid

from fastapi import APIRouter, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel
from sqlalchemy import select

from lightwake_api.deps import CurrentActor, Db, current_actor
from lightwake_domain.canvas_layout import LayoutMode, Within
from lightwake_domain.db import bind_workspace
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError, NotFoundError
from lightwake_domain.persistence.models import AuditEntry
from lightwake_domain.schemas import EdgeIn, NodeIn, NodeTagsIn
from lightwake_domain.services import access, canvas
from lightwake_domain.services.common import get_project

router = APIRouter(prefix="/v1/projects/{ref}", tags=["canvas"])


@router.get("/canvas")
async def view(ref: str, actor: CurrentActor, db: Db, name: str | None = None) -> dict:
    return await canvas.view_canvas(db, actor, ref, name)


@router.post("/canvas/nodes", status_code=201)
async def place(
    ref: str, items: list[NodeIn], actor: CurrentActor, db: Db, name: str | None = None
) -> dict:
    placed = await canvas.place_nodes(db, actor, ref, items, canvas_name=name)
    view = await canvas.view_canvas(db, actor, ref, name)
    # the ids of the new nodes, in the order sent (the web canvas's undo needs them)
    return {**view, "placed": [str(n.id) for n in placed]}


@router.post("/canvas/edges", status_code=201)
async def edges(
    ref: str, items: list[EdgeIn], actor: CurrentActor, db: Db, name: str | None = None
) -> dict:
    added = await canvas.add_edges(db, actor, ref, items, canvas_name=name)
    return {"count": len(items), "ids": [str(e.id) for e in added]}


class Move(BaseModel):
    id: uuid.UUID
    x: float
    y: float
    width: float | None = None
    height: float | None = None


@router.patch("/canvas/nodes/positions")
async def move(ref: str, items: list[Move], actor: CurrentActor, db: Db) -> dict:
    await get_project(db, actor, ref, Role.EDITOR)  # the project first: nodes are checked by id
    await canvas.move_nodes(db, actor, [(m.id, m.x, m.y, m.width, m.height) for m in items])
    return {"count": len(items)}


class TagsIn(BaseModel):
    nodes: list[NodeTagsIn]  # each node with its whole tag list, in order (the first decides)


@router.put("/canvas/nodes/tags")
async def set_tags(ref: str, body: TagsIn, actor: CurrentActor, db: Db) -> dict:
    """Sets the tags of nodes (normalised; idempotent). «Ordenar por etiquetas» groups by them."""
    changed = await canvas.set_node_tags(db, actor, ref, body.nodes)
    return {"count": len(body.nodes), "changed": changed}


@router.put("/canvas/nodes/{node_id}/sketch")
async def set_sketch(
    ref: str, node_id: uuid.UUID, content: dict, actor: CurrentActor, db: Db
) -> dict:
    """Saves the strokes of a sketch node (the whole drawing: last write wins)."""
    await get_project(db, actor, ref, Role.EDITOR)
    node = await canvas.set_sketch(db, actor, node_id, content)
    return {"id": str(node.id), "content": node.content}


@router.patch("/canvas/nodes/{node_id}/sketch")
async def merge_sketch(
    ref: str, node_id: uuid.UUID, change: dict, actor: CurrentActor, db: Db
) -> dict:
    """Merges what one editor changed into the drawing as stored now (strokes and texts added or
    removed; title, paper and height when sent) and returns the merged drawing."""
    await get_project(db, actor, ref, Role.EDITOR)
    node = await canvas.merge_sketch_change(db, actor, node_id, change)
    return {"id": str(node.id), "content": node.content}


@router.delete("/canvas/nodes/{node_id}", status_code=204)
async def remove(ref: str, node_id: uuid.UUID, actor: CurrentActor, db: Db) -> None:
    await get_project(db, actor, ref, Role.EDITOR)
    await canvas.remove_node(db, actor, node_id)


@router.delete("/canvas/edges/{edge_id}", status_code=204)
async def remove_edge(ref: str, edge_id: uuid.UUID, actor: CurrentActor, db: Db) -> None:
    await canvas.remove_edge(db, actor, ref, edge_id)


class LayoutIn(BaseModel):
    mode: LayoutMode = LayoutMode.PARTS
    ids: list[uuid.UUID] | None = None  # the nodes to arrange, for mode=selection
    within: Within = Within.CODE  # kinds and tags: the order inside each group


@router.post("/canvas/layout")
async def layout(
    ref: str,
    actor: CurrentActor,
    db: Db,
    name: str | None = None,
    body: LayoutIn | None = None,
) -> dict:
    """Arranges the canvas (parts, time, sites, grid, kinds, tags) or only the selected nodes. No
    overlaps."""
    body = body or LayoutIn()
    count = await canvas.layout_canvas(db, actor, ref, body.mode, name, body.ids, body.within)
    return {"count": count}


@router.get("/events")
async def events(ref: str, request: Request, actor: CurrentActor, db: Db) -> StreamingResponse:
    """Server-sent events with the project's audit trail (proposals, upserts, MCP writes).

    The trail names the project's rows and who changed them, so it is project data: access is
    decided at connect AND again on every poll (2 s): the actor is resolved again (the API's
    actor cache is dropped on every access change, so a new workspace role or a removed member
    shows up) and `get_project` runs in the same transaction that reads the batch. Whoever lost
    access gets the stream closed within one poll, before anything more is sent; the browser's
    EventSource then reconnects and the connect-time check answers 404/403 (ADR-038 §1)."""
    project = await get_project(db, actor, ref)
    slug = project.slug
    factory = request.app.state.app_factory

    async def stream() -> AsyncGenerator[str]:
        last = None
        while not await request.is_disconnected():
            try:
                current = await current_actor(request)  # role and membership as of now
            except HTTPException:
                return  # no longer a member of the instance, or the session ended
            async with factory() as s, s.begin():
                await bind_workspace(s, current.workspace_id)
                try:
                    await get_project(s, current, ref)
                except NotFoundError, ForbiddenError:
                    return  # lost access: end the stream before reading anything else
                stmt = select(AuditEntry).where(access.project_target(slug)).order_by(AuditEntry.at)
                if last is not None:
                    stmt = stmt.where(AuditEntry.at > last)
                rows = (await s.execute(stmt.limit(50))).scalars().all()
            for row in rows:
                last = row.at
                yield f"event: change\ndata: {json.dumps({'action': row.action, 'target': row.target, 'actor': row.actor})}\n\n"
            yield ": keep-alive\n\n"
            await asyncio.sleep(2)

    return StreamingResponse(stream(), media_type="text/event-stream")
