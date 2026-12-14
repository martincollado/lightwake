# SPDX-License-Identifier: AGPL-3.0-or-later
"""Resolve package manifest (schema) and the ordered plan of steps 1 to 9."""

from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field

from lightwake_local import plan as pl

PACKAGE_FORMAT = "lightwake-resolve-package/1"
MEDIA_FOLDERS = ("Frames", "Voice", "Sound", "Music", "Stock")
STEP_ORDER = ("1", "2", "2b", "3", "4", "5", "6", "7", "8", "9")


# --- Manifest schema ----------------------------------------------------------------


class _M(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)


class AssetRef(_M):
    """A media file: downloaded from `url`, or used in place if `local_path` is set."""

    url: str | None = None
    local_path: str | None = None
    name: str | None = None


class ShotIn(_M):
    code: str
    start_s: float
    end_s: float
    frame: AssetRef | None = None


class VoiceTakeIn(_M):
    duration_s: float
    asset: AssetRef


class VoiceClipIn(_M):
    """One recorded or generated take placed on A1 at an absolute project time."""

    cue: str | None = None
    take_number: int | None = None
    asset: AssetRef
    file_start_s: float
    speech_start_s: float | None = None
    speech_end_s: float | None = None
    duration_s: float
    placement: Literal["measured", "rule"] = "measured"
    lossy: bool = False
    latency_estimated: bool = False
    needs_review: bool = False
    punch_of: int | None = None
    # punch-in child: the piece of its own file that sounds (seconds from its file start)
    trim_in_s: float | None = None
    trim_out_s: float | None = None
    # a whole take plays only its voice window plus a handle, never the pre-roll or the tail of
    # the file (None in older manifests: the whole file plays)
    src_in_s: float | None = None
    src_length_s: float | None = None
    fade_in_s: float = 0.0
    fade_out_s: float = 0.0

    @property
    def windowed(self) -> bool:
        return (
            self.trim_in_s is None and self.src_in_s is not None and self.src_length_s is not None
        )


class VoiceBlockIn(_M):
    code: str
    shot_codes: list[str]
    lead_s: float | None = None
    duck_db: float | None = None
    take: VoiceTakeIn | None = None
    clips: list[VoiceClipIn] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class CueIn(_M):
    code: str
    kind: Literal["effect", "ambience", "room_tone"]
    name: str = ""
    asset: AssetRef | None = None
    start_s: float
    end_s: float
    target_lufs: float = -36.0
    max_gain_db: float = 12.0
    fade_in_s: float = 1.0
    fade_out_s: float = 1.0


class MusicSegmentIn(_M):
    asset: AssetRef
    source_start_s: float
    source_end_s: float
    start_s: float
    gain_db: float = 0.0
    fade_in_s: float = 0.0
    fade_out_s: float = 0.0


class MixSettingsIn(_M):
    duck_db: float = -11.0
    ramp_before_s: float = 2.5
    ramp_after_s: float = 3.0
    out_ramp_in_s: float = 2.0
    out_ramp_out_s: float = 2.5
    limiter: float = 0.89
    voice_lufs: float | None = None
    mix_lufs: float = -16.0
    true_peak_db: float = -1.5


class MixSpanIn(_M):
    kind: Literal["no_music", "real_sound_only", "silence"]
    start_s: float
    end_s: float
    name: str | None = None


class MarkerIn(_M):
    time_s: float
    color: str = "Blue"
    name: str
    note: str | None = None
    highlighted: bool = False
    long_text: str | None = None


class StockUseIn(_M):
    shot_code: str
    asset: AssetRef
    source_start_s: float = 0.0
    start_s: float
    end_s: float
    lut: AssetRef | None = None


class PackageManifest(_M):
    format: Literal["lightwake-resolve-package/1"] = PACKAGE_FORMAT
    package_id: str
    project: str | None = None
    project_name: str
    version: int = 1
    fps: float
    content_end_s: float
    shots: list[ShotIn]
    voice_blocks: list[VoiceBlockIn] = Field(default_factory=list)
    cues: list[CueIn] = Field(default_factory=list)
    music_segments: list[MusicSegmentIn] = Field(default_factory=list)
    mix: MixSettingsIn = Field(default_factory=MixSettingsIn)
    spans: list[MixSpanIn] = Field(default_factory=list)
    markers: list[MarkerIn] = Field(default_factory=list)
    stock_uses: list[StockUseIn] = Field(default_factory=list)

    @property
    def timeline_name(self) -> str:
        return f"Animatic v{self.version}"


# --- Actions -----------------------------------------------------------------------------


@dataclass(frozen=True)
class DownloadAction:
    label: str
    url: str
    dest: str


@dataclass(frozen=True)
class FfmpegAction:
    label: str
    args: list[str]  # without the binary
    outputs: list[str] = field(default_factory=list)


@dataclass(frozen=True)
class MeasureAction:
    """Measure integrated LUFS (ebur128) and store it in the run context."""

    label: str
    src: str
    key: str
    start_s: float | None = None
    duration_s: float | None = None


@dataclass(frozen=True)
class LevelAction:
    """Level `src` to `target_lufs` (measured under `key`) and write `dst`."""

    label: str
    src: str
    dst: str
    key: str
    target_lufs: float
    max_gain_db: float | None = None
    duration_s: float | None = None  # loop (-stream_loop) and trim to this length
    fade_in_s: float = 0.0
    fade_out_s: float = 0.0


@dataclass(frozen=True)
class WriteJsonAction:
    label: str
    path: str
    data: Any


@dataclass(frozen=True)
class WriteEnvelopeAction:
    label: str
    path: str  # raw float32 little-endian, mono, 1 kHz
    envelope: pl.Envelope
    duration_s: float
    rate_hz: int = 1000


@dataclass(frozen=True)
class ResolveAction:
    label: str
    op: str
    params: dict[str, Any]


Action = (
    DownloadAction
    | FfmpegAction
    | MeasureAction
    | LevelAction
    | WriteJsonAction
    | WriteEnvelopeAction
    | ResolveAction
)


@dataclass
class Step:
    id: str
    title: str
    actions: list[Action] = field(default_factory=list)
    needs_resolve: bool = False


@dataclass
class PackagePlan:
    manifest: PackageManifest
    workdir: str
    steps: list[Step]
    warnings: list[str] = field(default_factory=list)
    report_pairs: list[tuple[str, str, str]] = field(default_factory=list)  # label, key_a, key_b

    def select(self, ids: list[str] | None) -> list[Step]:
        if not ids:
            return list(self.steps)
        unknown = set(ids) - {s.id for s in self.steps}
        if unknown:
            raise ValueError(f"unknown steps: {sorted(unknown)}")
        return [s for s in self.steps if s.id in ids]

    @property
    def needs_resolve(self) -> bool:
        return any(s.needs_resolve for s in self.steps)

    @property
    def reference_mix(self) -> str | None:
        """Where step 9 writes the reference mix (None when there was nothing to mix)."""
        for step in self.steps:
            if step.id != "9":
                continue
            for a in step.actions:
                if isinstance(a, FfmpegAction) and a.label == "reference mix":
                    return a.outputs[0]
        return None


@dataclass(frozen=True)
class PlacedVoice:
    code: str
    start_s: float
    end_s: float
    duration_s: float
    duck_db: float
    path: str
    # Voice window for ducking when it differs from the whole file (clips only).
    win_start_s: float | None = None
    win_end_s: float | None = None
    cue: str | None = None
    take_number: int | None = None


# --- Builder ---------------------------------------------------------------------------------

PUNCH_FADE_S = 0.01  # crossfade at the edges of a punch-in (spec §8.1)


def _punch_windows(clips: list[VoiceClipIn]) -> dict[int, list[tuple[float, float]]]:
    """For each mother clip (by index), the ranges of HER file that her punch-in children replace."""
    out: dict[int, list[tuple[float, float]]] = {}
    mothers = {
        (c.cue, c.take_number): i
        for i, c in enumerate(clips)
        if c.punch_of is None and c.take_number is not None
    }
    for child in clips:
        if child.punch_of is None or child.trim_in_s is None or child.trim_out_s is None:
            continue
        i = mothers.get((child.cue, child.punch_of))
        if i is None:
            continue
        shift = child.file_start_s - clips[i].file_start_s
        out.setdefault(i, []).append((shift + child.trim_in_s, shift + child.trim_out_s))
    return out


def _clip_filters(clip: VoiceClipIn, muted: list[tuple[float, float]]) -> list[str]:
    """ffmpeg filters for one clip: a child keeps only its range with short fades; a mother goes
    silent where her children sound. The original is never touched: this works on a copy."""
    if clip.trim_in_s is not None and clip.trim_out_s is not None:
        length = max(clip.trim_out_s - clip.trim_in_s, 0.0)
        fade = min(PUNCH_FADE_S, length / 2)
        return [
            f"atrim=start={clip.trim_in_s:.3f}:end={clip.trim_out_s:.3f}",
            "asetpts=PTS-STARTPTS",
            f"afade=t=in:d={fade:.3f}",
            f"afade=t=out:st={max(length - fade, 0.0):.3f}:d={fade:.3f}",
        ]
    if clip.windowed:
        assert clip.src_in_s is not None and clip.src_length_s is not None
        a0, length = clip.src_in_s, clip.src_length_s
        out = [f"atrim=start={a0:.3f}:end={a0 + length:.3f}", "asetpts=PTS-STARTPTS"]
        # the punched ranges are file-relative; after the trim time starts at the window
        out += [
            f"volume=0:enable='between(t,{max(a - a0, 0.0):.3f},{max(b - a0, 0.0):.3f})'"
            for a, b in sorted(muted)
            if b > a0
        ]
        if clip.fade_in_s > 0:
            out.append(f"afade=t=in:d={clip.fade_in_s:.3f}")
        if clip.fade_out_s > 0:
            out.append(
                f"afade=t=out:st={max(length - clip.fade_out_s, 0.0):.3f}:d={clip.fade_out_s:.3f}"
            )
        return out
    return [f"volume=0:enable='between(t,{a:.3f},{b:.3f})'" for a, b in sorted(muted)]


def _safe(code: str) -> str:
    return "".join(c if c.isalnum() or c in "-_" else "_" for c in code)


def _safe_filename(name: str) -> str:
    """A file name that keeps its (sanitised) extension, so ffmpeg and Resolve can tell what it
    is. Only the last path component is used."""
    base = name.replace("\\", "/").rsplit("/", 1)[-1]
    stem, dot, ext = base.rpartition(".")
    if not dot or not stem:
        return _safe(base) or "file"
    ext = "".join(c for c in ext if c.isalnum())[:8]
    return f"{_safe(stem) or 'file'}.{ext}" if ext else _safe(stem) or "file"


def _local_path(path: str) -> str:
    """Absolute, so a manifest value like `-f` or `concat:x` can never be read by ffmpeg as an
    option or a protocol (`-i` takes whatever follows it)."""
    return os.path.abspath(os.path.expanduser(path))


class _Builder:
    def __init__(self, m: PackageManifest, workdir: str) -> None:
        self.m = m
        self.wd = Path(workdir)
        self.warnings: list[str] = []
        self.downloads: list[Action] = []
        self._seen: dict[str, str] = {}

    def p(self, *parts: str) -> str:
        return str(self.wd.joinpath(*parts))

    def asset(self, ref: AssetRef | None, hint: str) -> str | None:
        """Local path for an asset; schedules a download when it is remote."""
        if ref is None:
            return None
        if ref.local_path:
            return _local_path(ref.local_path)
        if not ref.url:
            return None
        if ref.url in self._seen:
            return self._seen[ref.url]
        dest = self.p("assets", f"{len(self._seen):03d}-{_safe_filename(ref.name or hint)}")
        self._seen[ref.url] = dest
        self.downloads.append(DownloadAction(f"download {hint}", ref.url, dest))
        return dest

    def build(self) -> PackagePlan:
        m = self.m
        shots = {s.code: s for s in m.shots}
        steps = [
            self.step1(),
            *self.voice_steps(shots),
            self.step4(),
        ]
        placed = self.placed
        steps += [self.step5(placed), self.step6(), self.step7(), self.step8(shots, placed)]
        steps.append(self.step9(placed))
        steps.insert(
            0,
            Step("0", "Fetch assets", self.downloads),
        )
        # The fetch step is built last (so it knows every asset) but runs first.
        return PackagePlan(m, str(self.wd), steps, self.warnings, self.pairs)

    # step 1
    def step1(self) -> Step:
        m = self.m
        step = Step("1", "Frame clips (ProRes 422 Proxy, zoompan)")
        self.frame_clips: dict[str, tuple[str, float]] = {}
        for i, shot in enumerate(sorted(m.shots, key=lambda s: s.start_s)):
            src = self.asset(shot.frame, f"frame-{shot.code}")
            if src is None:
                self.warnings.append(f"shot {shot.code} has no frame; skipped")
                continue
            frames = pl.frame_clip_frames(shot.start_s, shot.end_s, m.fps)
            dst = self.p("frames", f"{_safe(shot.code)}.mov")
            step.actions.append(
                FfmpegAction(
                    f"frame clip {shot.code}",
                    pl.frame_clip_args(src, dst, i, frames, m.fps),
                    [dst],
                )
            )
            self.frame_clips[shot.code] = (dst, pl.frames_to_seconds(frames, m.fps))
        return step

    # steps 2, 2b, 3
    def voice_steps(self, shots: dict[str, ShotIn]) -> list[Step]:
        m = self.m
        s2 = Step("2", "Voice: WAV 48 kHz stereo")
        s2b = Step("2b", "Level the voice to a common LUFS")
        s3 = Step("3", "Place the voice")
        self.placed: list[PlacedVoice] = []
        self.pairs: list[tuple[str, str, str]] = []
        level = m.mix.voice_lufs
        for blk in m.voice_blocks:
            for w in blk.warnings:
                self.warnings.append(f"voice block {blk.code}: {w}")
            if blk.clips:
                self._voice_clips(blk, s2, s2b, level)
                continue
            if blk.take is None:
                self.warnings.append(f"voice block {blk.code} has no active take; skipped")
                continue
            src = self.asset(blk.take.asset, f"voice-{blk.code}")
            if src is None:
                self.warnings.append(f"voice block {blk.code} take has no asset; skipped")
                continue
            raw = self.p("voice", f"{_safe(blk.code)}.wav")
            s2.actions.append(
                FfmpegAction(
                    f"voice {blk.code} to wav",
                    ["-y", "-i", src, "-ar", "48000", "-ac", "2", "-c:a", "pcm_s24le", raw],
                    [raw],
                )
            )
            final = raw
            if level is not None:
                final = self.p("voice_level", f"{_safe(blk.code)}.wav")
                key = f"voice:{blk.code}"
                s2b.actions.append(MeasureAction(f"measure voice {blk.code}", raw, key))
                s2b.actions.append(LevelAction(f"level voice {blk.code}", raw, final, key, level))
            missing = [c for c in blk.shot_codes if c not in shots]
            if missing:
                raise ValueError(f"voice block {blk.code} references unknown shots {missing}")
            h0, h1 = pl.hole([(shots[c].start_s, shots[c].end_s) for c in blk.shot_codes])
            dur = blk.take.duration_s
            start = pl.place_voice(h0, h1, dur, blk.lead_s)
            self.placed.append(
                PlacedVoice(
                    blk.code,
                    start,
                    start + dur,
                    dur,
                    blk.duck_db if blk.duck_db is not None else m.mix.duck_db,
                    final,
                )
            )
        s3.actions.append(
            WriteJsonAction(
                "write placed voice",
                self.p("voice", "placed.json"),
                [self._placed_row(v) for v in self.placed],
            )
        )
        if level is None:
            s2b.actions = []
            s2b.title += " (skipped: no voice_lufs in mix settings)"
        return [s2, s2b, s3]

    @staticmethod
    def _placed_row(v: PlacedVoice) -> dict[str, Any]:
        row: dict[str, Any] = {
            "code": v.code,
            "start_s": v.start_s,
            "end_s": v.end_s,
            "path": v.path,
        }
        if v.cue is not None or v.take_number is not None:
            row["cue"] = v.cue
            row["take_number"] = v.take_number
        return row

    def _voice_clips(self, blk: VoiceBlockIn, s2: Step, s2b: Step, level: float | None) -> None:
        """Steps 2, 2b, 3 for a block with clips: each clip goes to A1 at its file start;
        punch-in children come after their parent so they sit on top of its range."""
        m = self.m
        duck = blk.duck_db if blk.duck_db is not None else m.mix.duck_db
        ordered = sorted(enumerate(blk.clips), key=lambda ic: (ic[1].punch_of is not None, ic[0]))
        punched = _punch_windows(blk.clips)
        for idx, clip in ordered:
            label = clip.cue or blk.code
            if clip.take_number is not None:
                label = f"{label}.t{clip.take_number}"
            if clip.punch_of is not None:
                label = f"{label}.punch{idx}"
            src = self.asset(clip.asset, f"voice-{label}")
            if src is None:
                self.warnings.append(f"voice clip {label} has no asset; skipped")
                continue
            raw = self.p("voice", f"{_safe(label)}.wav")
            trimmed = clip.trim_in_s is not None and clip.trim_out_s is not None
            filters = _clip_filters(clip, punched.get(idx, []))
            af = ["-af", ",".join(filters)] if filters else []
            s2.actions.append(
                FfmpegAction(
                    f"voice {label} to wav",
                    ["-y", "-i", src, *af, "-ar", "48000", "-ac", "2", "-c:a", "pcm_s24le", raw],
                    [raw],
                )
            )
            final = raw
            if level is not None:
                final = self.p("voice_level", f"{_safe(label)}.wav")
                key = f"voice:{label}"
                s2b.actions.append(MeasureAction(f"measure voice {label}", raw, key))
                s2b.actions.append(LevelAction(f"level voice {label}", raw, final, key, level))
            flags = [
                name
                for name, on in (
                    ("lossy capture", clip.lossy),
                    ("latency estimated", clip.latency_estimated),
                    ("needs review (hole length changed)", clip.needs_review),
                )
                if on
            ]
            if flags:
                self.warnings.append(f"voice clip {label}: {', '.join(flags)}")
            start = clip.file_start_s
            dur = clip.duration_s
            if trimmed:
                assert clip.trim_in_s is not None and clip.trim_out_s is not None
                start = clip.file_start_s + clip.trim_in_s
                dur = clip.trim_out_s - clip.trim_in_s
                win = (start, start + dur)
            elif clip.windowed:
                assert clip.src_in_s is not None and clip.src_length_s is not None
                start = clip.file_start_s + clip.src_in_s
                dur = clip.src_length_s
                if clip.speech_start_s is not None and clip.speech_end_s is not None:
                    win = (
                        clip.file_start_s + clip.speech_start_s,
                        clip.file_start_s + clip.speech_end_s,
                    )
                else:
                    win = (start, start + dur)
            elif clip.speech_start_s is not None and clip.speech_end_s is not None:
                win = (start + clip.speech_start_s, start + clip.speech_end_s)
            else:
                win = (start, start + dur)
            self.placed.append(
                PlacedVoice(
                    label, start, start + dur, dur, duck, final,
                    win[0], win[1], clip.cue, clip.take_number,
                )
            )  # fmt: skip

    # step 4
    def step4(self) -> Step:
        m = self.m
        step = Step("4", "Music arrangement")
        self.arrangement = self.p("music", "arrangement.wav")
        if not m.music_segments:
            step.title += " (skipped: no segments)"
            self.arrangement = ""
            return step
        args = ["-y"]
        specs = []
        for i, seg in enumerate(m.music_segments):
            path = self.asset(seg.asset, f"music-{i}")
            if path is None:
                raise ValueError(f"music segment {i} has no asset")
            args += ["-i", path]
            specs.append(
                pl.SegmentSpec(
                    seg.source_start_s,
                    seg.source_end_s,
                    seg.start_s,
                    seg.gain_db,
                    seg.fade_in_s,
                    seg.fade_out_s,
                )
            )
        args += [
            "-filter_complex",
            pl.music_arrangement_graph(specs, m.content_end_s),
            "-map",
            "[out]",
            "-ar",
            "48000",
            "-ac",
            "2",
            "-c:a",
            "pcm_s24le",
            self.arrangement,
        ]
        step.actions.append(FfmpegAction("music arrangement", args, [self.arrangement]))
        return step

    # step 5
    def step5(self, placed: list[PlacedVoice]) -> Step:
        m = self.m
        step = Step("5", "Music bed (ducking envelope + limiter)")
        self.bed = ""
        if not self.arrangement:
            step.title += " (skipped: no arrangement)"
            return step
        env = pl.Envelope(
            voices=tuple(
                pl.DuckVoice(
                    v.win_start_s if v.win_start_s is not None else v.start_s,
                    v.win_end_s if v.win_end_s is not None else v.end_s,
                    v.duck_db,
                )
                for v in placed
            ),
            no_music=tuple(pl.Span(s.start_s, s.end_s) for s in m.spans if s.kind == "no_music"),
            ramp_before_s=m.mix.ramp_before_s,
            ramp_after_s=m.mix.ramp_after_s,
            out_in_s=m.mix.out_ramp_in_s,
            out_out_s=m.mix.out_ramp_out_s,
        )
        env_path = self.p("music", "envelope.f32")
        self.bed = self.p("music", "bed.wav")
        step.actions.append(
            WriteEnvelopeAction("write 1 kHz envelope", env_path, env, m.content_end_s)
        )
        step.actions.append(
            FfmpegAction(
                "music bed",
                [
                    "-y",
                    "-i",
                    self.arrangement,
                    "-f",
                    "f32le",
                    "-ar",
                    "1000",
                    "-ac",
                    "1",
                    "-i",
                    env_path,
                    "-filter_complex",
                    pl.music_bed_graph(m.mix.limiter),
                    "-map",
                    "[out]",
                    "-ar",
                    "48000",
                    "-c:a",
                    "pcm_s24le",
                    "-t",
                    pl.fmt(m.content_end_s),
                    self.bed,
                ],
                [self.bed],
            )
        )
        return step

    # step 6
    def step6(self) -> Step:
        step = Step("6", "Sound cue clips")
        self.cue_clips: list[tuple[CueIn, str, int]] = []
        usable = [c for c in self.m.cues if c.asset is not None]
        for c in self.m.cues:
            if c.asset is None:
                self.warnings.append(f"cue {c.code} has no asset; skipped")
        amb = [c for c in usable if c.kind != "effect"]
        tracks = pl.assign_ambience_tracks([(c.start_s, c.end_s) for c in amb])
        amb_track = {c.code: t for c, t in zip(amb, tracks, strict=True)}
        for c in usable:
            src = self.asset(c.asset, f"cue-{c.code}")
            assert src is not None
            dst = self.p("cues", f"{_safe(c.code)}.wav")
            key = f"cue:{c.code}"
            dur = c.end_s - c.start_s
            step.actions.append(MeasureAction(f"measure cue {c.code}", src, key))
            step.actions.append(
                LevelAction(
                    f"level cue {c.code}",
                    src,
                    dst,
                    key,
                    c.target_lufs,
                    c.max_gain_db,
                    duration_s=dur,
                    fade_in_s=c.fade_in_s,
                    fade_out_s=c.fade_out_s,
                )
            )
            track = pl.AUDIO_TRACK_REAL_SOUND if c.kind == "effect" else amb_track[c.code]
            self.cue_clips.append((c, dst, track))
        return step

    # step 7
    def step7(self) -> Step:
        step = Step("7", "Stock clips (LUT) on V2")
        self.stock: list[tuple[StockUseIn, str, str | None]] = []
        for u in self.m.stock_uses:
            path = self.asset(u.asset, f"stock-{u.shot_code}")
            if path is None:
                self.warnings.append(f"stock for {u.shot_code} has no asset; skipped")
                continue
            lut = self.asset(u.lut, f"lut-{u.shot_code}")
            self.stock.append((u, path, lut))
        step.actions.append(
            WriteJsonAction(
                "write stock list",
                self.p("stock", "stock.json"),
                [
                    {"shot": u.shot_code, "path": p, "lut": lut, "start_s": u.start_s}
                    for u, p, lut in self.stock
                ],
            )
        )
        return step

    # step 8
    def step8(self, shots: dict[str, ShotIn], placed: list[PlacedVoice]) -> Step:
        m = self.m
        fps = m.fps
        step = Step("8", f"Resolve timeline '{m.timeline_name}'", needs_resolve=True)
        acts = step.actions
        items: list[pl.AppendItem] = []
        for shot in sorted(m.shots, key=lambda s: s.start_s):
            if shot.code in self.frame_clips:
                # The clip is longer than the shot (2 s tail): the tail stays as a source handle.
                # Placing the tail on the timeline overlaps the next clip, and Resolve trims the
                # HEAD of an overlapping clip (the next shot would start two seconds late).
                path, _ = self.frame_clips[shot.code]
                items.append(
                    pl.append_item(
                        path,
                        media_type=1,
                        track_index=pl.VIDEO_TRACK_FRAMES,
                        record_start_s=shot.start_s,
                        record_end_s=shot.end_s,
                        duration_s=shot.end_s - shot.start_s,
                        fps=fps,
                    )
                )
        for u, path, lut in self.stock:
            items.append(
                pl.append_item(
                    path,
                    media_type=1,
                    track_index=pl.VIDEO_TRACK_STOCK,
                    record_start_s=u.start_s,
                    duration_s=u.end_s - u.start_s,
                    fps=fps,
                    source_start_s=u.source_start_s,
                    color="Orange",
                    lut=lut,
                )
            )
        for v in placed:
            items.append(
                pl.append_item(
                    v.path,
                    media_type=2,
                    track_index=pl.AUDIO_TRACK_VOICE,
                    record_start_s=v.start_s,
                    duration_s=v.duration_s,
                    fps=fps,
                )
            )
        for c, path, track in self.cue_clips:
            items.append(
                pl.append_item(
                    path,
                    media_type=2,
                    track_index=track,
                    record_start_s=c.start_s,
                    duration_s=c.end_s - c.start_s,
                    fps=fps,
                )
            )
        if self.bed:
            items.append(
                pl.append_item(
                    self.bed,
                    media_type=2,
                    track_index=pl.AUDIO_TRACK_MUSIC,
                    record_start_s=0.0,
                    duration_s=m.content_end_s,
                    fps=fps,
                )
            )
        items, extra_tracks = pl.spread_overlaps(items)
        acts.append(ResolveAction("open project", "ensure_project", {"name": m.project_name}))
        acts.append(
            ResolveAction(
                "media pool folders",
                "create_folders",
                {"names": list(MEDIA_FOLDERS)},
            )
        )
        # Each kind goes to its own media pool folder (`folders` below).
        by_folder: dict[str, set[str]] = {name: set() for name in MEDIA_FOLDERS}
        for i in items:
            if i.track_index == pl.VIDEO_TRACK_FRAMES and i.media_type == 1:
                by_folder["Frames"].add(i.path)
            elif i.media_type == 1:
                by_folder["Stock"].add(i.path)
            elif i.track_index == pl.AUDIO_TRACK_VOICE:
                by_folder["Voice"].add(i.path)
            elif i.track_index == pl.AUDIO_TRACK_MUSIC:
                by_folder["Music"].add(i.path)
            else:
                by_folder["Sound"].add(i.path)
        for folder, paths in by_folder.items():
            if paths:
                acts.append(
                    ResolveAction(
                        f"import media ({folder})",
                        "import_media",
                        {"paths": sorted(paths), "folder": folder},
                    )
                )
        acts.append(
            ResolveAction(
                "create timeline", "create_timeline", {"name": m.timeline_name, "fps": fps}
            )
        )
        acts.append(
            ResolveAction(
                "name tracks",
                "name_tracks",
                {
                    "video": {
                        str(k): v
                        for k, v in {**pl.VIDEO_TRACK_NAMES, **extra_tracks["video"]}.items()
                    },
                    "audio": {
                        str(k): v
                        for k, v in {**pl.AUDIO_TRACK_NAMES, **extra_tracks["audio"]}.items()
                    },
                },
            )
        )
        acts.append(
            ResolveAction("append clips", "append", {"items": [i.as_dict() for i in items]})
        )
        for mk in m.markers:
            acts.append(
                ResolveAction(
                    f"marker {mk.name}",
                    "add_marker",
                    {
                        "frame": pl.marker_frame(mk.time_s, fps),
                        "color": mk.color,
                        "name": mk.name,
                        "note": mk.note or mk.long_text or "",
                        "duration_frames": 1,
                    },
                )
            )
        return step

    # step 9
    def step9(self, placed: list[PlacedVoice]) -> Step:
        m = self.m
        step = Step("9", "Reference mix (loudnorm MP3) and report")
        inputs: list[tuple[str, float]] = [(v.path, v.start_s) for v in placed]
        inputs += [(path, c.start_s) for c, path, _ in self.cue_clips]
        if self.bed:
            inputs.append((self.bed, 0.0))
        if not inputs:
            step.title += " (skipped: nothing to mix)"
            return step
        args = ["-y"]
        chains = []
        for i, (path, start) in enumerate(inputs):
            args += ["-i", path]
            ms = round(start * 1000)
            chains.append(f"[{i}:a]aformat=channel_layouts=stereo,adelay={ms}|{ms}[d{i}]")
        labels = "".join(f"[d{i}]" for i in range(len(inputs)))
        chains.append(
            f"{labels}amix=inputs={len(inputs)}:normalize=0:duration=longest,"
            f"loudnorm=I={pl.fmt(m.mix.mix_lufs)}:TP={pl.fmt(m.mix.true_peak_db)}:LRA=11[out]"
        )
        out = self.p("mix", "reference.mp3")
        args += [
            "-filter_complex",
            ";".join(chains),
            "-map",
            "[out]",
            "-t",
            pl.fmt(m.content_end_s),
            "-c:a",
            "libmp3lame",
            "-b:a",
            "192k",
            out,
        ]
        step.actions.append(FfmpegAction("reference mix", args, [out]))
        if self.bed:
            for v in placed:
                ka, kb = f"voice-win:{v.code}", f"bed-win:{v.code}"
                step.actions.append(MeasureAction(f"voice {v.code} level", v.path, ka))
                step.actions.append(
                    MeasureAction(f"bed under {v.code}", self.bed, kb, v.start_s, v.duration_s)
                )
                self.pairs.append((v.code, ka, kb))
        step.actions.append(MeasureAction("reference mix loudness", out, "mix:reference"))
        return step


def build_plan(manifest: PackageManifest, workdir: str | Path) -> PackagePlan:
    """Build the full ordered plan (steps 0 = fetch, then 1 to 9)."""
    return _Builder(manifest, str(workdir)).build()
