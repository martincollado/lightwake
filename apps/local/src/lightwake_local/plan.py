# SPDX-License-Identifier: AGPL-3.0-or-later
"""Pure planning functions for the animatic (README section 9.2).

Nothing here touches the disk, ffmpeg or Resolve. Times are seconds (float);
frames appear only at the Resolve boundary.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from dataclasses import dataclass, replace
import math

# --- Fixed layout (README 9.2) -------------------------------------------------

VIDEO_TRACK_FRAMES = 1  # V1 frames (vignettes)
VIDEO_TRACK_STOCK = 2  # V2 stock
AUDIO_TRACK_VOICE = 1  # A1
AUDIO_TRACK_REAL_SOUND = 2  # A2 (effects)
AUDIO_TRACK_AMBIENCE_1 = 3  # A3
AUDIO_TRACK_MUSIC = 4  # A4
AUDIO_TRACK_AMBIENCE_2 = 5  # A5

VIDEO_TRACK_NAMES = {VIDEO_TRACK_FRAMES: "V1 Frames", VIDEO_TRACK_STOCK: "V2 Stock"}
AUDIO_TRACK_NAMES = {
    AUDIO_TRACK_VOICE: "A1 Voice",
    AUDIO_TRACK_REAL_SOUND: "A2 Real sound",
    AUDIO_TRACK_AMBIENCE_1: "A3 Ambience 1",
    AUDIO_TRACK_MUSIC: "A4 Music",
    AUDIO_TRACK_AMBIENCE_2: "A5 Ambience 2",
}

TAIL_S = 2.0  # tail added to every frame clip to fit the cut
ZOOM_AMOUNT = 0.04
OUT_WIDTH, OUT_HEIGHT = 1920, 1080
WORK_WIDTH, WORK_HEIGHT = 3840, 2160


def fmt(x: float) -> str:
    """Compact, deterministic number formatting for ffmpeg expressions."""
    s = f"{x:.6f}".rstrip("0").rstrip(".")
    return "0" if s in ("", "-0") else s


# --- Frames <-> seconds ----------------------------------------------------------


def seconds_to_frames(seconds: float, fps: float) -> int:
    return round(seconds * fps)


def frames_to_seconds(frames: int, fps: float) -> float:
    return frames / fps


def end_frame(start: int, duration_frames: int) -> int:
    """Value passed as ``endFrame`` to Resolve's AppendToTimeline.

    ``endFrame`` is EXCLUSIVE: ``startFrame=0, endFrame=49`` places 49 frames (measured against
    Resolve Studio 21.2, video, audio-only and both, 25 fps clips). The original scripts passed
    ``start + duration - 1`` and every clip came out one frame short. Single place for the rule.
    """
    return start + duration_frames


def source_frames_for(timeline_frames: int, timeline_fps: float, source_fps: float) -> int:
    """Source frames to ask for so a clip of another rate fills `timeline_frames`.

    Resolve converts the source span to timeline frames rounding DOWN (30 fps source on a 25 fps
    timeline: 29 frames -> 24, 30 -> 25; 50 fps on 25: 3 -> 1; never less than 1), so the span is
    rounded UP here.
    """
    return max(1, math.ceil(timeline_frames * source_fps / timeline_fps - 1e-9))


def marker_frame(time_s: float, fps: float) -> int:
    return seconds_to_frames(time_s, fps)


@dataclass(frozen=True)
class AppendItem:
    """One clip to append to the timeline (frames relative to timeline start)."""

    path: str
    media_type: int | None  # 1 = video only, 2 = audio only (Resolve mediaType); None = both
    track_index: int
    record_frame: int
    start_frame: int  # source in-point
    end_frame: int
    duration_frames: int
    color: str | None = None
    lut: str | None = None
    # None: `start_frame`/`end_frame` count timeline frames and the adapter converts them to the
    # clip's own rate. Set: they are already source frames at that rate (conform probes them).
    source_fps: float | None = None

    def as_dict(self) -> dict[str, object]:
        return {
            "path": self.path,
            "media_type": self.media_type,
            "track_index": self.track_index,
            "record_frame": self.record_frame,
            "start_frame": self.start_frame,
            "end_frame": self.end_frame,
            "duration_frames": self.duration_frames,
            "color": self.color,
            "lut": self.lut,
            "source_fps": self.source_fps,
        }


def append_item(
    path: str,
    *,
    media_type: int,
    track_index: int,
    record_start_s: float,
    duration_s: float,
    fps: float,
    source_start_s: float = 0.0,
    color: str | None = None,
    lut: str | None = None,
    record_end_s: float | None = None,
) -> AppendItem:
    """`record_end_s` makes the length the difference between the rounded boundaries, so a run of
    clips on one track neither gaps nor overlaps (Resolve trims the head of an overlapping clip)."""
    record_frame = seconds_to_frames(record_start_s, fps)
    if record_end_s is not None:
        duration_frames = max(1, seconds_to_frames(record_end_s, fps) - record_frame)
    else:
        duration_frames = max(1, seconds_to_frames(duration_s, fps))
    start = seconds_to_frames(source_start_s, fps)
    return AppendItem(
        path=path,
        media_type=media_type,
        track_index=track_index,
        record_frame=record_frame,
        start_frame=start,
        end_frame=end_frame(start, duration_frames),
        duration_frames=duration_frames,
        color=color,
        lut=lut,
    )


FIRST_EXTRA_TRACK = {"video": 3, "audio": 6}  # after V1-V2 and A1-A5


def spread_overlaps(
    items: Sequence[AppendItem],
) -> tuple[list[AppendItem], dict[str, dict[int, str]]]:
    """Move a clip that overlaps an earlier one on its track to an extra track.

    Resolve cannot stack clips on one track: the head of an overlapping clip is trimmed and a
    clip inside another one is dropped (the call even returns it). A punch-in sits over its
    mother take, and two effects can overlap, so the later clip goes to the first free extra track
    (A6, A7, ... and V3, V4, ...). Returns the items in their original order and the names of
    the extra tracks used, `{"video": {3: "V3 Extra"}, "audio": {6: "A6 Extra"}}`.
    """
    order = sorted(range(len(items)), key=lambda i: (items[i].record_frame, i))
    busy_until: dict[tuple[str, int], int] = {}
    out = list(items)
    names: dict[str, dict[int, str]] = {"video": {}, "audio": {}}
    for i in order:
        it = items[i]
        kind = "video" if it.media_type == 1 else "audio"
        end = it.record_frame + it.duration_frames
        track = it.track_index
        while busy_until.get((kind, track), 0) > it.record_frame:
            track = FIRST_EXTRA_TRACK[kind] if track < FIRST_EXTRA_TRACK[kind] else track + 1
        busy_until[(kind, track)] = end
        if track != it.track_index:
            out[i] = replace(it, track_index=track)
            names[kind][track] = f"{'V' if kind == 'video' else 'A'}{track} Extra"
    return out, names


# --- Step 1: frame clips -----------------------------------------------------------


def frame_clip_frames(start_s: float, end_s: float, fps: float) -> int:
    """Shot duration in frames plus the 2 s tail."""
    return round((end_s - start_s) * fps) + round(TAIL_S * fps)


def zoompan_filter(index: int, frames: int, fps: float) -> str:
    """Zoompan alternating 1 -> 1.04 (even index) and 1.04 -> 1 (odd index)."""
    last = max(frames - 1, 1)
    if index % 2 == 0:
        z = f"1+{fmt(ZOOM_AMOUNT)}*on/{last}"
    else:
        z = f"{fmt(1 + ZOOM_AMOUNT)}-{fmt(ZOOM_AMOUNT)}*on/{last}"
    return (
        f"scale={WORK_WIDTH}:{WORK_HEIGHT}:force_original_aspect_ratio=increase,"
        f"crop={WORK_WIDTH}:{WORK_HEIGHT},"
        f"zoompan=z='{z}':x='iw/2-(iw/zoom/2)':y='ih/2-(ih/zoom/2)'"
        f":d={frames}:s={OUT_WIDTH}x{OUT_HEIGHT}:fps={fmt(fps)},"
        "format=yuv422p10le"
    )


def frame_clip_args(src: str, dst: str, index: int, frames: int, fps: float) -> list[str]:
    """ffmpeg arguments (without the binary) for one frame clip (ProRes 422 Proxy)."""
    return [
        "-y",
        "-i",
        src,
        "-vf",
        zoompan_filter(index, frames, fps),
        "-frames:v",
        str(frames),
        "-r",
        fmt(fps),
        "-c:v",
        "prores_ks",
        "-profile:v",
        "0",
        "-pix_fmt",
        "yuv422p10le",
        dst,
    ]


# --- Step 3: voice placement --------------------------------------------------------


def hole(shots: Sequence[tuple[float, float]]) -> tuple[float, float]:
    """Hole of a voice block: min start .. max end of its shots."""
    if not shots:
        raise ValueError("a voice block needs at least one shot")
    return min(s for s, _ in shots), max(e for _, e in shots)


def place_voice(
    hole_start: float, hole_end: float, duration_s: float, lead_s: float | None
) -> float:
    """Start time of a voice take inside its hole.

    With a J-cut (`lead_s` truthy) the voice enters `lead_s` before the hole;
    otherwise it is offset by a third of the slack:
    `hole.start + max(0, (hole - duration) / 3)`.
    """
    if lead_s:
        return hole_start - lead_s
    return hole_start + max(0.0, ((hole_end - hole_start) - duration_s) / 3)


# --- Step 5: ducking envelope ---------------------------------------------------------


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


def sample_envelope(
    envelope: Callable[[float], float], duration_s: float, rate_hz: int = 1000
) -> list[float]:
    """Sample the envelope at `rate_hz` (1 kHz by default) from t = 0."""
    n = round(duration_s * rate_hz)
    return [envelope(i / rate_hz) for i in range(n)]


# --- Step 6: sound cues -----------------------------------------------------------------


def cue_gain_db(target_lufs: float, measured_lufs: float, max_gain_db: float) -> float:
    """Gain to reach the target loudness, boost capped at `max_gain_db`."""
    return min(target_lufs - measured_lufs, max_gain_db)


def assign_ambience_tracks(spans: Sequence[tuple[float, float]]) -> list[int]:
    """Audio track per ambience span, alternating A3/A5 when they overlap.

    Spans are processed in start order; A3 is used if A3's last end <= start,
    else A5. Returns tracks in the INPUT order.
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


def cue_filter(gain_db: float, duration_s: float, fade_in_s: float, fade_out_s: float) -> str:
    """Premixed cue: gain and fades baked in (Resolve cannot set clip volume)."""
    parts = [f"volume={fmt(gain_db)}dB"]
    if fade_in_s > 0:
        parts.append(f"afade=t=in:st=0:d={fmt(fade_in_s)}")
    if fade_out_s > 0:
        parts.append(f"afade=t=out:st={fmt(max(0.0, duration_s - fade_out_s))}:d={fmt(fade_out_s)}")
    return ",".join(parts)


# --- Step 4: music arrangement --------------------------------------------------------------


@dataclass(frozen=True)
class SegmentSpec:
    source_start_s: float
    source_end_s: float
    start_s: float
    gain_db: float = 0.0
    fade_in_s: float = 0.0
    fade_out_s: float = 0.0


def music_arrangement_graph(segments: Sequence[SegmentSpec], content_end_s: float) -> str:
    """filter_complex for the arrangement: one input per segment, mixed and trimmed."""
    if not segments:
        raise ValueError("no music segments")
    chains: list[str] = []
    for i, seg in enumerate(segments):
        dur = seg.source_end_s - seg.source_start_s
        parts = [
            f"atrim=start={fmt(seg.source_start_s)}:end={fmt(seg.source_end_s)}",
            "asetpts=PTS-STARTPTS",
            f"volume={fmt(seg.gain_db)}dB",
        ]
        if seg.fade_in_s > 0:
            parts.append(f"afade=t=in:st=0:d={fmt(seg.fade_in_s)}")
        if seg.fade_out_s > 0:
            parts.append(
                f"afade=t=out:st={fmt(max(0.0, dur - seg.fade_out_s))}:d={fmt(seg.fade_out_s)}"
            )
        ms = round(seg.start_s * 1000)
        parts.append(f"adelay={ms}|{ms}")
        chains.append(f"[{i}:a]" + ",".join(parts) + f"[s{i}]")
    labels = "".join(f"[s{i}]" for i in range(len(segments)))
    chains.append(
        f"{labels}amix=inputs={len(segments)}:normalize=0:duration=longest,"
        f"atrim=0:{fmt(content_end_s)}[out]"
    )
    return ";".join(chains)


def music_bed_graph(limiter: float, sample_rate: int = 48000) -> str:
    """Multiply the arrangement ([0:a]) by the 1 kHz envelope ([1:a]) and limit."""
    return (
        f"[1:a]aresample={sample_rate},pan=stereo|c0=c0|c1=c0[env];"
        "[0:a][env]amultiply[m];"
        f"[m]alimiter=limit={fmt(limiter)}[out]"
    )
