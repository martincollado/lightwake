# SPDX-License-Identifier: AGPL-3.0-or-later
"""Executes a package plan: ffmpeg/ffprobe via subprocess, Resolve via an adapter.

Dry-run by default: nothing is run or written unless `dry_run=False`.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
import re
import shlex
import shutil
import struct
import subprocess
from typing import Any

from lightwake_local import plan as pl
from lightwake_local.package import (
    DownloadAction,
    FfmpegAction,
    LevelAction,
    MeasureAction,
    PackagePlan,
    ResolveAction,
    Step,
    WriteEnvelopeAction,
    WriteJsonAction,
)
from lightwake_local.resolve import ResolveAdapter, ResolveUnavailableError

CommandRunner = Callable[[list[str]], "subprocess.CompletedProcess[str]"]
Downloader = Callable[[str, str], None]

_LUFS_RE = re.compile(r"^\s*I:\s+(-?\d+(?:\.\d+)?|-inf)\s+LUFS", re.MULTILINE)
SILENCE_LUFS = -70.0


class RunnerError(RuntimeError):
    pass


def default_runner(argv: list[str]) -> subprocess.CompletedProcess[str]:
    """Run an argument list (never a shell) and capture text output."""
    return subprocess.run(argv, capture_output=True, text=True, check=False)


def parse_integrated_lufs(stderr: str) -> float:
    """Integrated loudness from the ebur128 summary (the last `I:` line)."""
    matches = _LUFS_RE.findall(stderr)
    if not matches:
        raise RunnerError("could not parse integrated loudness from ffmpeg output")
    last = matches[-1]
    return SILENCE_LUFS if last == "-inf" else float(last)


def placement_warnings(items: list[dict[str, Any]], placed: Any) -> list[str]:
    """Clips that Resolve put somewhere else than planned (it trims an overlapped head, and a
    source at another rate lands on whole timeline frames)."""
    out: list[str] = []
    for it, got in zip(items, placed or [], strict=False):
        if got.record_frame != it["record_frame"] or got.duration_frames != it["duration_frames"]:
            out.append(
                f"{Path(it['path']).name}: planned {it['duration_frames']} frames at "
                f"{it['record_frame']}, Resolve placed {got.duration_frames} at {got.record_frame}"
            )
    return out


@dataclass
class RunResult:
    dry_run: bool
    steps: list[dict[str, Any]] = field(default_factory=list)
    measurements: dict[str, float] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)

    def report(self, plan: PackagePlan) -> dict[str, Any]:
        diffs = []
        for label, ka, kb in plan.report_pairs:
            if ka in self.measurements and kb in self.measurements:
                diffs.append(
                    {
                        "block": label,
                        "voice_lufs": self.measurements[ka],
                        "bed_lufs": self.measurements[kb],
                        "voice_minus_bed_db": round(
                            self.measurements[ka] - self.measurements[kb], 2
                        ),
                    }
                )
        return {
            "package_id": plan.manifest.package_id,
            "dry_run": self.dry_run,
            "steps": self.steps,
            "measurements": self.measurements,
            "voice_vs_bed": diffs,
            "warnings": [*plan.warnings, *self.warnings],
        }


class Runner:
    def __init__(
        self,
        *,
        dry_run: bool = True,
        ffmpeg: str = "ffmpeg",
        run: CommandRunner = default_runner,
        downloader: Downloader | None = None,
        resolve_factory: Callable[[], ResolveAdapter] | None = None,
        log: Callable[[str], None] = print,
    ) -> None:
        self.dry_run = dry_run
        self.ffmpeg = ffmpeg
        self._run = run
        self._download = downloader
        self._resolve_factory = resolve_factory
        self._resolve: ResolveAdapter | None = None
        self.log = log

    # -- preflight -----------------------------------------------------------------

    def preflight(self, steps: list[Step]) -> None:
        """Fail early, before touching anything, when `--execute` cannot succeed."""
        if self.dry_run:
            return
        needs_ffmpeg = any(
            isinstance(a, FfmpegAction | MeasureAction | LevelAction)
            for s in steps
            for a in s.actions
        )
        if needs_ffmpeg and self._run is default_runner and shutil.which(self.ffmpeg) is None:
            raise RunnerError(f"ffmpeg not found ({self.ffmpeg!r}); install it or pass --ffmpeg")
        if any(s.needs_resolve and s.actions for s in steps):
            if self._resolve_factory is None:
                raise ResolveUnavailableError(
                    "--execute needs DaVinci Resolve for step 8, but no Resolve adapter is "
                    "configured. Run only the ffmpeg steps (--steps ...) or start Resolve."
                )
            self._resolve = self._resolve_factory()  # raises ResolveUnavailableError

    # -- execution -------------------------------------------------------------------

    def execute(self, plan: PackagePlan, step_ids: list[str] | None = None) -> RunResult:
        steps = plan.select(step_ids)
        self.preflight(steps)
        result = RunResult(self.dry_run, warnings=list(plan.warnings))
        prefix = "[dry-run] " if self.dry_run else ""
        for w in plan.warnings:
            self.log(f"warning: {w}")
        for step in steps:
            self.log(f"{prefix}step {step.id}: {step.title} ({len(step.actions)} actions)")
            status = "planned" if self.dry_run else "done"
            for action in step.actions:
                self.log(f"{prefix}  - {self._describe(action)}")
                if not self.dry_run:
                    try:
                        self._do(action, result)
                    except Exception:
                        status = "failed"
                        result.steps.append({"id": step.id, "title": step.title, "status": status})
                        raise
            result.steps.append(
                {"id": step.id, "title": step.title, "status": status, "actions": len(step.actions)}
            )
        return result

    # -- helpers -----------------------------------------------------------------------

    def _describe(self, a: Any) -> str:
        match a:
            case FfmpegAction():
                return f"{a.label}: {shlex.join([self.ffmpeg, *a.args])}"
            case DownloadAction():
                return f"{a.label}: {a.url} -> {a.dest}"
            case MeasureAction():
                return f"{a.label}: measure LUFS of {a.src}"
            case LevelAction():
                return f"{a.label}: {a.src} -> {a.dst} (target {a.target_lufs} LUFS)"
            case WriteJsonAction() | WriteEnvelopeAction():
                return f"{a.label}: write {a.path}"
            case ResolveAction():
                return f"{a.label}: resolve.{a.op}"
        return repr(a)

    def _ffmpeg(self, args: list[str]) -> subprocess.CompletedProcess[str]:
        proc = self._run([self.ffmpeg, "-hide_banner", "-nostdin", *args])
        if proc.returncode != 0:
            raise RunnerError(f"ffmpeg failed ({proc.returncode}): {proc.stderr[-800:]}")
        return proc

    def _do(self, a: Any, result: RunResult) -> None:
        match a:
            case DownloadAction():
                if Path(a.dest).exists():
                    return
                if self._download is None:
                    raise RunnerError(f"no downloader configured for {a.url}")
                Path(a.dest).parent.mkdir(parents=True, exist_ok=True)
                self._download(a.url, a.dest)
            case FfmpegAction():
                for out in a.outputs:
                    Path(out).parent.mkdir(parents=True, exist_ok=True)
                self._ffmpeg(a.args)
            case MeasureAction():
                args = []
                if a.start_s is not None:
                    args += ["-ss", pl.fmt(a.start_s)]
                if a.duration_s is not None:
                    args += ["-t", pl.fmt(a.duration_s)]
                args += ["-i", a.src, "-filter_complex", "ebur128=peak=true", "-f", "null", "-"]
                proc = self._ffmpeg(args)
                result.measurements[a.key] = parse_integrated_lufs(proc.stderr)
            case LevelAction():
                measured = result.measurements[a.key]
                gain = (
                    a.target_lufs - measured
                    if a.max_gain_db is None
                    else pl.cue_gain_db(a.target_lufs, measured, a.max_gain_db)
                )
                if a.duration_s is not None:
                    af = pl.cue_filter(gain, a.duration_s, a.fade_in_s, a.fade_out_s)
                    pre = ["-stream_loop", "-1"]
                    post = ["-t", pl.fmt(a.duration_s)]
                else:
                    af, pre, post = f"volume={pl.fmt(gain)}dB", [], []
                Path(a.dst).parent.mkdir(parents=True, exist_ok=True)
                self._ffmpeg(
                    ["-y", *pre, "-i", a.src, "-af", af, *post, "-ar", "48000", "-ac", "2",
                     "-c:a", "pcm_s24le", a.dst]
                )  # fmt: skip
            case WriteJsonAction():
                import json

                Path(a.path).parent.mkdir(parents=True, exist_ok=True)
                Path(a.path).write_text(json.dumps(a.data, indent=2), encoding="utf-8")
            case WriteEnvelopeAction():
                samples = pl.sample_envelope(a.envelope, a.duration_s, a.rate_hz)
                Path(a.path).parent.mkdir(parents=True, exist_ok=True)
                Path(a.path).write_bytes(struct.pack(f"<{len(samples)}f", *samples))
            case ResolveAction():
                assert self._resolve is not None
                returned = getattr(self._resolve, a.op)(**a.params)
                if a.op == "append":
                    result.warnings.extend(placement_warnings(a.params["items"], returned))
            case _:
                raise RunnerError(f"unknown action {a!r}")
