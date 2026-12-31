# SPDX-License-Identifier: AGPL-3.0-or-later
"""The guided chain (spec §6.2): per-stage status and "what is missing", always computed.

Nothing here is stored (CLAUDE: no computed value as a source of truth), which is why
`projects.current_stage` is no longer read anywhere: the chain is derived from the rows on every
call. The module has two halves:

- `load_facts` reads the rows (scoped to the actor's workspace, read only) into a plain snapshot.
- `compute_chain` is a pure function over that snapshot, so every rule is unit-testable.

The domain speaks in keys and params, never in prose: labels and the suggested prompt for Claude
live in the web catalogue (ADR-021). `link` is a path relative to `/p/{slug}/`.

Rules worth knowing:
- A stage is `done` exactly when it has no *blocking* missing item. Non-blocking items are advice
  (for example a location without coordinates) and never hold the chain back.
- "Every X has Y" is never true over an empty set: a project with no shots is not "all framed".
- `not_started` means none of the stage's own output exists yet; otherwise `in_progress`.
- Photo projects skip the video-only stages (sound, animatic) and the video-only parts of the
  others (voice blocks, timings). Skipped stages are left out of the chain: `total` is smaller.
"""

from dataclasses import dataclass, field
from decimal import Decimal
from enum import StrEnum
from typing import Final
import uuid

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import frame_styles, voice_cues
from lightwake_domain.auth import Actor
from lightwake_domain.enums import (
    DocumentKind,
    ExportKind,
    ProjectKind,
    RealityStatus,
    ShootStatus,
    Stage,
)
from lightwake_domain.persistence.models import (
    Document,
    Export,
    Frame,
    Location,
    Part,
    Permit,
    Shot,
    SoundCue,
    VoiceBlock,
    VoiceCue,
    VoiceTake,
)
from lightwake_domain.services import audio as audio_svc
from lightwake_domain.services.common import get_project, shot_code, voice_code

Param = str | int


class StageStatus(StrEnum):
    NOT_STARTED = "not_started"
    IN_PROGRESS = "in_progress"
    DONE = "done"


class ItemKey(StrEnum):
    """Every kind of missing item. The web catalogue has one message per value."""

    VISION_NO_ANGLE = "vision_no_angle"
    VISION_NO_CONTRASTS = "vision_no_contrasts"
    STYLE_NO_FRAME_STYLE = "style_no_frame_style"
    STYLE_NO_VISUAL_BIBLE = "style_no_visual_bible"
    TEXTS_NO_VOICE_BLOCKS = "texts_no_voice_blocks"
    TEXTS_VOICE_BLOCK_INCOMPLETE = "texts_voice_block_incomplete"
    TEXTS_VOICE_BLOCK_WITHOUT_AUTHOR = "texts_voice_block_without_author"
    PARTS_NO_PARTS = "parts_no_parts"
    PARTS_PART_WITHOUT_START = "parts_part_without_start"
    PARTS_NO_TARGET_DURATION = "parts_no_target_duration"
    PARTS_OVER_TARGET = "parts_over_target"
    SHOTS_NO_SHOTS = "shots_no_shots"
    SHOTS_PART_WITHOUT_SHOTS = "shots_part_without_shots"
    SHOTS_SHOT_WITHOUT_WHAT = "shots_shot_without_what"
    SHOTS_SHOT_WITHOUT_TIMES = "shots_shot_without_times"
    REALITY_NO_SHOTS = "reality_no_shots"
    REALITY_SHOT_TO_CHECK = "reality_shot_to_check"
    REALITY_LOCATION_WITHOUT_COORDS = "reality_location_without_coords"
    REALITY_PERMIT_NOT_REQUESTED = "reality_permit_not_requested"
    FRAMES_NO_SHOTS = "frames_no_shots"
    FRAMES_SHOT_WITHOUT_FRAME = "frames_shot_without_frame"
    SOUND_NO_VOICE_BLOCKS = "sound_no_voice_blocks"
    SOUND_VOICE_BLOCK_WITHOUT_TAKE = "sound_voice_block_without_take"
    SOUND_NO_CUES = "sound_no_cues"
    ANIMATIC_NO_PACKAGE = "animatic_no_package"
    ANIMATIC_PACKAGE_PENDING = "animatic_package_pending"
    GUIDE_NO_EXPORT = "guide_no_export"
    GUIDE_EXPORT_PENDING = "guide_export_pending"
    SHOOT_NO_SHOTS = "shoot_no_shots"
    SHOOT_SHOT_PENDING = "shoot_shot_pending"


class StatKey(StrEnum):
    """Counters shown next to a stage (a value, and a total when it is "x of y")."""

    CONTRASTS = "contrasts"
    VOICE_BLOCKS = "voice_blocks"
    PARTS = "parts"
    SHOTS = "shots"
    REALITY_SAFE = "reality_safe"
    REALITY_PERMIT = "reality_permit"
    REALITY_TO_CHECK = "reality_to_check"
    REALITY_CHANGED = "reality_changed"
    LOCATIONS_WITH_COORDS = "locations_with_coords"
    FRAMES_ACTIVE = "frames_active"
    VOICE_BLOCKS_WITH_TAKE = "voice_blocks_with_take"
    SOUND_CUES = "sound_cues"
    SHOOT_SHOT = "shoot_shot"
    SHOOT_DISCARDED = "shoot_discarded"
    SHOOT_PENDING = "shoot_pending"


class ChainItem(BaseModel, frozen=True):
    key: ItemKey
    params: dict[str, Param] = {}
    link: str = ""
    blocking: bool = True


class ChainStat(BaseModel, frozen=True):
    key: StatKey
    value: int
    total: int | None = None


class ChainPrompt(BaseModel, frozen=True):
    """A suggested prompt for Claude (MCP). The text lives in the web catalogue, per stage."""

    key: str
    params: dict[str, Param]


class StageState(BaseModel, frozen=True):
    stage: Stage
    number: int
    status: StageStatus
    missing_count: int
    items: list[ChainItem]
    stats: list[ChainStat]
    prompt: ChainPrompt


class Chain(BaseModel, frozen=True):
    kind: ProjectKind
    stages: list[StageState]
    current: Stage | None
    done_count: int
    total: int


# ── Facts: a plain snapshot of the rows ─────────────────────────────────────


@dataclass(frozen=True)
class ShotFact:
    code: str
    part_order: int
    what: str = ""
    start_s: Decimal | None = None
    end_s: Decimal | None = None
    reality: str = RealityStatus.TO_CHECK
    shoot_status: str = ShootStatus.PENDING
    has_frame: bool = False


@dataclass(frozen=True)
class PartFact:
    order: int
    start_s: Decimal | None = None


@dataclass(frozen=True)
class VoiceBlockFact:
    code: str
    text: str = ""
    author: str | None = None
    has_active_take: bool = False


@dataclass(frozen=True)
class LocationFact:
    name: str
    has_coords: bool = False
    interior: bool = False  # indoors: coordinates are never missing


@dataclass(frozen=True)
class PermitFact:
    entity: str
    not_requested: bool = False


@dataclass(frozen=True)
class ChainFacts:
    title: str
    kind: ProjectKind
    angle: str | None = None
    contrasts: tuple[str, ...] = ()
    frame_style: str = ""
    target_duration_s: Decimal | None = None
    has_vision_doc: bool = False
    has_visual_bible: bool = False
    parts: tuple[PartFact, ...] = ()
    shots: tuple[ShotFact, ...] = ()
    voice_blocks: tuple[VoiceBlockFact, ...] = ()
    locations: tuple[LocationFact, ...] = ()
    permits: tuple[PermitFact, ...] = ()
    sound_cue_count: int = 0
    package_statuses: tuple[str, ...] = ()
    guide_statuses: tuple[str, ...] = ()


# ── Rules, one per stage ────────────────────────────────────────────────────

# Tolerance when comparing the edit's last out point with the target duration (seconds).
DURATION_TOLERANCE_S: Final = Decimal("0.5")

PLAN = "planos"


def _shot_link(code: str) -> str:
    return f"{PLAN}/{code}"


@dataclass
class _Outcome:
    items: list[ChainItem] = field(default_factory=list)
    stats: list[ChainStat] = field(default_factory=list)
    started: bool = False

    def add(self, key: ItemKey, link: str, *, blocking: bool = True, **params: Param) -> None:
        self.items.append(ChainItem(key=key, params=params, link=link, blocking=blocking))


def _blank(text: str | None) -> bool:
    return not (text or "").strip()


def _vision(f: ChainFacts) -> _Outcome:
    out = _Outcome(started=bool(f.angle) or bool(f.contrasts) or f.has_vision_doc)
    if _blank(f.angle):
        out.add(ItemKey.VISION_NO_ANGLE, "textos#idea")
    if not f.contrasts:
        # Advice only, with no link: no page edits contrasts (the suggested prompt asks for them).
        out.add(ItemKey.VISION_NO_CONTRASTS, "", blocking=False)
    out.stats.append(ChainStat(key=StatKey.CONTRASTS, value=len(f.contrasts)))
    return out


def _style(f: ChainFacts) -> _Outcome:
    out = _Outcome(started=not _blank(f.frame_style) or f.has_visual_bible)
    if _blank(f.frame_style):
        out.add(ItemKey.STYLE_NO_FRAME_STYLE, "ajustes")
    if not f.has_visual_bible:
        out.add(ItemKey.STYLE_NO_VISUAL_BIBLE, "textos", blocking=False)
    return out


def _texts(f: ChainFacts) -> _Outcome:
    out = _Outcome(started=bool(f.voice_blocks))
    out.stats.append(ChainStat(key=StatKey.VOICE_BLOCKS, value=len(f.voice_blocks)))
    if not f.voice_blocks:
        out.add(ItemKey.TEXTS_NO_VOICE_BLOCKS, "textos")
    for block in f.voice_blocks:
        # Only the text is needed; the author is advice (who narrates is someone else's field).
        link = f"textos#{block.code}"
        if _blank(block.text):
            out.add(ItemKey.TEXTS_VOICE_BLOCK_INCOMPLETE, link, code=block.code)
        elif _blank(block.author):
            key = ItemKey.TEXTS_VOICE_BLOCK_WITHOUT_AUTHOR
            out.add(key, link, blocking=False, code=block.code)
    return out


def _last_end(f: ChainFacts) -> Decimal | None:
    ends = [s.end_s for s in f.shots if s.end_s is not None]
    return max(ends) if ends else None


def _parts(f: ChainFacts) -> _Outcome:
    out = _Outcome(started=bool(f.parts))
    out.stats.append(ChainStat(key=StatKey.PARTS, value=len(f.parts)))
    if not f.parts:
        out.add(ItemKey.PARTS_NO_PARTS, PLAN)
        return out
    if f.kind == ProjectKind.PHOTO:
        return out
    for part in f.parts:
        if part.start_s is None:
            out.add(ItemKey.PARTS_PART_WITHOUT_START, PLAN, part=part.order)
    if f.target_duration_s is None:
        out.add(ItemKey.PARTS_NO_TARGET_DURATION, PLAN)
    else:
        end = _last_end(f)
        if end is not None and end > f.target_duration_s + DURATION_TOLERANCE_S:
            out.add(ItemKey.PARTS_OVER_TARGET, PLAN, end=int(end), target=int(f.target_duration_s))
    return out


def _shots(f: ChainFacts) -> _Outcome:
    out = _Outcome(started=bool(f.shots))
    out.stats.append(ChainStat(key=StatKey.SHOTS, value=len(f.shots)))
    if not f.shots:
        out.add(ItemKey.SHOTS_NO_SHOTS, PLAN)
        return out
    with_shots = {s.part_order for s in f.shots}
    for part in f.parts:
        if part.order not in with_shots:
            out.add(ItemKey.SHOTS_PART_WITHOUT_SHOTS, PLAN, part=part.order)
    for s in f.shots:
        if _blank(s.what):
            out.add(ItemKey.SHOTS_SHOT_WITHOUT_WHAT, _shot_link(s.code), code=s.code)
        if f.kind == ProjectKind.VIDEO and not _has_times(s):
            out.add(ItemKey.SHOTS_SHOT_WITHOUT_TIMES, _shot_link(s.code), code=s.code)
    return out


def _has_times(s: ShotFact) -> bool:
    return s.start_s is not None and s.end_s is not None and s.end_s > s.start_s


def _reality(f: ChainFacts) -> _Outcome:
    counts = {r: sum(1 for s in f.shots if s.reality == r) for r in RealityStatus}
    out = _Outcome(
        started=bool(f.locations) or any(s.reality != RealityStatus.TO_CHECK for s in f.shots)
    )
    out.stats += [
        ChainStat(key=StatKey.REALITY_SAFE, value=counts[RealityStatus.SAFE]),
        ChainStat(key=StatKey.REALITY_PERMIT, value=counts[RealityStatus.PERMIT]),
        ChainStat(key=StatKey.REALITY_TO_CHECK, value=counts[RealityStatus.TO_CHECK]),
        ChainStat(key=StatKey.REALITY_CHANGED, value=counts[RealityStatus.CHANGED]),
        ChainStat(
            key=StatKey.LOCATIONS_WITH_COORDS,
            value=sum(1 for loc in f.locations if loc.has_coords),
            total=sum(1 for loc in f.locations if loc.has_coords or not loc.interior),
        ),
    ]
    if not f.shots:
        out.add(ItemKey.REALITY_NO_SHOTS, PLAN)
        return out
    for s in f.shots:
        if s.reality == RealityStatus.TO_CHECK:
            out.add(ItemKey.REALITY_SHOT_TO_CHECK, _shot_link(s.code), code=s.code)
    # Advice, not a blocker: the spec's "ready" is "nothing left to check" (spec §6.2).
    for loc in f.locations:
        if not loc.has_coords and not loc.interior:
            out.add(
                ItemKey.REALITY_LOCATION_WITHOUT_COORDS, "sitios", blocking=False, name=loc.name
            )
    for permit in f.permits:
        if permit.not_requested:
            out.add(
                ItemKey.REALITY_PERMIT_NOT_REQUESTED,
                "permisos",
                blocking=False,
                entity=permit.entity,
            )
    return out


def _frames(f: ChainFacts) -> _Outcome:
    framed = sum(1 for s in f.shots if s.has_frame)
    out = _Outcome(started=framed > 0)
    out.stats.append(ChainStat(key=StatKey.FRAMES_ACTIVE, value=framed, total=len(f.shots)))
    if not f.shots:
        out.add(ItemKey.FRAMES_NO_SHOTS, PLAN)
        return out
    for s in f.shots:
        if not s.has_frame:
            out.add(ItemKey.FRAMES_SHOT_WITHOUT_FRAME, _shot_link(s.code), code=s.code)
    return out


def _sound(f: ChainFacts) -> _Outcome:
    with_take = sum(1 for b in f.voice_blocks if b.has_active_take)
    out = _Outcome(started=with_take > 0 or f.sound_cue_count > 0)
    out.stats += [
        ChainStat(key=StatKey.VOICE_BLOCKS_WITH_TAKE, value=with_take, total=len(f.voice_blocks)),
        ChainStat(key=StatKey.SOUND_CUES, value=f.sound_cue_count),
    ]
    if not f.voice_blocks:
        out.add(ItemKey.SOUND_NO_VOICE_BLOCKS, "textos")
    for b in f.voice_blocks:
        if not b.has_active_take:
            out.add(ItemKey.SOUND_VOICE_BLOCK_WITHOUT_TAKE, "sonido", code=b.code)
    if f.sound_cue_count == 0:
        out.add(ItemKey.SOUND_NO_CUES, "sonido")
    return out


def _export_rule(statuses: tuple[str, ...], none: ItemKey, pending: ItemKey, link: str) -> _Outcome:
    out = _Outcome(started=bool(statuses))
    if "done" in statuses:
        return out
    # A failed export is not "in progress": only pending or running ones are.
    running = any(st in ("pending", "running") for st in statuses)
    out.add(pending if running else none, link)
    return out


def _animatic(f: ChainFacts) -> _Outcome:
    return _export_rule(
        f.package_statuses,
        ItemKey.ANIMATIC_NO_PACKAGE,
        ItemKey.ANIMATIC_PACKAGE_PENDING,
        "exportar",
    )


def _guide(f: ChainFacts) -> _Outcome:
    return _export_rule(
        f.guide_statuses, ItemKey.GUIDE_NO_EXPORT, ItemKey.GUIDE_EXPORT_PENDING, "exportar"
    )


def _shoot(f: ChainFacts) -> _Outcome:
    shot = sum(1 for s in f.shots if s.shoot_status == ShootStatus.SHOT)
    discarded = sum(1 for s in f.shots if s.shoot_status == ShootStatus.DISCARDED)
    pending = len(f.shots) - shot - discarded
    out = _Outcome(started=shot + discarded > 0)
    out.stats += [
        ChainStat(key=StatKey.SHOOT_SHOT, value=shot, total=len(f.shots)),
        ChainStat(key=StatKey.SHOOT_DISCARDED, value=discarded),
        ChainStat(key=StatKey.SHOOT_PENDING, value=pending),
    ]
    if not f.shots:
        out.add(ItemKey.SHOOT_NO_SHOTS, PLAN)
        return out
    for s in f.shots:
        if s.shoot_status == ShootStatus.PENDING:
            out.add(ItemKey.SHOOT_SHOT_PENDING, f"{PLAN}?shoot=pending", code=s.code)
    return out


RULES = {
    Stage.VISION: _vision,
    Stage.STYLE: _style,
    Stage.TEXTS: _texts,
    Stage.PARTS: _parts,
    Stage.SHOTS: _shots,
    Stage.REALITY: _reality,
    Stage.FRAMES: _frames,
    Stage.SOUND: _sound,
    Stage.ANIMATIC: _animatic,
    Stage.GUIDE: _guide,
    Stage.SHOOT: _shoot,
}
VIDEO_ONLY: Final = frozenset({Stage.SOUND, Stage.ANIMATIC})
# Texts are voice blocks: optional for photo (spec §6.2), so the stage is left out there too.
SKIPPED_FOR_PHOTO: Final = VIDEO_ONLY | {Stage.TEXTS}
PROMPT_CODES: Final = 6


def applicable_stages(kind: ProjectKind) -> list[Stage]:
    skipped = SKIPPED_FOR_PHOTO if kind == ProjectKind.PHOTO else frozenset()
    return [s for s in Stage if s not in skipped]


def _prompt(stage: Stage, facts: ChainFacts, blocking: list[ChainItem]) -> ChainPrompt:
    codes = [str(i.params["code"]) for i in blocking if "code" in i.params]
    shown = ", ".join(codes[:PROMPT_CODES]) + ("…" if len(codes) > PROMPT_CODES else "")
    return ChainPrompt(
        key=f"prompt_{stage.value}",
        params={"title": facts.title, "n": len(blocking), "codes": shown},
    )


def compute_chain(facts: ChainFacts) -> Chain:
    """Pure: status, missing items, counters and the suggested prompt for every applicable stage."""
    stages: list[StageState] = []
    for stage in applicable_stages(facts.kind):
        out = RULES[stage](facts)
        blocking = [i for i in out.items if i.blocking]
        if not blocking:
            status = StageStatus.DONE
        elif out.started:
            status = StageStatus.IN_PROGRESS
        else:
            status = StageStatus.NOT_STARTED
        stages.append(
            StageState(
                stage=stage,
                number=list(Stage).index(stage) + 1,
                status=status,
                missing_count=len(blocking),
                items=out.items,
                stats=out.stats,
                prompt=_prompt(stage, facts, blocking),
            )
        )
    current = next((s.stage for s in stages if s.status != StageStatus.DONE), None)
    return Chain(
        kind=facts.kind,
        stages=stages,
        current=current,
        done_count=sum(1 for s in stages if s.status == StageStatus.DONE),
        total=len(stages),
    )


# ── Loading the facts ───────────────────────────────────────────────────────


async def load_facts(session: AsyncSession, actor: Actor, ref: str) -> ChainFacts:
    """Reads the project rows (at least viewer, inside the actor's workspace) into facts."""
    project = await get_project(session, actor, ref)
    pid = project.id

    async def rows(stmt):
        return (await session.execute(stmt)).all()

    parts = await rows(select(Part.id, Part.order, Part.start_s).where(Part.project_id == pid))
    order_of = {p.id: p.order for p in parts}
    shot_rows = (await session.execute(select(Shot).where(Shot.project_id == pid))).scalars().all()
    framed = {
        r[0]
        for r in await rows(
            select(Frame.shot_id)
            .join(Shot, Shot.id == Frame.shot_id)
            .where(Shot.project_id == pid, Frame.active.is_(True))
        )
    }
    shots = sorted(
        (
            ShotFact(
                code=shot_code(order_of[s.part_id], s.order),
                part_order=order_of[s.part_id],
                what=s.what,
                start_s=s.start_s,
                end_s=s.end_s,
                reality=s.reality_status,
                shoot_status=s.shoot_status,
                has_frame=s.id in framed,
            )
            for s in shot_rows
        ),
        key=lambda s: (s.part_order, int(s.code.split(".")[1])),
    )
    # a block has its voice when what plays for it is complete (spec §3.6): every cue chosen, or
    # an active whole-block take
    cue_facts_of: dict[uuid.UUID, list[voice_cues.CueP]] = {}
    for c in (
        await session.execute(
            select(VoiceCue)
            .join(VoiceBlock, VoiceBlock.id == VoiceCue.block_id)
            .where(VoiceBlock.project_id == pid)
        )
    ).scalars():
        cue_facts_of.setdefault(c.block_id, []).append(audio_svc.cue_facts(c))
    active_takes: dict[uuid.UUID, list[VoiceTake]] = {}
    for t in (
        await session.execute(
            select(VoiceTake)
            .join(VoiceBlock, VoiceBlock.id == VoiceTake.block_id)
            .where(
                VoiceBlock.project_id == pid,
                VoiceTake.active.is_(True),
                VoiceTake.punch_of_take_id.is_(None),
            )
        )
    ).scalars():
        active_takes.setdefault(t.block_id, []).append(t)
    taken = set()
    for block_id in {*cue_facts_of, *active_takes}:
        ats = active_takes.get(block_id, [])
        chosen = {t.cue_id: audio_svc.take_facts(t) for t in ats if t.cue_id is not None}
        whole = next((audio_svc.take_facts(t) for t in ats if t.cue_id is None), None)
        if voice_cues.resolve_block(cue_facts_of.get(block_id, []), chosen, whole).kind in (
            "cues",
            "block",
        ):
            taken.add(block_id)
    blocks = (
        (
            await session.execute(
                select(VoiceBlock)
                .where(VoiceBlock.project_id == pid, VoiceBlock.alternative_of_id.is_(None))
                .order_by(VoiceBlock.order)
            )
        )
        .scalars()
        .all()
    )
    locations = (
        (
            await session.execute(
                select(Location).where(Location.project_id == pid).order_by(Location.name)
            )
        )
        .scalars()
        .all()
    )
    permits = (
        (
            await session.execute(
                select(Permit).where(Permit.project_id == pid).order_by(Permit.entity)
            )
        )
        .scalars()
        .all()
    )
    kinds = {r[0] for r in await rows(select(Document.kind).where(Document.project_id == pid))}
    cues = len(await rows(select(SoundCue.id).where(SoundCue.project_id == pid)))
    exports = await rows(select(Export.kind, Export.status).where(Export.project_id == pid))
    return ChainFacts(
        title=project.title,
        kind=ProjectKind(project.kind),
        angle=project.angle,
        contrasts=tuple(str(c) for c in (project.contrasts or [])),
        frame_style=frame_styles.style_text(project.frame_style_preset, project.frame_style),
        target_duration_s=project.target_duration_s,
        has_vision_doc=DocumentKind.VISION in kinds,
        has_visual_bible=DocumentKind.VISUAL_BIBLE in kinds,
        parts=tuple(
            PartFact(order=p.order, start_s=p.start_s) for p in sorted(parts, key=lambda p: p.order)
        ),
        shots=tuple(shots),
        voice_blocks=tuple(
            VoiceBlockFact(
                code=voice_code(b.order),
                text=b.text,
                author=b.author,
                has_active_take=b.id in taken,
            )
            for b in blocks
        ),
        locations=tuple(
            LocationFact(
                name=loc.name,
                has_coords=loc.lat is not None and loc.lon is not None,
                interior=loc.setting == "interior",
            )
            for loc in locations
        ),
        permits=tuple(
            PermitFact(entity=p.entity, not_requested=p.status == "not_requested") for p in permits
        ),
        sound_cue_count=cues,
        package_statuses=tuple(st for k, st in exports if k == ExportKind.RESOLVE_PACKAGE),
        guide_statuses=tuple(st for k, st in exports if k == ExportKind.GUIDE_HTML),
    )


async def get_chain(session: AsyncSession, actor: Actor, ref: str) -> Chain:
    return compute_chain(await load_facts(session, actor, ref))


__all__ = [
    "Chain",
    "ChainFacts",
    "ChainItem",
    "ItemKey",
    "StageState",
    "StageStatus",
    "applicable_stages",
    "compute_chain",
    "get_chain",
    "load_facts",
]
