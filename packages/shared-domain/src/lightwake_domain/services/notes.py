# SPDX-License-Identifier: AGPL-3.0-or-later
"""Free canvas notes: promoting one into a shot (README §3: «una nota libre puede promoverse a
plano») and reading and writing them for the native app (ADR-049).

A note's content is `{text}`, plus `shot`, `site` and `asset` (ids) when it is linked to a
shot or a site of the same project and/or carries a photo. The ids live in the content, never in
the typed `shot_id`/`location_id` columns: those make the canvas treat the node as that row's card
and cascade on delete. Notes are layout, so deleting the shot a note points at leaves the note, and
`view` simply stops resolving the link."""

from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import AssetKind, NodeKind, Role
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.models import (
    Asset,
    Canvas,
    CanvasNode,
    Location,
    Part,
    Project,
    Shot,
)
from lightwake_domain.schemas import NodeIn, ShotIn
from lightwake_domain.services import canvas as canvas_svc
from lightwake_domain.services import projects as projects_svc
from lightwake_domain.services.common import audit, get_part, get_project, record, shot_code
from lightwake_domain.services.media import IMAGE_MIMES

MAX_NOTE_TEXT = 5000
#: what a note photo may be: what the capture path takes (HEIC stays an original for the worker)
PHOTO_MIMES = frozenset({*IMAGE_MIMES, "image/heic", "image/heif"})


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


# ── The native app's notes (ADR-049) ───────────────────────────────────────

_UNSET: Any = object()


def _link(content: Any, key: str) -> uuid.UUID | None:
    raw = content.get(key) if isinstance(content, dict) else None
    try:
        return uuid.UUID(str(raw)) if raw else None
    except ValueError:
        return None


def _content(
    text: str, shot: uuid.UUID | None, site: uuid.UUID | None, asset: uuid.UUID | None
) -> dict[str, str]:
    """`{text}` is how the API stores a note (its content is always an object); a link or a photo
    adds its key."""
    out = {"text": text}
    for key, value in (("shot", shot), ("site", site), ("asset", asset)):
        if value is not None:
            out[key] = str(value)
    return out


async def _check_links(
    session: AsyncSession,
    project: Project,
    shot: uuid.UUID | None,
    site: uuid.UUID | None,
    asset: uuid.UUID | None,
) -> None:
    """The three must belong to THIS project (never another one the person can also see)."""
    if shot is not None:
        found = await session.execute(
            select(Shot.id).where(Shot.id == shot, Shot.project_id == project.id)
        )
        if found.first() is None:
            raise NotFoundError("shot not found", id=str(shot))
    if site is not None:
        found = await session.execute(
            select(Location.id).where(Location.id == site, Location.project_id == project.id)
        )
        if found.first() is None:
            raise NotFoundError("site not found", id=str(site))
    if asset is not None:
        row = await session.get(Asset, asset)
        if (
            row is None
            or row.project_id != project.id
            or row.kind != AssetKind.REFERENCE
            or row.mime not in PHOTO_MIMES
        ):
            raise NotFoundError("photo not found", id=str(asset))


async def _note_out(session: AsyncSession, project: Project, rows: list[tuple[CanvasNode, str]]):
    shots = {}
    sites = {}
    shot_ids = {i for n, _ in rows if (i := _link(n.content, "shot"))}
    site_ids = {i for n, _ in rows if (i := _link(n.content, "site"))}
    if shot_ids:
        found = await session.execute(
            select(Shot.id, Shot.order, Part.order)
            .join(Part, Part.id == Shot.part_id)
            .where(Shot.id.in_(shot_ids), Shot.project_id == project.id)
        )
        shots = {sid: shot_code(part, order) for sid, order, part in found}
    if site_ids:
        found = await session.execute(
            select(Location.id, Location.name).where(
                Location.id.in_(site_ids), Location.project_id == project.id
            )
        )
        sites = dict(found.all())
    out = []
    for n, canvas_name in rows:
        shot, site, asset = (
            _link(n.content, "shot"),
            _link(n.content, "site"),
            _link(n.content, "asset"),
        )
        out.append(
            {
                "id": str(n.id),
                "canvas": canvas_name,
                "text": _note_text(n.content),
                "shot_id": str(shot) if shot in shots else None,
                "shot_code": shots.get(shot),
                "site_id": str(site) if site in sites else None,
                "site_name": sites.get(site),
                "photo_asset_id": str(asset) if asset else None,
                "created_at": n.created_at.isoformat(),
                "updated_at": n.updated_at.isoformat(),
            }
        )
    return out


async def _project_notes(
    session: AsyncSession, project: Project, node_id: uuid.UUID | None = None
) -> list[tuple[CanvasNode, str]]:
    stmt = (
        select(CanvasNode, Canvas.name)
        .join(Canvas, Canvas.id == CanvasNode.canvas_id)
        .where(
            Canvas.project_id == project.id,
            CanvasNode.kind == NodeKind.NOTE,
            CanvasNode.proposal_id.is_(None),  # the ghosts of a proposal are not notes yet
        )
        .order_by(CanvasNode.created_at, CanvasNode.id)
    )
    if node_id is not None:
        stmt = stmt.where(CanvasNode.id == node_id)
    return [(n, name) for n, name in (await session.execute(stmt)).all()]


async def list_notes(session: AsyncSession, actor: Actor, ref: str) -> list[dict[str, Any]]:
    """The project's free notes on every canvas, oldest first. Read only: it never creates a canvas."""
    project = await get_project(session, actor, ref)
    return await _note_out(session, project, await _project_notes(session, project))


async def create_note(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    *,
    text: str = "",
    shot_id: uuid.UUID | None = None,
    site_id: uuid.UUID | None = None,
    photo_asset_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """A new note in the project's first canvas, in a free spot."""
    actor.write()
    project = await get_project(session, actor, ref, Role.EDITOR)
    text = text.strip()
    if len(text) > MAX_NOTE_TEXT:
        raise ValidationError("note too long", max=MAX_NOTE_TEXT)
    if not text and photo_asset_id is None:
        raise ValidationError("a note needs a text or a photo")
    await _check_links(session, project, shot_id, site_id, photo_asset_id)
    (node,) = await canvas_svc.place_nodes(
        session,
        actor,
        ref,
        [NodeIn(kind=NodeKind.NOTE, content=_content(text, shot_id, site_id, photo_asset_id))],
    )
    return (await _note_out(session, project, [(node, await _canvas_name(session, node))]))[0]


async def _canvas_name(session: AsyncSession, node: CanvasNode) -> str:
    canvas = await session.get(Canvas, node.canvas_id)
    return canvas.name if canvas is not None else ""


async def _own_note(
    session: AsyncSession, actor: Actor, ref: str, node_id: uuid.UUID
) -> tuple[Project, CanvasNode, str]:
    project = await get_project(session, actor, ref, Role.EDITOR)
    found = await _project_notes(session, project, node_id)
    if not found:  # another project's node, a sketch, a ghost and a missing id look the same
        raise NotFoundError("note not found", id=str(node_id))
    return project, found[0][0], found[0][1]


async def update_note(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    node_id: uuid.UUID,
    *,
    text: Any = _UNSET,
    shot_id: Any = _UNSET,
    site_id: Any = _UNSET,
    photo_asset_id: Any = _UNSET,
) -> dict[str, Any]:
    """Changes what is passed (`None` clears a link or the photo); last write wins."""
    actor.write()
    project, node, canvas_name = await _own_note(session, actor, ref, node_id)
    new_text = _note_text(node.content) if text is _UNSET else str(text or "").strip()
    shot = _link(node.content, "shot") if shot_id is _UNSET else shot_id
    site = _link(node.content, "site") if site_id is _UNSET else site_id
    asset = _link(node.content, "asset") if photo_asset_id is _UNSET else photo_asset_id
    if len(new_text) > MAX_NOTE_TEXT:
        raise ValidationError("note too long", max=MAX_NOTE_TEXT)
    if not new_text and asset is None:
        raise ValidationError("a note needs a text or a photo")
    # only what changed is checked: a link that was valid when it was made may have lost its row
    await _check_links(
        session,
        project,
        shot if shot_id is not _UNSET else None,
        site if site_id is not _UNSET else None,
        asset if photo_asset_id is not _UNSET else None,
    )
    # keep any other key a note carries (written by the web, the MCP or a proposal): only ours change
    merged = {
        k: v
        for k, v in (node.content if isinstance(node.content, dict) else {}).items()
        if k not in ("text", "shot", "site", "asset")
    }
    node.content = {**merged, **_content(new_text, shot, site, asset)}  # new value: JSONB tracking
    await session.flush()
    record(session, actor, "canvas.note_updated", project.slug, node=node_id)
    await live.emit(session, project.id, live.CANVAS, [node.id], actor)
    await session.refresh(node)
    return (await _note_out(session, project, [(node, canvas_name)]))[0]


async def delete_note(session: AsyncSession, actor: Actor, ref: str, node_id: uuid.UUID) -> None:
    """Removes the note from the canvas (its photo asset stays with the project)."""
    actor.write()
    await _own_note(session, actor, ref, node_id)
    await canvas_svc.remove_node(session, actor, node_id)
