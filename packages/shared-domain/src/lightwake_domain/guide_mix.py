# SPDX-License-Identifier: AGPL-3.0-or-later
"""The reference mix of the shooting guide (spec §9.1, step 3): what plays when, as pure data.

`build_plan` turns the audio timeline view (`services.audio.timeline`: the same placement of the
voice, the same music segments, ducking windows, spans and cues the app shows in E15) into a
`MixPlan`: a list of events plus the ducking envelope. The worker renders it with ffmpeg
(`lightwake_worker.media_mix`); nothing here runs a codec, so it is tested without one.

Nothing is re-derived: voice windows come from `voice_cues` (through the view), the envelope is
`audio.Envelope` (the tested one, sampled at 1 kHz like runner step 5), cue gain is the view's
`cue_gain_db`. The plan is hashed (`cache_key`) over the sha256 of every source file and every
parameter, so the mix is rebuilt only when something it depends on changes.

Levels (decided here, README §9.1):

- voice plays from its listening rendition (ADR-028, already at -16 LUFS) shifted to the project's
  `voice_lufs` if set; without a rendition, from the original with its measured loudness (an
  unmeasured original plays as it is);
- music and cues play from the originals with the gain the app shows (segment gain; cue gain
  from its measured loudness, boost capped);
- the whole mix is normalised to the project's mix loudness and true peak, as runner step 9.
"""

from array import array
from collections.abc import Sequence
from dataclasses import dataclass, field, replace
import hashlib
import json
import math
from typing import Any, Final

from lightwake_domain import audio, derivatives

VERSION: Final = 1  # bump when the plan, the graph or the encoder settings change
SAMPLE_RATE: Final = 48_000
ENVELOPE_HZ: Final = 1000
CHANNELS: Final = 1  # mono: a reference to hear on location, half the bytes
CODEC: Final = "aac"  # AAC-LC in MP4: every phone plays it; Ogg Opus is only recent on iOS
# Bitrates tried in order until the file fits the cap. 64 kb/s mono is ~0.48 MB per minute, so a
# 6 minute guide mix is ~2.9 MB (3.8 MB as base64, inside the HTML).
BITRATE_LADDER_K: Final = (64, 48, 40, 32)
# Encoded bytes allowed inside the guide (the base64 data URI is a third bigger). 4 MB is ~8.7
# minutes at 64 kb/s and ~17 minutes at 32 kb/s; past that the guide ships without sound.
MAX_BYTES: Final = 4_000_000
PUNCH_FADE_S: Final = 0.01  # crossfade at the edges of a punch-in (README §8.1)

LANE_VOICE: Final = "voice"
LANE_MUSIC: Final = "music"
LANE_CUE: Final = "cue"


@dataclass(frozen=True)
class Source:
    """The file an asset of the timeline is decoded from."""

    read_id: str  # the asset whose bytes are decoded (an original or its rendition)
    sha256: str
    lufs: float | None = None  # loudness of THAT file; None = unmeasured
    duration_s: float | None = None
    rendition: bool = False


@dataclass(frozen=True)
class Event:
    lane: str
    label: str  # V3, V3.2, a piece name, C1: what the golden test reads
    source: str  # Source.read_id
    sha256: str
    start_s: float  # where it plays on the guide's clock
    src_in_s: float  # where in the file it starts playing
    length_s: float | None  # None: to the end of the file
    gain_db: float
    fade_in_s: float = 0.0
    fade_out_s: float = 0.0
    loop: bool = False
    mute: tuple[tuple[float, float], ...] = ()  # file-relative ranges silenced (a punched mother)


@dataclass(frozen=True)
class MixPlan:
    duration_s: float
    events: tuple[Event, ...]
    voices: tuple[tuple[float, float, float], ...]  # ducking windows (start, end, dB)
    no_music: tuple[tuple[float, float], ...]
    ramp_before_s: float
    ramp_after_s: float
    out_in_s: float
    out_out_s: float
    limiter: float
    mix_lufs: float
    true_peak_db: float

    def envelope(self) -> audio.Envelope:
        return audio.Envelope(
            voices=tuple(audio.DuckVoice(a, b, db) for a, b, db in self.voices),
            no_music=tuple(audio.Span(a, b) for a, b in self.no_music),
            ramp_before_s=self.ramp_before_s,
            ramp_after_s=self.ramp_after_s,
            out_in_s=self.out_in_s,
            out_out_s=self.out_out_s,
        )

    def lane(self, lane: str) -> tuple[Event, ...]:
        return tuple(e for e in self.events if e.lane == lane)

    def to_dict(self) -> dict[str, Any]:
        return {
            "version": VERSION,
            "rate": SAMPLE_RATE,
            "channels": CHANNELS,
            "codec": CODEC,
            "ladder": list(BITRATE_LADDER_K),
            "max_bytes": MAX_BYTES,
            "duration_s": self.duration_s,
            "events": [
                {
                    "lane": e.lane,
                    "label": e.label,
                    "sha256": e.sha256,
                    "start_s": e.start_s,
                    "src_in_s": e.src_in_s,
                    "length_s": e.length_s,
                    "gain_db": e.gain_db,
                    "fade_in_s": e.fade_in_s,
                    "fade_out_s": e.fade_out_s,
                    "loop": e.loop,
                    "mute": [list(m) for m in e.mute],
                }
                for e in self.events
            ],
            "voices": [list(v) for v in self.voices],
            "no_music": [list(s) for s in self.no_music],
            "ramps": [self.ramp_before_s, self.ramp_after_s, self.out_in_s, self.out_out_s],
            "limiter": self.limiter,
            "target": [self.mix_lufs, self.true_peak_db],
        }


def cache_key(plan: MixPlan) -> str:
    """The content hash of everything the rendered file depends on (sources by sha256, never by
    id: the same bytes under another asset id still hit the cache)."""
    blob = json.dumps(plan.to_dict(), sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(blob.encode()).hexdigest()


def _f(value: Any, default: float = 0.0) -> float:
    return default if value is None else float(value)


def voice_gain_db(target_lufs: float | None, source: Source) -> float:
    """Gain that puts a voice file at the voice level: the project's `voice_lufs`, or the listening
    level a rendition already has. An unmeasured original plays as it is."""
    target = derivatives.LISTEN_LUFS if target_lufs is None else target_lufs
    if source.rendition:
        return round(target - derivatives.LISTEN_LUFS, 3)
    if source.lufs is None:
        return 0.0
    return round(target - source.lufs, 3)


def build_plan(
    view: dict[str, Any], sources: dict[str, Source], duration_s: float
) -> MixPlan | None:
    """The plan from the E15 view and the files behind its assets; `None` when nothing sounds.

    Anything that starts at or after `duration_s` is dropped and what crosses it is cut: the mix is
    exactly as long as the guide's clock, so the audio never ends before the animatic does.
    """
    mix = view["mix"]
    alternatives = {b["code"] for b in view["voice"] if b.get("alternative_of")}
    voice_target = mix.get("voice_lufs")
    events: list[Event] = []

    def add(e: Event) -> None:
        if e.start_s >= duration_s:
            return
        length = e.length_s
        if length is not None and e.start_s + length > duration_s:
            length = duration_s - e.start_s
        events.append(replace(e, length_s=length))

    # --- voice: the clips the placement chose, punch-ins over their mother ---
    clips: list[tuple[str, dict[str, Any]]] = []
    for block in view["voice"]:
        if block.get("alternative_of"):
            continue  # an alternative reading never plays in the animatic
        clips += [(block["code"], c) for c in block["clips"] if c["asset_id"] in sources]
    mother_start = {c["take_id"]: _f(c["file_start_s"]) for _, c in clips if not c.get("punch_of")}
    punches: dict[str, list[tuple[float, float]]] = {}
    for _, c in clips:
        parent = c.get("punch_of")
        if parent and parent in mother_start:
            punches.setdefault(parent, []).append(
                (_f(c["start_s"]) - mother_start[parent], _f(c["end_s"]) - mother_start[parent])
            )
    for code, c in clips:
        src = sources[c["asset_id"]]
        gain = voice_gain_db(_f(voice_target) if voice_target is not None else None, src)
        label = c["cue"] or code
        if c.get("punch_of"):
            start, end, file_start = _f(c["start_s"]), _f(c["end_s"]), _f(c["file_start_s"])
            length = max(end - start, 0.0)
            fade = min(PUNCH_FADE_S, length / 2)
            add(
                Event(
                    LANE_VOICE,
                    f"{label}*",
                    src.read_id,
                    src.sha256,
                    start,
                    start - file_start,
                    length,
                    gain,
                    fade,
                    fade,
                )
            )
        else:
            # only the voice window plus its handle plays, never the pre-roll or the tail of the
            # file (`voice_cues.voice_source_window`); older views without the fields play it all
            file_start = _f(c["file_start_s"])
            src_in = _f(c.get("src_in_s"))
            length = c.get("src_length_s")
            # the punched ranges are file-relative; the event plays from `src_in`
            mutes = tuple(
                (max(a - src_in, 0.0), max(b - src_in, 0.0))
                for a, b in sorted(punches.get(c["take_id"], ()))
                if b > src_in
            )
            add(
                Event(
                    LANE_VOICE,
                    label,
                    src.read_id,
                    src.sha256,
                    file_start + src_in,
                    src_in,
                    None if length is None else _f(length),
                    gain,
                    _f(c.get("fade_in_s")),
                    _f(c.get("fade_out_s")),
                    mute=mutes,
                )
            )

    # --- music: the active piece's segments (the envelope makes the NO_MUSIC spans silent) ---
    for seg in view["music"]["segments"]:
        if seg["asset_id"] not in sources:
            continue
        src = sources[seg["asset_id"]]
        length = _f(seg["source_end_s"]) - _f(seg["source_start_s"])
        add(
            Event(
                LANE_MUSIC,
                seg["piece"],
                src.read_id,
                src.sha256,
                _f(seg["start_s"]),
                _f(seg["source_start_s"]),
                length,
                _f(seg["gain_db"]),
                _f(seg["fade_in_s"]),
                _f(seg["fade_out_s"]),
            )
        )

    # --- sound cues that have audio: leveled to their target, looped when shorter ---
    for cue in view["cues"]:
        if not cue["asset_id"] or cue["asset_id"] not in sources:
            continue
        src = sources[cue["asset_id"]]
        length = _f(cue["end_s"]) - _f(cue["start_s"])
        # no measured loudness: the app shows no gain, the mix plays the file as it is
        gain = _f(cue["gain_db"])
        add(
            Event(
                LANE_CUE,
                cue["code"],
                src.read_id,
                src.sha256,
                _f(cue["start_s"]),
                0.0,
                length,
                gain,
                _f(cue["fade_in_s"]),
                _f(cue["fade_out_s"]),
                loop=src.duration_s is not None and src.duration_s < length,
            )
        )

    if not events:
        return None
    events.sort(key=lambda e: (e.start_s, e.lane, e.label))
    return MixPlan(
        duration_s=float(duration_s),
        events=tuple(events),
        voices=tuple(
            (_f(d["start_s"]), _f(d["end_s"]), _f(d["duck_db"]))
            for d in view.get("ducks", ())
            if d.get("block") not in alternatives
        ),
        no_music=tuple(
            (_f(s["start_s"]), _f(s["end_s"])) for s in view["spans"] if s["kind"] == "no_music"
        ),
        ramp_before_s=_f(mix["ramp_before_s"]),
        ramp_after_s=_f(mix["ramp_after_s"]),
        out_in_s=_f(mix["out_ramp_in_s"]),
        out_out_s=_f(mix["out_ramp_out_s"]),
        limiter=_f(mix["limiter"], 0.89),
        mix_lufs=_f(mix["mix_lufs"], -16.0),
        true_peak_db=_f(mix["true_peak_db"], -1.5),
    )


def sample_envelope(plan: MixPlan, rate_hz: int = ENVELOPE_HZ) -> array[float]:
    """The music gain over the whole guide, sampled like runner step 5 (1 kHz from t = 0)."""
    envelope = plan.envelope()
    n = round(plan.duration_s * rate_hz)
    return array("f", (envelope(i / rate_hz) for i in range(n)))


def timeline(plan: MixPlan) -> list[dict[str, Any]]:
    """What plays when, with its gain: the readable form of the plan (the golden test reads this)."""
    return [
        {
            "lane": e.lane,
            "label": e.label,
            "from_s": round(e.start_s, 3),
            "to_s": None if e.length_s is None else round(e.start_s + e.length_s, 3),
            "gain_db": round(e.gain_db, 2),
            "fade": [e.fade_in_s, e.fade_out_s],
            "src_in_s": round(e.src_in_s, 3),
            "loop": e.loop,
        }
        for e in plan.events
    ]


# --- ffmpeg graph (pure string building; the worker runs it) --------------------------------------


def _t(value: float) -> str:
    return f"{value:.3f}".rstrip("0").rstrip(".") or "0"


def _event_chain(e: Event) -> str:
    parts = []
    if e.length_s is not None or e.src_in_s:
        end = "" if e.length_s is None else f":end={_t(e.src_in_s + e.length_s)}"
        parts.append(f"atrim=start={_t(e.src_in_s)}{end}")
    parts += ["asetpts=PTS-STARTPTS", f"aresample={SAMPLE_RATE}", "aformat=channel_layouts=mono"]
    if e.gain_db:
        parts.append(f"volume={_t(e.gain_db)}dB")
    for a, b in e.mute:
        parts.append(f"volume=0:enable='between(t,{_t(a)},{_t(b)})'")
    if e.fade_in_s > 0:
        parts.append(f"afade=t=in:st=0:d={_t(e.fade_in_s)}")
    if e.fade_out_s > 0 and e.length_s is not None:
        parts.append(
            f"afade=t=out:st={_t(max(0.0, e.length_s - e.fade_out_s))}:d={_t(e.fade_out_s)}"
        )
    parts.append(f"adelay={round(e.start_s * SAMPLE_RATE)}S:all=1")
    return ",".join(parts)


def build_graph(plan: MixPlan) -> tuple[str, int]:
    """`filter_complex` for the whole mix and the index of the envelope input.

    Inputs are the events in plan order (one `-i` each, so a piece cut into segments is opened once
    per segment, as the runner does) and the 1 kHz envelope last. Music goes through the envelope
    and the limiter; voice and cues join it as they are; the result is exactly `duration_s` long.
    """
    chains: list[str] = []
    voice_like: list[str] = []
    music: list[str] = []
    for i, e in enumerate(plan.events):
        label = f"e{i}"
        chains.append(f"[{i}:a]{_event_chain(e)}[{label}]")
        (music if e.lane == LANE_MUSIC else voice_like).append(f"[{label}]")
    env_index = len(plan.events)
    final = list(voice_like)
    if music:
        chains.append(f"{''.join(music)}amix=inputs={len(music)}:normalize=0:duration=longest[arr]")
        chains.append(
            f"[{env_index}:a]aresample={SAMPLE_RATE},aformat=sample_fmts=fltp:channel_layouts=mono[env]"
        )
        chains.append("[arr]aformat=sample_fmts=fltp:channel_layouts=mono[arrf]")
        chains.append("[arrf][env]amultiply[mult]")
        chains.append(f"[mult]alimiter=limit={_t(plan.limiter)}[bed]")
        final.append("[bed]")
    d = _t(plan.duration_s)
    chains.append(
        f"{''.join(final)}amix=inputs={len(final)}:normalize=0:duration=longest,"
        f"apad=whole_dur={d},atrim=0:{d},asetpts=PTS-STARTPTS[out]"
    )
    return ";".join(chains), env_index


def inputs_for(plan: MixPlan) -> list[Sequence[str]]:
    """Per-event input options (everything before `-i`): looped cues repeat their file."""
    return [("-stream_loop", "-1") if e.loop else () for e in plan.events]


@dataclass(frozen=True)
class Rendered:
    data: bytes
    mime: str
    duration_s: float
    bitrate_k: int
    lufs: float | None = None
    true_peak_db: float | None = None
    extra: dict[str, Any] = field(default_factory=dict)


def estimate_bytes(duration_s: float, bitrate_k: int) -> int:
    return math.ceil(duration_s * bitrate_k * 1000 / 8)


def bitrate_for(duration_s: float) -> int | None:
    """The first bitrate of the ladder whose estimate fits the cap; None when none does."""
    for k in BITRATE_LADDER_K:
        if estimate_bytes(duration_s, k) <= MAX_BYTES:
            return k
    return None
