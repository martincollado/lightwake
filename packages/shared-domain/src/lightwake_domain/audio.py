# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pure audio maths and the timeline view (spec §9.2 steps 3, 5 and 6, screen E15).

Everything here is computed from rows and never stored (voice placement, ducking spans, the
«Sonidos que grabar» list, cue gain). Times are seconds as `Decimal`; only the cosine ramps use
floats, as in the runner. The semantics are the ones of `lightwake_local.plan` (the runner), and
`apps/local/tests/test_audio_parity.py` proves both give the same numbers.
"""

from collections.abc import Sequence
from dataclasses import dataclass, field
from decimal import Decimal
import math
from typing import Any
import uuid

from lightwake_domain import voice_cues
from lightwake_domain.voice_cues import (  # noqa: F401  (re-exported: the runner parity test)
    TakeP,
    hole,
    place_voice,
)

# --- Fixed tracks (README §9.2) ----------------------------------------------------------

AUDIO_TRACK_REAL_SOUND = 2  # A2
AUDIO_TRACK_AMBIENCE_1 = 3  # A3
AUDIO_TRACK_AMBIENCE_2 = 5  # A5

LANE_VOICE = "voice"
LANE_REAL = "real_sound"
LANE_AMBIENCE_1 = "ambience_1"
LANE_MUSIC = "music"
LANE_AMBIENCE_2 = "ambience_2"
LANES = (LANE_VOICE, LANE_REAL, LANE_AMBIENCE_1, LANE_MUSIC, LANE_AMBIENCE_2)

_ZERO = Decimal(0)
_MS = Decimal("0.001")


def _q(value: Decimal | float | None) -> float | None:
    """Output rounding: milliseconds, as floats for JSON."""
    if value is None:
        return None
    return float(Decimal(str(value)).quantize(_MS))


# --- Voice placement (step 3) ----------------------------------------------------------------


# --- Ducking envelope (step 5) ------------------------------------------------------------------


def cosine_ramp(t: float, start: float, end: float, before: float, after: float) -> float:
    """1 inside [start, end], cosine ramps outside, 0 beyond them."""
    if start <= t <= end:
        return 1.0
    if t < start:
        if before > 0 and t > start - before:
            return 0.5 * (1 + math.cos(math.pi * (start - t) / before))
        return 0.0
    if after > 0 and t < end + after:
        return 0.5 * (1 + math.cos(math.pi * (t - end) / after))
    return 0.0


@dataclass(frozen=True)
class DuckVoice:
    start_s: float
    end_s: float
    duck_db: float  # negative


@dataclass(frozen=True)
class Span:
    start_s: float
    end_s: float


@dataclass(frozen=True)
class Envelope:
    """Music gain over time: ducking under voices, silence in no_music spans."""

    voices: tuple[DuckVoice, ...] = ()
    no_music: tuple[Span, ...] = ()
    ramp_before_s: float = 2.5
    ramp_after_s: float = 3.0
    out_in_s: float = 2.0
    out_out_s: float = 2.5

    def __call__(self, t: float) -> float:
        db = 0.0
        for v in self.voices:
            ramp = cosine_ramp(t, v.start_s, v.end_s, self.ramp_before_s, self.ramp_after_s)
            db = min(db, v.duck_db * ramp)
        f = 0.0
        for s in self.no_music:
            f = max(f, cosine_ramp(t, s.start_s, s.end_s, self.out_in_s, self.out_out_s))
        return 10 ** (db / 20) * (1 - f)


# --- Cues (step 6) -----------------------------------------------------------------------------------


def cue_gain_db(target_lufs: float, measured_lufs: float, max_gain_db: float) -> float:
    """Gain to reach the target loudness, boost capped at `max_gain_db`."""
    return min(target_lufs - measured_lufs, max_gain_db)


def assign_ambience_tracks(spans: Sequence[tuple[float, float]]) -> list[int]:
    """Audio track per ambience span, alternating A3/A5 when they overlap.

    Spans are processed in start order; A3 is used if A3's last end <= start, else A5. Returns
    the tracks in the INPUT order.
    """
    order = sorted(range(len(spans)), key=lambda i: (spans[i][0], spans[i][1]))
    a3_end = -math.inf
    tracks = [AUDIO_TRACK_AMBIENCE_1] * len(spans)
    for i in order:
        start, end = spans[i]
        if a3_end <= start:
            tracks[i] = AUDIO_TRACK_AMBIENCE_1
            a3_end = end
        else:
            tracks[i] = AUDIO_TRACK_AMBIENCE_2
    return tracks


def subtract_spans(
    base: tuple[Decimal, Decimal], cuts: Sequence[tuple[Decimal, Decimal]]
) -> list[tuple[Decimal, Decimal]]:
    """`base` minus the `cuts` (README §9.1: music spans are the segments minus SIN_MUSICA)."""
    pieces = [base]
    for c_start, c_end in sorted(cuts):
        nxt: list[tuple[Decimal, Decimal]] = []
        for s, e in pieces:
            if c_end <= s or c_start >= e:
                nxt.append((s, e))
                continue
            if c_start > s:
                nxt.append((s, c_start))
            if c_end < e:
                nxt.append((c_end, e))
        pieces = nxt
    return pieces


# --- Timeline view ------------------------------------------------------------------------------------


@dataclass(frozen=True)
class ShotT:
    code: str
    start_s: Decimal | None
    end_s: Decimal | None
    voice_order: int | None = None
    sound: str = ""


TakeT = (
    TakeP  # a voice take; (id, voice, duration_s, active) is still enough for a whole-block take
)


@dataclass(frozen=True)
class BlockT:
    id: uuid.UUID
    order: int
    text: str = ""
    lead_s: Decimal | None = None
    duck_db: Decimal | None = None
    alternative_of_order: int | None = None
    takes: tuple[TakeT, ...] = ()
    cues: tuple[voice_cues.CueP, ...] = ()


@dataclass(frozen=True)
class CueT:
    id: uuid.UUID
    kind: str
    name: str
    start_s: Decimal
    end_s: Decimal
    target_lufs: Decimal
    max_gain_db: Decimal
    fade_in_s: Decimal
    fade_out_s: Decimal
    record_real: bool = False
    anchor_code: str | None = None
    has_asset: bool = False
    measured_lufs: Decimal | None = None
    note: str | None = None
    asset_id: uuid.UUID | None = None  # the stored audio file, so the browser can play it


@dataclass(frozen=True)
class SegmentT:
    id: uuid.UUID
    piece_id: uuid.UUID
    piece_name: str
    source_start_s: Decimal
    source_end_s: Decimal
    start_s: Decimal
    gain_db: Decimal = _ZERO
    fade_in_s: Decimal = _ZERO
    fade_out_s: Decimal = _ZERO
    note: str | None = None
    asset_id: uuid.UUID | None = None  # the piece's stored audio file, if it has one


@dataclass(frozen=True)
class MixT:
    duck_db: Decimal = Decimal(-11)
    ramp_before_s: Decimal = Decimal("2.5")
    ramp_after_s: Decimal = Decimal(3)
    out_ramp_in_s: Decimal = Decimal(2)
    out_ramp_out_s: Decimal = Decimal("2.5")
    limiter: Decimal = Decimal("0.89")
    voice_lufs: Decimal | None = None
    mix_lufs: Decimal = Decimal(-16)
    true_peak_db: Decimal = Decimal("-1.5")


@dataclass(frozen=True)
class SpanT:
    id: uuid.UUID
    kind: str
    start_s: Decimal
    end_s: Decimal
    name: str | None = None


@dataclass(frozen=True)
class MarkerT:
    id: uuid.UUID
    time_s: Decimal
    kind: str
    color: str
    name: str
    note: str | None = None
    highlighted: bool = False


@dataclass(frozen=True)
class TimelineInput:
    shots: Sequence[ShotT] = ()
    blocks: Sequence[BlockT] = ()
    cues: Sequence[CueT] = ()
    segments: Sequence[SegmentT] = ()
    spans: Sequence[SpanT] = ()
    markers: Sequence[MarkerT] = ()
    mix: MixT = field(default_factory=MixT)
    content_end_s: Decimal | None = None
    extra_sounds: Sequence[str] = ()
    fps: Decimal = Decimal(25)


def _take_row(t: TakeT, needs_review: bool = False) -> dict[str, Any]:
    return {
        "id": str(t.id),
        "voice": t.voice,
        "duration_s": _q(t.duration_s),
        "active": t.active,
        "number": t.number,
        "source": t.source,
        "asset_id": str(t.asset_id) if t.asset_id else None,
        "needs_review": needs_review,
    }


def _clip_row(block_order: int, c: voice_cues.ClipP) -> dict[str, Any]:
    """A clip of the voice lane. `src_in_s`/`src_length_s`/`fades` are the piece of the file that
    plays (the voice window plus a small handle: `voice_cues.voice_source_window`), and
    `play_start_s` where that piece starts on the project clock. `file_start_s` stays the start of
    the whole file."""
    w = voice_cues.voice_source_window(c.placed, c.take)
    return {
        "take_id": str(c.take.id),
        "asset_id": str(c.take.asset_id) if c.take.asset_id else None,
        "cue": voice_cues.cue_code(block_order, c.cue.order) if c.cue else None,
        "punch_of": str(c.take.parent_id) if c.take.parent_id else None,
        "file_start_s": _q(c.placed.file_start_s),
        "start_s": _q(c.placed.start_s),
        "end_s": _q(c.placed.end_s),
        "basis": c.placed.basis,
        "src_in_s": _q(w.src_in_s),
        "src_length_s": _q(w.length_s),
        "play_start_s": _q(c.placed.file_start_s + w.src_in_s),
        "fade_in_s": _q(w.fade_in_s),
        "fade_out_s": _q(w.fade_out_s),
    }


def voice_blocks_view(
    blocks: Sequence[BlockT],
    shots: Sequence[ShotT],
    mix: MixT,
    fps: Decimal | float | int = 25,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Voice lane rows (with what plays for each block, spec §3.6) and the ducking spans.

    A block with one cue and block takes only gives what it always gave: the active take placed by
    the thirds rule. A block with cue takes places each chosen take (measured window > cue TC >
    estimate) and ducks the music under each voice window, closing the gaps shorter than the ramp.
    """
    timed: dict[int, list[tuple[Decimal, Decimal]]] = {}
    codes: dict[int, list[str]] = {}
    for s in shots:
        if s.voice_order is None:
            continue
        codes.setdefault(s.voice_order, []).append(s.code)
        if s.start_s is not None and s.end_s is not None:
            timed.setdefault(s.voice_order, []).append((s.start_s, s.end_s))
    rows: list[dict[str, Any]] = []
    ducks: list[dict[str, Any]] = []
    for b in sorted(blocks, key=lambda x: x.order):
        code = f"V{b.order}"
        h = hole(timed[b.order]) if b.order in timed else None
        plan = voice_cues.plan_block(b.order, b.text, b.lead_s, h, b.cues, b.takes, fps)
        block_takes = [t for t in b.takes if t.cue_id is None and t.parent_id is None]
        active = next((t for t in block_takes if t.active), None)
        placed = None
        if plan.clips:
            start = min(c.placed.start_s for c in plan.clips)
            end = max(c.placed.end_s for c in plan.clips)
            placed = {"start_s": _q(start), "end_s": _q(end)}
            eff_db = b.duck_db if b.duck_db is not None else mix.duck_db
            for w_start, w_end in voice_cues.merge_voice_windows(
                plan.voice_windows(), mix.ramp_after_s
            ):
                ducks.append(
                    {
                        "block": code,
                        "start_s": _q(w_start),
                        "end_s": _q(w_end),
                        "duck_db": float(eff_db),
                        "ramp_from_s": _q(w_start - mix.ramp_before_s),
                        "ramp_to_s": _q(w_end + mix.ramp_after_s),
                    }
                )
        review = {c.take.id for c in plan.clips if c.needs_review}
        chosen_of = {c.cue.id: c.take.id for c in plan.clips if c.cue and c.take.parent_id is None}
        rows.append(
            {
                "id": str(b.id),
                "code": code,
                "text": b.text,
                "lead_s": _q(b.lead_s),
                "duck_db": _q(b.duck_db),
                "alternative_of": f"V{b.alternative_of_order}" if b.alternative_of_order else None,
                "shots": codes.get(b.order, []),
                "hole": {"start_s": _q(h[0]), "end_s": _q(h[1])} if h else None,
                "placed": placed,
                "active_take_id": str(active.id) if active else None,
                "takes": [_take_row(t, t.id in review) for t in block_takes],
                "resolution": plan.resolution.kind,
                "clips": [_clip_row(b.order, c) for c in plan.clips],
                "cues": [
                    {
                        "id": str(c.id),
                        "code": voice_cues.cue_code(b.order, c.order),
                        "order": c.order,
                        "state": plan.states[c.id],
                        "chosen_take_id": str(chosen_of[c.id]) if c.id in chosen_of else None,
                        "window": {
                            "start_s": _q(plan.cue_windows[c.id][0]),
                            "end_s": _q(plan.cue_windows[c.id][1]),
                            "estimated": plan.cue_windows[c.id][2],
                        }
                        if c.id in plan.cue_windows
                        else None,
                    }
                    for c in sorted(b.cues, key=lambda x: x.order)
                ],
                "warnings": list(plan.warnings),
            }
        )
    return rows, ducks


def cues_view(cues: Sequence[CueT]) -> list[dict[str, Any]]:
    """Cue rows with their code (C1…, by start then name, as in the runner manifest) and lane."""
    ordered = sorted(cues, key=lambda c: (c.start_s, c.name))
    # Lanes follow the runner (package.py, step 6): A3/A5 are assigned over the cues that have
    # audio. A cue without audio is skipped by the runner; here it still needs a lane, so it
    # takes the one it would get next to the usable ones without moving any of them.
    usable = [c for c in ordered if c.kind != "effect" and c.has_asset]
    span = {c.id: (float(c.start_s), float(c.end_s)) for c in ordered}
    base = [span[c.id] for c in usable]
    tracks = assign_ambience_tracks(base)
    lane_of = {
        c.id: LANE_AMBIENCE_1 if tr == AUDIO_TRACK_AMBIENCE_1 else LANE_AMBIENCE_2
        for c, tr in zip(usable, tracks, strict=True)
    }
    for c in ordered:
        if c.kind != "effect" and not c.has_asset:
            tr = assign_ambience_tracks([*base, span[c.id]])[-1]
            lane_of[c.id] = LANE_AMBIENCE_1 if tr == AUDIO_TRACK_AMBIENCE_1 else LANE_AMBIENCE_2
    out = []
    for i, c in enumerate(ordered, start=1):
        gain = capped = None
        if c.measured_lufs is not None:
            want = float(c.target_lufs - c.measured_lufs)
            gain = cue_gain_db(float(c.target_lufs), float(c.measured_lufs), float(c.max_gain_db))
            capped = want > float(c.max_gain_db)
        out.append(
            {
                "id": str(c.id),
                "code": f"C{i}",
                "kind": c.kind,
                "lane": LANE_REAL if c.kind == "effect" else lane_of[c.id],
                "name": c.name,
                "start_s": _q(c.start_s),
                "end_s": _q(c.end_s),
                "target_lufs": _q(c.target_lufs),
                "max_gain_db": _q(c.max_gain_db),
                "fade_in_s": _q(c.fade_in_s),
                "fade_out_s": _q(c.fade_out_s),
                "record_real": c.record_real,
                "anchor_shot": c.anchor_code,
                "has_asset": c.has_asset,
                "asset_id": str(c.asset_id) if c.asset_id else None,
                "measured_lufs": _q(c.measured_lufs),
                "gain_db": round(gain, 2) if gain is not None else None,
                "gain_capped": capped,
                "note": c.note,
            }
        )
    return out


def sounds_to_record(
    shots: Sequence[ShotT], cues: Sequence[CueT], extras: Sequence[str] = ()
) -> list[dict[str, Any]]:
    """«Sonidos que grabar»: the `sound` of each shot, the cues marked `record_real` and the
    extra checklist items, de-duplicated. Derived, never stored (README §2)."""
    out: dict[str, dict[str, Any]] = {}

    def add(text: str, source: str, ref: str | None) -> None:
        text = text.strip()
        if not text:
            return
        entry = out.setdefault(text, {"text": text, "source": source, "refs": []})
        if ref and ref not in entry["refs"]:
            entry["refs"].append(ref)

    for s in shots:
        add(s.sound, "shot", s.code)
    for c in sorted(cues, key=lambda c: (c.start_s, c.name)):
        if c.record_real:
            add(c.name, "cue", c.anchor_code)
    for text in extras:
        add(text, "extra", None)
    return list(out.values())


EDGE_SILENCE_MIN_S = Decimal("0.5")
WARN_HEAD_SILENCE = "mix.head_silence"
WARN_TAIL_SILENCE = "mix.tail_silence"


def edge_report(view: dict[str, Any], duration_s: Decimal | float) -> dict[str, Any] | None:
    """Head and tail silence of the final mix, from the E15 view (pure).

    Counts what has a source file: voice windows (not alternative readings), the audible parts of
    music segments (after NO_MUSIC spans) and sound cues with audio; a cue or piece without a file
    makes no sound. `None` when nothing sounds. The warnings use `EDGE_SILENCE_MIN_S`.
    """
    end = Decimal(str(duration_s))
    spans: list[tuple[Decimal, Decimal]] = []
    alternatives = {b["code"] for b in view["voice"] if b.get("alternative_of")}
    for block in view["voice"]:
        if block["code"] in alternatives:
            continue
        # a voice sounds through its played window, handle included (`voice_source_window`)
        for c in block["clips"]:
            if not c["asset_id"]:
                continue
            if c.get("play_start_s") is not None and c.get("src_length_s") is not None:
                begin = Decimal(str(c["play_start_s"]))
                spans.append((begin, begin + Decimal(str(c["src_length_s"]))))
            else:
                spans.append((Decimal(str(c["start_s"])), Decimal(str(c["end_s"]))))
    with_file = {g["id"] for g in view["music"]["segments"] if g["asset_id"]}
    spans += [
        (Decimal(str(a["start_s"])), Decimal(str(a["end_s"])))
        for a in view["music"]["audible"]
        if a["segment_id"] in with_file
    ]
    spans += [
        (Decimal(str(c["start_s"])), Decimal(str(c["end_s"])))
        for c in view["cues"]
        if c["asset_id"]
    ]
    spans = [(max(a, _ZERO), min(b, end)) for a, b in spans if b > a and a < end and b > _ZERO]
    if not spans:
        return None
    first = min(a for a, _ in spans)
    last = max(b for _, b in spans)
    head, tail = first, max(end - last, _ZERO)
    warnings = []
    if head >= EDGE_SILENCE_MIN_S:
        warnings.append({"code": WARN_HEAD_SILENCE, "seconds": _q(head)})
    if tail >= EDGE_SILENCE_MIN_S:
        warnings.append({"code": WARN_TAIL_SILENCE, "seconds": _q(tail)})
    return {
        "duration_s": _q(end),
        "first_sound_s": _q(first),
        "last_sound_s": _q(last),
        "head_silence_s": _q(head),
        "tail_silence_s": _q(tail),
        "warnings": warnings,
    }


def build_timeline(data: TimelineInput) -> dict[str, Any]:
    """The E15 view: lanes, ruler, spans, markers, ducking and the record list."""
    mix = data.mix
    voice, ducks = voice_blocks_view(data.blocks, data.shots, mix, data.fps)
    cues = cues_view(data.cues)

    seg_rows = []
    for g in sorted(data.segments, key=lambda s: s.start_s):
        end = g.start_s + (g.source_end_s - g.source_start_s)
        seg_rows.append(
            {
                "id": str(g.id),
                "piece_id": str(g.piece_id),
                "piece": g.piece_name,
                "asset_id": str(g.asset_id) if g.asset_id else None,
                "source_start_s": _q(g.source_start_s),
                "source_end_s": _q(g.source_end_s),
                "start_s": _q(g.start_s),
                "end_s": _q(end),
                "gain_db": _q(g.gain_db),
                "fade_in_s": _q(g.fade_in_s),
                "fade_out_s": _q(g.fade_out_s),
                "note": g.note,
            }
        )

    no_music = [(s.start_s, s.end_s) for s in data.spans if s.kind == "no_music"]
    audible = []
    for g in sorted(data.segments, key=lambda s: s.start_s):
        end = g.start_s + (g.source_end_s - g.source_start_s)
        for a, b in subtract_spans((g.start_s, end), no_music):
            audible.append({"segment_id": str(g.id), "start_s": _q(a), "end_s": _q(b)})

    shots = [
        {"code": s.code, "start_s": _q(s.start_s), "end_s": _q(s.end_s)}
        for s in data.shots
        if s.start_s is not None and s.end_s is not None
    ]
    ends: list[Decimal] = []
    ends += [s.end_s for s in data.shots if s.end_s is not None]
    ends += [c.end_s for c in data.cues]
    ends += [g.start_s + (g.source_end_s - g.source_start_s) for g in data.segments]
    ends += [s.end_s for s in data.spans]
    ends += [m.time_s for m in data.markers]
    ends += [Decimal(str(v["placed"]["end_s"])) for v in voice if v["placed"]]
    duration = max([data.content_end_s or _ZERO, *ends], default=_ZERO)

    return {
        "duration_s": _q(duration),
        "content_end_s": _q(data.content_end_s),
        "lanes": list(LANES),
        "shots": shots,
        "voice": voice,
        "ducks": ducks,
        "cues": cues,
        "music": {"segments": seg_rows, "audible": audible},
        "spans": [
            {
                "id": str(s.id),
                "kind": s.kind,
                "start_s": _q(s.start_s),
                "end_s": _q(s.end_s),
                "name": s.name,
            }
            for s in sorted(data.spans, key=lambda s: s.start_s)
        ],
        "markers": [
            {
                "id": str(m.id),
                "time_s": _q(m.time_s),
                "kind": m.kind,
                "color": m.color,
                "name": m.name,
                "note": m.note,
                "highlighted": m.highlighted,
            }
            for m in sorted(data.markers, key=lambda m: m.time_s)
        ],
        "mix": {
            "duck_db": _q(mix.duck_db),
            "ramp_before_s": _q(mix.ramp_before_s),
            "ramp_after_s": _q(mix.ramp_after_s),
            "out_ramp_in_s": _q(mix.out_ramp_in_s),
            "out_ramp_out_s": _q(mix.out_ramp_out_s),
            "limiter": float(mix.limiter),
            "voice_lufs": _q(mix.voice_lufs),
            "mix_lufs": _q(mix.mix_lufs),
            "true_peak_db": _q(mix.true_peak_db),
        },
        "to_record": sounds_to_record(data.shots, data.cues, data.extra_sounds),
    }
