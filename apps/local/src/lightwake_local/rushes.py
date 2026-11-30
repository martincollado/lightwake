# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rushes (README Fase 6): find the takes in a folder or in DaVinci markers, extract one still per
take with ffmpeg and report takes and stills to the instance.

Only this app touches camera media. ffmpeg and ffprobe run as argument lists (never a shell). The
dry run reads nothing and writes nothing: it prints the plan.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
import hashlib
import json
from pathlib import Path
import re
import shlex
import subprocess
from typing import Any

from lightwake_local.resolve import ResolveAdapter
from lightwake_local.runner import CommandRunner, RunnerError, default_runner

VIDEO_SUFFIXES = {".mov", ".mp4", ".m4v", ".mxf", ".mkv", ".avi"}
SHOT_PREFIX = re.compile(r"^(\d+\.\d+)(?=[^0-9]|$)")
STILL_WIDTH = 640
CHUNK = 20  # takes per request: the upload is idempotent, so a retry is safe

Probe = Callable[[str], "ClipInfo"]


@dataclass(frozen=True)
class ClipInfo:
    duration_s: float
    fps: float


@dataclass(frozen=True)
class TakeFound:
    source_ref: str
    clip_name: str
    in_s: float
    out_s: float
    shot: str | None = None

    @property
    def still_name(self) -> str:
        key = f"{self.source_ref}|{self.in_s:.3f}|{self.out_s:.3f}"
        return hashlib.sha1(key.encode(), usedforsecurity=False).hexdigest()[:16] + ".jpg"

    @property
    def mid_s(self) -> float:
        return (self.in_s + self.out_s) / 2

    def as_report(self) -> dict[str, Any]:
        return {
            "source_ref": self.source_ref,
            "clip_name": self.clip_name,
            "in_s": round(self.in_s, 3),
            "out_s": round(self.out_s, 3),
            "shot": self.shot,
            "still": self.still_name,
        }


def shot_from_name(name: str) -> str | None:
    """`1.1_take2.mov` -> `1.1`, and a marker name `2.1 wide` -> `2.1`. The shot code leads the
    name; anything else is unassigned."""
    base = Path(name).stem if Path(name).suffix.lower() in VIDEO_SUFFIXES else name
    m = SHOT_PREFIX.match(base.strip())  # a marker name such as "2.1 other" is not a file name
    return m.group(1) if m else None


def probe_argv(ffprobe: str, path: str) -> list[str]:
    return [
        ffprobe, "-v", "error", "-select_streams", "v:0",
        "-show_entries", "stream=r_frame_rate:format=duration", "-of", "json", path,
    ]  # fmt: skip


def still_argv(ffmpeg: str, src: str, at_s: float, dest: str) -> list[str]:
    return [
        ffmpeg, "-hide_banner", "-nostdin", "-y", "-v", "error",
        "-ss", f"{at_s:.3f}", "-i", src, "-frames:v", "1",
        "-vf", f"scale={STILL_WIDTH}:-2", "-q:v", "3", dest,
    ]  # fmt: skip


def parse_probe(stdout: str) -> ClipInfo:
    try:
        data = json.loads(stdout)
        num, _, den = str(data["streams"][0]["r_frame_rate"]).partition("/")
        fps = float(num) / float(den or 1)
        duration = float(data["format"]["duration"])
    except (KeyError, IndexError, ValueError, ZeroDivisionError, json.JSONDecodeError) as exc:
        raise RunnerError("could not read the clip's frame rate and duration") from exc
    if fps <= 0 or duration <= 0:
        raise RunnerError("the clip reports no frame rate or duration")
    return ClipInfo(duration_s=duration, fps=fps)


def make_probe(ffprobe: str = "ffprobe", run: CommandRunner = default_runner) -> Probe:
    def probe(path: str) -> ClipInfo:
        proc = run(probe_argv(ffprobe, path))
        if proc.returncode != 0:
            raise RunnerError(f"ffprobe failed on {Path(path).name}: {proc.stderr[-300:]}")
        return parse_probe(proc.stdout)

    return probe


def scan_folder(folder: Path, probe: Probe | None) -> list[TakeFound]:
    """Every video file directly in `folder` is a take (in 0, out = its duration).

    With `probe=None` (dry run) the duration is unknown and the take is listed as 0..0.
    """
    if not folder.is_dir():
        raise RunnerError(f"not a folder: {folder}")
    found: list[TakeFound] = []
    for f in sorted(folder.iterdir()):
        if not f.is_file() or f.suffix.lower() not in VIDEO_SUFFIXES:
            continue
        duration = probe(str(f)).duration_s if probe else 0.0
        found.append(TakeFound(str(f), f.name, 0.0, duration, shot_from_name(f.name)))
    return found


def takes_from_markers(markers: list[dict[str, Any]]) -> list[TakeFound]:
    """Markers exported from Resolve (JSON), or read from the media pool with `--resolve`.

    Each marker names its clip (`clip`: a path) and gives either `in_s`/`out_s` or `frame` with
    `fps` (and optionally `duration_frames`). `shot` may be given, else it is read from the name.
    """
    found: list[TakeFound] = []
    for m in markers:
        clip = m.get("clip") or m.get("path")
        if not clip:
            raise RunnerError("a marker has no clip path")
        if "in_s" in m:
            start, end = float(m["in_s"]), float(m.get("out_s", float(m["in_s"]) + 1))
        else:
            fps = float(m.get("fps") or 0)
            if fps <= 0 or "frame" not in m:
                raise RunnerError("a marker needs in_s/out_s, or frame and fps")
            start = float(m["frame"]) / fps
            end = start + max(1, int(m.get("duration_frames") or 1)) / fps
        name = str(m.get("name") or "")
        shot = m.get("shot") or shot_from_name(name) or shot_from_name(Path(clip).name)
        found.append(TakeFound(str(clip), Path(clip).name, start, end, shot))
    return found


def takes_from_resolve(resolve: ResolveAdapter) -> list[TakeFound]:
    return takes_from_markers(resolve.read_clip_markers())


def load_markers_file(path: Path) -> list[TakeFound]:
    try:
        data = json.loads(path.read_text("utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise RunnerError(f"cannot read the markers file {path}: {exc}") from exc
    items = data.get("markers") if isinstance(data, dict) else data
    if not isinstance(items, list):
        raise RunnerError("the markers file must be a list, or an object with a 'markers' list")
    return takes_from_markers(items)


@dataclass
class RushesResult:
    dry_run: bool
    takes: list[TakeFound]
    stills: dict[str, Path]
    plan: list[str]


def extract_stills(
    takes: list[TakeFound],
    workdir: Path,
    *,
    dry_run: bool,
    ffmpeg: str = "ffmpeg",
    run: CommandRunner = default_runner,
    log: Callable[[str], None] = print,
) -> RushesResult:
    """One JPEG per take, taken at its middle. The dry run only prints the commands."""
    prefix = "[dry-run] " if dry_run else ""
    plan: list[str] = []
    stills: dict[str, Path] = {}
    for t in takes:
        dest = workdir / "stills" / t.still_name
        argv = still_argv(ffmpeg, t.source_ref, t.mid_s, str(dest))
        line = (
            f"{t.clip_name} [{t.in_s:.2f}-{t.out_s:.2f}s] shot={t.shot or '-'}: {shlex.join(argv)}"
        )
        plan.append(line)
        log(f"{prefix}{line}")
        if dry_run:
            continue
        dest.parent.mkdir(parents=True, exist_ok=True)
        proc: subprocess.CompletedProcess[str] = run(argv)
        if proc.returncode != 0 or not dest.is_file():
            raise RunnerError(
                f"ffmpeg could not take a still of {t.clip_name}: {proc.stderr[-400:]}"
            )
        stills[t.still_name] = dest
    return RushesResult(dry_run, takes, stills, plan)


def chunks(takes: list[TakeFound]) -> list[list[TakeFound]]:
    return [takes[i : i + CHUNK] for i in range(0, len(takes), CHUNK)]
