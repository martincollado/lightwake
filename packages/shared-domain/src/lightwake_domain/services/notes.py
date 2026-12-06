# SPDX-License-Identifier: AGPL-3.0-or-later
"""Free canvas notes: promoting one into a shot (README §3: «una nota libre puede promoverse a
plano») and reading and writing them for the native app (ADR-049).

A note's content is `{text}` (a Markdown subset, see `note_markdown`), plus `shot` and `site`
(ids) when it is linked to a shot or a site of the same project, `assets` (photo ids; the legacy
single `asset` is still read), `tags` and `pinned`. The ids live in the content, never in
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
from lightwake_domain.note_markdown import strip_note_markdown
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

MAX_NOTE_TEXT = 20000
MAX_NOTE_TAGS = 10
MAX_TAG_LENGTH = 30
MAX_NOTE_ASSETS = 12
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
    session: AsyncSession,
    actor: Actor,
    ref: str,
    node_id: uuid.UUID,
    part: str | None = None,
    *,
    part_id: uuid.UUID | None = None,
) -> Shot:
    """Turns a free note into a new shot at the end of an existing part (the note's text, without
    its Markdown marks, becomes the shot's `what`; reality stays to check) and re-points the node
    at that shot, keeping its place on the canvas. The part is `part_id`, else `part` (its number),
    else the project's last one. Repeating the call on a promoted node returns the same shot."""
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
    text = strip_note_markdown(_note_text(node.content))
    if not text:
        raise ValidationError("the note is empty")
    order = await _part_order(session, project, part, part_id)
    (shot,) = await projects_svc.upsert_shots(session, actor, ref, [ShotIn(part=order, what=text)])
    node.kind = NodeKind.SHOT
    node.shot_id = shot.id
    node.content = None
    await session.flush()
    audit(session, actor, "canvas.note_promoted", project.slug, node=node_id, shot=shot.id)
    await live.emit(session, project.id, live.CANVAS, [node.id], actor)
    return shot


async def _part_order(
    session: AsyncSession, project: Project, part: str | None, part_id: uuid.UUID | None
) -> int:
    """The number of the part a note goes to: by id, by number, or the last one."""
    if part_id is not None:
        found = (
            await session.execute(
                select(Part.order).where(Part.id == part_id, Part.project_id == project.id)
            )
        ).scalar_one_or_none()
        if found is None:
            raise NotFoundError("part not found", id=str(part_id))
        return found
    if part is not None:
        try:
            order = int(part)
        except ValueError as exc:
            raise ValidationError("part must be the part's number", part=part) from exc
        await get_part(
            session, project, order
        )  # a missing part is a clear not-found, never created
        return order
    last = (
        await session.execute(
            select(Part.order)
            .where(Part.project_id == project.id)
            .order_by(Part.order.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if last is None:
        raise NotFoundError("the project has no parts yet")
    return last


async def promote_note_for_app(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    node_id: uuid.UUID,
    part_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """`promote_note` for the native app: `{shot_id, code, part_id}` (null `part_id`: last part)."""
    shot = await promote_note(session, actor, ref, node_id, part_id=part_id)
    part = await session.get(Part, shot.part_id)
    return {
        "shot_id": str(shot.id),
        "code": shot_code(part.order, shot.order) if part is not None else None,
        "part_id": str(shot.part_id),
    }


# ── The native app's notes (ADR-049) ───────────────────────────────────────

_UNSET: Any = object()


def _link(content: Any, key: str) -> uuid.UUID | None:
    raw = content.get(key) if isinstance(content, dict) else None
    try:
        return uuid.UUID(str(raw)) if raw else None
    except ValueError:
        return None


def _assets(content: Any) -> list[uuid.UUID]:
    """The note's photos: `assets`, else the legacy single `asset`."""
    if not isinstance(content, dict):
        return []
    raw = content.get("assets")
    if not isinstance(raw, list):
        legacy = _link(content, "asset")
        return [legacy] if legacy else []
    out: list[uuid.UUID] = []
    for item in raw:
        try:
            found = uuid.UUID(str(item))
        except ValueError:
            continue
        if found not in out:
            out.append(found)
    return out


def clean_tags(tags: list[str]) -> list[str]:
    """Trimmed, 1 to `MAX_TAG_LENGTH` chars, no duplicates ignoring case (the first spelling wins),
    at most `MAX_NOTE_TAGS`."""
    out: list[str] = []
    seen: set[str] = set()
    for raw in tags:
        tag = str(raw).strip()
        if not 1 <= len(tag) <= MAX_TAG_LENGTH:
            raise ValidationError("a tag is 1 to 30 characters", max=MAX_TAG_LENGTH)
        if tag.casefold() not in seen:
            seen.add(tag.casefold())
            out.append(tag)
    if len(out) > MAX_NOTE_TAGS:
        raise ValidationError("too many tags", max=MAX_NOTE_TAGS)
    return out


def _tags(content: Any) -> list[str]:
    raw = content.get("tags") if isinstance(content, dict) else None
    return [t for t in raw if isinstance(t, str)] if isinstance(raw, list) else []


def _pinned(content: Any) -> bool:
    return isinstance(content, dict) and content.get("pinned") is True


def _content(
    text: str,
    shot: uuid.UUID | None,
    site: uuid.UUID | None,
    assets: list[uuid.UUID],
    tags: list[str],
    pinned: bool,
) -> dict[str, Any]:
    """`{text}` is how the API stores a note (its content is always an object); a link, photos,
    tags or a pin add their key (only when set, so a plain note stays `{text}`)."""
    out: dict[str, Any] = {"text": text}
    for key, value in (("shot", shot), ("site", site)):
        if value is not None:
            out[key] = str(value)
    if assets:
        out["assets"] = [str(a) for a in assets]
    if tags:
        out["tags"] = tags
    if pinned:
        out["pinned"] = True
    return out


def _clean_assets(assets: list[uuid.UUID]) -> list[uuid.UUID]:
    out = list(dict.fromkeys(assets))
    if len(out) > MAX_NOTE_ASSETS:
        raise ValidationError("too many photos", max=MAX_NOTE_ASSETS)
    return out


async def _check_links(
    session: AsyncSession,
    project: Project,
    shot: uuid.UUID | None,
    site: uuid.UUID | None,
    assets: list[uuid.UUID],
) -> None:
    """They must belong to THIS project (never another one the person can also see)."""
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
    for asset in assets:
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
        shot, site = _link(n.content, "shot"), _link(n.content, "site")
        assets = _assets(n.content)
        out.append(
            {
                "id": str(n.id),
                "canvas": canvas_name,
                "text": _note_text(n.content),
                "shot_id": str(shot) if shot in shots else None,
                "shot_code": shots.get(shot),
                "site_id": str(site) if site in sites else None,
                "site_name": sites.get(site),
                "photo_asset_id": str(assets[0]) if assets else None,  # legacy: the first photo
                "asset_ids": [str(a) for a in assets],
                "tags": _tags(n.content),
                "pinned": _pinned(n.content),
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
    asset_ids: list[uuid.UUID] | None = None,
    tags: list[str] | None = None,
    pinned: bool = False,
) -> dict[str, Any]:
    """A new note in the project's first canvas, in a free spot."""
    actor.write()
    project = await get_project(session, actor, ref, Role.EDITOR)
    text = text.strip()
    if len(text) > MAX_NOTE_TEXT:
        raise ValidationError("note too long", max=MAX_NOTE_TEXT)
    assets = _clean_assets(asset_ids or [])
    if not text and not assets:
        raise ValidationError("a note needs a text or a photo")
    await _check_links(session, project, shot_id, site_id, assets)
    content = _content(text, shot_id, site_id, assets, clean_tags(tags or []), bool(pinned))
    (node,) = await canvas_svc.place_nodes(
        session, actor, ref, [NodeIn(kind=NodeKind.NOTE, content=content)]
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
    asset_ids: Any = _UNSET,
    tags: Any = _UNSET,
    pinned: Any = _UNSET,
    legacy_photo: Any = _UNSET,
) -> dict[str, Any]:
    """Changes what is passed (`None` clears a link; an empty list clears photos or tags);
    last write wins. `legacy_photo` is the old app's single photo: it only ever touches the
    first asset, so an old client never collapses a note with several photos."""
    actor.write()
    project, node, canvas_name = await _own_note(session, actor, ref, node_id)
    new_text = _note_text(node.content) if text is _UNSET else str(text or "").strip()
    shot = _link(node.content, "shot") if shot_id is _UNSET else shot_id
    site = _link(node.content, "site") if site_id is _UNSET else site_id
    old_assets = _assets(node.content)
    assets = old_assets if asset_ids is _UNSET else _clean_assets(list(asset_ids or []))
    if asset_ids is _UNSET and legacy_photo is not _UNSET:
        rest = old_assets[1:]
        if legacy_photo is None:
            assets = rest
        elif not old_assets or str(legacy_photo) != str(old_assets[0]):
            assets = _clean_assets([legacy_photo, *rest])
    new_tags = _tags(node.content) if tags is _UNSET else clean_tags(list(tags or []))
    new_pinned = _pinned(node.content) if pinned is _UNSET else bool(pinned)
    if len(new_text) > MAX_NOTE_TEXT:
        raise ValidationError("note too long", max=MAX_NOTE_TEXT)
    if not new_text and not assets:
        raise ValidationError("a note needs a text or a photo")
    # only what changed is checked: a link that was valid when it was made may have lost its row
    await _check_links(
        session,
        project,
        shot if shot_id is not _UNSET else None,
        site if site_id is not _UNSET else None,
        [a for a in assets if a not in old_assets],
    )
    # keep any other key a note carries (written by the web, the MCP or a proposal): only ours change
    merged = {
        k: v
        for k, v in (node.content if isinstance(node.content, dict) else {}).items()
        if k not in ("text", "shot", "site", "asset", "assets", "tags", "pinned")
    }
    # new value: JSONB tracking
    node.content = {**merged, **_content(new_text, shot, site, assets, new_tags, new_pinned)}
    await session.flush()
    record(session, actor, "canvas.note_updated", project.slug, node=node_id)
    await live.emit(session, project.id, live.CANVAS, [node.id], actor)
    await session.refresh(node)
    return (await _note_out(session, project, [(node, canvas_name)]))[0]


async def delete_note(session: AsyncSession, actor: Actor, ref: str, node_id: uuid.UUID) -> None:
    """Removes the note from the canvas (its photo assets stay with the project)."""
    actor.write()
    await _own_note(session, actor, ref, node_id)
    await canvas_svc.remove_node(session, actor, node_id)
