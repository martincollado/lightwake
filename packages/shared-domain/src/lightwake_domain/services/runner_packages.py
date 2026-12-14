# SPDX-License-Identifier: AGPL-3.0-or-later
"""Resolve packages for the local runner (`apps/local`, format `lightwake-resolve-package/1`).

The manifest is built from the project rows and stored as an `Export` of kind `resolve_package`
(no migration: `params["manifest"]` holds it and `params["report"]` the runner's report). The
package id is the export id. Assets are referenced by relative URL; the runner downloads them
from the instance with its own token, nothing is sent to the runner unasked.
"""

from collections.abc import Callable
from dataclasses import replace
from decimal import Decimal
import hashlib
import mimetypes
from typing import Any
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live, voice_cues
from lightwake_domain.auth import Actor
from lightwake_domain.enums import AssetKind, ExportKind, Role
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.extensions.protocols import ANIMATIC
from lightwake_domain.persistence.models import (
    Asset,
    Export,
    Frame,
    Marker,
    MixSettings,
    MixSpan,
    MusicPiece,
    MusicSegment,
    Part,
    Project,
    Shot,
    SoundCue,
    StockUse,
    VoiceBlock,
    VoiceCue,
    VoiceTake,
)
from lightwake_domain.services import access, entitlements, media
from lightwake_domain.services import audio as audio_svc
from lightwake_domain.services.common import audit, get_project, shot_code, voice_code
from lightwake_domain.storage import Storage as Store

PACKAGE_FORMAT = "lightwake-resolve-package/1"
AssetUrl = Callable[[uuid.UUID], str]


def default_asset_url(asset_id: uuid.UUID) -> str:
    return f"/v1/assets/{asset_id}"


def _f(value: Decimal | float | int | None) -> float | None:
    return None if value is None else float(value)


async def build_manifest(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    *,
    package_id: str,
    version: int = 1,
    asset_url: AssetUrl = default_asset_url,
) -> dict[str, Any]:
    """The runner manifest of the project as it is now. Only shots with times can be placed."""
    project = await get_project(session, actor, ref)
    pid = project.id

    async def rows(model: Any, *order: Any) -> list[Any]:
        stmt = select(model).where(model.project_id == pid)
        if order:
            stmt = stmt.order_by(*order)
        return list((await session.execute(stmt)).scalars())

    assets: dict[uuid.UUID, Asset] = {}

    async def ref_of(asset_id: uuid.UUID | None) -> dict[str, Any] | None:
        if asset_id is None:
            return None
        if asset_id not in assets:
            row = await session.get(Asset, asset_id)
            if row is None:
                return None
            assets[asset_id] = row
        a = assets[asset_id]
        # the runner names its downloads after this: always give an extension it can use
        name = a.original_name or f"{a.id}{mimetypes.guess_extension(a.mime) or ''}"
        if a.storage == "local_path":
            return {"local_path": a.key, "name": name}
        return {"url": asset_url(a.id), "name": name}

    parts = {p.id: p.order for p in await rows(Part)}
    shots: list[Shot] = await rows(Shot)
    shots.sort(key=lambda s: (parts[s.part_id], s.order))
    code_of = {s.id: shot_code(parts[s.part_id], s.order) for s in shots}
    shot_ids = [s.id for s in shots]

    active_frames: dict[uuid.UUID, uuid.UUID] = {}
    if shot_ids:
        for f in (
            await session.execute(
                select(Frame).where(Frame.shot_id.in_(shot_ids), Frame.active.is_(True))
            )
        ).scalars():
            active_frames[f.shot_id] = f.asset_id

    # template examples are placeholders, not content (ADR-043)
    placed = [
        s for s in shots if s.start_s is not None and s.end_s is not None and not s.is_example
    ]
    manifest_shots = [
        {
            "code": code_of[s.id],
            "start_s": float(s.start_s),  # ty: ignore[invalid-argument-type]
            "end_s": float(s.end_s),  # ty: ignore[invalid-argument-type]
            "frame": await ref_of(active_frames.get(s.id)),
        }
        for s in placed
    ]

    blocks: list[VoiceBlock] = await rows(VoiceBlock, VoiceBlock.order)
    block_ids = [b.id for b in blocks] or [uuid.uuid4()]
    cue_rows: dict[uuid.UUID, list[VoiceCue]] = {}
    for c in (
        await session.execute(select(VoiceCue).where(VoiceCue.block_id.in_(block_ids)))
    ).scalars():
        cue_rows.setdefault(c.block_id, []).append(c)
    take_rows: dict[uuid.UUID, list[VoiceTake]] = {}
    for t in (
        await session.execute(select(VoiceTake).where(VoiceTake.block_id.in_(block_ids)))
    ).scalars():
        take_rows.setdefault(t.block_id, []).append(t)
    fps = Decimal(str(project.fps))
    voice_blocks = []
    for b in blocks:
        rows_b = take_rows.get(b.id, [])
        block_take = next(
            (t for t in rows_b if t.active and t.cue_id is None and t.punch_of_take_id is None),
            None,
        )
        take_ref = await ref_of(block_take.asset_id) if block_take else None
        timed = [(s.start_s, s.end_s) for s in placed if s.voice_block_id == b.id]
        hole = voice_cues.hole(timed) if timed else None  # ty: ignore[invalid-argument-type]
        plan = voice_cues.plan_block(
            b.order,
            b.text,
            b.lead_s,
            hole,
            [audio_svc.cue_facts(c) for c in cue_rows.get(b.id, [])],
            [audio_svc.take_facts(t) for t in rows_b],
            fps,
        )
        number_of = {t.id: t.take_number for t in rows_b}
        clips = []
        for clip in plan.clips:
            row = next(t for t in rows_b if t.id == clip.take.id)
            asset_ref = await ref_of(row.asset_id)
            if asset_ref is None or row.asset_id is None:
                continue
            take = clip.take
            asset = assets[row.asset_id]  # ref_of cached it
            has_window = take.speech_start_s is not None and take.speech_end_s is not None
            file_len = asset.duration_s or (
                take.speech_end_s if has_window else take.preroll_s + take.duration_s
            )
            window = voice_cues.voice_source_window(
                clip.placed, replace(take, file_duration_s=asset.duration_s)
            )
            clips.append(
                {
                    "cue": voice_cues.cue_code(b.order, clip.cue.order) if clip.cue else None,
                    "take_number": take.number,
                    "asset": asset_ref,
                    "file_start_s": float(clip.placed.file_start_s),
                    "speech_start_s": _f(take.speech_start_s) if has_window else None,
                    "speech_end_s": _f(take.speech_end_s) if has_window else None,
                    "duration_s": float(file_len),
                    "placement": "rule" if clip.placed.basis == "rule" else "measured",
                    "lossy": take.lossy,
                    "latency_estimated": take.latency_estimated,
                    "needs_review": clip.needs_review,
                    "punch_of": number_of.get(take.parent_id) if take.parent_id else None,
                    # a punch-in child sounds only over its range: the piece of its own file
                    # between these two points (seconds from its file start)
                    "trim_in_s": float(max(clip.placed.start_s - clip.placed.file_start_s, 0))
                    if take.parent_id
                    else None,
                    "trim_out_s": float(clip.placed.end_s - clip.placed.file_start_s)
                    if take.parent_id
                    else None,
                    # what plays of a whole take: its voice window plus a small handle, never
                    # the pre-roll or the tail of the file (`voice_source_window`)
                    "src_in_s": float(window.src_in_s),
                    "src_length_s": float(window.length_s),
                    "fade_in_s": float(window.fade_in_s),
                    "fade_out_s": float(window.fade_out_s),
                }
            )
        voice_blocks.append(
            {
                "code": voice_code(b.order),
                "shot_codes": [code_of[s.id] for s in placed if s.voice_block_id == b.id],
                "lead_s": _f(b.lead_s),
                "duck_db": _f(b.duck_db),
                "take": {"duration_s": float(block_take.duration_s), "asset": take_ref}
                if block_take and take_ref
                else None,
                "clips": clips,
                "warnings": list(plan.warnings),
            }
        )

    cues = []
    for i, c in enumerate(await rows(SoundCue, SoundCue.start_s, SoundCue.name), start=1):
        cues.append(
            {
                "code": f"C{i}",
                "kind": c.kind,
                "name": c.name,
                "asset": await ref_of(c.asset_id),
                "start_s": float(c.start_s),
                "end_s": float(c.end_s),
                "target_lufs": float(c.target_lufs),
                "max_gain_db": float(c.max_gain_db),
                "fade_in_s": float(c.fade_in_s),
                "fade_out_s": float(c.fade_out_s),
            }
        )

    music_segments = []
    pieces = {p.id: p for p in await rows(MusicPiece) if p.active and p.asset_id}
    if pieces:
        segs = (
            (
                await session.execute(
                    select(MusicSegment)
                    .where(MusicSegment.piece_id.in_(list(pieces)))
                    .order_by(MusicSegment.start_s)
                )
            )
            .scalars()
            .all()
        )
        for seg in segs:
            music_segments.append(
                {
                    "asset": await ref_of(pieces[seg.piece_id].asset_id),
                    "source_start_s": float(seg.source_start_s),
                    "source_end_s": float(seg.source_end_s),
                    "start_s": float(seg.start_s),
                    "gain_db": float(seg.gain_db),
                    "fade_in_s": float(seg.fade_in_s),
                    "fade_out_s": float(seg.fade_out_s),
                }
            )

    mix_row = await session.get(MixSettings, pid)
    mix: dict[str, Any] = (
        {
            "duck_db": float(mix_row.duck_db),
            "ramp_before_s": float(mix_row.ramp_before_s),
            "ramp_after_s": float(mix_row.ramp_after_s),
            "out_ramp_in_s": float(mix_row.out_ramp_in_s),
            "out_ramp_out_s": float(mix_row.out_ramp_out_s),
            "limiter": float(mix_row.limiter),
            "voice_lufs": _f(mix_row.voice_lufs),
            "mix_lufs": float(mix_row.mix_lufs),
            "true_peak_db": float(mix_row.true_peak_db),
        }
        if mix_row
        else {}
    )

    spans = [
        {"kind": m.kind, "start_s": float(m.start_s), "end_s": float(m.end_s), "name": m.name}
        for m in await rows(MixSpan, MixSpan.start_s)
    ]
    markers = [
        {
            "time_s": float(m.time_s),
            "color": m.color,
            "name": m.name,
            "note": m.note,
            "highlighted": m.highlighted,
            "long_text": m.long_text,
        }
        for m in await rows(Marker, Marker.time_s)
    ]

    stock_uses = []
    if shot_ids:
        for u in (
            await session.execute(select(StockUse).where(StockUse.shot_id.in_(shot_ids)))
        ).scalars():
            asset = await ref_of(u.asset_id)
            if asset is None:
                continue
            stock_uses.append(
                {
                    "shot_code": code_of[u.shot_id],
                    "asset": asset,
                    "source_start_s": float(u.source_start_s),
                    "start_s": float(u.start_s),
                    "end_s": float(u.end_s),
                    "lut": await ref_of(u.lut_asset_id),
                }
            )

    content_end = _f(project.content_end_s)
    if content_end is None:
        content_end = max((float(s.end_s) for s in placed if s.end_s is not None), default=0.0)
    return {
        "format": PACKAGE_FORMAT,
        "package_id": package_id,
        "project": project.slug,
        "project_name": project.title,
        "version": version,
        "fps": float(project.fps),
        "content_end_s": content_end,
        "shots": manifest_shots,
        "voice_blocks": voice_blocks,
        "cues": cues,
        "music_segments": music_segments,
        "mix": mix,
        "spans": spans,
        "markers": markers,
        "stock_uses": stock_uses,
    }


async def create_package(
    session: AsyncSession, actor: Actor, ref: str, *, asset_url: AssetUrl = default_asset_url
) -> Export:
    """Snapshots the manifest into a new `resolve_package` export (status `pending`)."""
    actor.write()
    project: Project = await get_project(session, actor, ref, need=Role.EDITOR)
    await entitlements.require_capability(actor.workspace_id, ANIMATIC)
    placed = (
        await session.execute(
            select(func.count())
            .select_from(Shot)
            .where(
                Shot.project_id == project.id,
                Shot.start_s.is_not(None),
                Shot.end_s.is_not(None),
                Shot.is_example.is_(False),
            )
        )
    ).scalar_one()
    if not placed:
        raise ValidationError("no shot has start and end times; there is nothing to assemble")
    version = (
        await session.execute(
            select(func.count())
            .select_from(Export)
            .where(Export.project_id == project.id, Export.kind == ExportKind.RESOLVE_PACKAGE)
        )
    ).scalar_one() + 1
    export = Export(
        workspace_id=actor.workspace_id,
        project_id=project.id,
        kind=ExportKind.RESOLVE_PACKAGE,
        status="pending",
        params={},
    )
    session.add(export)
    await session.flush()
    manifest = await build_manifest(
        session,
        actor,
        str(project.id),
        package_id=str(export.id),
        version=version,
        asset_url=asset_url,
    )
    export.params = {"manifest": manifest, "report": None}
    await session.flush()
    audit(session, actor, "runner_package.created", f"{project.slug}/{export.id}")
    await live.emit(session, project.id, live.EXPORTS, [export.id], actor)
    return export


async def _get_export(
    session: AsyncSession, actor: Actor, package_id: uuid.UUID, need: Role = Role.VIEWER
) -> Export:
    actor.read()
    export = await session.get(Export, package_id)
    if (
        export is None
        or export.workspace_id != actor.workspace_id
        or export.kind != ExportKind.RESOLVE_PACKAGE
    ):
        raise NotFoundError("package not found", id=str(package_id))
    await access.require_row(session, actor, export.project_id, need, what="package")
    return export


async def get_manifest(
    session: AsyncSession, actor: Actor, package_id: uuid.UUID
) -> dict[str, Any]:
    export = await _get_export(session, actor, package_id)
    return dict(export.params["manifest"])


async def store_report(
    session: AsyncSession, actor: Actor, package_id: uuid.UUID, report: dict[str, Any]
) -> Export:
    """Keeps the runner's report on the export; a dry run leaves it `pending` (nothing was made)."""
    actor.write()
    export = await _get_export(session, actor, package_id, Role.EDITOR)
    if report.get("package_id") not in (None, str(package_id)):
        raise ValidationError("report belongs to another package", id=str(package_id))
    export.params = {**export.params, "report": report}
    export.status = "pending" if report.get("dry_run", True) else "done"
    await session.flush()
    if export.project_id is not None:
        owner = await session.get(Project, export.project_id)
        if owner is not None:
            audit(
                session,
                actor,
                "runner_package.reported",
                f"{owner.slug}/{export.id}",
                dry_run=report.get("dry_run"),
            )
        await live.emit(session, export.project_id, live.EXPORTS, [export.id], actor)
    return export


async def get_report(
    session: AsyncSession, actor: Actor, package_id: uuid.UUID
) -> dict[str, Any] | None:
    export = await _get_export(session, actor, package_id)
    return export.params.get("report")


_MIX_SUFFIX = {"audio/mpeg": ".mp3", "audio/wav": ".wav", "audio/flac": ".flac"}


def sniff_mix_mime(data: bytes) -> str | None:
    """The audio type the bytes really are (MP3, WAV or FLAC), whatever the client claimed."""
    if data[:3] == b"ID3" or (len(data) > 1 and data[0] == 0xFF and data[1] & 0xE0 == 0xE0):
        return "audio/mpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WAVE":
        return "audio/wav"
    if data[:4] == b"fLaC":
        return "audio/flac"
    return None


async def store_mix(
    session: AsyncSession,
    actor: Actor,
    storage: Store,
    package_id: uuid.UUID,
    data: bytes,
) -> Asset:
    """Keeps the reference mix the runner built as an asset of kind `mix` of the package's project.

    Never destructive: every package adds its own asset and the Sound screen plays the latest one.
    Idempotent per package (the same bytes again return the asset already stored). Needs the
    editor role on the package's project; a package of a project the actor cannot see is a 404.
    """
    actor.write()
    export = await _get_export(session, actor, package_id, Role.EDITOR)
    if export.project_id is None:
        raise NotFoundError("package not found", id=str(package_id))
    if not data:
        raise ValidationError("empty file")
    if len(data) > media.MAX_UPLOAD:
        raise ValidationError("file too large", max_bytes=media.MAX_UPLOAD)
    mime = sniff_mix_mime(data)
    if mime is None:
        raise ValidationError("the reference mix must be an MP3, WAV or FLAC audio file")
    previous = (export.params or {}).get("mix_asset_id")
    if previous:
        current = await session.get(Asset, uuid.UUID(previous))
        if current is not None and current.sha256 == hashlib.sha256(data).hexdigest():
            return current
    project = await session.get(Project, export.project_id)
    if project is None:
        raise NotFoundError("package not found", id=str(package_id))
    asset = await media.store_asset(
        session,
        actor,
        storage,
        data,
        kind=AssetKind.MIX,
        mime=mime,
        project=project,
        original_name=f"reference{_MIX_SUFFIX[mime]}",
    )
    export.params = {**export.params, "mix_asset_id": str(asset.id)}
    await session.flush()
    audit(
        session,
        actor,
        "runner_package.mix_stored",
        f"{project.slug}/{export.id}",
        asset=str(asset.id),
    )
    await live.emit(session, project.id, live.MIX, [asset.id], actor)
    await live.emit(session, project.id, live.EXPORTS, [export.id], actor)
    return asset
