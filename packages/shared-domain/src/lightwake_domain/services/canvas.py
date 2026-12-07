# SPDX-License-Identifier: AGPL-3.0-or-later
"""The canvas: a layout layer over domain rows (ADR-008). Moving a node never changes a shot;
deleting a node never deletes a row; deleting a row deletes its nodes (typed FKs cascade).
"""

from decimal import Decimal
from itertools import pairwise
from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.auth import Actor
from lightwake_domain.canvas_layout import (
    UNTAGGED,
    Box,
    Edge,
    Item,
    LayoutMode,
    Within,
    estimate_size,
    free_spot,
    overlap,
    plan_layout,
)
from lightwake_domain.enums import DOMAIN_NODE_KINDS, EdgeKind, NodeKind, NodeOrigin, Role
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.models import (
    Canvas,
    CanvasEdge,
    CanvasNode,
    Document,
    Frame,
    Location,
    Part,
    Permit,
    Project,
    Shot,
    ShotLocation,
    ShotPermit,
    VoiceBlock,
)
from lightwake_domain.schemas import EdgeIn, NodeIn, NodeTagsIn, normalize_tags
from lightwake_domain.services import access
from lightwake_domain.services.common import (
    audit,
    get_part,
    get_project,
    get_shot_by_code,
    get_voice_block,
    record,
    shot_code,
    summary_ids,
    voice_code,
)
from lightwake_domain.sketch import merge_sketch, parse_sketch_change, validate_sketch_content

REF_COLUMN = {
    NodeKind.SHOT: "shot_id",
    NodeKind.PART: "part_id",
    NodeKind.LOCATION: "location_id",
    NodeKind.VOICE_BLOCK: "voice_block_id",
    NodeKind.DOCUMENT: "document_id",
    NodeKind.PERMIT: "permit_id",
}


async def get_canvas(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    name: str | None = None,
    need: Role = Role.VIEWER,
) -> tuple[Project, Canvas]:
    """The named canvas of a project, created on first use (default «Ideas»). A caller that
    writes passes `need=Role.EDITOR`: the effective role in THIS project, not the workspace's."""
    project = await get_project(session, actor, ref, need)
    stmt = select(Canvas).where(Canvas.project_id == project.id).order_by(Canvas.created_at)
    if name:
        stmt = stmt.where(Canvas.name == name)
    canvas = (await session.execute(stmt)).scalars().first()
    if canvas is None:
        actor.write()
        await access.require_project(session, actor, project.id, Role.EDITOR)
        canvas = Canvas(
            workspace_id=actor.workspace_id, project_id=project.id, name=name or "Ideas"
        )
        session.add(canvas)
        await session.flush()
    return project, canvas


_REF_MODEL: dict[NodeKind, Any] = {
    NodeKind.SHOT: Shot,
    NodeKind.PART: Part,
    NodeKind.LOCATION: Location,
    NodeKind.VOICE_BLOCK: VoiceBlock,
    NodeKind.DOCUMENT: Document,
    NodeKind.PERMIT: Permit,
}


def _as_uuid(ref: str) -> uuid.UUID | None:
    try:
        return uuid.UUID(ref)
    except ValueError:
        return None


async def _resolve(session: AsyncSession, project: Project, kind: NodeKind, ref: str) -> uuid.UUID:
    """The domain row a node stands for: its visible key (shot code, part order, voice code,
    place name, document title, permit entity) or the row's own id, which is what `view_canvas`
    returns as `ref` (so a removed node can be placed back, e.g. by the web canvas's undo)."""
    row_id = _as_uuid(ref)
    if row_id is not None:
        model = _REF_MODEL[kind]
        found = (
            await session.execute(
                select(model.id).where(model.id == row_id, model.project_id == project.id)
            )
        ).scalar_one_or_none()
        if found is None:
            raise NotFoundError(f"{kind} not found", ref=ref)
        return found
    if kind == NodeKind.SHOT:
        return (await get_shot_by_code(session, project, ref)).id
    if kind == NodeKind.PART:
        return (await get_part(session, project, int(ref))).id
    if kind == NodeKind.VOICE_BLOCK:
        return (await get_voice_block(session, project, ref)).id
    model, field = {
        NodeKind.LOCATION: (Location, Location.name),
        NodeKind.DOCUMENT: (Document, Document.title),
        NodeKind.PERMIT: (Permit, Permit.entity),
    }[kind]
    row = (
        await session.execute(select(model).where(model.project_id == project.id, field == ref))
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError(f"{kind} not found", ref=ref)
    return row.id


async def place_nodes(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    nodes: list[NodeIn],
    *,
    canvas_name: str | None = None,
    origin: NodeOrigin = NodeOrigin.MANUAL,
    proposal_id: uuid.UUID | None = None,
    as_block: bool = False,
) -> list[CanvasNode]:
    """Places nodes in free space: with no position, in the free spot under the board; with one,
    where asked unless a card is already there (then the nearest free spot). Sizes are stored.

    `as_block` (the ghosts of a proposal) keeps the nodes' relative positions and moves the whole
    set below the board if it would land on it. Part and group frames never count as obstacles
    for a card (cards sit inside them on purpose).
    """
    actor.write()
    for item in nodes:
        # the ghosts of a proposal carry `{change, preview}`, not a drawing; a bare sketch is empty
        if item.kind == NodeKind.SKETCH and proposal_id is None and item.content is not None:
            item.content = validate_sketch_content(item.content)
    project, canvas = await get_canvas(session, actor, ref, canvas_name, Role.EDITOR)
    existing = list(
        (
            await session.execute(select(CanvasNode).where(CanvasNode.canvas_id == canvas.id))
        ).scalars()
    )
    sizes = [
        estimate_size(
            item.kind,
            text=_content_text(item.content),
            stored=(item.width, item.height),
        )
        for item in nodes
    ]
    taken = [_stored_box(n) for n in existing]
    solid = [b for b, n in zip(taken, existing, strict=True) if n.kind not in ("part", "group")]
    shift = 0.0
    if as_block and taken:
        placed = [
            Box(item.x, item.y, w, h)
            for item, (w, h) in zip(nodes, sizes, strict=True)
            if item.x is not None and item.y is not None
        ]
        if any(overlap(p, t) for p in placed for t in taken):
            top = min(p.y for p in placed)
            shift = max(t.bottom for t in taken) + 80 - top
    out = []
    for item, (w, h) in zip(nodes, sizes, strict=True):
        is_frame = item.kind in ("part", "group")
        obstacles = [] if is_frame else solid
        if item.x is None or item.y is None:
            x, y = free_spot(w, h, solid)
        elif as_block:
            x, y = item.x, item.y + shift
        else:
            spot = Box(item.x, item.y, w, h)
            x, y = (
                (item.x, item.y)
                if not any(overlap(spot, o) for o in obstacles)
                else free_spot(w, h, solid, near=(item.x, item.y))
            )
        bw = item.width if item.width is not None else w
        bh = item.height if item.height is not None else h
        node = CanvasNode(
            workspace_id=actor.workspace_id,
            canvas_id=canvas.id,
            kind=item.kind,
            x=Decimal(str(round(x, 2))),
            y=Decimal(str(round(y, 2))),
            width=Decimal(str(round(bw, 2))),
            height=Decimal(str(round(bh, 2))),
            content=item.content,
            style=item.style,
            origin=origin,
            proposal_id=proposal_id,
            tags=list(item.tags),
        )
        box = Box(x, y, bw, bh)
        if not is_frame:
            solid.append(box)
        if item.kind in DOMAIN_NODE_KINDS:
            if item.ref is None:
                if proposal_id is None:
                    raise ValidationError("a domain node needs a ref", kind=item.kind)
            else:
                setattr(
                    node,
                    REF_COLUMN[item.kind],
                    await _resolve(session, project, item.kind, item.ref),
                )
        session.add(node)
        out.append(node)
    await session.flush()
    if proposal_id is None:  # the ghosts of a proposal are told by `proposal.created`
        record(session, actor, "canvas.nodes_added", project.slug, count=len(out))
    await live.emit(session, project.id, live.CANVAS, [n.id for n in out], actor)
    return out


async def add_edges(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    edges: list[EdgeIn],
    *,
    canvas_name: str | None = None,
    proposal_id: uuid.UUID | None = None,
) -> list[CanvasEdge]:
    actor.write()
    project, canvas = await get_canvas(session, actor, ref, canvas_name, Role.EDITOR)
    out = [
        CanvasEdge(
            workspace_id=actor.workspace_id,
            canvas_id=canvas.id,
            source_id=e.source,
            target_id=e.target,
            kind=e.kind,
            label=e.label,
            proposal_id=proposal_id,
        )
        for e in edges
    ]
    session.add_all(out)
    await session.flush()
    if proposal_id is None:
        record(session, actor, "canvas.edges_added", project.slug, count=len(out))
    await live.emit(session, project.id, live.CANVAS, [e.id for e in out], actor)
    return out


async def _own_node(session: AsyncSession, actor: Actor, node_id: uuid.UUID) -> CanvasNode:
    """A node by its own id, only if the actor may edit the project its canvas belongs to."""
    node = await session.get(CanvasNode, node_id)
    canvas = await session.get(Canvas, node.canvas_id) if node is not None else None
    if node is None or canvas is None or node.workspace_id != actor.workspace_id:
        raise NotFoundError("node not found", id=str(node_id))
    await access.require_project(session, actor, canvas.project_id, Role.EDITOR, what="node")
    return node


async def move_nodes(
    session: AsyncSession,
    actor: Actor,
    moves: list[tuple[uuid.UUID, float, float]]
    | list[tuple[uuid.UUID, float, float, float | None, float | None]],
) -> None:
    """Moves nodes; an optional width and height go with the position (undo of a layout)."""
    actor.write()
    by_canvas: dict[uuid.UUID, list[uuid.UUID]] = {}
    resized = 0
    for move in moves:
        node_id, x, y = move[:3]
        node = await _own_node(session, actor, node_id)
        by_canvas.setdefault(node.canvas_id, []).append(node_id)
        node.x, node.y = Decimal(str(x)), Decimal(str(y))
        if len(move) == 5:
            if move[3] is not None:
                node.width = Decimal(str(move[3]))
                resized += 1
            if move[4] is not None:
                node.height = Decimal(str(move[4]))
    await _emit_for_canvases(
        session,
        actor,
        by_canvas,
        "canvas.nodes_moved",
        {"resized": resized} if resized else {},
    )


async def _emit_for_canvases(
    session: AsyncSession,
    actor: Actor,
    by_canvas: dict[uuid.UUID, list[uuid.UUID]],
    action: str,
    detail: dict[str, object],
) -> None:
    """One audit entry and one event per project the canvases belong to (a node write only knows
    its canvas): the entry says how many nodes, the event which."""
    if not by_canvas:
        return
    rows = (
        await session.execute(
            select(Canvas.id, Canvas.project_id, Project.slug)
            .join(Project, Project.id == Canvas.project_id)
            .where(Canvas.id.in_(by_canvas))
        )
    ).all()
    per_project: dict[uuid.UUID, tuple[str, list[uuid.UUID]]] = {}
    for canvas_id, project_id, slug in rows:
        per_project.setdefault(project_id, (slug, []))[1].extend(by_canvas[canvas_id])
    for project_id, (slug, ids) in per_project.items():
        record(session, actor, action, slug, count=len(ids), ids=summary_ids(ids), **detail)
        await live.emit(session, project_id, live.CANVAS, ids, actor)


async def set_sketch(
    session: AsyncSession, actor: Actor, node_id: uuid.UUID, content: dict[str, Any]
) -> CanvasNode:
    """Replaces the whole drawing of a sketch node (last write wins; the web editor sends
    `merge_sketch_change` instead, which keeps what others drew meanwhile). The content is
    validated here, so the API and the MCP share one gate. Tells the project's other viewers."""
    actor.write()
    node = await _own_node(session, actor, node_id)
    if node.kind != NodeKind.SKETCH or node.proposal_id is not None:
        raise ValidationError("only a sketch node holds strokes", id=str(node_id), kind=node.kind)
    node.content = validate_sketch_content(content)
    await session.flush()
    await _emit_for_canvases(
        session, actor, {node.canvas_id: [node_id]}, "canvas.sketch_updated", {}
    )
    return node


async def merge_sketch_change(
    session: AsyncSession, actor: Actor, node_id: uuid.UUID, change: dict[str, Any]
) -> CanvasNode:
    """Applies what one editor changed (strokes and texts added or removed, title, paper, height)
    to the drawing as stored now, so two people drawing at once both keep their strokes. The row is
    locked for the merge, so two merges never read the same drawing. Tells the other viewers."""
    actor.write()
    parsed = parse_sketch_change(change)
    node = await _own_node(session, actor, node_id)
    if node.kind != NodeKind.SKETCH or node.proposal_id is not None:
        raise ValidationError("only a sketch node holds strokes", id=str(node_id), kind=node.kind)
    await session.refresh(node, ["content"], with_for_update=True)
    node.content = merge_sketch(node.content, parsed)
    await session.flush()
    await _emit_for_canvases(
        session, actor, {node.canvas_id: [node_id]}, "canvas.sketch_updated", {}
    )
    return node


async def _project_nodes(
    session: AsyncSession, actor: Actor, ref: str, ids: list[uuid.UUID]
) -> tuple[Project, dict[uuid.UUID, CanvasNode]]:
    """The project (editor role) and the nodes `ids` on its canvases. A node of another project
    or workspace (RLS hides it) is not found, the same as one that does not exist."""
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    rows = (
        (
            await session.execute(
                select(CanvasNode)
                .join(Canvas, Canvas.id == CanvasNode.canvas_id)
                .where(CanvasNode.id.in_(ids), Canvas.project_id == project.id)
            )
        )
        .scalars()
        .all()
    )
    found = {n.id: n for n in rows}
    missing = [str(i) for i in ids if i not in found]
    if missing:
        raise NotFoundError("node not found", id=missing[0])
    return project, found


async def set_node_tags(
    session: AsyncSession, actor: Actor, ref: str, items: list[NodeTagsIn]
) -> int:
    """Gives each node exactly the tags listed (normalised, in that order). Idempotent: the same
    call twice leaves the same tags. Returns how many nodes changed."""
    actor.write()
    project, found = await _project_nodes(session, actor, ref, [i.id for i in items])
    changed = []
    for item in items:
        node = found[item.id]
        if list(node.tags or []) != item.tags:
            node.tags = list(item.tags)
            changed.append(node.id)
    if changed:
        record(session, actor, "canvas.nodes_tagged", project.slug, count=len(changed))
        await live.emit(session, project.id, live.CANVAS, changed, actor)
    return len(changed)


async def tag_nodes(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    ids: list[uuid.UUID],
    add: list[str] | None = None,
    remove: list[str] | None = None,
) -> int:
    """Adds tags at the end of each node's list (the ones it already has keep their place) and
    takes others away. Idempotent. Returns how many nodes changed."""
    adding, removing = normalize_tags(add or []), set(normalize_tags(remove or []))
    _, found = await _project_nodes(session, actor, ref, ids)
    items = []
    for node_id in ids:
        now = [t for t in (found[node_id].tags or []) if t not in removing]
        now += [t for t in adding if t not in now and t not in removing]
        items.append(NodeTagsIn(id=node_id, tags=now))
    return await set_node_tags(session, actor, ref, items)


async def remove_node(session: AsyncSession, actor: Actor, node_id: uuid.UUID) -> None:
    """Removes the node from the canvas. The shot (or any row) it points at stays."""
    actor.write()
    node = await _own_node(session, actor, node_id)
    canvas_id = node.canvas_id
    await session.delete(node)
    await _emit_for_canvases(session, actor, {canvas_id: [node_id]}, "canvas.node_removed", {})


async def remove_edge(session: AsyncSession, actor: Actor, ref: str, edge_id: uuid.UUID) -> None:
    """Removes one edge from the canvas. Nodes and the rows they point at stay."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    edge = await session.get(CanvasEdge, edge_id)
    canvas = await session.get(Canvas, edge.canvas_id) if edge is not None else None
    # Another workspace's edge (RLS hides it) and another project's edge look the same: not found.
    if (
        edge is None
        or canvas is None
        or edge.workspace_id != actor.workspace_id
        or canvas.project_id != project.id
    ):
        raise NotFoundError("edge not found", id=str(edge_id))
    await session.delete(edge)
    audit(session, actor, "canvas.edge_removed", project.slug, edge=edge_id, kind=edge.kind)
    await live.emit(session, project.id, live.CANVAS, [edge_id], actor)


async def overview(session: AsyncSession, actor: Actor, ref: str) -> dict[str, Any]:
    """Counts and the extent of the project's canvases, read only (it never creates a canvas,
    unlike `get_canvas`). No coordinates per node: just how much is there and how far it spreads."""
    actor.read()
    project = await get_project(session, actor, ref)
    canvases = list(
        (
            await session.execute(
                select(Canvas.id, Canvas.name).where(Canvas.project_id == project.id)
            )
        ).all()
    )
    ids = [c.id for c in canvases]
    nodes = (
        list(
            (
                await session.execute(select(CanvasNode).where(CanvasNode.canvas_id.in_(ids)))
            ).scalars()
        )
        if ids
        else []
    )
    edges = (
        list(
            (
                await session.execute(select(CanvasEdge.kind).where(CanvasEdge.canvas_id.in_(ids)))
            ).scalars()
        )
        if ids
        else []
    )
    by_kind: dict[str, int] = {}
    for n in nodes:
        by_kind[str(n.kind)] = by_kind.get(str(n.kind), 0) + 1
    extent = None
    if nodes:
        xs = [float(n.x) for n in nodes]
        ys = [float(n.y) for n in nodes]
        extent = {
            "width": round(max(xs) - min(xs)),
            "height": round(max(ys) - min(ys)),
        }
    return {
        "canvases": [c.name for c in canvases],
        "nodes": len(nodes),
        "by_kind": by_kind,
        "ai_nodes_pending": sum(1 for n in nodes if n.proposal_id is not None),
        "edges": len(edges),
        "extent": extent,
    }


async def view_canvas(
    session: AsyncSession, actor: Actor, ref: str, canvas_name: str | None = None
) -> dict[str, Any]:
    """Nodes with the domain data they show (code, what, reality, active frame)."""
    project, canvas = await get_canvas(session, actor, ref, canvas_name)
    nodes = list(
        (
            await session.execute(select(CanvasNode).where(CanvasNode.canvas_id == canvas.id))
        ).scalars()
    )
    edges = list(
        (
            await session.execute(select(CanvasEdge).where(CanvasEdge.canvas_id == canvas.id))
        ).scalars()
    )
    parts = {
        p.id: p
        for p in (
            await session.execute(select(Part).where(Part.project_id == project.id))
        ).scalars()
    }
    shots = {
        s.id: s
        for s in (
            await session.execute(select(Shot).where(Shot.project_id == project.id))
        ).scalars()
    }
    frames = (
        {
            f.shot_id: str(f.asset_id)
            for f in (
                await session.execute(
                    select(Frame).where(Frame.shot_id.in_(list(shots)), Frame.active.is_(True))
                )
            ).scalars()
        }
        if shots
        else {}
    )
    blocks = {
        b.id: b
        for b in (
            await session.execute(select(VoiceBlock).where(VoiceBlock.project_id == project.id))
        ).scalars()
    }

    locations = {
        r.id: r
        for r in (
            await session.execute(select(Location).where(Location.project_id == project.id))
        ).scalars()
    }
    documents = {
        r.id: r
        for r in (
            await session.execute(select(Document).where(Document.project_id == project.id))
        ).scalars()
    }
    permits = {
        r.id: r
        for r in (
            await session.execute(select(Permit).where(Permit.project_id == project.id))
        ).scalars()
    }

    def data(n: CanvasNode) -> dict[str, Any] | None:
        if n.shot_id and n.shot_id in shots:
            s = shots[n.shot_id]
            return {
                "code": shot_code(parts[s.part_id].order, s.order),
                "what": s.what,
                "reality": s.reality_status,
                "start_s": float(s.start_s) if s.start_s is not None else None,
                "end_s": float(s.end_s) if s.end_s is not None else None,
                "frame_asset": frames.get(s.id),
                "essential": s.essential,
                # photo-only (ADR-007): null on video projects, where they are never stored
                "orientation": s.orientation,
                "takes_target": s.takes_target,
                "delivery_target": s.delivery_target,
                "delivery": s.delivery,
            }
        if n.part_id and n.part_id in parts:
            p = parts[n.part_id]
            return {"order": p.order, "name": p.name, "subtitle": p.subtitle}
        if n.voice_block_id and n.voice_block_id in blocks:
            b = blocks[n.voice_block_id]
            return {"code": voice_code(b.order), "text": b.text, "author": b.author}
        if n.location_id and n.location_id in locations:
            return {"name": locations[n.location_id].name}
        if n.document_id and n.document_id in documents:
            d = documents[n.document_id]
            return {"title": d.title, "excerpt": d.body_md[:200] or None}
        if n.permit_id and n.permit_id in permits:
            pm = permits[n.permit_id]
            return {"title": pm.entity, "excerpt": pm.scope or None, "status": pm.status}
        return None

    def ref(n: CanvasNode) -> str | None:
        """The id of the domain row a reference node stands for (what a comment thread hangs from)."""
        column = REF_COLUMN.get(NodeKind(n.kind))
        value = getattr(n, column) if column else None
        return str(value) if value else None

    return {
        "canvas": {"id": str(canvas.id), "name": canvas.name, "viewport": canvas.viewport},
        "nodes": [
            {
                "id": str(n.id),
                "kind": n.kind,
                "x": float(n.x),
                "y": float(n.y),
                "width": float(n.width) if n.width is not None else None,
                "height": float(n.height) if n.height is not None else None,
                "content": n.content,
                "origin": n.origin,
                "proposal": str(n.proposal_id) if n.proposal_id else None,
                "data": data(n),
                "ref": ref(n),
                "tags": list(n.tags or []),
            }
            for n in nodes
        ],
        "edges": [
            {
                "id": str(e.id),
                "source": str(e.source_id),
                "target": str(e.target_id),
                "kind": e.kind,
                "label": e.label,
                "proposal": str(e.proposal_id) if e.proposal_id else None,
            }
            for e in edges
        ],
    }


# ── Layout ──────────────────────────────────────────────────────────────────
# The geometry lives in `lightwake_domain.canvas_layout` (pure); this reads the rows it needs,
# runs it and writes the boxes back. Same engine for the API, the MCP and the web.

_TEXT_CONTENT = ("text", "title", "url", "name")


def _content_text(content: Any) -> str:
    if isinstance(content, str):
        return content
    if isinstance(content, dict):
        for key in _TEXT_CONTENT:
            if isinstance(content.get(key), str):
                return content[key]
    return ""


def _stored(n: CanvasNode) -> tuple[float | None, float | None]:
    return (
        float(n.width) if n.width is not None else None,
        float(n.height) if n.height is not None else None,
    )


def _stored_box(n: CanvasNode) -> Box:
    """The box of a node; one stored before sizes were kept (null) gets its estimated size."""
    w, h = _stored(n)
    if w is None or h is None:
        ew, eh = estimate_size(n.kind, text=_content_text(n.content), stored=(w, h))
        w, h = w or ew, h or eh
    return Box(float(n.x), float(n.y), w, h)


def frame_key(n: CanvasNode) -> str | None:
    """The group a frame drawn by «Ordenar por tipo / por etiquetas» stands for (`content.group`:
    `kind:<kind>`, `tag:<tag>` or `untagged`); None for any other node, frames made by hand too.
    Only the key is stored: the label comes from the catalogue and the count is computed."""
    if n.kind != NodeKind.GROUP or not isinstance(n.content, dict):
        return None
    key = n.content.get("group")
    return key if isinstance(key, str) and key else None


def _group_of(n: CanvasNode, mode: LayoutMode) -> str:
    if mode == LayoutMode.KINDS:
        return f"kind:{n.kind}"
    tags = n.tags or []
    return f"tag:{tags[0]}" if tags else UNTAGGED


async def layout_canvas(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    mode: LayoutMode = LayoutMode.PARTS,
    canvas_name: str | None = None,
    ids: list[uuid.UUID] | None = None,
    within: Within = Within.CODE,
) -> int:
    """Lays the canvas out in `mode` (see `canvas_layout`). Returns the shot count.

    Missing shot nodes are created (and, for the modes that group by part, part frames); nodes
    are moved and resized, never deleted, and the rows they point at are never touched. With
    `mode=selection` only the nodes in `ids` move. `kinds` and `tags` put every card in a framed
    column of its group (ordered `within`) and create nothing but their own frames; any mode but
    `selection` drops the group frames it no longer needs (they hold nothing, only a key).
    """
    actor.write()
    project, canvas = await get_canvas(session, actor, ref, canvas_name, Role.EDITOR)
    parts = list(
        (
            await session.execute(
                select(Part).where(Part.project_id == project.id).order_by(Part.order)
            )
        ).scalars()
    )
    shots = list(
        (
            await session.execute(
                select(Shot).where(Shot.project_id == project.id).order_by(Shot.order)
            )
        ).scalars()
    )
    part_order = {p.id: p.order for p in parts}
    nodes = list(
        (
            await session.execute(select(CanvasNode).where(CanvasNode.canvas_id == canvas.id))
        ).scalars()
    )
    selection = mode == LayoutMode.SELECTION
    grouping = mode in (LayoutMode.KINDS, LayoutMode.TAGS)
    if not selection and not grouping:
        have_shot = {n.shot_id for n in nodes if n.shot_id is not None and n.proposal_id is None}
        have_part = {n.part_id for n in nodes if n.part_id is not None and n.proposal_id is None}
        fresh = [
            CanvasNode(
                workspace_id=actor.workspace_id,
                canvas_id=canvas.id,
                kind=NodeKind.SHOT,
                shot_id=s.id,
            )
            for s in shots
            if s.id not in have_shot
        ]
        if mode in (LayoutMode.PARTS, LayoutMode.TIME):
            fresh += [
                CanvasNode(
                    workspace_id=actor.workspace_id,
                    canvas_id=canvas.id,
                    kind=NodeKind.PART,
                    part_id=p.id,
                )
                for p in parts
                if p.id not in have_part
            ]
        session.add_all(fresh)
        await session.flush()
        nodes += fresh

    if not selection:
        cards = [n for n in nodes if n.proposal_id is None and n.kind not in ("part", "group")]
        wanted = {_group_of(n, mode) for n in cards} if grouping else set()
        frames: dict[str, CanvasNode] = {}
        dropped: list[CanvasNode] = []
        for n in nodes:
            key = frame_key(n) if n.proposal_id is None else None
            if key is None:
                continue
            if key in wanted and key not in frames:
                frames[key] = n
            else:
                dropped.append(n)
        for n in dropped:
            await session.delete(n)
        new_frames = [
            CanvasNode(
                workspace_id=actor.workspace_id,
                canvas_id=canvas.id,
                kind=NodeKind.GROUP,
                content={"group": key},
            )
            for key in sorted(wanted - frames.keys())
        ]
        session.add_all(new_frames)
        await session.flush()
        gone = {n.id for n in dropped}
        nodes = [n for n in nodes if n.id not in gone] + new_frames

    shot_by_id = {s.id: s for s in shots}
    links = await _shot_links(session, [s.id for s in shots])
    first_shot_of: dict[tuple[str, uuid.UUID], CanvasNode] = {}
    shot_node: dict[uuid.UUID, CanvasNode] = {}
    for n in sorted(nodes, key=lambda n: (float(n.y), float(n.x), str(n.id))):
        if n.shot_id is not None and n.proposal_id is None and n.shot_id not in shot_node:
            shot_node[n.shot_id] = n
    loc_node: dict[uuid.UUID, CanvasNode] = {}
    for n in nodes:
        if n.location_id is not None and n.proposal_id is None:
            loc_node.setdefault(n.location_id, n)
    ordered_shots = sorted(shots, key=lambda s: (part_order.get(s.part_id, 0), s.order))
    for s in ordered_shots:
        node = shot_node.get(s.id)
        if node is None:
            continue
        for kind, row_id in links.get(s.id, []):
            first_shot_of.setdefault((kind, row_id), node)
        if s.voice_block_id is not None:
            first_shot_of.setdefault(("voice_block", s.voice_block_id), node)

    texts = await _row_texts(session, project, nodes)
    items: list[Item] = []
    for n in nodes:
        text = texts.get(n.id, {})
        w, h = estimate_size(
            n.kind,
            text=text.get("text") or _content_text(n.content),
            title=text.get("title", ""),
            excerpt=text.get("excerpt", ""),
            status=bool(text.get("status")),
            author=bool(text.get("author")),
            stored=_stored(n),
        )
        item = Item(
            id=str(n.id),
            kind=n.kind,
            w=w,
            h=h,
            x=float(n.x),
            y=float(n.y),
            fixed=n.proposal_id is not None,
        )
        if grouping and not item.fixed:
            item.group = frame_key(n) if n.kind == NodeKind.GROUP else _group_of(n, mode)
        if n.kind == NodeKind.PART and n.part_id is not None:
            item.part = part_order.get(n.part_id)
        elif n.kind == NodeKind.SHOT:
            shot = shot_by_id.get(n.shot_id) if n.shot_id else None
            if shot is None or shot_node.get(shot.id) is not n:
                item.kind = "note"  # a second node for the same shot: laid out as a free card
                item.w, item.h = estimate_size("shot")
            else:
                item.part, item.order = part_order.get(shot.part_id), shot.order
                item.start_s = float(shot.start_s) if shot.start_s is not None else None
                primary = next((r for k, r in links.get(shot.id, []) if k == "location"), None)
                if primary is not None and primary in loc_node:
                    item.place = str(loc_node[primary].id)
        else:
            key = next(
                (
                    (k, r)
                    for k, r in (
                        ("location", n.location_id),
                        ("permit", n.permit_id),
                        ("voice_block", n.voice_block_id),
                    )
                    if r is not None
                ),
                None,
            )
            owner = first_shot_of.get(key) if key else None
            item.anchor = str(owner.id) if owner else None
        items.append(item)

    edges = [
        Edge(str(e.source_id), str(e.target_id), e.kind)
        for e in (
            await session.execute(select(CanvasEdge).where(CanvasEdge.canvas_id == canvas.id))
        ).scalars()
        if e.proposal_id is None
    ]
    selected = {str(i) for i in ids or []}
    plan = plan_layout(items, edges, mode, selected, within)
    by_id = {str(n.id): n for n in nodes}
    for node_id, box in plan.boxes.items():
        n = by_id[node_id]
        n.x, n.y = Decimal(str(round(box.x, 2))), Decimal(str(round(box.y, 2)))
        n.width, n.height = Decimal(str(round(box.w, 2))), Decimal(str(round(box.h, 2)))
    await session.flush()

    if mode == LayoutMode.PARTS:
        await _thread_parts(session, actor, canvas, nodes, parts)
    # a layout touches most of the board: the viewers fetch it again instead of getting every id
    record(
        session,
        actor,
        "canvas.laid_out",
        project.slug,
        mode=mode.value,
        **({"within": within.value} if grouping else {}),
        nodes=len(plan.boxes),
        shots=len(shots),
    )
    await live.emit(session, project.id, live.CANVAS, None, actor)
    return len(shots)


async def layout_by_parts(
    session: AsyncSession, actor: Actor, ref: str, canvas_name: str | None = None
) -> int:
    """`layout_canvas` in the `parts` mode (kept for the callers that only know this one)."""
    return await layout_canvas(session, actor, ref, LayoutMode.PARTS, canvas_name)


async def _thread_parts(
    session: AsyncSession,
    actor: Actor,
    canvas: Canvas,
    nodes: list[CanvasNode],
    parts: list[Part],
) -> None:
    """Part -> part sequence edges, once (the order inside a column is implied by the layout)."""
    by_part = {n.part_id: n for n in nodes if n.part_id is not None and n.proposal_id is None}
    frames = [by_part[p.id] for p in parts if p.id in by_part]
    existing = {
        (e.source_id, e.target_id)
        for e in (
            await session.execute(
                select(CanvasEdge).where(
                    CanvasEdge.canvas_id == canvas.id, CanvasEdge.kind == EdgeKind.SEQUENCE
                )
            )
        ).scalars()
    }
    for a, b in pairwise(frames):
        if (a.id, b.id) not in existing:
            session.add(
                CanvasEdge(
                    workspace_id=actor.workspace_id,
                    canvas_id=canvas.id,
                    source_id=a.id,
                    target_id=b.id,
                    kind=EdgeKind.SEQUENCE,
                )
            )
    await session.flush()


async def _shot_links(
    session: AsyncSession, shot_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[tuple[str, uuid.UUID]]]:
    """Per shot: its places (primary first) and its permits, as ("location"|"permit", row id)."""
    out: dict[uuid.UUID, list[tuple[str, uuid.UUID]]] = {}
    if not shot_ids:
        return out
    locs = (
        await session.execute(
            select(ShotLocation)
            .where(ShotLocation.shot_id.in_(shot_ids))
            .order_by(ShotLocation.role != "primary", ShotLocation.order)  # primary first
        )
    ).scalars()
    for r in locs:
        out.setdefault(r.shot_id, []).append(("location", r.location_id))
    permits = (
        await session.execute(select(ShotPermit).where(ShotPermit.shot_id.in_(shot_ids)))
    ).scalars()
    for p in permits:
        out.setdefault(p.shot_id, []).append(("permit", p.permit_id))
    return out


async def _row_texts(
    session: AsyncSession, project: Project, nodes: list[CanvasNode]
) -> dict[uuid.UUID, dict[str, Any]]:
    """The text each domain node shows, so its size can be estimated (never stored on the node)."""
    out: dict[uuid.UUID, dict[str, Any]] = {}
    for model, attr, fill in (
        (VoiceBlock, "voice_block_id", lambda r: {"text": r.text, "author": r.author}),
        (
            Document,
            "document_id",
            lambda r: {"title": r.title, "excerpt": (r.body_md or "")[:200]},
        ),
        (
            Permit,
            "permit_id",
            lambda r: {"title": r.entity, "excerpt": r.scope or "", "status": r.status},
        ),
    ):
        wanted = {getattr(n, attr) for n in nodes if getattr(n, attr) is not None}
        if not wanted:
            continue
        rows = {
            r.id: r
            for r in (await session.execute(select(model).where(model.id.in_(wanted)))).scalars()
        }
        for n in nodes:
            row = rows.get(getattr(n, attr))
            if row is not None:
                out[n.id] = fill(row)
    return out
