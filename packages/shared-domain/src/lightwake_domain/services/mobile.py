# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the native app reads and writes besides notes and captures (ADR-049): the person's
workspaces and projects, a project's shots and sites, its sketches and the photos of its notes.

Everything here goes through the services' own checks (`get_project`, the per-project access rule of
ADR-038, `Actor.write`), so the app sees and changes exactly what the same person could on the web:
nothing here widens access. Notes are in `notes.py`.
"""

from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor, rank
from lightwake_domain.enums import AssetKind, NodeKind, ProjectStatus, Role
from lightwake_domain.errors import NotFoundError, TooLargeError
from lightwake_domain.persistence.models import (
    Asset,
    Canvas,
    CanvasNode,
    Frame,
    Location,
    Part,
    Project,
    Shot,
    ShotLocation,
)
from lightwake_domain.schemas import NodeIn
from lightwake_domain.services import access, media
from lightwake_domain.services import canvas as canvas_svc
from lightwake_domain.services import projects as projects_svc
from lightwake_domain.services import workspaces as workspaces_svc
from lightwake_domain.services.captures import sniff_image
from lightwake_domain.services.common import get_project, shot_code
from lightwake_domain.services.notes import PHOTO_MIMES
from lightwake_domain.sketch import keep_stroke_tools, validate_sketch_content

MAX_PHOTO_BYTES = 25 * 1024 * 1024  # as the capture path
#: what the app may fetch through its image route: the photos of its notes and the shots' frames
IMAGE_KINDS = frozenset({AssetKind.REFERENCE, AssetKind.FRAME})


async def workspaces(owner_session: AsyncSession, actor: Actor) -> list[dict[str, Any]]:
    """The caller's workspaces (owner-role session, filtered by the caller). The grant belongs to
    ONE of them (`connected`): to work in another one the person connects the app again from it."""
    found = await workspaces_svc.list_for_user(owner_session, actor.user_id, actor.workspace_id)
    return [
        {
            "id": str(w.id),
            "name": w.name,
            "role": w.role,
            "connected": w.active,
            "project_count": w.project_count,
        }
        for w in found
    ]


async def projects(session: AsyncSession, actor: Actor) -> list[dict[str, Any]]:
    """Projects the person sees (not the archived ones), the most recently touched first, each
    with their effective role there (`can_write`: whether the notes and sketches may be edited)."""
    out = []
    for p in await projects_svc.list_projects(session, actor):
        if p.status == ProjectStatus.ARCHIVED.value:
            continue
        role = await access.project_role(session, actor, p.id) or Role.VIEWER
        out.append(
            {
                "id": str(p.id),
                "slug": p.slug,
                "title": p.title,
                "kind": p.kind,
                "status": p.status,
                "role": role,
                "can_write": rank(role) >= rank(Role.EDITOR),
                "updated_at": p.updated_at.isoformat(),
            }
        )
    return out


async def shots(session: AsyncSession, actor: Actor, ref: str) -> list[dict[str, Any]]:
    project = await get_project(session, actor, ref)
    rows = (
        await session.execute(
            select(Part, Shot)
            .join(Shot, Shot.part_id == Part.id)
            .where(Part.project_id == project.id)
            .order_by(Part.order, Shot.order)
        )
    ).all()
    frames = dict(
        (
            await session.execute(
                select(Frame.shot_id, Frame.asset_id)
                .join(Shot, Shot.id == Frame.shot_id)
                .where(Shot.project_id == project.id, Frame.active.is_(True))
            )
        ).all()
    )
    sites: dict[uuid.UUID, list[str]] = {}
    for shot_id, site_id in (
        await session.execute(
            select(ShotLocation.shot_id, ShotLocation.location_id)
            .join(Shot, Shot.id == ShotLocation.shot_id)
            .where(Shot.project_id == project.id)
            .order_by(ShotLocation.order)
        )
    ).all():
        sites.setdefault(shot_id, []).append(str(site_id))
    return [
        {
            "id": str(s.id),
            "code": shot_code(p.order, s.order),
            "part": {"order": p.order, "name": p.name},
            "what": s.what,
            "reality": s.reality_status,
            "frame_asset_id": str(frames[s.id]) if s.id in frames else None,
            "site_ids": sites.get(s.id, []),
        }
        for p, s in rows
    ]


async def parts(session: AsyncSession, actor: Actor, ref: str) -> list[dict[str, Any]]:
    """The project's parts in order: where a note may be promoted to."""
    project = await get_project(session, actor, ref)
    rows = (
        await session.execute(
            select(Part.id, Part.name, Part.order)
            .where(Part.project_id == project.id)
            .order_by(Part.order)
        )
    ).all()
    return [{"id": str(pid), "name": name, "position": order} for pid, name, order in rows]


async def sites(session: AsyncSession, actor: Actor, ref: str) -> list[dict[str, Any]]:
    project = await get_project(session, actor, ref)
    rows = (
        await session.execute(
            select(Location).where(Location.project_id == project.id).order_by(Location.name)
        )
    ).scalars()
    by_site: dict[uuid.UUID, list[str]] = {}
    for site_id, part, order in (
        await session.execute(
            select(ShotLocation.location_id, Part.order, Shot.order)
            .join(Shot, Shot.id == ShotLocation.shot_id)
            .join(Part, Part.id == Shot.part_id)
            .where(Shot.project_id == project.id)
            .order_by(Part.order, Shot.order)
        )
    ).all():
        by_site.setdefault(site_id, []).append(shot_code(part, order))
    return [
        {
            "id": str(loc.id),
            "name": loc.name,
            "lat": float(loc.lat) if loc.lat is not None else None,
            "lon": float(loc.lon) if loc.lon is not None else None,
            "timezone": loc.timezone,
            "map_query": loc.map_query,
            "access": loc.access,
            "notes": loc.notes,
            "shots": by_site.get(loc.id, []),
        }
        for loc in rows
    ]


# ── Photos of notes ─────────────────────────────────────────────────────────


async def upload_photo(
    session: AsyncSession,
    actor: Actor,
    storage: media.Store,
    ref: str,
    data: bytes,
    name: str | None,
) -> dict[str, Any]:
    """Stores a phone photo with the project (the capture path's rules: type by its first bytes,
    25 MiB, HEIC kept as the original for the worker). It becomes a note's photo when a note names
    its id; until then it is only an asset of the project."""
    actor.write()
    project = await get_project(session, actor, ref, Role.EDITOR)
    if len(data) > MAX_PHOTO_BYTES:
        raise TooLargeError("photo too large", max_bytes=MAX_PHOTO_BYTES)
    mime = sniff_image(data)
    asset = await media.store_asset(
        session,
        actor,
        storage,
        data,
        kind=AssetKind.REFERENCE,
        mime=mime,
        project=project,
        original_name=(name or "")[:300] or None,
    )
    return {"asset_id": str(asset.id), "mime": asset.mime, "bytes": asset.bytes}


async def image_asset(session: AsyncSession, actor: Actor, ref: str, asset_id: uuid.UUID) -> Asset:
    """An image of THIS project the app may show: a note's photo or a shot's frame. Anything else
    (exports, audio, another project's files, library references) does not exist for the app."""
    project = await get_project(session, actor, ref)
    asset = await session.get(Asset, asset_id)  # RLS: only this workspace's rows
    if (
        asset is None
        or asset.project_id != project.id
        or asset.kind not in IMAGE_KINDS
        or asset.storage != "object"
        or asset.mime not in PHOTO_MIMES
    ):
        raise NotFoundError("image not found", id=str(asset_id))
    return asset


# ── Sketches ────────────────────────────────────────────────────────────────

_EMPTY_SKETCH: dict[str, Any] = {"v": 1}


async def _project_sketches(
    session: AsyncSession, project: Project, node_id: uuid.UUID | None = None
) -> list[tuple[CanvasNode, str]]:
    stmt = (
        select(CanvasNode, Canvas.name)
        .join(Canvas, Canvas.id == CanvasNode.canvas_id)
        .where(
            Canvas.project_id == project.id,
            CanvasNode.kind == NodeKind.SKETCH,
            CanvasNode.proposal_id.is_(None),
        )
        .order_by(CanvasNode.created_at, CanvasNode.id)
    )
    if node_id is not None:
        stmt = stmt.where(CanvasNode.id == node_id)
    return [(n, name) for n, name in (await session.execute(stmt)).all()]


def _sketch_out(node: CanvasNode, canvas_name: str, *, content: bool) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(node.id),
        "canvas": canvas_name,
        "created_at": node.created_at.isoformat(),
        "updated_at": node.updated_at.isoformat(),
    }
    if content:
        out["content"] = node.content if isinstance(node.content, dict) else {**_EMPTY_SKETCH}
    return out


async def list_sketches(
    session: AsyncSession, actor: Actor, ref: str, *, with_content: bool = True
) -> list[dict[str, Any]]:
    project = await get_project(session, actor, ref)
    return [
        _sketch_out(n, name, content=with_content)
        for n, name in await _project_sketches(session, project)
    ]


async def get_sketch(
    session: AsyncSession, actor: Actor, ref: str, node_id: uuid.UUID
) -> dict[str, Any]:
    project = await get_project(session, actor, ref)
    found = await _project_sketches(session, project, node_id)
    if not found:
        raise NotFoundError("sketch not found", id=str(node_id))
    return _sketch_out(*found[0], content=True)


async def create_sketch(
    session: AsyncSession, actor: Actor, ref: str, content: dict[str, Any] | None = None
) -> dict[str, Any]:
    """A new sketch node in the project's first canvas, empty or with `content` (validated)."""
    actor.write()
    await get_project(session, actor, ref, Role.EDITOR)
    body = validate_sketch_content(content if content is not None else _EMPTY_SKETCH)
    (node,) = await canvas_svc.place_nodes(
        session, actor, ref, [NodeIn(kind=NodeKind.SKETCH, content=body)]
    )
    canvas = await session.get(Canvas, node.canvas_id)
    await session.refresh(node)
    return _sketch_out(node, canvas.name if canvas else "", content=True)


async def save_sketch(
    session: AsyncSession, actor: Actor, ref: str, node_id: uuid.UUID, content: dict[str, Any]
) -> dict[str, Any]:
    """Replaces the whole drawing (last write wins). Unlike the canvas route, the node must be a
    sketch of THIS project."""
    actor.write()
    project = await get_project(session, actor, ref, Role.EDITOR)
    found = await _project_sketches(session, project, node_id)
    if not found:
        raise NotFoundError("sketch not found", id=str(node_id))
    # An app built before strokes carried a tool drops it on load: put back what it did not change.
    content = keep_stroke_tools(found[0][0].content, content)
    node = await canvas_svc.set_sketch(session, actor, node_id, content)
    await session.refresh(node)
    return _sketch_out(node, found[0][1], content=True)
