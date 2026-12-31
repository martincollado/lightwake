# SPDX-License-Identifier: AGPL-3.0-or-later
"""The voice studio (docs/estudio-de-voz.md, ADR-029): cues (the takes of Spanish dubbing) cut from
a voice block, the attempts recorded for each, the director's notes and the view of all of it.

A block (V7) is cut into cues (V7.2); a cue gathers attempts (`VoiceTake`, "toma"). Whole-block
takes (`cue_id` NULL) keep existing. What plays for a block and where it lands is decided by the
pure `lightwake_domain.voice_cues`; this module reads and writes rows around it. All writes need
the editor role, are video-only and leave a `studio.*` audit entry (the direction's history).
"""

from datetime import datetime
from decimal import Decimal
from typing import Any
import uuid

from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy import delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live, voice_cues
from lightwake_domain.audio import _q
from lightwake_domain.auth import Actor
from lightwake_domain.enums import (
    AssetKind,
    CueMarkKind,
    DocumentKind,
    Role,
    VoicePlacement,
    VoiceTakeSource,
)
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.models import (
    Asset,
    AuditEntry,
    AuthUser,
    Document,
    Frame,
    Member,
    Part,
    Project,
    Shot,
    VoiceBlock,
    VoiceCue,
    VoiceTake,
)
from lightwake_domain.services import jobs, narrators
from lightwake_domain.services.audio import (
    MEASURE_VOICE_JOB,
    _file_durations,
    _ms,
    _require_video,
    cue_facts,
    next_take_number,
    take_facts,
)
from lightwake_domain.services.audio import timeline as audio_timeline
from lightwake_domain.services.common import audit, get_project, get_voice_block, shot_code
from lightwake_domain.services.concurrency import require_fresh
from lightwake_domain.services.media import require_audio_asset

VISION_TITLE = "Voice direction"
MEASURE_JOB = MEASURE_VOICE_JOB
MARK_SPLIT = "recorded_before_split"
MARK_MERGE = "recorded_before_merge"


class _In(BaseModel):
    model_config = ConfigDict(extra="forbid")


class CueMarkIn(_In):
    pos: int = Field(ge=0)  # char offset into the block text
    kind: CueMarkKind


class CuePatchIn(_In):
    """Patch of a cue: only the fields sent change (`model_fields_set`). TCs are ABSOLUTE project
    seconds; null resets one to its estimate."""

    tc_in_s: Decimal | None = None
    tc_out_s: Decimal | None = None
    speaker: str | None = Field(default=None, max_length=200)
    narrator_id: uuid.UUID | None = Field(
        default=None,
        description="This take's own narrator (overrides the block's); null falls back to it.",
    )
    direction: str | None = None
    marks: list[CueMarkIn] | None = None
    expected_updated_at: datetime | None = Field(
        default=None, description="Optimistic concurrency: the `updated_at` you read."
    )


class RecordedTakeIn(_In):
    asset_id: uuid.UUID
    voice: str = Field(min_length=1, max_length=200)
    duration_s: Decimal = Field(gt=0)  # the voice; the worker refines it with the measured window
    slot_offset_s: Decimal | None = None
    capture: dict[str, Any] | None = None
    punch_of_take_id: uuid.UUID | None = None
    punch_in_s: Decimal | None = None
    punch_out_s: Decimal | None = None
    source: VoiceTakeSource = VoiceTakeSource.RECORDED


class TakePatchIn(_In):
    note: str | None = None
    director_note: str | None = None
    placement: VoicePlacement | None = None


# ── Rows ──────────────────────────────────────────────────────────────────────────────────────


async def cues_of(session: AsyncSession, block: VoiceBlock) -> list[VoiceCue]:
    """The cues of a block in order. A block that has none (rows made outside the services) gets
    its whole-text cue now."""
    rows = list(
        (
            await session.execute(
                select(VoiceCue).where(VoiceCue.block_id == block.id).order_by(VoiceCue.order)
            )
        ).scalars()
    )
    if not rows:
        cue = VoiceCue(
            workspace_id=block.workspace_id,
            block_id=block.id,
            order=1,
            text_start=0,
            text_end=len(block.text),
        )
        session.add(cue)
        await session.flush()
        rows = [cue]
    return rows


async def sync_whole_text_cue(session: AsyncSession, block: VoiceBlock) -> None:
    """A block with a single cue keeps it covering the whole text when the text is edited. With
    several cues the cuts are left alone: the view warns that the text changed."""
    rows = await cues_of(session, block)
    if len(rows) == 1 and rows[0].text_start == 0 and rows[0].text_end != len(block.text):
        rows[0].text_end = len(block.text)
        await session.flush()


async def _cue(session: AsyncSession, project: Project, code: str) -> tuple[VoiceBlock, VoiceCue]:
    try:
        block_order, cue_order = voice_cues.parse_cue_code(code)
    except ValueError as exc:
        raise ValidationError("invalid cue code", code=code) from exc
    block = await get_voice_block(session, project, f"V{block_order}")
    cue = next((c for c in await cues_of(session, block) if c.order == cue_order), None)
    if cue is None:
        raise NotFoundError("cue not found", code=code)
    return block, cue


async def _hole(session: AsyncSession, block: VoiceBlock) -> tuple[Decimal, Decimal] | None:
    spans = [
        (s, e)
        for s, e in (
            await session.execute(
                select(Shot.start_s, Shot.end_s).where(Shot.voice_block_id == block.id)
            )
        ).all()
        if s is not None and e is not None
    ]
    return voice_cues.hole(spans) if spans else None


async def _take_in(
    session: AsyncSession, project: Project, take_id: uuid.UUID
) -> tuple[VoiceTake, VoiceBlock]:
    take = await session.get(VoiceTake, take_id)
    block = await session.get(VoiceBlock, take.block_id) if take else None
    if take is None or block is None or block.project_id != project.id:
        raise NotFoundError("take not found", take=str(take_id))
    return take, block


def _stale(take: VoiceTake, mark: str) -> None:
    take.capture = {**(take.capture or {}), "studio_mark": mark}


# ── Cutting ───────────────────────────────────────────────────────────────────────────────────


async def split_cue(
    session: AsyncSession, actor: Actor, ref: str, block_code: str, position: int
) -> None:
    """Cuts the cue that contains `position` (a char offset into the block text, between words)
    in two. Its takes follow spec §3.6: they become whole-block takes when the cue covered the
    whole block; otherwise they stay in the first piece, lose their choice and are marked."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    block = await get_voice_block(session, project, block_code)
    rows = await cues_of(session, block)
    if not voice_cues.is_word_boundary(block.text, position):
        raise ValidationError("a cut must fall between two words", position=position)
    cue = next((c for c in rows if c.text_start < position < c.text_end), None)
    if cue is None:
        raise ValidationError("the position must fall inside a cue", position=position)

    whole = cue.text_start == 0 and cue.text_end == len(block.text)
    for later in (c for c in rows if c.order > cue.order):
        later.order += 1  # the (block, order) key is deferred: it is checked on commit
    marks = list(cue.marks or [])
    first_end, tc_out, old_marks = cue.text_end, cue.tc_out_s, marks
    new = VoiceCue(
        workspace_id=actor.workspace_id,
        block_id=block.id,
        order=cue.order + 1,
        text_start=position,
        text_end=first_end,
        tc_in_s=None,
        tc_out_s=tc_out,
        speaker=cue.speaker,
        narrator_id=cue.narrator_id,
        marks=[m for m in old_marks if m["pos"] >= position] or None,
    )
    cue.text_end = position
    cue.tc_out_s = None
    cue.marks = [m for m in old_marks if m["pos"] < position] or None
    session.add(new)
    await session.flush()

    takes = list(
        (await session.execute(select(VoiceTake).where(VoiceTake.cue_id == cue.id))).scalars()
    )
    if whole:
        number = await next_take_number(session, block.id, None)
        has_active = (
            await session.execute(
                select(VoiceTake.id).where(
                    VoiceTake.block_id == block.id,
                    VoiceTake.cue_id.is_(None),
                    VoiceTake.active.is_(True),
                )
            )
        ).first() is not None
        for t in sorted(takes, key=lambda t: (t.take_number or 0, t.created_at)):
            t.cue_id = None
            if t.punch_of_take_id is None:
                t.take_number = number
                number += 1
                if t.active and has_active:
                    t.active = False
                elif t.active:
                    has_active = True
    else:
        for t in takes:
            t.active = False
            _stale(t, MARK_SPLIT)
    await session.flush()
    audit(
        session,
        actor,
        "studio.cue_split",
        f"{project.slug}/{block_code}",
        position=position,
        takes=len(takes),
    )
    await live.emit(session, project.id, live.VOICE, None, actor)


async def merge_cue_with_next(session: AsyncSession, actor: Actor, ref: str, cue_code: str) -> None:
    """Joins a cue with the one after it. The takes of both pass to the joined cue, marked
    «recorded before joining» and with no choice, because each says only part of the text."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    block, cue = await _cue(session, project, cue_code)
    rows = await cues_of(session, block)
    nxt = next((c for c in rows if c.order == cue.order + 1), None)
    if nxt is None:
        raise ValidationError("there is no next cue to join", cue=cue_code)

    mine = list(
        (await session.execute(select(VoiceTake).where(VoiceTake.cue_id == cue.id))).scalars()
    )
    theirs = list(
        (await session.execute(select(VoiceTake).where(VoiceTake.cue_id == nxt.id))).scalars()
    )
    number = max((t.take_number or 0 for t in mine), default=0) + 1
    for t in sorted(theirs, key=lambda t: (t.take_number or 0, t.created_at)):
        t.cue_id = cue.id
        if t.punch_of_take_id is None:
            t.take_number = number
            number += 1
    for t in [*mine, *theirs]:
        t.active = False
        _stale(t, MARK_MERGE)
    await session.flush()

    cue.text_end = nxt.text_end
    cue.tc_out_s = nxt.tc_out_s
    if cue.speaker is None and cue.narrator_id is None:
        cue.speaker, cue.narrator_id = nxt.speaker, nxt.narrator_id
    if nxt.direction and nxt.direction != cue.direction:
        cue.direction = f"{cue.direction}\n{nxt.direction}" if cue.direction else nxt.direction
    cue.retake_request = cue.retake_request or nxt.retake_request
    cue.marks = [*(cue.marks or []), *(nxt.marks or [])] or None
    await session.delete(nxt)
    await session.flush()
    for later in (c for c in rows if c.order > nxt.order):
        later.order -= 1
    await session.flush()
    audit(
        session,
        actor,
        "studio.cue_merged",
        f"{project.slug}/{cue_code}",
        takes=len(mine) + len(theirs),
    )
    await live.emit(session, project.id, live.VOICE, None, actor)


async def update_cue(
    session: AsyncSession, actor: Actor, ref: str, cue_code: str, patch: CuePatchIn
) -> None:
    """Fixes (or resets) the TCs, the speaker, the direction and the marks of a cue."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    block, cue = await _cue(session, project, cue_code)
    await require_fresh(session, cue, patch.expected_updated_at)
    sent = patch.model_fields_set
    changes: dict[str, object] = {}
    hole = await _hole(session, block)
    for field in ("tc_in_s", "tc_out_s"):
        if field not in sent:
            continue
        value = getattr(patch, field)
        if value is None:
            setattr(cue, field, None)
        else:
            if hole is None:
                raise ValidationError("the block has no timed shots to measure a TC from")
            setattr(cue, field, _ms(value - hole[0]))
        changes[field] = value
    if cue.tc_in_s is not None and cue.tc_out_s is not None and cue.tc_out_s <= cue.tc_in_s:
        raise ValidationError("the out TC must be after the in TC", cue=cue_code)
    if "speaker" in sent:
        cue.speaker = (patch.speaker or "").strip() or None
        changes["speaker"] = cue.speaker
        if "narrator_id" not in sent:
            await narrators.unlink_if_renamed(session, cue)
    if "narrator_id" in sent:
        await narrators.link_cue(session, actor, cue, patch.narrator_id)
        changes["narrator_id"] = str(cue.narrator_id) if cue.narrator_id else None
        changes["speaker"] = cue.speaker
    if "direction" in sent:
        cue.direction = (patch.direction or "").strip() or None
        changes["direction"] = cue.direction
    if "marks" in sent:
        marks = sorted(patch.marks or [], key=lambda m: m.pos)
        for m in marks:
            if not cue.text_start <= m.pos <= cue.text_end:
                raise ValidationError("a mark must fall inside its cue", cue=cue_code, pos=m.pos)
        cue.marks = [{"pos": m.pos, "kind": m.kind.value} for m in marks] or None
        changes["marks"] = len(marks)
    await session.flush()
    audit(session, actor, "studio.cue_updated", f"{project.slug}/{cue_code}", **changes)
    await live.emit(session, project.id, live.VOICE, None, actor)


# ── Takes and direction ─────────────────────────────────────────────────────────────────────


async def request_retake(
    session: AsyncSession, actor: Actor, ref: str, cue_code: str, take_id: uuid.UUID, text: str
) -> None:
    """The director asks for another take: the note goes on the take just heard and the request on
    the cue; the next recorded take copies it into `direction_given` and clears it."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    _, cue = await _cue(session, project, cue_code)
    take = await session.get(VoiceTake, take_id)
    if take is None or take.cue_id != cue.id or take.punch_of_take_id is not None:
        raise NotFoundError("take not found in that cue", take=str(take_id), cue=cue_code)
    text = text.strip()
    if not text:
        raise ValidationError("say what the next take should change")
    take.director_note = text
    cue.retake_request = text
    await session.flush()
    audit(
        session,
        actor,
        "studio.retake_requested",
        f"{project.slug}/{cue_code}",
        take=take.take_number,
        text=text,
    )
    await live.emit(session, project.id, live.VOICE, None, actor)


async def _is_fallback_voice(
    session: AsyncSession, actor: Actor, block: VoiceBlock, voice: str
) -> bool:
    """True when the booth named a take for lack of a speaker: it sends the block's author, else
    the recordist. Neither says who the narrator that applies is (ADR-058)."""
    if voice == block.author:
        return True
    member = (
        await session.execute(
            select(Member).where(
                Member.workspace_id == actor.workspace_id, Member.user_id == actor.user_id
            )
        )
    ).scalar_one_or_none()
    return member is not None and voice in (member.name, member.email)


async def add_recorded_take(
    session: AsyncSession, actor: Actor, ref: str, cue_code: str, item: RecordedTakeIn
) -> VoiceTake:
    """Adds the attempt just recorded for a cue. Idempotent per (cue, asset). The first take of a
    cue becomes its chosen one; the pending request becomes `direction_given`; the worker is asked
    (same transaction) to measure the voice window and levels."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    block, cue = await _cue(session, project, cue_code)
    await require_audio_asset(session, project, item.asset_id, {AssetKind.VOICE})
    punch = (item.punch_of_take_id, item.punch_in_s, item.punch_out_s)
    if any(v is not None for v in punch) and not all(v is not None for v in punch):
        raise ValidationError("a punch-in needs the take, the in and the out points")
    parent = None
    if item.punch_of_take_id is not None:
        parent = await session.get(VoiceTake, item.punch_of_take_id)
        if parent is None or parent.cue_id != cue.id or parent.punch_of_take_id is not None:
            raise NotFoundError("the take to punch into is not in that cue")
        await _check_punch_range(session, parent, item)
    voice = item.voice  # settled before the row exists: these reads would flush it half built
    if parent is None and item.source == VoiceTakeSource.RECORDED and not cue.speaker:
        narrator = await narrators.narrator_for(session, project, block, cue)
        if narrator and await _is_fallback_voice(session, actor, block, item.voice):
            voice = narrator.name
    take = (
        (
            await session.execute(
                select(VoiceTake).where(
                    VoiceTake.cue_id == cue.id, VoiceTake.asset_id == item.asset_id
                )
            )
        )
        .scalars()
        .first()
    )
    created = take is None
    if take is None:
        any_take = (
            await session.execute(
                select(VoiceTake.id).where(
                    VoiceTake.cue_id == cue.id, VoiceTake.punch_of_take_id.is_(None)
                )
            )
        ).first()
        take = VoiceTake(
            workspace_id=actor.workspace_id,
            block_id=block.id,
            cue_id=cue.id,
            asset_id=item.asset_id,
            active=parent is None and any_take is None,
            take_number=None if parent else await next_take_number(session, block.id, cue.id),
            # a punch-in fixes a piece of a take: it does not answer the director's request
            direction_given=None if parent else cue.retake_request,
        )
        session.add(take)
        if parent is None:
            cue.retake_request = None
    take.voice = voice
    take.duration_s = _ms(item.duration_s)
    take.source = item.source.value
    take.placement = VoicePlacement.MEASURED.value
    take.slot_offset_s = _ms(item.slot_offset_s) if item.slot_offset_s is not None else None
    take.capture = item.capture
    if parent is not None and item.punch_in_s is not None and item.punch_out_s is not None:
        capture = dict(item.capture or {})
        if (
            capture.get("parent_offset_s") is None
            and item.slot_offset_s is not None
            and parent.slot_offset_s is not None
            and parent.placement == VoicePlacement.MEASURED.value
        ):  # recorded against the mother at her measured place
            capture["parent_offset_s"] = float(_ms(item.slot_offset_s - parent.slot_offset_s))
        take.capture = capture
        punch_in, punch_out = item.punch_in_s, item.punch_out_s
        take.punch_of_take_id = parent.id
        take.punch_in_s = _ms(punch_in)
        take.punch_out_s = _ms(punch_out)
    await session.flush()
    if created:
        await jobs.enqueue(session, actor, MEASURE_JOB, {"take_id": str(take.id)})
    audit(
        session,
        actor,
        "studio.take_added",
        f"{project.slug}/{cue_code}",
        take=take.take_number,
        source=take.source,
        active=take.active,
    )
    await live.emit(session, project.id, live.VOICE, [take.id], actor)
    return take


async def _check_punch_range(
    session: AsyncSession, parent: VoiceTake, item: RecordedTakeIn
) -> None:
    """A punch-in replaces a range of its mother's file: inside the file, not over another one."""
    p_in, p_out = item.punch_in_s, item.punch_out_s
    if p_in is None or p_out is None:
        return
    if p_in < 0 or p_out <= p_in:
        raise ValidationError("the punch-in range must start at or after 0 and end after it starts")
    asset = await session.get(Asset, parent.asset_id) if parent.asset_id else None
    if asset is not None and asset.duration_s is not None and p_out > asset.duration_s:
        raise ValidationError("the punch-in range ends after the take's file")
    siblings = (
        (
            await session.execute(
                select(VoiceTake).where(
                    VoiceTake.punch_of_take_id == parent.id, VoiceTake.asset_id != item.asset_id
                )
            )
        )
        .scalars()
        .all()
    )
    for k in siblings:
        if (
            k.punch_in_s is not None
            and k.punch_out_s is not None
            and p_in < k.punch_out_s
            and k.punch_in_s < p_out
        ):
            raise ValidationError("the punch-in range overlaps another punch-in of that take")


async def choose_take(
    session: AsyncSession, actor: Actor, ref: str, cue_code: str, take_id: uuid.UUID
) -> None:
    """The take that counts for a cue. A punch-in child can never be the chosen one."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    block, cue = await _cue(session, project, cue_code)
    take = await session.get(VoiceTake, take_id)
    if take is None or take.cue_id != cue.id or take.punch_of_take_id is not None:
        raise NotFoundError("take not found in that cue", take=str(take_id), cue=cue_code)
    await session.refresh(block, with_for_update=True)  # serialised with deletes and links
    await session.execute(
        update(VoiceTake)
        .where(VoiceTake.cue_id == cue.id, VoiceTake.active.is_(True))
        .values(active=False)
    )
    take.active = True
    await session.flush()
    audit(session, actor, "studio.take_chosen", f"{project.slug}/{cue_code}", take=take.take_number)
    await live.emit(session, project.id, live.VOICE, None, actor)


async def update_take(
    session: AsyncSession, actor: Actor, ref: str, take_id: uuid.UUID, patch: TakePatchIn
) -> None:
    """The recorder's note, the director's note and the placement («recolocar con la regla» is
    `placement = rule`; `measured` goes back to where it was said). Nothing is moved by itself."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    take, block = await _take_in(session, project, take_id)
    sent = patch.model_fields_set
    changes: dict[str, object] = {}
    for field in ("note", "director_note"):
        if field in sent:
            value = (getattr(patch, field) or "").strip() or None
            setattr(take, field, value)
            changes[field] = value
    if "placement" in sent:
        if patch.placement is None:
            raise ValidationError("a null placement is not allowed")
        take.placement = patch.placement.value
        changes["placement"] = take.placement
    await session.flush()
    audit(
        session,
        actor,
        "studio.take_updated",
        f"{project.slug}/V{block.order}",
        take=take.take_number,
        **changes,
    )
    await live.emit(session, project.id, live.VOICE, None, actor)


MAX_DELETE_TAKES = 500


async def delete_voice_takes(
    session: AsyncSession, actor: Actor, ref: str, take_ids: list[uuid.UUID]
) -> dict[str, Any]:
    """Deletes takes (any source), in a batch. Idempotent: an id that is not there (or not of this
    project) comes back in `missing`, never an error.

    - The punch-in children of a deleted take go with it (database cascade).
    - Deleting the chosen (active) take of a cue, or of a block for whole-block takes, makes the
      most recent remaining top-level take of that cue or block the active one; with none left the
      cue is «not recorded» again (the state is derived, nothing to store).
    - Only rows go: the asset and its stored bytes stay, and so does any `Generation` (the spend
      record), which is just no longer linked from a take.
    """
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    ids = list(dict.fromkeys(take_ids))
    if not ids:
        raise ValidationError("nothing to delete")
    if len(ids) > MAX_DELETE_TAKES:
        raise ValidationError("too many takes", max=MAX_DELETE_TAKES)
    rows = (
        await session.execute(
            select(VoiceTake, VoiceBlock)
            .join(VoiceBlock, VoiceBlock.id == VoiceTake.block_id)
            .where(VoiceTake.id.in_(ids), VoiceBlock.project_id == project.id)
        )
    ).all()
    found = {t.id: (t, b) for t, b in rows}
    result: dict[str, Any] = {
        "deleted": [],
        "missing": [str(i) for i in ids if i not in found],
        "promoted": [],
        "cascade": {},
    }
    if not found:
        return result
    doomed = set(found)
    # one writer at a time per block (choosing a take, linking a generation, this): the active
    # flags read below are the committed ones
    await session.execute(
        select(VoiceBlock.id)
        .where(VoiceBlock.id.in_({b.id for _, b in found.values()}))
        .order_by(VoiceBlock.id)
        .with_for_update()
    )
    now_active = set(
        (
            await session.execute(
                select(VoiceTake.id).where(VoiceTake.id.in_(doomed), VoiceTake.active.is_(True))
            )
        ).scalars()
    )
    kids = set(
        (
            await session.execute(
                select(VoiceTake.id).where(
                    VoiceTake.punch_of_take_id.in_(doomed), VoiceTake.id.notin_(doomed)
                )
            )
        ).scalars()
    )
    # the (block, cue) places that lose their chosen take
    lost = {(t.block_id, t.cue_id): b for t, b in found.values() if t.id in now_active}
    await session.execute(delete(VoiceTake).where(VoiceTake.id.in_(doomed | kids)))
    await session.flush()
    for (block_id, cue_id), block in lost.items():
        stmt = select(VoiceTake).where(
            VoiceTake.block_id == block_id,
            VoiceTake.cue_id == cue_id if cue_id else VoiceTake.cue_id.is_(None),
            VoiceTake.punch_of_take_id.is_(None),
        )
        if (await session.execute(stmt.where(VoiceTake.active.is_(True)).limit(1))).first():
            continue  # a choice landed meanwhile: it stays
        heir = (
            (
                await session.execute(
                    stmt.order_by(VoiceTake.created_at.desc(), VoiceTake.take_number.desc()).limit(
                        1
                    )
                )
            )
            .scalars()
            .first()
        )
        if heir is None:
            continue
        heir.active = True
        await session.flush()
        result["promoted"].append(
            {
                "block": f"V{block.order}",
                "cue_id": str(cue_id) if cue_id else None,
                "take_id": str(heir.id),
            }
        )
    if kids:
        result["cascade"] = {"punch_ins": len(kids)}
    result["deleted"] = [str(i) for i in ids if i in found]
    audit(
        session,
        actor,
        "studio.takes_deleted",
        f"{project.slug}/takes",
        count=len(found),
        punch_ins=len(kids),
    )
    await live.emit(session, project.id, live.VOICE, None, actor)
    return result


async def keep_here(session: AsyncSession, actor: Actor, ref: str, take_id: uuid.UUID) -> None:
    """«Mantenerla aquí»: the block's current hole becomes the one the take was recorded for, which
    clears its «para revisar» mark."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    take, block = await _take_in(session, project, take_id)
    hole = await _hole(session, block)
    if hole is None:
        raise ValidationError("the block has no timed shots", block=f"V{block.order}")
    take.capture = {**(take.capture or {}), "hole_duration_s": float(hole[1] - hole[0])}
    await session.flush()
    audit(
        session,
        actor,
        "studio.take_kept_here",
        f"{project.slug}/V{block.order}",
        take=take.take_number,
        hole_s=float(hole[1] - hole[0]),
    )
    await live.emit(session, project.id, live.VOICE, None, actor)


async def set_vision(session: AsyncSession, actor: Actor, ref: str, body_md: str) -> None:
    """The director's vision: one `voice_direction` document per project."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    _require_video(project)
    doc = (
        await session.execute(
            select(Document).where(
                Document.project_id == project.id, Document.kind == DocumentKind.VOICE_DIRECTION
            )
        )
    ).scalar_one_or_none()
    if doc is None:
        doc = Document(
            workspace_id=actor.workspace_id,
            project_id=project.id,
            kind=DocumentKind.VOICE_DIRECTION,
            title=VISION_TITLE,
        )
        session.add(doc)
    doc.body_md = body_md
    await session.flush()
    audit(session, actor, "studio.vision_set", f"{project.slug}/vision", chars=len(body_md))
    await live.emit(session, project.id, live.DOCUMENTS, None, actor)


async def history(
    session: AsyncSession, actor: Actor, ref: str, limit: int = 20
) -> list[dict[str, Any]]:
    """The direction's history: the `studio.*` audit entries of this project, newest first."""
    project = await get_project(session, actor, ref)
    entries = list(
        (
            await session.execute(
                select(AuditEntry)
                .where(
                    AuditEntry.workspace_id == actor.workspace_id,
                    AuditEntry.action.like("studio.%"),
                    AuditEntry.target.like(f"{project.slug}/%"),
                )
                .order_by(AuditEntry.at.desc())
                .limit(max(1, min(limit, 200)))
            )
        ).scalars()
    )
    user_ids = {e.actor.split(":", 1)[1] for e in entries if ":" in e.actor}
    emails: dict[str, str] = {}
    if user_ids:
        emails = {
            u.id: u.email
            for u in (
                await session.execute(select(AuthUser).where(AuthUser.id.in_(user_ids)))
            ).scalars()
        }
    out = []
    for e in entries:
        uid = e.actor.split(":", 1)[1] if ":" in e.actor else None
        out.append(
            {
                "at": e.at.isoformat() if isinstance(e.at, datetime) else None,
                "actor": e.actor,
                "actor_email": emails.get(uid) if uid else None,
                "action": e.action,
                "target": e.target,
                "detail": e.detail,
            }
        )
    return out


# ── The view ──────────────────────────────────────────────────────────────────────────────────


def _play_view(t: voice_cues.TakeP, placed: voice_cues.Placed) -> dict[str, Any]:
    w = voice_cues.voice_source_window(placed, t)
    return {
        "src_in_s": _q(w.src_in_s),
        "length_s": _q(w.length_s),
        "start_s": _q(placed.file_start_s + w.src_in_s),
        "fade_in_s": _q(w.fade_in_s),
        "fade_out_s": _q(w.fade_out_s),
    }


def _take_view(
    t: voice_cues.TakeP,
    row: VoiceTake,
    placed: voice_cues.Placed | None,
    review: bool,
    children: list[dict[str, Any]],
) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "number": t.number,
        "source": t.source,
        "placement": t.placement,
        "voice": t.voice,
        "asset_id": str(t.asset_id) if t.asset_id else None,
        "duration_s": _q(t.duration_s),
        "slot_offset_s": _q(t.slot_offset_s) if t.slot_offset_s is not None else None,
        "speech_start_s": _q(t.speech_start_s) if t.speech_start_s is not None else None,
        "speech_end_s": _q(t.speech_end_s) if t.speech_end_s is not None else None,
        "file_start_s": _q(placed.file_start_s) if placed else None,
        "placed": {"start_s": _q(placed.start_s), "end_s": _q(placed.end_s)} if placed else None,
        # what of the file plays (voice window + handle): the web plays the same piece the mix does
        "play": _play_view(t, placed) if placed else None,
        "generation_id": str(row.generation_id) if row.generation_id else None,
        "active": t.active,
        "needs_review": review,
        "lossy": t.lossy,
        "latency_estimated": t.latency_estimated,
        "capture": row.capture,
        "measurements": row.measurements,
        "note": row.note,
        "director_note": row.director_note,
        "direction_given": row.direction_given,
        "created_at": row.created_at.isoformat() if row.created_at else None,
        "punch_in_s": _q(t.punch_in_s) if t.punch_in_s is not None else None,
        "punch_out_s": _q(t.punch_out_s) if t.punch_out_s is not None else None,
        "stale": (row.capture or {}).get("studio_mark"),
        "children": children,
    }


def _attach_narrators(
    blocks: list[dict[str, Any]], known: dict[str, dict[str, Any] | None], default_id: str | None
) -> None:
    """Each block and cue shows its own narrator (`narrator`, or null), the one that applies to it
    (`voice_narrator`, the one its takes are recorded with) and where that one comes from
    (`narrator_source`: cue, block, project or null)."""
    for b in blocks:
        b["narrator"] = known.get(b["narrator_id"] or "")
        nid, b["narrator_source"] = narrators.resolve(None, b["narrator_id"], default_id)
        b["voice_narrator"] = known.get(nid or "")
        for c in b["cues"]:
            c["narrator"] = known.get(c["narrator_id"] or "")
            nid, c["narrator_source"] = narrators.resolve(
                c["narrator_id"], b["narrator_id"], default_id
            )
            c["voice_narrator"] = known.get(nid or "")


async def studio_view(session: AsyncSession, actor: Actor, ref: str) -> dict[str, Any]:
    """Everything the studio screens show, computed on every read (nothing derived is stored)."""
    project = await get_project(session, actor, ref)
    _require_video(project)
    pid = project.id
    fps = Decimal(str(project.fps))

    timed: dict[uuid.UUID, list[tuple[Decimal, Decimal]]] = {}
    shot_rows = list((await session.execute(select(Shot).where(Shot.project_id == pid))).scalars())
    part_order = {
        p.id: p.order
        for p in (await session.execute(select(Part).where(Part.project_id == pid))).scalars()
    }
    frames: dict[uuid.UUID, uuid.UUID] = {}
    if shot_rows:
        for f in (
            await session.execute(
                select(Frame).where(
                    Frame.shot_id.in_([sh.id for sh in shot_rows]), Frame.active.is_(True)
                )
            )
        ).scalars():
            frames[f.shot_id] = f.asset_id
    shots_of: dict[uuid.UUID, list[Shot]] = {}
    for shot in shot_rows:
        if shot.voice_block_id:
            shots_of.setdefault(shot.voice_block_id, []).append(shot)
            if shot.start_s is not None and shot.end_s is not None:
                timed.setdefault(shot.voice_block_id, []).append((shot.start_s, shot.end_s))
    blocks = list(
        (
            await session.execute(
                select(VoiceBlock).where(VoiceBlock.project_id == pid).order_by(VoiceBlock.order)
            )
        ).scalars()
    )
    order_of = {b.id: b.order for b in blocks}
    ids = list(order_of) or [uuid.uuid4()]
    cue_rows: dict[uuid.UUID, list[VoiceCue]] = {}
    for c in (
        await session.execute(
            select(VoiceCue).where(VoiceCue.block_id.in_(ids)).order_by(VoiceCue.order)
        )
    ).scalars():
        cue_rows.setdefault(c.block_id, []).append(c)
    take_rows: dict[uuid.UUID, list[VoiceTake]] = {}
    for t in (
        await session.execute(
            select(VoiceTake)
            .where(VoiceTake.block_id.in_(ids))
            .order_by(VoiceTake.take_number, VoiceTake.created_at)
        )
    ).scalars():
        take_rows.setdefault(t.block_id, []).append(t)

    vision = (
        await session.execute(
            select(Document).where(
                Document.project_id == pid, Document.kind == DocumentKind.VOICE_DIRECTION
            )
        )
    ).scalar_one_or_none()

    file_len = await _file_durations(
        session, [t.asset_id for rows in take_rows.values() for t in rows if t.asset_id]
    )
    facts_of: dict[uuid.UUID, list[voice_cues.CueP]] = {}
    for b in blocks:
        facts_of[b.id] = [cue_facts(c) for c in cue_rows.get(b.id, [])] or [
            # a block with no cue row yet (made outside the services) is shown with the whole-text
            # cue it gets on its first write; the id is stable per block
            voice_cues.CueP(
                id=uuid.uuid5(uuid.NAMESPACE_OID, f"{b.id}/cue/1"),
                order=1,
                text_start=0,
                text_end=len(b.text),
            )
        ]
    total_cues = sum(len(v) for v in facts_of.values())
    # the revision of each stored cue, for the sheet's optimistic concurrency (a cue not stored yet
    # has none)
    revision_of = {c.id: c.updated_at.isoformat() for rows in cue_rows.values() for c in rows}
    summary = dict.fromkeys(
        (
            voice_cues.STATE_CHOSEN,
            voice_cues.STATE_RETAKE,
            voice_cues.STATE_RECORDED,
            voice_cues.STATE_BLOCK_TAKE,
            voice_cues.STATE_EMPTY,
        ),
        0,
    )
    index = 0
    out_blocks: list[dict[str, Any]] = []
    for b in blocks:
        h = voice_cues.hole(timed[b.id]) if b.id in timed else None
        trows = take_rows.get(b.id, [])
        facts = facts_of[b.id]
        tfacts = {
            t.id: take_facts(t, file_len.get(t.asset_id) if t.asset_id else None) for t in trows
        }
        plan = voice_cues.plan_block(
            b.order, b.text, b.lead_s, h, facts, list(tfacts.values()), fps
        )
        hole_len = (h[1] - h[0]) if h else None

        def view_of(
            t: VoiceTake,
            cue_window: tuple[Decimal, Decimal, bool] | None,
            parent_file_start: Decimal | None = None,
            _h: tuple[Decimal, Decimal] | None = h,
            _hole_len: Decimal | None = hole_len,
            _b: VoiceBlock = b,
            _tfacts: dict[uuid.UUID, voice_cues.TakeP] = tfacts,
            _trows: list[VoiceTake] = trows,
        ) -> dict[str, Any]:
            f = _tfacts[t.id]
            placed = (
                voice_cues.place_take(
                    f, _h, _b.lead_s, cue_window, parent_file_start_s=parent_file_start
                )
                if _h
                else None
            )
            kids = [
                view_of(k, cue_window, placed.file_start_s if placed else None)
                for k in _trows
                if k.punch_of_take_id == t.id
            ]
            return _take_view(
                f,
                t,
                placed,
                voice_cues.needs_review(f, _hole_len, fps),
                kids,
            )

        cues_out = []
        for c in plan.cues:
            index += 1
            state = plan.states[c.id]
            summary[state] += 1
            window = plan.cue_windows.get(c.id)
            cues_out.append(
                {
                    "id": str(c.id),
                    "updated_at": revision_of.get(c.id),
                    "code": voice_cues.cue_code(b.order, c.order),
                    "order": c.order,
                    "index": index,
                    "total": total_cues,
                    "text_start": c.text_start,
                    "text_end": c.text_end,
                    "text": voice_cues.cue_text(b.text, c.text_start, c.text_end),
                    "lines": voice_cues.count_lines(
                        voice_cues.cue_text(b.text, c.text_start, c.text_end)
                    ),
                    "speaker": c.speaker,
                    "narrator_id": str(c.narrator_id) if c.narrator_id else None,
                    "direction": c.direction,
                    "marks": [dict(m) for m in c.marks],
                    "retake_request": c.retake_request,
                    "tc_in_s": _q(window[0]) if window else None,
                    "tc_out_s": _q(window[1]) if window else None,
                    "tc_estimated": window[2] if window else True,
                    "state": state,
                    "takes": [
                        view_of(t, window)
                        for t in trows
                        if t.cue_id == c.id and t.punch_of_take_id is None
                    ],
                }
            )
        out_blocks.append(
            {
                "id": str(b.id),
                "code": f"V{b.order}",
                "text": b.text,
                "note": b.note,
                "author": b.author,
                "narrator_id": str(b.narrator_id) if b.narrator_id else None,
                "alternative_of": f"V{order_of[b.alternative_of_id]}"
                if b.alternative_of_id and b.alternative_of_id in order_of
                else None,
                "hole": {"start_s": _q(h[0]), "end_s": _q(h[1])} if h else None,
                "resolution": plan.resolution.kind,
                "cues": cues_out,
                "block_takes": [
                    view_of(t, None)
                    for t in trows
                    if t.cue_id is None and t.punch_of_take_id is None
                ],
                "warnings": list(plan.warnings),
                "shots": [
                    {
                        "code": shot_code(part_order[sh.part_id], sh.order),
                        "start_s": _q(sh.start_s) if sh.start_s is not None else None,
                        "end_s": _q(sh.end_s) if sh.end_s is not None else None,
                        "place": sh.site or sh.group or None,
                        "frame_asset_id": str(frames[sh.id]) if sh.id in frames else None,
                    }
                    for sh in sorted(
                        shots_of.get(b.id, []),
                        key=lambda x: (x.start_s is None, x.start_s or 0, x.order),
                    )
                ],
            }
        )
    tl = await audio_timeline(session, actor, ref)
    linked = {
        uuid.UUID(x)
        for b in out_blocks
        for x in [b["narrator_id"], *(c["narrator_id"] for c in b["cues"])]
        if x
    }
    default_id = project.default_narrator_id
    if default_id:
        linked.add(default_id)
    rows_of = await narrators.by_ids(session, actor.workspace_id, linked)
    _attach_narrators(
        out_blocks,
        {str(k): narrators.brief(v) for k, v in rows_of.items()},
        str(default_id) if default_id else None,
    )
    return {
        "narrators": tl["narrators"],
        "default_narrator": tl["default_narrator"],
        "project": {
            "slug": project.slug,
            "title": project.title,
            "fps": float(project.fps),
            "duration_s": tl["duration_s"],
            # what `expected_updated_at` of the project's narrator takes
            "updated_at": tl["project_updated_at"],
        },
        "music": [
            {"start_s": g["start_s"], "end_s": g["end_s"], "label": g["piece"]}
            for g in tl["music"]["segments"]
        ],
        "ambience": [
            {
                "start_s": c["start_s"],
                "end_s": c["end_s"],
                "label": c["name"],
                "lane": "A3" if c["lane"] == "ambience_1" else "A5",
            }
            for c in tl["cues"]
            if c["kind"] != "effect"
        ],
        "vision": {
            "body_md": vision.body_md,
            "updated_at": vision.updated_at.isoformat() if vision.updated_at else None,
        }
        if vision
        else None,
        "summary": {"cues": total_cues, **summary},
        "blocks": out_blocks,
    }
