# SPDX-License-Identifier: AGPL-3.0-or-later
"""Assets, frame versions (one active per shot), the reference library and people."""

import hashlib
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import frame_styles, live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import AssetKind, AssetOrigin, Privacy, Role, Storage
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.models import (
    Asset,
    AuditEntry,
    Export,
    Frame,
    Generation,
    Person,
    Project,
    Reference,
)
from lightwake_domain.services import access, derivatives, entitlements
from lightwake_domain.services.common import audit, get_project, get_shot_by_code
from lightwake_domain.storage import Storage as Store


async def authorize_asset_read(session: AsyncSession, actor: Actor, asset: Asset) -> None:
    """Generic asset reads: an export's file (dossier PDF, guide, packages) follows the rule of
    the dedicated export routes, so in a private project only the owner may read it. Frames,
    stills and photos are not export files and stay readable by any member."""
    actor.read()
    # ADR-038: a file of a project the actor does not see does not exist for them (404, not 403).
    # The asset's own project, and the project of an export whose file it is (an export's file
    # carries its project too, this is the belt to those braces).
    await access.require_row(session, actor, asset.project_id, Role.VIEWER, what="asset")
    exported = (
        await session.execute(
            select(Export.project_id).where(Export.asset_id == asset.id).distinct()
        )
    ).scalars()
    for export_project in exported:
        await access.require_row(session, actor, export_project, Role.VIEWER, what="asset")
    private = (
        await session.execute(
            select(Project.id)
            .join(Export, Export.project_id == Project.id)
            .where(Export.asset_id == asset.id, Project.privacy == Privacy.PRIVATE)
            .limit(1)
        )
    ).first()
    if private is not None:
        actor.admin()


MAX_UPLOAD = 50 * 1024 * 1024
IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp"}
# What users and providers may store. Anything else (text/html, image/svg+xml, ...) can run
# script when opened from our origin, so it is refused outright.
ALLOWED_MIMES = frozenset(
    {
        *IMAGE_MIMES,
        # phone photos (captures, ADR-044): kept as the original, the worker converts them
        # (ADR-028); frames still take IMAGE_MIMES only
        "image/heic",
        "image/heif",
        "audio/wav",
        "audio/x-wav",
        "audio/mpeg",
        "audio/mp4",
        "audio/aac",
        "audio/flac",
        "video/mp4",
        "video/quicktime",
        "application/pdf",
        "application/json",
        "text/plain",
    }
)
_SUFFIXES = {
    "image/png": ".png",
    "image/jpeg": ".jpg",
    "image/webp": ".webp",
    "image/heic": ".heic",
    "image/heif": ".heif",
    "audio/wav": ".wav",
    "audio/x-wav": ".wav",
    "audio/mpeg": ".mp3",
    "audio/mp4": ".m4a",
    "audio/aac": ".aac",
    "audio/flac": ".flac",
    "video/mp4": ".mp4",
    "video/quicktime": ".mov",
    "application/pdf": ".pdf",
    "application/json": ".json",
    "text/plain": ".txt",
}


async def require_audio_asset(
    session: AsyncSession, project: Project, asset_id: uuid.UUID, kinds: set[AssetKind]
) -> Asset:
    """A stored audio file of this project, of one of `kinds`: what a voice take, a music piece or
    a sound cue may point at. Another workspace's asset does not exist here (RLS)."""
    asset = await session.get(Asset, asset_id)
    if asset is None or asset.project_id != project.id:
        raise NotFoundError("asset not found in this project", asset=str(asset_id))
    if asset.storage != Storage.OBJECT or not (asset.mime or "").startswith("audio/"):
        raise ValidationError("this needs a stored audio file", asset=str(asset_id))
    if asset.kind not in kinds:
        raise ValidationError(
            "wrong kind of asset", asset=str(asset_id), kind=asset.kind, expected=sorted(kinds)
        )
    return asset


def normalize_mime(mime: str | None) -> str:
    """Lower-cased type without parameters, validated against the whitelist."""
    clean = (mime or "").split(";", 1)[0].strip().lower()
    if clean not in ALLOWED_MIMES:
        raise ValidationError("file type not allowed", mime=clean or None)
    return clean


def is_inline_safe(mime: str) -> bool:
    """Only passive media may be shown inline; everything else is downloaded."""
    clean = mime.split(";", 1)[0].strip().lower()
    return clean != "image/svg+xml" and clean.startswith(("image/", "audio/", "video/"))


#: Files the platform makes for the project (the runner's reference mix, guides, Resolve packages):
#: never an upload of the user's, so never refused for storage.
_PLATFORM_KINDS = frozenset(
    {AssetKind.MIX, AssetKind.GUIDE, AssetKind.GUIDE_MIX, AssetKind.RESOLVE_PACKAGE}
)


async def store_asset(
    session: AsyncSession,
    actor: Actor,
    storage: Store,
    data: bytes,
    *,
    kind: AssetKind,
    mime: str,
    project: Project | None = None,
    original_name: str | None = None,
    origin: AssetOrigin = AssetOrigin.UPLOADED,
    generation_id: uuid.UUID | None = None,
) -> Asset:
    actor.write()
    if project is not None:
        await access.require_project(session, actor, project.id, Role.EDITOR)
    mime = normalize_mime(mime)
    if not data:
        raise ValidationError("empty file")
    if len(data) > MAX_UPLOAD:
        raise ValidationError("file too large", max_bytes=MAX_UPLOAD)
    if origin == AssetOrigin.UPLOADED and kind not in _PLATFORM_KINDS:
        # an upload is refused over the plan's storage; a generated result is already paid for
        await entitlements.require_storage(session, actor, len(data))
    suffix = _SUFFIXES.get(mime, "")
    key, sha = await storage.put(actor.workspace_id, data, suffix)
    asset = Asset(
        workspace_id=actor.workspace_id,
        project_id=project.id if project else None,
        kind=kind,
        storage=Storage.OBJECT,
        key=key,
        sha256=sha,
        mime=mime,
        bytes=len(data),
        origin=origin,
        generation_id=generation_id,
        original_name=original_name,
    )
    session.add(asset)
    await session.flush()
    # Web and guide renditions are made later by the worker (ADR-028); the original stays as is.
    await derivatives.request(session, actor, asset)
    return asset


async def add_frame(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    code: str,
    asset_id: uuid.UUID,
    *,
    activate: bool | None = None,
    generation_id: uuid.UUID | None = None,
) -> Frame:
    """New version of a shot's frame. The first version is active; later ones only on request."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    shot = await get_shot_by_code(session, project, code)
    asset = await session.get(Asset, asset_id)
    if asset is None:
        raise NotFoundError("asset not found")
    await access.require_row(session, actor, asset.project_id, Role.VIEWER, what="asset")
    if asset.mime not in IMAGE_MIMES:
        raise ValidationError("a frame must be an image", mime=asset.mime)
    last = (
        await session.execute(
            select(func.coalesce(func.max(Frame.version), 0)).where(Frame.shot_id == shot.id)
        )
    ).scalar_one()
    make_active = activate if activate is not None else last == 0
    if make_active:
        await session.execute(update(Frame).where(Frame.shot_id == shot.id).values(active=False))
    frame = Frame(
        workspace_id=actor.workspace_id,
        shot_id=shot.id,
        version=last + 1,
        asset_id=asset.id,
        shot_prompt=shot.frame_prompt,
        style_prompt=frame_styles.style_text(project.frame_style_preset, project.frame_style),
        active=make_active,
        generation_id=generation_id,
    )
    session.add(frame)
    await session.flush()
    audit(session, actor, "frame.added", f"{project.slug}/{code}", version=frame.version)
    await live.emit(session, project.id, live.FRAMES, [frame.id], actor)
    return frame


async def add_frame_image(
    session: AsyncSession,
    actor: Actor,
    storage: Store,
    ref: str,
    code: str,
    data: bytes,
    mime: str,
    *,
    activate: bool | None = None,
    generation_id: uuid.UUID | None = None,
    original_name: str | None = None,
) -> Frame:
    """Stores an image and adds it as the next frame version of a shot, in one step.

    Idempotent: bytes already registered as a frame of that shot return that frame, so a repeated
    call from an agent never piles up identical versions."""
    actor.write()
    mime = normalize_mime(mime)
    if mime not in IMAGE_MIMES:
        raise ValidationError("a frame must be an image", mime=mime)
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    shot = await get_shot_by_code(session, project, code)
    if generation_id is not None and await session.get(Generation, generation_id) is None:
        raise NotFoundError("generation not found", generation=str(generation_id))
    sha = hashlib.sha256(data).hexdigest()
    same = (
        (
            await session.execute(
                select(Frame)
                .join(Asset, Asset.id == Frame.asset_id)
                .where(Frame.shot_id == shot.id, Asset.sha256 == sha)
                .order_by(Frame.version.desc())
            )
        )
        .scalars()
        .first()
    )
    if same is not None:
        if activate:
            return await activate_frame(session, actor, ref, code, same.version)
        return same
    asset = await store_asset(
        session,
        actor,
        storage,
        data,
        kind=AssetKind.FRAME,
        mime=mime,
        project=project,
        original_name=original_name,
        origin=AssetOrigin.GENERATED if generation_id else AssetOrigin.UPLOADED,
        generation_id=generation_id,
    )
    return await add_frame(
        session, actor, ref, code, asset.id, activate=activate, generation_id=generation_id
    )


async def activate_frame(
    session: AsyncSession, actor: Actor, ref: str, code: str, version: int
) -> Frame:
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    shot = await get_shot_by_code(session, project, code)
    frame = (
        await session.execute(
            select(Frame).where(Frame.shot_id == shot.id, Frame.version == version)
        )
    ).scalar_one_or_none()
    if frame is None:
        raise NotFoundError("frame version not found", version=version)
    await session.execute(update(Frame).where(Frame.shot_id == shot.id).values(active=False))
    await session.flush()
    frame.active = True
    await session.flush()
    audit(session, actor, "frame.activated", f"{project.slug}/{code}", version=version)
    await live.emit(session, project.id, live.FRAMES, [frame.id], actor)
    return frame


async def list_frames(session: AsyncSession, actor: Actor, ref: str, code: str) -> list[Frame]:
    project = await get_project(session, actor, ref)
    shot = await get_shot_by_code(session, project, code)
    return list(
        (
            await session.execute(
                select(Frame).where(Frame.shot_id == shot.id).order_by(Frame.version)
            )
        ).scalars()
    )


async def frame_origins(
    session: AsyncSession, actor: Actor, frames: list[Frame]
) -> dict[uuid.UUID, str]:
    """`uploaded` (no generation), `external` (registered from Claude's own connectors) or
    `generated` (made here through a budgeted, approved generation), per frame id."""
    ids = {f.generation_id for f in frames if f.generation_id is not None}
    registered: set[str | None] = set()
    if ids:
        registered = set(
            (
                await session.execute(
                    select(AuditEntry.target).where(
                        AuditEntry.workspace_id == actor.workspace_id,
                        AuditEntry.action == "generation.registered",
                        AuditEntry.target.in_([str(i) for i in ids]),
                    )
                )
            ).scalars()
        )
    return {
        f.id: "uploaded"
        if f.generation_id is None
        else "external"
        if str(f.generation_id) in registered
        else "generated"
        for f in frames
    }


# ── Reference library (workspace level, never published) ───────────────────


async def add_reference(
    session: AsyncSession,
    actor: Actor,
    asset_id: uuid.UUID,
    *,
    title: str = "",
    source: str | None = None,
    tags: list[str] | None = None,
    note: str | None = None,
) -> Reference:
    actor.write()
    asset = await session.get(Asset, asset_id)
    if asset is None:
        raise NotFoundError("asset not found")
    await access.require_row(session, actor, asset.project_id, Role.EDITOR, what="asset")
    ref = Reference(
        workspace_id=actor.workspace_id,
        asset_id=asset_id,
        title=title,
        source=source,
        tags=[t.strip().lower() for t in (tags or []) if t.strip()],
        note=note,
    )
    session.add(ref)
    await session.flush()
    return ref


async def list_references(
    session: AsyncSession, actor: Actor, tag: str | None = None
) -> list[Reference]:
    actor.read()
    stmt = (
        select(Reference)
        .join(Asset, Asset.id == Reference.asset_id)
        .where(access.project_filter(actor, Asset.project_id, workspace_level=True))
        .order_by(Reference.created_at.desc())
    )
    for hidden in await access.hidden_project_tags(session, actor):
        stmt = stmt.where(~Reference.tags.contains([hidden]))
    if tag:
        stmt = stmt.where(Reference.tags.contains([tag.lower()]))
    return list((await session.execute(stmt)).scalars())


async def reference_licenses(session: AsyncSession, refs: list[Reference]) -> dict[uuid.UUID, str]:
    """The licence name of each reference's image, by reference id, for the library cards (a
    saved search result keeps `<name> — <url>` on its asset; only the name is shown). References
    whose asset has no licence are left out."""
    if not refs:
        return {}
    rows = (
        await session.execute(
            select(Asset.id, Asset.license).where(
                Asset.id.in_({r.asset_id for r in refs}), Asset.license.is_not(None)
            )
        )
    ).all()
    by_asset = {asset_id: str(text).split(" — ")[0] for asset_id, text in rows if text}
    return {r.id: by_asset[r.asset_id] for r in refs if r.asset_id in by_asset}


async def remove_reference(session: AsyncSession, actor: Actor, reference_id: uuid.UUID) -> None:
    """Takes a reference out of the library (the card's trash action). The image asset stays: a
    shot or a dossier may still use it. Editors and the owner; one the person cannot see is the
    same as one that does not exist."""
    actor.write()
    ref = await session.get(Reference, reference_id)
    visible = {r.id for r in await list_references(session, actor)} if ref else set()
    if ref is None or ref.id not in visible:
        raise NotFoundError("reference not found")
    asset = await session.get(Asset, ref.asset_id)
    if asset is not None:
        await access.require_row(session, actor, asset.project_id, Role.EDITOR, what="asset")
    await session.delete(ref)
    await session.flush()
    audit(session, actor, "reference.removed", str(reference_id))


async def list_people(session: AsyncSession, actor: Actor, ref: str) -> list[Person]:
    project = await get_project(session, actor, ref)
    return list(
        (
            await session.execute(
                select(Person)
                .where((Person.project_id == project.id) | (Person.project_id.is_(None)))
                .order_by(Person.name)
            )
        ).scalars()
    )
