# SPDX-License-Identifier: AGPL-3.0-or-later
"""The E15 audio timeline (video projects only): a view over rows, plus its few edits.

The view is computed on every read (voice placement, ducking spans, «Sonidos que grabar»,
cue gain); nothing computed is stored. Edits: the active take of a block, a cue's levels and
fades, and music segments. All of them need the editor role and leave an audit entry.
"""

from datetime import datetime
from decimal import Decimal
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import audio, live, voice_cues
from lightwake_domain.auth import Actor, rank
from lightwake_domain.enums import (
    AssetKind,
    AssetOrigin,
    ChecklistKind,
    ExportKind,
    GenerationKind,
    ProjectKind,
    Role,
    Storage,
    VoicePlacement,
    VoiceTakeSource,
)
from lightwake_domain.errors import (
    NoMusicToCoverError,
    NotFoundError,
    NothingSoundsError,
    ValidationError,
)
from lightwake_domain.persistence.models import (
    Asset,
    ChecklistItem,
    Export,
    Frame,
    Generation,
    Marker,
    MixSettings,
    MixSpan,
    MusicPiece,
    MusicSegment,
    Part,
    Project,
    Shot,
    SoundCue,
    VoiceBlock,
    VoiceCue,
    VoiceTake,
)
from lightwake_domain.services import access, jobs, narrators
from lightwake_domain.services.common import (
    SUMMARY_IDS,
    audit,
    get_project,
    get_voice_block,
    shot_code,
)
from lightwake_domain.services.concurrency import require_fresh
from lightwake_domain.services.media import require_audio_asset


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CuePatch(_In):
    """Levels and fades of a cue (README E15). Times stay with the cue's own edit."""

    target_lufs: Decimal | None = Field(default=None, ge=-70, le=0)
    max_gain_db: Decimal | None = Field(default=None, ge=0, le=40)
    fade_in_s: Decimal | None = Field(default=None, ge=0)
    fade_out_s: Decimal | None = Field(default=None, ge=0)
    record_real: bool | None = None
    note: str | None = None
    expected_updated_at: datetime | None = Field(
        default=None, description="Optimistic concurrency: the `updated_at` you read."
    )


class MusicSegmentIn(_In):
    """One cut of a piece: `source_start_s`/`source_end_s` are the in/out points in the piece,
    `start_s` is where it sits on the film's timeline (the key: one segment per start)."""

    source_start_s: Decimal = Field(ge=0)
    source_end_s: Decimal = Field(ge=0)
    start_s: Decimal = Field(ge=0)
    gain_db: Decimal = Field(default=Decimal(0), ge=-60, le=24)
    fade_in_s: Decimal = Field(default=Decimal(0), ge=0)
    fade_out_s: Decimal = Field(default=Decimal(0), ge=0)
    note: str | None = None


class SegmentIn(MusicSegmentIn):
    piece_id: uuid.UUID | None = None  # default: the project's active piece


class MusicPieceIn(_In):
    """A piece of music, keyed by name within the project. `source` (a URL, kept as a link and
    never copied), `license` and `lufs` describe its audio file; they need a source to hang on."""

    name: str = Field(min_length=1, max_length=200)
    source: str | None = Field(default=None, min_length=1)
    # An uploaded audio file of the project (kind music), instead of an external `source` link.
    asset_id: uuid.UUID | None = None
    license: str | None = None
    lufs: Decimal | None = Field(default=None, ge=-70, le=0)
    active: bool | None = None  # new pieces default to active; True deactivates the others
    segments: list[MusicSegmentIn] = Field(default_factory=list)


class MixSettingsIn(_In):
    """Mix settings, patch semantics: only the fields sent change. All levels are dB or LUFS."""

    voice_lufs: Decimal | None = Field(default=None, ge=-70, le=0)  # null clears the target
    duck_db: Decimal | None = Field(default=None, ge=-60, le=0)  # how far music dips under voice
    ramp_before_s: Decimal | None = Field(default=None, ge=0, le=30)  # duck attack, before voice
    ramp_after_s: Decimal | None = Field(default=None, ge=0, le=30)  # duck release, after voice
    out_ramp_in_s: Decimal | None = Field(default=None, ge=0, le=30)
    out_ramp_out_s: Decimal | None = Field(default=None, ge=0, le=30)
    limiter: Decimal | None = Field(default=None, gt=0, le=1)
    mix_lufs: Decimal | None = Field(default=None, ge=-70, le=0)
    true_peak_db: Decimal | None = Field(default=None, ge=-20, le=0)


class VoiceTakeIn(_In):
    """An uploaded recording of a voice block (asset kind voice). The first take of a block becomes
    the active one; `activate` true switches to this one, false only adds it as an alternative."""

    asset_id: uuid.UUID
    voice: str = Field(min_length=1, max_length=200)
    duration_s: Decimal = Field(gt=0)
    activate: bool | None = None


class SegmentPatch(_In):
    source_start_s: Decimal | None = Field(default=None, ge=0)
    source_end_s: Decimal | None = Field(default=None, ge=0)
    start_s: Decimal | None = Field(default=None, ge=0)
    gain_db: Decimal | None = Field(default=None, ge=-60, le=24)
    fade_in_s: Decimal | None = Field(default=None, ge=0)
    fade_out_s: Decimal | None = Field(default=None, ge=0)
    note: str | None = None


def _require_video(project: Project) -> None:
    if project.kind != ProjectKind.VIDEO:
        raise ValidationError("audio is only for video projects", kind=project.kind)


async def _mix_report(session: AsyncSession, project_id: uuid.UUID) -> dict[str, Any] | None:
    """The reference-mix report the runner uploaded: the latest real run, else the latest dry run
    (a dry run measures nothing, so it must not hide an earlier real report)."""
    rows = (
        await session.execute(
            select(Export)
            .where(Export.project_id == project_id, Export.kind == ExportKind.RESOLVE_PACKAGE)
            .order_by(Export.created_at.desc())
        )
    ).scalars()
    best: tuple[Export, dict[str, Any]] | None = None
    for export in rows:
        report = (export.params or {}).get("report")
        if not report:
            continue
        if not report.get("dry_run", True):
            best = (export, report)
            break
        if best is None:
            best = (export, report)
    if best is None:
        return None
    export, report = best
    return {
        "package_id": str(export.id),
        "at": export.updated_at.isoformat() if export.updated_at else None,
        "dry_run": bool(report.get("dry_run", True)),
        "voice_vs_bed": report.get("voice_vs_bed", []),
        "measurements": report.get("measurements", {}),
        "warnings": report.get("warnings", []),
    }


async def _mix_file(session: AsyncSession, project_id: uuid.UUID) -> dict[str, Any] | None:
    """The latest stored reference-mix audio of the project (kind `mix`), if one was uploaded."""
    row = (
        await session.execute(
            select(Asset)
            .where(
                Asset.project_id == project_id,
                Asset.kind == AssetKind.MIX,
                Asset.storage == Storage.OBJECT,
                Asset.mime.like("audio/%"),
            )
            .order_by(Asset.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    return {
        "asset_id": str(row.id),
        "duration_s": float(row.duration_s) if row.duration_s else None,
    }


def cue_facts(c: VoiceCue) -> voice_cues.CueP:
    return voice_cues.CueP(
        id=c.id,
        order=c.order,
        text_start=c.text_start,
        text_end=c.text_end,
        tc_in_s=c.tc_in_s,
        tc_out_s=c.tc_out_s,
        speaker=c.speaker,
        direction=c.direction,
        marks=tuple(c.marks or ()),
        retake_request=c.retake_request,
        narrator_id=c.narrator_id,
    )


def take_facts(t: VoiceTake, file_duration_s: Decimal | None = None) -> voice_cues.TakeP:
    return voice_cues.TakeP(
        id=t.id,
        voice=t.voice,
        duration_s=t.duration_s,
        active=t.active,
        cue_id=t.cue_id,
        number=t.take_number,
        source=t.source,
        placement=t.placement,
        asset_id=t.asset_id,
        slot_offset_s=t.slot_offset_s,
        speech_start_s=t.speech_start_s,
        speech_end_s=t.speech_end_s,
        parent_id=t.punch_of_take_id,
        punch_in_s=t.punch_in_s,
        punch_out_s=t.punch_out_s,
        capture=t.capture,
        file_duration_s=file_duration_s,
    )


async def _file_durations(
    session: AsyncSession, asset_ids: list[uuid.UUID]
) -> dict[uuid.UUID, Decimal]:
    """Length of the whole file of each asset that has it measured (the trim clamps to it)."""
    if not asset_ids:
        return {}
    rows = await session.execute(
        select(Asset.id, Asset.duration_s).where(
            Asset.id.in_(asset_ids), Asset.duration_s.isnot(None)
        )
    )
    return {i: d for i, d in rows.all() if d is not None}


async def timeline(session: AsyncSession, actor: Actor, ref: str) -> dict[str, Any]:
    project = await get_project(session, actor, ref)
    _require_video(project)
    pid = project.id

    parts = {
        p.id: p.order
        for p in (await session.execute(select(Part).where(Part.project_id == pid))).scalars()
    }
    shot_rows = list((await session.execute(select(Shot).where(Shot.project_id == pid))).scalars())
    shot_rows.sort(key=lambda s: (parts[s.part_id], s.order))
    code_of = {s.id: shot_code(parts[s.part_id], s.order) for s in shot_rows}
    block_rows = list(
        (
            await session.execute(
                select(VoiceBlock).where(VoiceBlock.project_id == pid).order_by(VoiceBlock.order)
            )
        ).scalars()
    )
    order_of = {b.id: b.order for b in block_rows}
    shots = [
        audio.ShotT(
            code=code_of[s.id],
            start_s=s.start_s,
            end_s=s.end_s,
            voice_order=order_of.get(s.voice_block_id) if s.voice_block_id else None,
            sound=s.sound or "",
        )
        for s in shot_rows
    ]

    takes: dict[uuid.UUID, list[audio.TakeT]] = {}
    cue_of: dict[uuid.UUID, list[voice_cues.CueP]] = {}
    if block_rows:
        for c in (
            await session.execute(
                select(VoiceCue)
                .where(VoiceCue.block_id.in_(list(order_of)))
                .order_by(VoiceCue.order)
            )
        ).scalars():
            cue_of.setdefault(c.block_id, []).append(cue_facts(c))
        take_rows = list(
            (
                await session.execute(
                    select(VoiceTake)
                    .where(VoiceTake.block_id.in_(list(order_of)))
                    .order_by(VoiceTake.created_at)
                )
            ).scalars()
        )
        file_len = await _file_durations(session, [t.asset_id for t in take_rows if t.asset_id])
        for t in take_rows:
            takes.setdefault(t.block_id, []).append(
                take_facts(t, file_len.get(t.asset_id) if t.asset_id else None)
            )
    blocks = [
        audio.BlockT(
            id=b.id,
            order=b.order,
            text=b.text,
            lead_s=b.lead_s,
            duck_db=b.duck_db,
            alternative_of_order=order_of.get(b.alternative_of_id) if b.alternative_of_id else None,
            takes=tuple(takes.get(b.id, [])),
            cues=tuple(cue_of.get(b.id, [])),
        )
        for b in block_rows
    ]

    cue_rows = list(
        (await session.execute(select(SoundCue).where(SoundCue.project_id == pid))).scalars()
    )
    asset_ids = [c.asset_id for c in cue_rows if c.asset_id]
    lufs: dict[uuid.UUID, Decimal | None] = {}
    if asset_ids:
        lufs = {
            a.id: a.lufs
            for a in (await session.execute(select(Asset).where(Asset.id.in_(asset_ids)))).scalars()
        }
    cues = [
        audio.CueT(
            id=c.id,
            kind=c.kind,
            name=c.name,
            start_s=c.start_s,
            end_s=c.end_s,
            target_lufs=c.target_lufs,
            max_gain_db=c.max_gain_db,
            fade_in_s=c.fade_in_s,
            fade_out_s=c.fade_out_s,
            record_real=c.record_real,
            anchor_code=code_of.get(c.anchor_shot_id) if c.anchor_shot_id else None,
            has_asset=c.asset_id is not None,
            measured_lufs=lufs.get(c.asset_id) if c.asset_id else None,
            note=c.note,
            asset_id=c.asset_id,
        )
        for c in cue_rows
    ]

    pieces = {
        p.id: p
        for p in (
            await session.execute(
                select(MusicPiece).where(MusicPiece.project_id == pid, MusicPiece.active.is_(True))
            )
        ).scalars()
    }
    segments: list[audio.SegmentT] = []
    if pieces:
        for g in (
            await session.execute(
                select(MusicSegment)
                .where(MusicSegment.piece_id.in_(list(pieces)))
                .order_by(MusicSegment.start_s)
            )
        ).scalars():
            segments.append(
                audio.SegmentT(
                    id=g.id,
                    piece_id=g.piece_id,
                    piece_name=pieces[g.piece_id].name,
                    source_start_s=g.source_start_s,
                    source_end_s=g.source_end_s,
                    start_s=g.start_s,
                    gain_db=g.gain_db,
                    fade_in_s=g.fade_in_s,
                    fade_out_s=g.fade_out_s,
                    note=g.note,
                    asset_id=pieces[g.piece_id].asset_id,
                )
            )

    mix_row = await session.get(MixSettings, pid)
    mix = (
        audio.MixT(
            duck_db=mix_row.duck_db,
            ramp_before_s=mix_row.ramp_before_s,
            ramp_after_s=mix_row.ramp_after_s,
            out_ramp_in_s=mix_row.out_ramp_in_s,
            out_ramp_out_s=mix_row.out_ramp_out_s,
            limiter=mix_row.limiter,
            voice_lufs=mix_row.voice_lufs,
            mix_lufs=mix_row.mix_lufs,
            true_peak_db=mix_row.true_peak_db,
        )
        if mix_row
        else audio.MixT()
    )
    spans = [
        audio.SpanT(id=m.id, kind=m.kind, start_s=m.start_s, end_s=m.end_s, name=m.name)
        for m in (await session.execute(select(MixSpan).where(MixSpan.project_id == pid))).scalars()
    ]
    markers = [
        audio.MarkerT(
            id=m.id,
            time_s=m.time_s,
            kind=m.kind,
            color=m.color,
            name=m.name,
            note=m.note,
            highlighted=m.highlighted,
        )
        for m in (await session.execute(select(Marker).where(Marker.project_id == pid))).scalars()
    ]
    extras = [
        c.text
        for c in (
            await session.execute(
                select(ChecklistItem)
                .where(
                    ChecklistItem.workspace_id == actor.workspace_id,
                    ChecklistItem.list == ChecklistKind.SOUNDS,
                    (ChecklistItem.project_id == pid) | ChecklistItem.project_id.is_(None),
                )
                .order_by(ChecklistItem.order)
            )
        ).scalars()
    ]

    view = audio.build_timeline(
        audio.TimelineInput(
            shots=shots,
            blocks=blocks,
            cues=cues,
            segments=segments,
            spans=spans,
            markers=markers,
            mix=mix,
            content_end_s=project.content_end_s,
            extra_sounds=extras,
            fps=Decimal(str(project.fps)),
        )
    )
    view["fps"] = project.fps
    # The animatic monitor (E110i): each timed shot carries its place and its active frame.
    frames: dict[uuid.UUID, uuid.UUID] = {}
    if shot_rows:
        for f in (
            await session.execute(
                select(Frame).where(
                    Frame.shot_id.in_([s.id for s in shot_rows]), Frame.active.is_(True)
                )
            )
        ).scalars():
            frames[f.shot_id] = f.asset_id
    by_code = {code_of[s.id]: s for s in shot_rows}
    for entry in view["shots"]:
        row = by_code.get(entry["code"])
        entry["place"] = (row.site or row.group or None) if row else None
        entry["frame_asset_id"] = str(frames[row.id]) if row and row.id in frames else None
    # narrators (E110f): every block's, and the live ones a picker offers
    default_id = project.default_narrator_id
    linked: set[uuid.UUID] = {b.narrator_id for b in block_rows if b.narrator_id}
    if default_id:
        linked.add(default_id)
    if block_rows:
        for nid in (
            await session.execute(
                select(VoiceCue.narrator_id).where(
                    VoiceCue.block_id.in_(list(order_of)), VoiceCue.narrator_id.is_not(None)
                )
            )
        ).scalars():
            if nid is not None:
                linked.add(nid)
    rows_of = await narrators.by_ids(session, actor.workspace_id, linked)
    known = {str(k): narrators.brief(v) for k, v in rows_of.items()}
    by_block = {b.id: b for b in block_rows}
    for v in view["voice"]:
        row = by_block.get(uuid.UUID(v["id"]))
        v["author"] = row.author if row else None
        own = row.narrator_id if row else None
        v["narrator"] = known.get(str(own)) if own else None
        nid, v["narrator_source"] = narrators.resolve(None, own, default_id)
        v["voice_narrator"] = known.get(str(nid)) if nid else None
        # the cues of this block that have a narrator of their own
        v["cue_narrators"] = []
        if row is not None:
            v["cue_narrators"] = [
                {
                    "code": voice_cues.cue_code(row.order, c.order),
                    "narrator": known[str(c.narrator_id)],
                }
                for c in cue_of.get(row.id, [])
                if c.narrator_id and str(c.narrator_id) in known
            ]
    view["default_narrator"] = known.get(str(default_id)) if default_id else None
    # reloaded: a caller that just wrote the project has the attribute expired
    await session.refresh(project, ["updated_at"])
    view["project_updated_at"] = project.updated_at.isoformat()
    role = await access.project_role(session, actor, pid)
    # the workspace's list goes only to whoever can pick from it (editors of this project)
    view["narrators"] = (
        await narrators.live_choices(session, actor.workspace_id)
        if role is not None and rank(role) >= rank(Role.EDITOR)
        else []
    )
    view["pieces"] = [{"id": str(p.id), "name": p.name} for p in pieces.values()]
    view["music_versions"] = await _music_versions(session, pid)
    view["cue_versions"] = await _cue_versions(session, pid, cue_rows)
    view["mix_report"] = await _mix_report(session, pid)
    view["mix_file"] = await _mix_file(session, pid)
    view["mix_check"] = audio.edge_report(view, _guide_duration(project, view))
    return view


def _guide_duration(project: Project, view: dict[str, Any]) -> Decimal:
    """What `guide.guide_duration` reads: the content end, else the target, else the last shot."""
    shot_end = max((Decimal(str(s["end_s"])) for s in view["shots"]), default=_ZERO)
    return (
        project.content_end_s
        or project.target_duration_s
        or shot_end
        or Decimal(str(view["duration_s"]))
    )


async def _music_versions(session: AsyncSession, project_id: uuid.UUID) -> list[dict[str, Any]]:
    """Every piece of the project, active or not: the versions you can audition and activate."""
    rows = (
        await session.execute(
            select(MusicPiece, Asset.generation_id, Asset.mime)
            .outerjoin(Asset, Asset.id == MusicPiece.asset_id)
            .where(MusicPiece.project_id == project_id)
            .order_by(MusicPiece.created_at)
        )
    ).all()
    return [
        {
            "id": str(p.id),
            "name": p.name,
            "active": p.active,
            "asset_id": str(p.asset_id) if p.asset_id else None,
            "generation_id": str(gen_id) if gen_id else None,
            "playable": bool(p.asset_id and (mime or "").startswith("audio/")),
            "created_at": p.created_at.isoformat() if p.created_at else None,
        }
        for p, gen_id, mime in rows
    ]


async def _cue_versions(
    session: AsyncSession, project_id: uuid.UUID, cues: list[SoundCue]
) -> dict[str, list[dict[str, Any]]]:
    """Generated sound effects waiting for a cue (target.cue_id), newest first. A generated
    effect never replaces the cue's file by itself: `set_cue_asset` is an explicit click."""
    out: dict[str, list[dict[str, Any]]] = {}
    if not cues:
        return out
    by_id = {c.id: c for c in cues}
    rows = (
        await session.execute(
            select(Asset, Generation.target)
            .join(Generation, Generation.id == Asset.generation_id)
            .where(Asset.project_id == project_id, Asset.kind == AssetKind.SFX)
            .order_by(Asset.created_at.desc())
        )
    ).all()
    for asset, target in rows:
        raw = (target or {}).get("cue_id")
        try:
            cue = by_id.get(uuid.UUID(str(raw)))
        except ValueError:
            continue
        if cue is None:
            continue
        out.setdefault(str(cue.id), []).append(
            {
                "asset_id": str(asset.id),
                "generation_id": str(asset.generation_id),
                "active": cue.asset_id == asset.id,
                "created_at": asset.created_at.isoformat() if asset.created_at else None,
            }
        )
    return out


# ── Edits ───────────────────────────────────────────────────────────────────────────────────


async def set_active_take(
    session: AsyncSession, actor: Actor, ref: str, block_code: str, take_id: uuid.UUID
) -> VoiceTake:
    """Exactly one active BLOCK take per block (partial unique index), switched in one step.
    Takes of a cue are chosen with `studio.choose_take`."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    block = await get_voice_block(session, project, block_code)
    take = await session.get(VoiceTake, take_id)
    if (
        take is None
        or take.block_id != block.id
        or take.cue_id is not None
        or take.punch_of_take_id is not None
    ):
        raise NotFoundError("take not found in that block", take=str(take_id), block=block_code)
    await session.execute(
        update(VoiceTake)
        .where(
            VoiceTake.block_id == block.id,
            VoiceTake.cue_id.is_(None),
            VoiceTake.active.is_(True),
        )
        .values(active=False)
    )
    take.active = True
    await session.flush()
    audit(session, actor, "audio.take_activated", f"{project.slug}/{block_code}", take=take_id)
    await live.emit(session, project.id, live.VOICE, [take.id, block.id], actor)
    return take


async def set_block_narrator(
    session: AsyncSession, actor: Actor, ref: str, block_code: str, narrator_id: uuid.UUID | None
) -> VoiceBlock:
    """The block's narrator (E110f): a live narrator of the workspace, or null to unlink."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    block = await get_voice_block(session, project, block_code)
    await narrators.link_block(session, actor, block, narrator_id)
    await session.flush()
    audit(
        session,
        actor,
        "audio.block_narrator_set",
        f"{project.slug}/{block_code}",
        narrator=str(narrator_id) if narrator_id else None,
    )
    await live.emit(session, project.id, live.VOICE, [block.id], actor)
    return block


async def next_take_number(
    session: AsyncSession, block_id: uuid.UUID, cue_id: uuid.UUID | None
) -> int:
    """Max + 1 among the top-level takes of a cue (or of the block's whole-block takes); a
    number is never reused. Punch-in children carry no number of their own."""
    stmt = select(func.coalesce(func.max(VoiceTake.take_number), 0)).where(
        VoiceTake.block_id == block_id
    )
    stmt = stmt.where(VoiceTake.cue_id == cue_id if cue_id else VoiceTake.cue_id.is_(None))
    return int((await session.execute(stmt)).scalar_one() or 0) + 1


async def add_voice_take(
    session: AsyncSession, actor: Actor, ref: str, block_code: str, item: VoiceTakeIn
) -> VoiceTake:
    """Adds an uploaded recording as a take of a voice block. Idempotent per (block, asset): the
    same file again updates its voice and duration. Exactly one active take per block: the first
    take becomes active by itself, a later one only with `activate`."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    block = await get_voice_block(session, project, block_code)
    await require_audio_asset(session, project, item.asset_id, {AssetKind.VOICE})
    take = (
        (
            await session.execute(
                select(VoiceTake).where(
                    VoiceTake.block_id == block.id,
                    VoiceTake.cue_id.is_(None),
                    VoiceTake.asset_id == item.asset_id,
                )
            )
        )
        .scalars()
        .first()
    )
    has_active = (
        await session.execute(
            select(VoiceTake.id).where(
                VoiceTake.block_id == block.id,
                VoiceTake.cue_id.is_(None),
                VoiceTake.active.is_(True),
            )
        )
    ).first() is not None
    if take is None:
        take = VoiceTake(
            workspace_id=actor.workspace_id,
            block_id=block.id,
            asset_id=item.asset_id,
            voice=item.voice,
            duration_s=_ms(item.duration_s),
            active=False,
            source="uploaded",
            take_number=await next_take_number(session, block.id, None),
        )
        session.add(take)
        await session.flush()
    else:
        take.voice = item.voice
        take.duration_s = _ms(item.duration_s)
    make_active = item.activate if item.activate is not None else not has_active
    if make_active and not take.active:
        await session.execute(
            update(VoiceTake)
            .where(
                VoiceTake.block_id == block.id,
                VoiceTake.cue_id.is_(None),
                VoiceTake.active.is_(True),
            )
            .values(active=False)
        )
        take.active = True
    await session.flush()
    audit(
        session,
        actor,
        "audio.take_added",
        f"{project.slug}/{block_code}",
        take=take.id,
        active=take.active,
    )
    await live.emit(session, project.id, live.VOICE, [take.id, block.id], actor)
    return take


async def update_cue(
    session: AsyncSession, actor: Actor, ref: str, cue_id: uuid.UUID, patch: CuePatch
) -> SoundCue:
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    cue = await session.get(SoundCue, cue_id)
    if cue is None or cue.project_id != project.id:
        raise NotFoundError("cue not found", cue=str(cue_id))
    await require_fresh(session, cue, patch.expected_updated_at)
    changes = patch.model_dump(exclude_unset=True, exclude={"expected_updated_at"})
    for key, value in changes.items():
        if value is None and key != "note":
            raise ValidationError("a null value is not allowed", field=key)
        setattr(cue, key, value)
    if cue.fade_in_s + cue.fade_out_s > cue.end_s - cue.start_s:
        raise ValidationError("fades are longer than the cue", cue=str(cue_id))
    await session.flush()
    audit(session, actor, "audio.cue_updated", f"{project.slug}/{cue.name}", **changes)
    await live.emit(session, project.id, live.CUES, [cue.id], actor)
    return cue


def _check_segment(
    source_start: Decimal, source_end: Decimal, fade_in: Decimal, fade_out: Decimal
) -> None:
    if source_end <= source_start:
        raise ValidationError("segment end must be after its start in the source")
    if fade_in + fade_out > source_end - source_start:
        raise ValidationError("fades are longer than the segment")


async def add_segment(
    session: AsyncSession, actor: Actor, ref: str, data: SegmentIn
) -> MusicSegment:
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    stmt = select(MusicPiece).where(MusicPiece.project_id == project.id)
    if data.piece_id:
        stmt = stmt.where(MusicPiece.id == data.piece_id)
    else:
        stmt = stmt.where(MusicPiece.active.is_(True)).order_by(MusicPiece.created_at)
    piece = (await session.execute(stmt)).scalars().first()
    if piece is None:
        raise ValidationError("the project has no music piece to cut segments from")
    _check_segment(data.source_start_s, data.source_end_s, data.fade_in_s, data.fade_out_s)
    seg = MusicSegment(
        workspace_id=actor.workspace_id, piece_id=piece.id, **data.model_dump(exclude={"piece_id"})
    )
    session.add(seg)
    await session.flush()
    audit(session, actor, "audio.segment_added", f"{project.slug}/{piece.name}", start=data.start_s)
    await live.emit(session, project.id, live.MUSIC, [seg.id, piece.id], actor)
    return seg


async def _get_segment(
    session: AsyncSession, project: Project, segment_id: uuid.UUID
) -> MusicSegment:
    seg = await session.get(MusicSegment, segment_id)
    piece = await session.get(MusicPiece, seg.piece_id) if seg else None
    if seg is None or piece is None or piece.project_id != project.id:
        raise NotFoundError("segment not found", segment=str(segment_id))
    return seg


async def update_segment(
    session: AsyncSession, actor: Actor, ref: str, segment_id: uuid.UUID, patch: SegmentPatch
) -> MusicSegment:
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    seg = await _get_segment(session, project, segment_id)
    changes = patch.model_dump(exclude_unset=True)
    for key, value in changes.items():
        if value is None and key != "note":
            raise ValidationError("a null value is not allowed", field=key)
        setattr(seg, key, value)
    _check_segment(seg.source_start_s, seg.source_end_s, seg.fade_in_s, seg.fade_out_s)
    await session.flush()
    audit(session, actor, "audio.segment_updated", f"{project.slug}/{segment_id}", **changes)
    await live.emit(session, project.id, live.MUSIC, [seg.id, seg.piece_id], actor)
    return seg


async def delete_segment(
    session: AsyncSession, actor: Actor, ref: str, segment_id: uuid.UUID
) -> None:
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    seg = await _get_segment(session, project, segment_id)
    await session.delete(seg)
    await session.flush()
    audit(session, actor, "audio.segment_deleted", f"{project.slug}/{segment_id}")
    await live.emit(session, project.id, live.MUSIC, [segment_id], actor)


# ── Music and mix (batch, idempotent) ───────────────────────────────────────────────────────

_MS = Decimal("0.001")
_ZERO = Decimal(0)
COVER_FADE_IN_S = Decimal("1")
COVER_FADE_OUT_S = Decimal("2")


def _ms(value: Decimal) -> Decimal:
    """The columns are NUMERIC(9,3): keys must be compared at that precision."""
    return value.quantize(_MS)


async def _piece_asset(
    session: AsyncSession, actor: Actor, project: Project, piece: MusicPiece, item: MusicPieceIn
) -> None:
    """Source, licence and LUFS live on the piece's audio file: one asset per piece, updated in
    place (never a new one per call). `asset_id` points the piece at an uploaded file instead."""
    if item.asset_id is not None:
        if item.source is not None:
            raise ValidationError("give either source or asset_id, not both", piece=item.name)
        asset = await require_audio_asset(session, project, item.asset_id, {AssetKind.MUSIC})
        piece.asset_id = asset.id
        if item.license is not None:
            asset.license = item.license
        if item.lufs is not None:
            asset.lufs = item.lufs
        return
    if item.source is None and item.license is None and item.lufs is None:
        return
    asset = await session.get(Asset, piece.asset_id) if piece.asset_id else None
    if asset is None:
        if item.source is None:
            raise ValidationError(
                "license and lufs describe the audio file: give its source too", piece=item.name
            )
        asset = Asset(
            workspace_id=actor.workspace_id,
            project_id=project.id,
            kind=AssetKind.MUSIC,
            storage=Storage.EXTERNAL,
            key=item.source,
            origin=AssetOrigin.UPLOADED,
            original_name=item.name[:300],
        )
        session.add(asset)
        await session.flush()
        piece.asset_id = asset.id
    elif item.source is not None:
        if asset.storage != Storage.EXTERNAL:
            raise ValidationError("this piece already has a stored file", piece=item.name)
        asset.key = item.source
    if item.license is not None:
        asset.license = item.license
    if item.lufs is not None:
        asset.lufs = item.lufs


async def upsert_music(
    session: AsyncSession, actor: Actor, ref: str, items: list[MusicPieceIn]
) -> list[tuple[MusicPiece, list[MusicSegment]]]:
    """Pieces keyed by name, their segments keyed by `start_s` within the piece. Repeating a call
    changes nothing. Like the other upserts it never deletes: segments not listed stay."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    out: list[tuple[MusicPiece, list[MusicSegment]]] = []
    for item in items:
        piece = (
            (
                await session.execute(
                    select(MusicPiece).where(
                        MusicPiece.project_id == project.id, MusicPiece.name == item.name
                    )
                )
            )
            .scalars()
            .first()
        )
        activates = item.active is True
        if piece is None:
            activates = item.active is not False
            piece = MusicPiece(
                workspace_id=actor.workspace_id,
                project_id=project.id,
                name=item.name,
                active=activates,
            )
            session.add(piece)
            await session.flush()
        elif item.active is not None:
            piece.active = item.active
        if activates:
            # one active piece: the timeline and the Resolve package read the active one
            await session.execute(
                update(MusicPiece)
                .where(
                    MusicPiece.project_id == project.id,
                    MusicPiece.id != piece.id,
                    MusicPiece.active.is_(True),
                )
                .values(active=False)
            )
        await _piece_asset(session, actor, project, piece, item)
        segments: list[MusicSegment] = []
        for seg_in in item.segments:
            data = seg_in.model_copy(
                update={
                    "source_start_s": _ms(seg_in.source_start_s),
                    "source_end_s": _ms(seg_in.source_end_s),
                    "start_s": _ms(seg_in.start_s),
                    "fade_in_s": _ms(seg_in.fade_in_s),
                    "fade_out_s": _ms(seg_in.fade_out_s),
                }
            )
            _check_segment(data.source_start_s, data.source_end_s, data.fade_in_s, data.fade_out_s)
            seg = (
                (
                    await session.execute(
                        select(MusicSegment).where(
                            MusicSegment.piece_id == piece.id,
                            MusicSegment.start_s == data.start_s,
                        )
                    )
                )
                .scalars()
                .first()
            )
            if seg is None:
                seg = MusicSegment(workspace_id=actor.workspace_id, piece_id=piece.id)
                session.add(seg)
            for key, value in data.model_dump().items():
                setattr(seg, key, value)
            await session.flush()
            segments.append(seg)
        out.append((piece, segments))
    audit(
        session,
        actor,
        "audio.music_upserted",
        project.slug,
        pieces=len(out),
        segments=sum(len(segs) for _, segs in out),
        names=",".join(p.name for p, _ in out[:SUMMARY_IDS]),
    )
    await live.emit(session, project.id, live.MUSIC, [p.id for p, _ in out], actor)
    return out


async def set_mix(
    session: AsyncSession, actor: Actor, ref: str, patch: MixSettingsIn
) -> MixSettings:
    """Sets the fields sent and leaves the rest. Idempotent. Creates the row if the project
    predates it."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    row = await session.get(MixSettings, project.id)
    if row is None:
        row = MixSettings(workspace_id=actor.workspace_id, project_id=project.id)
        session.add(row)
    changes = patch.model_dump(exclude_unset=True)
    for key, value in changes.items():
        if value is None and key != "voice_lufs":
            raise ValidationError("a null value is not allowed", field=key)
        setattr(row, key, value)
    await session.flush()
    audit(session, actor, "audio.mix_set", project.slug, **{k: str(v) for k, v in changes.items()})
    await live.emit(session, project.id, live.MIX, [project.id], actor)
    return row


def _fit_fades(seg: MusicSegment) -> None:
    """Shrinks the fades of a segment, proportionally, when together they outlast it."""
    length = seg.source_end_s - seg.source_start_s
    total = seg.fade_in_s + seg.fade_out_s
    if length <= 0 or total <= length:
        return
    seg.fade_in_s = _ms(seg.fade_in_s * length / total)
    seg.fade_out_s = min(_ms(seg.fade_out_s * length / total), length - seg.fade_in_s)


async def cover_with_music(
    session: AsyncSession, actor: Actor, ref: str, *, head: bool = True, tail: bool = True
) -> dict[str, Any]:
    """One-click fix for a silent head or tail: the first segment of the active music starts at 0
    and/or the last one ends at the guide's duration. Idempotent (what already reaches the edge is
    left alone).

    Head: the segment grows backwards over the source (same audio at the same time) when the file
    has that much before `source_start_s`; otherwise it starts at 0 from the start of the file.
    Tail: the segment grows forwards over the source, as far as the file lasts. Each grown edge
    gets a fade (`COVER_FADE_IN_S` / `COVER_FADE_OUT_S`) when it has less. Raises
    `NoMusicToCoverError` when no active piece has a segment with a file."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    pieces = {
        p.id: p
        for p in (
            await session.execute(
                select(MusicPiece).where(
                    MusicPiece.project_id == project.id,
                    MusicPiece.active.is_(True),
                    MusicPiece.asset_id.isnot(None),
                )
            )
        ).scalars()
    }
    segs = (
        list(
            (
                await session.execute(
                    select(MusicSegment)
                    .where(MusicSegment.piece_id.in_(list(pieces)))
                    .order_by(MusicSegment.start_s)
                )
            ).scalars()
        )
        if pieces
        else []
    )
    if not segs:
        raise NoMusicToCoverError("the project has no music with a file to cover the ends with")
    view = await timeline(session, actor, ref)
    duration = _guide_duration(project, view)
    file_len = await _file_durations(
        session, [p.asset_id for p in pieces.values() if p.asset_id is not None]
    )
    changed: dict[str, Any] = {}
    first, last = segs[0], max(segs, key=lambda g: g.start_s + g.source_end_s - g.source_start_s)
    if head and first.start_s > 0:
        grow = first.start_s
        back = min(grow, first.source_start_s)
        first.source_start_s = _ms(first.source_start_s - back)
        first.start_s = _ms(first.start_s - back)
        if first.start_s > 0:  # the file has no more before: it starts at 0 from its beginning
            stretched = first.source_end_s + first.start_s
            cap = (
                file_len.get(pieces[first.piece_id].asset_id)
                if pieces[first.piece_id].asset_id
                else None
            )
            first.source_end_s = _ms(min(stretched, cap) if cap is not None else stretched)
            first.start_s = _ms(_ZERO)
        first.fade_in_s = max(first.fade_in_s, COVER_FADE_IN_S)
        changed["head_segment"] = str(first.id)
    end = last.start_s + (last.source_end_s - last.source_start_s)
    if tail and end < duration:
        limit = (
            file_len.get(pieces[last.piece_id].asset_id) if pieces[last.piece_id].asset_id else None
        )
        want = last.source_end_s + (duration - end)
        last.source_end_s = _ms(min(want, limit) if limit is not None else want)
        last.fade_out_s = max(last.fade_out_s, COVER_FADE_OUT_S)
        changed["tail_segment"] = str(last.id)
    for g in {first, last}:
        _fit_fades(g)  # a short edge segment or file must not turn the fix into an error
        _check_segment(g.source_start_s, g.source_end_s, g.fade_in_s, g.fade_out_s)
    await session.flush()
    if changed:
        audit(session, actor, "audio.music_covered", project.slug, **changed)
        await live.emit(session, project.id, live.MUSIC, [first.id, last.id], actor)
    return {"changed": changed, "mix_check": (await timeline(session, actor, ref))["mix_check"]}


async def trim_to_content(session: AsyncSession, actor: Actor, ref: str) -> dict[str, Any]:
    """One-click fix for a silent tail: the guide's duration becomes the last audible second.

    Sets `content_end_s`, what `guide_duration` reads first (the target duration is left as
    planned). Only the tail is trimmed; a silent
    head is not shifted (`cover_with_music` fixes it) and is reported back. Idempotent. Raises
    `NothingSoundsError` when nothing makes sound."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    # a concurrent edit of the project (its duration) waits for this write instead of being
    # overwritten with an end computed from an older read
    await session.refresh(project, with_for_update=True)
    view = await timeline(session, actor, ref)
    check = view["mix_check"]
    if check is None:
        raise NothingSoundsError("nothing sounds in the mix: there is no last audible second")
    last = _ms(Decimal(str(check["last_sound_s"])))
    before = _guide_duration(project, view)
    if last < before:
        # `content_end_s` is what the guide reads first and what the timeline shows as the end;
        # the target duration is a planning figure and stays as the owner set it.
        field = "content_end_s"
        project.content_end_s = last
        await session.flush()
        audit(
            session,
            actor,
            "audio.trimmed_to_content",
            project.slug,
            field=field,
            before=before,
            after=last,
        )
        await live.emit(session, project.id, live.PROJECT, [project.id], actor)
    return {
        "duration_s": float(min(last, before)),
        "previous_duration_s": float(before),
        "head_silence_s": check["head_silence_s"],
    }


async def set_cue_asset(
    session: AsyncSession, actor: Actor, ref: str, cue_id: uuid.UUID, asset_id: uuid.UUID
) -> SoundCue:
    """Points a cue at one of the project's sound files (a generated candidate, say): the
    explicit «use this one». Never done by a generation on its own."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    cue = await session.get(SoundCue, cue_id)
    if cue is None or cue.project_id != project.id:
        raise NotFoundError("cue not found", cue=str(cue_id))
    asset = await require_audio_asset(session, project, asset_id, {AssetKind.SFX})
    cue.asset_id = asset.id
    await session.flush()
    audit(session, actor, "audio.cue_asset_set", f"{project.slug}/{cue.name}", asset=str(asset.id))
    await live.emit(session, project.id, live.CUES, [cue.id], actor)
    return cue


async def check_generation_target(
    session: AsyncSession, project_id: uuid.UUID | None, kind: str, target: dict[str, Any] | None
) -> None:
    """Before anything is recorded or spent: a music or sfx generation needs a video project, and
    a sound effect needs the cue it is for (target.cue_id). Music needs no target (it becomes a
    new piece). Other kinds are none of this function's business."""
    if kind not in (GenerationKind.MUSIC, GenerationKind.SFX) or project_id is None:
        return
    project = await session.get(Project, project_id)
    if project is None:
        raise NotFoundError("project not found")
    _require_video(project)
    if kind == GenerationKind.SFX and await _target_cue(session, project, target) is None:
        raise ValidationError("a sound effect needs the cue it is for (target.cue_id)")


async def _target_cue(
    session: AsyncSession, project: Project, target: dict[str, Any] | None
) -> SoundCue | None:
    try:
        cue_id = uuid.UUID(str((target or {}).get("cue_id")))
    except ValueError:
        return None
    cue = await session.get(SoundCue, cue_id)
    return cue if cue is not None and cue.project_id == project.id else None


MEASURE_VOICE_JOB = "measure_voice_take"
# set on the generation once it became a take, so deleting that take is not undone by a re-link
VOICE_LINKED_KEY = "voice_take_linked"


async def _link_voice(
    session: AsyncSession, actor: Actor, project: Project, gen: Generation, asset: Asset
) -> dict[str, Any]:
    """A finished voice generation aimed at a cue (`target.cue_id`) or a block (`target.block_id`
    or `target.block`, «V7») becomes a take, so it can be listed and played in the studio.

    Idempotent per generation (a re-run adds nothing). Source `generated`, placed by the rule (it
    lands on the cue's TC; the file has no pre-roll), numbered after the existing ones, and the
    chosen one only when the cue (or the block, for a whole-block take) has none yet: it never
    replaces the take you chose. The worker is asked to measure it. A voice generation without a
    target stays what it was, an asset."""
    if project.kind != ProjectKind.VIDEO:
        return {}
    existing = (
        await session.execute(select(VoiceTake).where(VoiceTake.generation_id == gen.id))
    ).scalar_one_or_none()
    if existing is not None:
        return {"take_id": str(existing.id), "take_number": existing.take_number}
    if (gen.external_ids or {}).get(VOICE_LINKED_KEY):
        return {}  # linked once and the take deleted since: a redelivery does not bring it back
    target = gen.target or {}
    cue: VoiceCue | None = None
    block: VoiceBlock | None = None
    try:
        cue = await session.get(VoiceCue, uuid.UUID(str(target.get("cue_id"))))
    except ValueError:
        cue = None
    if cue is not None:
        block = await session.get(VoiceBlock, cue.block_id)
    else:
        try:
            block = await session.get(VoiceBlock, uuid.UUID(str(target.get("block_id"))))
        except ValueError:
            code = str(target.get("block") or "")
            block = await get_voice_block(session, project, code) if code else None
    if block is None or block.project_id != project.id:
        return {}
    # one link at a time per block: the take number, the chosen take and the one-take-per-generation
    # check below read what the previous link committed
    await session.refresh(block, with_for_update=True)
    existing = (
        await session.execute(select(VoiceTake).where(VoiceTake.generation_id == gen.id))
    ).scalar_one_or_none()
    if existing is not None:
        return {"take_id": str(existing.id), "take_number": existing.take_number}
    cue_id = cue.id if cue is not None else None
    scope = VoiceTake.cue_id == cue_id if cue_id else VoiceTake.cue_id.is_(None)
    has_active = (
        await session.execute(
            select(VoiceTake.id).where(
                VoiceTake.block_id == block.id, scope, VoiceTake.active.is_(True)
            )
        )
    ).first() is not None
    duration = (gen.external_ids or {}).get("duration_s") or asset.duration_s or 0
    narrator = await narrators.narrator_for(session, project, block, cue)
    voice = (
        str(target.get("voice") or "").strip()
        or narrators.speaker_name(cue.speaker if cue else None, narrator, block.author)
        or str((gen.params or {}).get("voice_id") or "")
        or "AI voice"
    )
    take = VoiceTake(
        workspace_id=actor.workspace_id,
        block_id=block.id,
        cue_id=cue_id,
        asset_id=asset.id,
        generation_id=gen.id,
        voice=voice[:200],
        duration_s=_ms(Decimal(str(duration))),
        active=not has_active,
        source=VoiceTakeSource.GENERATED.value,
        placement=VoicePlacement.RULE.value,
        take_number=await next_take_number(session, block.id, cue_id),
        capture={"preroll_s": 0},
    )
    session.add(take)
    gen.external_ids = {**(gen.external_ids or {}), VOICE_LINKED_KEY: True}
    await session.flush()
    await jobs.enqueue(session, actor, MEASURE_VOICE_JOB, {"take_id": str(take.id)})
    audit(
        session,
        actor,
        "studio.take_added",
        f"{project.slug}/V{block.order}",
        take=take.take_number,
        source=take.source,
        active=take.active,
    )
    await live.emit(session, project.id, live.VOICE, [take.id], actor)
    return {"take_id": str(take.id), "take_number": take.take_number, "active": take.active}


async def link_generated(
    session: AsyncSession, actor: Actor, gen: Generation, asset: Asset
) -> dict[str, Any]:
    """What a finished music or sfx generation becomes (one place, used by the API run and the
    worker download). Music: a NEW piece, with one segment over the whole clip when its length
    is known; it is active only when the project had no active piece, so it never silences or
    replaces the music you already chose. Sound effects: nothing to link, the asset stays a
    candidate of its cue (target.cue_id) until `set_cue_asset`."""
    actor.write()
    if gen.project_id is None:
        return {}
    project = await session.get(Project, gen.project_id)
    if project is None:
        return {}
    if gen.kind in (GenerationKind.MUSIC, GenerationKind.SFX):
        # a generated file is measured like any other (duration and loudness: a cue's gain needs it)
        await jobs.enqueue(session, actor, "measure_audio", {"asset_id": str(asset.id)})
    if gen.kind == GenerationKind.VOICE:
        return await _link_voice(session, actor, project, gen, asset)
    if gen.kind != GenerationKind.MUSIC:
        return {}
    _require_video(project)
    target = gen.target or {}
    base = (str(target.get("name") or "").strip() or f"{gen.provider} {gen.model}")[:180]
    taken = set(
        (
            await session.execute(
                select(MusicPiece.name).where(MusicPiece.project_id == project.id)
            )
        ).scalars()
    )
    name, n = base, 1
    while name in taken:
        n += 1
        name = f"{base} ({n})"
    has_active = (
        await session.execute(
            select(func.count())
            .select_from(MusicPiece)
            .where(MusicPiece.project_id == project.id, MusicPiece.active.is_(True))
        )
    ).scalar_one() > 0
    piece = MusicPiece(
        workspace_id=actor.workspace_id,
        project_id=project.id,
        name=name,
        asset_id=asset.id,
        active=not has_active,
    )
    session.add(piece)
    await session.flush()
    duration = (gen.external_ids or {}).get("duration_s")
    if duration:
        session.add(
            MusicSegment(
                workspace_id=actor.workspace_id,
                piece_id=piece.id,
                source_start_s=Decimal(0),
                source_end_s=_ms(Decimal(str(duration))),
                start_s=_ms(Decimal(str(target.get("start_s") or 0))),
            )
        )
        await session.flush()
    audit(session, actor, "audio.music_generated", f"{project.slug}/{name}", generation=str(gen.id))
    await live.emit(session, project.id, live.MUSIC, [piece.id], actor)
    return {"piece_id": str(piece.id), "piece_name": name, "active": piece.active}
