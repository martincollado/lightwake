# SPDX-License-Identifier: AGPL-3.0-or-later
"""Voice studio maths, pure and synchronous (spec docs/estudio-de-voz.md §3, §7.4; ADR-029).

A voice block (V7) is cut into cues, the "takes" of Spanish dubbing (V7.2); each cue gathers the
attempts (`VoiceTake`) recorded for it. Everything here is computed from rows and never stored:
line counts, split proposals, estimated TCs, where a take lands, which takes play for a block, the
state of a cue, the «para revisar» mark, the ducking windows and the countdown beeps.

Times are seconds as `Decimal`. TC and offsets are relative to the start of the block hole unless
the name says absolute; the placement functions return absolute project time.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from decimal import Decimal
import re
from typing import Any
import uuid

LINE_WIDTH = 60
MAX_LINES = 5
CUE_GAP_S = Decimal("0.6")
_ZERO = Decimal(0)
_MS = Decimal("0.001")

STATE_RETAKE = "retake"
STATE_CHOSEN = "chosen"
STATE_RECORDED = "recorded"
STATE_BLOCK_TAKE = "block_take"
STATE_EMPTY = "empty"


def q(value: Decimal) -> Decimal:
    return value.quantize(_MS)


# --- Hole and the thirds rule (README §9.2 step 3; `lightwake_domain.audio` re-exports them) --------


def hole(shots: Sequence[tuple[Decimal, Decimal]]) -> tuple[Decimal, Decimal]:
    """Hole of a voice block: min start .. max end of its shots."""
    if not shots:
        raise ValueError("a voice block needs at least one shot")
    return min(s for s, _ in shots), max(e for _, e in shots)


def place_voice(
    hole_start: Decimal, hole_end: Decimal, duration_s: Decimal, lead_s: Decimal | None
) -> Decimal:
    """Start of a voice take inside its hole.

    With a J-cut (`lead_s` truthy) the voice enters `lead_s` before the hole; otherwise it is
    offset by a third of the slack: `hole.start + max(0, (hole - duration) / 3)`.
    """
    if lead_s:
        return hole_start - lead_s
    return hole_start + max(_ZERO, ((hole_end - hole_start) - duration_s) / 3)


# --- Codes -------------------------------------------------------------------------------------


def cue_code(block_order: int, cue_order: int) -> str:
    """The visible code, derived from block and order, never stored (ADR-014)."""
    return f"V{block_order}.{cue_order}"


_CUE_CODE = re.compile(r"^[Vv]?(\d+)\.(\d+)$")


def parse_cue_code(code: str) -> tuple[int, int]:
    m = _CUE_CODE.match(code.strip())
    if not m:
        raise ValueError(f"invalid cue code: {code!r}")
    return int(m.group(1)), int(m.group(2))


# --- Text cuts ---------------------------------------------------------------------------------


def cue_text(block_text: str, start: int, end: int) -> str:
    return block_text[start:end]


def cuts_cover(text_len: int, ranges: Sequence[tuple[int, int]]) -> bool:
    """True when the ranges (in cue order) are contiguous and cover 0..text_len."""
    pos = 0
    for start, end in ranges:
        if start != pos or end < start:
            return False
        pos = end
    return pos == text_len


def text_changed(text_len: int, ranges: Sequence[tuple[int, int]]) -> bool:
    """«El texto de V7 cambió»: the cuts no longer fit the block text. Nothing is rewritten."""
    return bool(ranges) and not cuts_cover(text_len, ranges)


def is_word_boundary(text: str, position: int) -> bool:
    """A cut may only fall between words (next to whitespace), never inside one."""
    if position <= 0 or position >= len(text):
        return False
    return text[position - 1].isspace() or text[position].isspace()


# --- Convention lines --------------------------------------------------------------------------


def count_lines(text: str, width: int = LINE_WIDTH) -> int:
    """Lines of `width` characters (greedy word wrap); a partial last line counts whole."""
    total = 0
    for paragraph in text.split("\n"):
        words = paragraph.split()
        if not words:
            continue
        lines = 1
        used = 0
        for word in words:
            n = len(word)
            if used == 0:
                used = n
            elif used + 1 + n <= width:
                used += 1 + n
            else:
                lines += 1
                used = n
            while used > width:  # a word longer than a line breaks hard
                lines += 1
                used -= width
        total += lines
    return total


_SENTENCE_END = (".", "!", "?", "…", "[…]", "...")
_CLOSERS = "\"»”')]"


def _boundaries(text: str, extra: Sequence[int] = ()) -> tuple[list[int], list[int]]:
    """(sentence boundaries, every word boundary): offsets where the next word starts."""
    sentence: list[int] = []
    words: list[int] = []
    for m in re.finditer(r"\s+", text):
        i, j = m.start(), m.end()
        if i == 0 or j >= len(text):
            continue
        words.append(j)
        head = text[:i].rstrip(_CLOSERS) if text[:i].endswith(tuple(_CLOSERS)) else text[:i]
        if text[:i].endswith(_SENTENCE_END) or head.endswith(_SENTENCE_END):
            sentence.append(j)
    for pos in extra:  # long pauses marked by the direction
        if 0 < pos < len(text):
            snap = min(
                (w for w in words),
                key=lambda w: abs(w - pos),
                default=None,
            )
            if snap is not None and snap not in sentence:
                sentence.append(snap)
    return sorted(sentence), words


def propose_split(
    text: str,
    *,
    width: int = LINE_WIDTH,
    max_lines: int = MAX_LINES,
    long_pauses: Sequence[int] = (),
) -> list[int]:
    """Cut offsets (text positions where a new cue starts) so no cue passes `max_lines` lines.

    Empty when the text already fits. Cuts fall at a sentence end or a «[…]», or at a marked long
    pause; only when no such boundary leaves a piece that fits does it fall back to a word
    boundary. Never in the middle of a word.
    """
    cuts: list[int] = []
    start = 0
    while count_lines(text[start:], width) > max_lines:
        tail = text[start:]
        sentence, words = _boundaries(tail, [p - start for p in long_pauses])
        fits = [b for b in sentence if count_lines(tail[:b], width) <= max_lines]
        if not fits:
            fits = [b for b in words if count_lines(tail[:b], width) <= max_lines]
        if not fits:
            fits = words[:1]
        if not fits:
            break  # a single unbreakable word
        marked = [b for b in fits if tail[:b].rstrip().endswith("[…]")]
        start += max(marked or fits)  # the director's «[…]» beats a later sentence end
        cuts.append(start)
    return cuts


# --- Facts --------------------------------------------------------------------------------------


@dataclass(frozen=True)
class CueP:
    """A cue as the maths sees it."""

    id: uuid.UUID
    order: int
    text_start: int
    text_end: int
    tc_in_s: Decimal | None = None
    tc_out_s: Decimal | None = None
    speaker: str | None = None
    direction: str | None = None
    marks: tuple[Mapping[str, Any], ...] = ()
    retake_request: str | None = None
    narrator_id: uuid.UUID | None = None

    @property
    def chars(self) -> int:
        return max(self.text_end - self.text_start, 0)


@dataclass(frozen=True)
class TakeP:
    """A voice take: whole-block (`cue_id` None) or of a cue; a punch-in child has `parent_id`."""

    id: uuid.UUID
    voice: str
    duration_s: Decimal  # the VOICE duration of a recorded take, whatever the file holds
    active: bool = False
    cue_id: uuid.UUID | None = None
    number: int | None = None
    source: str = "uploaded"
    placement: str = "measured"
    asset_id: uuid.UUID | None = None
    slot_offset_s: Decimal | None = None
    speech_start_s: Decimal | None = None
    speech_end_s: Decimal | None = None
    parent_id: uuid.UUID | None = None
    punch_in_s: Decimal | None = None
    punch_out_s: Decimal | None = None
    capture: Mapping[str, Any] | None = None
    file_duration_s: Decimal | None = None  # the whole file, when known (Asset)

    @property
    def preroll_s(self) -> Decimal:
        return _dec((self.capture or {}).get("preroll_s")) or _ZERO

    @property
    def parent_offset_s(self) -> Decimal | None:
        """Punch-in child: where its file starts relative to its mother's file, as recorded."""
        return _dec((self.capture or {}).get("parent_offset_s"))

    @property
    def saved_hole_s(self) -> Decimal | None:
        return _dec((self.capture or {}).get("hole_duration_s"))

    @property
    def lossy(self) -> bool:
        return bool((self.capture or {}).get("lossy", False))

    @property
    def latency_estimated(self) -> bool:
        return (self.capture or {}).get("latency_method") == "estimated"

    @property
    def voice_s(self) -> Decimal:
        """Length of the voice: the measured window when there is one, else `duration_s`."""
        if self.speech_start_s is not None and self.speech_end_s is not None:
            return max(self.speech_end_s - self.speech_start_s, _ZERO)
        return self.duration_s


def _dec(value: Any) -> Decimal | None:
    if value is None:
        return None
    return Decimal(str(value))


# --- Estimated TCs ---------------------------------------------------------------------------------


def estimate_cue_windows(
    hole_start: Decimal,
    hole_end: Decimal,
    lead_s: Decimal | None,
    chars: Sequence[int],
    voice_duration_s: Decimal | None = None,
) -> list[tuple[Decimal, Decimal]]:
    """Absolute (in, out) of each cue when nobody fixed them (spec §3.5, step 3).

    The block voice enters by the thirds rule (with its J-cut `lead_s`); its length is
    `voice_duration_s` when a take gives it, else what is left of the hole. The cues share it by
    number of letters, with `CUE_GAP_S` between them.
    """
    if not chars:
        return []
    if voice_duration_s is None:
        entry = hole_start - lead_s if lead_s else hole_start
        total = max(hole_end - entry, _ZERO)
    else:
        total = voice_duration_s
        entry = place_voice(hole_start, hole_end, total, lead_s)
    gaps = CUE_GAP_S * (len(chars) - 1)
    speech = max(total - gaps, _ZERO)
    weight = sum(chars) or len(chars)
    out: list[tuple[Decimal, Decimal]] = []
    cursor = entry
    for n in chars:
        share = speech * (Decimal(n if sum(chars) else 1) / Decimal(weight))
        out.append((q(cursor), q(cursor + share)))
        cursor += share + CUE_GAP_S
    return out


def cue_windows(
    hole: tuple[Decimal, Decimal],
    lead_s: Decimal | None,
    cues: Sequence[CueP],
    voice_duration_s: Decimal | None = None,
) -> list[tuple[Decimal, Decimal, bool]]:
    """Absolute (in, out, estimated) per cue: a fixed TC wins, a missing side is estimated."""
    est = estimate_cue_windows(hole[0], hole[1], lead_s, [c.chars for c in cues], voice_duration_s)
    out: list[tuple[Decimal, Decimal, bool]] = []
    for cue, (e_in, e_out) in zip(cues, est, strict=True):
        t_in = hole[0] + cue.tc_in_s if cue.tc_in_s is not None else e_in
        t_out = hole[0] + cue.tc_out_s if cue.tc_out_s is not None else e_out
        out.append((q(t_in), q(t_out), cue.tc_in_s is None or cue.tc_out_s is None))
    return out


# --- Placement precedence ---------------------------------------------------------------------------


@dataclass(frozen=True)
class Placed:
    """Where a take lands (absolute project seconds). `basis` says which rule decided."""

    file_start_s: Decimal
    start_s: Decimal  # the voice window
    end_s: Decimal
    basis: str  # "measured" | "cue_tc" | "estimate" | "rule"


def place_take(
    take: TakeP,
    hole: tuple[Decimal, Decimal],
    lead_s: Decimal | None,
    cue_window: tuple[Decimal, Decimal, bool] | None = None,
    *,
    parent_file_start_s: Decimal | None = None,
) -> Placed:
    """The single precedence rule (spec §3.5), most to least reliable:

    1. `placement == "measured"` with a `slot_offset_s`: the file starts at hole + offset and the
       voice is its window (`speech_start/end`; without them: pre-roll .. + duration).
    2. the cue's fixed TC; 3. the cue's estimate (cue takes only);
    A take of a whole block without offset (and any take outside a cue) uses the thirds rule, as
    before the studio existed. The thirds rule puts the VOICE at its start, not the file; for a cue
    take `placement == "rule"` is the cue's estimate, which for a one-cue block IS the thirds rule.
    """
    pre = (
        take.speech_start_s
        if take.speech_start_s is not None and take.speech_end_s is not None
        else take.preroll_s
    )
    voice = take.voice_s
    if take.parent_id is not None and take.punch_in_s is not None:
        # A punch-in child follows its mother wherever she goes (measured or relocated): its file
        # sits at the offset from her file start it was recorded with, and what sounds is only the
        # punched range of her file, [punch_in, punch_out].
        base = parent_file_start_s if parent_file_start_s is not None else hole[0]
        rel = take.parent_offset_s
        if rel is not None:
            file_start = base + rel
        elif take.placement == "measured" and take.slot_offset_s is not None:
            file_start = hole[0] + take.slot_offset_s
        else:
            file_start = base + take.punch_in_s - take.preroll_s
        out = take.punch_out_s if take.punch_out_s is not None else take.punch_in_s + voice
        return Placed(file_start, base + take.punch_in_s, base + out, "measured")
    if take.placement == "measured" and take.slot_offset_s is not None:
        file_start = hole[0] + take.slot_offset_s
        return Placed(file_start, file_start + pre, file_start + pre + voice, "measured")
    if cue_window is not None and take.cue_id is not None:
        # a cue take without (or not using) its offset goes to the cue: its fixed TC, else its
        # estimate; `rule` keeps that label (the rule decided, not the measure)
        start = cue_window[0]
        basis = "rule" if take.placement == "rule" else ("estimate" if cue_window[2] else "cue_tc")
        return Placed(start - pre, start, start + voice, basis)
    start = place_voice(hole[0], hole[1], voice, lead_s)
    return Placed(start - pre, start, start + voice, "rule")


# --- What of the file plays (non-destructive trim) ----------------------------------------------------

HANDLE_S = Decimal("0.08")  # kept around the voice window: breaths and consonant tails
EDGE_FADE_S = Decimal("0.01")  # click-free edges of the trimmed piece


@dataclass(frozen=True)
class SourceWindow:
    """The piece of a take's file that plays: seconds from the file start, with its edge fades."""

    src_in_s: Decimal
    length_s: Decimal
    fade_in_s: Decimal
    fade_out_s: Decimal

    @property
    def src_out_s(self) -> Decimal:
        return self.src_in_s + self.length_s


def voice_source_window(placed: Placed, take: TakeP) -> SourceWindow:
    """The ONE rule for what every consumer (mix, export, app player) plays of a take's file.

    A recorded file holds a pre-roll (room noise, the count-in beeps bleeding from the speakers)
    and a tail; only the voice window plus `HANDLE_S` on each side plays. The window is where
    `place_take` put the voice (`placed.start_s .. end_s`), so it is the measured speech window,
    else pre-roll .. pre-roll + duration. A punch-in child plays exactly its range. The file is
    never rewritten: this is just where to start and how long to play, clamped to the file.
    """
    voice_in = max(placed.start_s - placed.file_start_s, _ZERO)
    voice_out = max(placed.end_s - placed.file_start_s, voice_in)
    handle = _ZERO if take.parent_id is not None else HANDLE_S
    src_in = max(voice_in - handle, _ZERO)
    src_out = voice_out + handle
    if take.file_duration_s is not None:
        src_out = min(src_out, take.file_duration_s)
        src_in = min(src_in, src_out)
    length = max(src_out - src_in, _ZERO)
    fade = min(EDGE_FADE_S, length / 2)
    return SourceWindow(q(src_in), q(length), fade, fade)


# --- Block resolution (spec §3.6) -------------------------------------------------------------------


@dataclass(frozen=True)
class Resolution:
    """What plays and exports for a block."""

    kind: str  # "cues" | "block" | "partial" | "none"
    cue_takes: tuple[tuple[uuid.UUID, TakeP], ...] = ()  # cue id → chosen take, cue order
    block_take: TakeP | None = None
    missing: tuple[uuid.UUID, ...] = ()  # cues without a chosen take


def resolve_block(
    cues: Sequence[CueP],
    chosen: Mapping[uuid.UUID, TakeP],
    block_take: TakeP | None,
) -> Resolution:
    """All cues chosen → the cue takes; else the active block take; else what there is, partial."""
    ordered = sorted(cues, key=lambda c: c.order)
    have = tuple((c.id, chosen[c.id]) for c in ordered if c.id in chosen)
    missing = tuple(c.id for c in ordered if c.id not in chosen)
    if ordered and not missing:
        return Resolution("cues", have, block_take, ())
    if block_take is not None:
        return Resolution("block", (), block_take, tuple(c.id for c in ordered))
    if have:
        return Resolution("partial", have, None, missing)
    return Resolution("none", (), None, missing)


def cue_state(
    *,
    retake_request: str | None,
    chosen: bool,
    has_takes: bool,
    has_block_take: bool,
) -> str:
    """One state, in priority order: retake > chosen > recorded > block_take > empty."""
    if retake_request:
        return STATE_RETAKE
    if chosen:
        return STATE_CHOSEN
    if has_takes:
        return STATE_RECORDED
    if has_block_take:
        return STATE_BLOCK_TAKE
    return STATE_EMPTY


def needs_review(take: TakeP, current_hole_s: Decimal | None, fps: Decimal | float | int) -> bool:
    """«Para revisar»: the hole changed by more than one frame since the take was recorded.

    Computed by comparing, never stored. A take that does not use its offset (rule placement, no
    offset, or no saved hole) is never flagged.
    """
    saved = take.saved_hole_s
    if (
        current_hole_s is None
        or saved is None
        or take.placement != "measured"
        or take.slot_offset_s is None
    ):
        return False
    return abs(current_hole_s - saved) > Decimal(1) / Decimal(str(fps))


# --- Ducking -------------------------------------------------------------------------------------------


def merge_voice_windows(
    windows: Sequence[tuple[Decimal, Decimal]], ramp_s: Decimal
) -> list[tuple[Decimal, Decimal]]:
    """Voice windows of one block with the gaps SHORTER than `ramp_s` closed, so the music does not
    rise and fall between V7.1 and V7.2 (spec §3.6)."""
    merged: list[tuple[Decimal, Decimal]] = []
    for start, end in sorted(windows):
        if merged and start - merged[-1][1] < ramp_s:
            merged[-1] = (merged[-1][0], max(merged[-1][1], end))
        else:
            merged.append((start, end))
    return merged


# --- Countdown --------------------------------------------------------------------------------------


def beep_times(tc_in_s: float, count: int = 3, spacing_s: float = 1.0) -> list[float]:
    """Instants of the beeps before an entry: `count` beeps `spacing_s` apart, the voice enters on
    the fourth beat. For a recorded take pass the start of its voice, so a retake lands in the same
    place."""
    return [tc_in_s - spacing_s * (count - i) for i in range(count)]


def preroll_start(tc_in_s: float, preroll_s: float = 5.0) -> float:
    return tc_in_s - preroll_s


# --- One block, resolved ---------------------------------------------------------------------------


def normalize_cues(text_len: int, cues: Sequence[CueP]) -> list[CueP]:
    """A lone cue that starts at 0 covers the whole block text, whatever its stored end: the text
    of an uncut block may be edited from anywhere and the cue follows it. Several cues are left
    as cut (the view warns that the text changed)."""
    ordered = sorted(cues, key=lambda c: c.order)
    if len(ordered) == 1 and ordered[0].text_start == 0 and ordered[0].text_end != text_len:
        return [replace(ordered[0], text_end=text_len)]
    return ordered


@dataclass(frozen=True)
class ClipP:
    """A take that plays and exports, with where it lands."""

    take: TakeP
    cue: CueP | None
    placed: Placed
    needs_review: bool = False


@dataclass(frozen=True)
class BlockPlan:
    resolution: Resolution
    clips: tuple[ClipP, ...]
    cue_windows: Mapping[uuid.UUID, tuple[Decimal, Decimal, bool]]
    cues: tuple[CueP, ...]
    states: Mapping[uuid.UUID, str]
    warnings: tuple[str, ...]

    def voice_windows(self) -> list[tuple[Decimal, Decimal]]:
        return [(c.placed.start_s, c.placed.end_s) for c in self.clips]


def plan_block(
    order: int,
    text: str,
    lead_s: Decimal | None,
    hole_: tuple[Decimal, Decimal] | None,
    cues: Sequence[CueP],
    takes: Sequence[TakeP],
    fps: Decimal | float | int = 25,
) -> BlockPlan:
    """Everything the studio, the timeline, the guide and the Resolve manifest need to agree on:
    what plays (spec §3.6), where each take lands (§3.5), the state of each cue and the warnings."""
    ordered = normalize_cues(len(text), cues)
    parents = [t for t in takes if t.parent_id is None]
    chosen = {t.cue_id: t for t in parents if t.active and t.cue_id is not None}
    block_take = next((t for t in parents if t.active and t.cue_id is None), None)
    res = resolve_block(ordered, chosen, block_take)
    has_block_take = any(t.cue_id is None for t in parents)
    by_cue = {c.id: [t for t in parents if t.cue_id == c.id] for c in ordered}
    states = {
        c.id: cue_state(
            retake_request=c.retake_request,
            chosen=c.id in chosen,
            has_takes=bool(by_cue[c.id]),
            has_block_take=has_block_take,
        )
        for c in ordered
    }
    warnings: list[str] = []
    if text_changed(len(text), [(c.text_start, c.text_end) for c in ordered]):
        warnings.append("the text changed since the cuts were made")
    windows: dict[uuid.UUID, tuple[Decimal, Decimal, bool]] = {}
    clips: list[ClipP] = []
    if hole_ is not None:
        if res.kind == "cues":
            voice = sum((t.voice_s for _, t in res.cue_takes), _ZERO)
            voice += CUE_GAP_S * (len(ordered) - 1)
        else:
            voice = block_take.voice_s if block_take is not None else None
        windows = dict(
            zip(
                (c.id for c in ordered),
                cue_windows(hole_, lead_s, ordered, voice),
                strict=True,
            )
        )
        cue_of = {c.id: c for c in ordered}
        playing: list[tuple[CueP | None, TakeP]] = (
            [(None, res.block_take)]
            if res.kind == "block" and res.block_take is not None
            else [(cue_of[cid], t) for cid, t in res.cue_takes]
        )
        for cue, take in playing:
            placed = place_take(take, hole_, lead_s, windows.get(cue.id) if cue else None)
            clips.append(ClipP(take, cue, placed, needs_review(take, hole_[1] - hole_[0], fps)))
            for child in sorted(
                (t for t in takes if t.parent_id == take.id), key=lambda t: t.punch_in_s or _ZERO
            ):
                c_placed = place_take(child, hole_, lead_s, parent_file_start_s=placed.file_start_s)
                clips.append(ClipP(child, cue, c_placed))
    if res.kind == "partial":
        cue_of = {c.id: c for c in ordered}
        warnings += [f"{cue_code(order, cue_of[cid].order)} has no take" for cid in res.missing]
    for clip in clips:
        if clip.needs_review:
            label = cue_code(order, clip.cue.order) if clip.cue else f"V{order}"
            warnings.append(
                f"{label} take {clip.take.number}: the hole changed since it was recorded"
            )
    return BlockPlan(res, tuple(clips), windows, tuple(ordered), states, tuple(warnings))
