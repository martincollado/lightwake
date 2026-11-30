# SPDX-License-Identifier: AGPL-3.0-or-later
"""Conform (README Fase 6): a Resolve timeline of the takes in montage order.

The manifest (`lightwake-conform-package/1`) is frozen by the instance. Source frames come from each
clip's own frame rate (probed at `--execute`), record frames from the timeline rate and the
lengths Resolve really placed, and the `endFrame` convention (exclusive, measured against Resolve
Studio 21.2) stays in `plan.end_frame`. The take keeps its sound (no `mediaType`).

Resolve turns a source span into timeline frames rounding down, so a 30 fps take on a 25 fps
timeline can land one frame short of the plan. The cursor therefore follows the placements the
adapter returns (no gaps, no trimmed heads) and the markers sit where the takes really start.
"""

from __future__ import annotations

from collections.abc import Callable
from pathlib import Path
from typing import Any

from pydantic import BaseModel, ConfigDict

from lightwake_local import plan as pl
from lightwake_local.resolve import Placed, ResolveAdapter
from lightwake_local.runner import RunnerError
from lightwake_local.rushes import ClipInfo, Probe

CONFORM_FORMAT = "lightwake-conform-package/1"
FOLDER = "Rushes"
MARKER_COLOR = "Blue"


class ConformItem(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    take_id: str
    shot: str | None = None
    clip_name: str = ""
    source_ref: str
    in_s: float
    out_s: float
    note: str | None = None
    metaphor: str | None = None


class ConformManifest(BaseModel):
    model_config = ConfigDict(extra="ignore", frozen=True)
    format: str
    package_id: str
    project: str
    project_name: str
    fps: float
    items: list[ConformItem]


def parse_manifest(data: dict[str, Any]) -> ConformManifest:
    manifest = ConformManifest.model_validate(data)
    if manifest.format != CONFORM_FORMAT:
        raise RunnerError(f"unsupported conform package format {manifest.format!r}")
    if not manifest.items:
        raise RunnerError("the conform package has no takes")
    return manifest


def timeline_name(manifest: ConformManifest, override: str | None) -> str:
    return override or f"Montage {manifest.package_id[:8]}"


def build_items(
    manifest: ConformManifest, probe: Probe | None
) -> tuple[list[dict[str, Any]], list[tuple[int, str, str, int]]]:
    """(append items, markers) for the timeline. Without `probe` the source rate is assumed equal
    to the timeline's (the dry run does not read the media)."""
    fps = manifest.fps
    items: list[dict[str, Any]] = []
    markers: list[tuple[int, str, str, int]] = []
    cursor = 0
    for it in manifest.items:
        info = probe(it.source_ref) if probe else ClipInfo(duration_s=it.out_s, fps=fps)
        length_s = it.out_s - it.in_s
        src_start = pl.seconds_to_frames(it.in_s, info.fps)
        tl_len = max(1, pl.seconds_to_frames(length_s, fps))
        src_len = pl.source_frames_for(tl_len, fps, info.fps)
        items.append(
            pl.AppendItem(
                path=it.source_ref,
                media_type=None,
                track_index=1,
                record_frame=cursor,
                start_frame=src_start,
                end_frame=pl.end_frame(src_start, src_len),
                duration_frames=tl_len,
                color="Blue",
                source_fps=info.fps,
            ).as_dict()
        )
        label = it.shot or it.clip_name
        note = " / ".join(x for x in (it.metaphor, it.note) if x)
        markers.append((cursor, label, note, 1))
        cursor += tl_len
    return items, markers


def run_conform(
    manifest: ConformManifest,
    *,
    dry_run: bool,
    resolve_factory: Callable[[], ResolveAdapter] | None,
    probe: Probe | None,
    name: str | None = None,
    log: Callable[[str], None] = print,
) -> dict[str, Any]:
    """Builds the timeline, or prints what it would do. Returns a small report."""
    tl_name = timeline_name(manifest, name)
    prefix = "[dry-run] " if dry_run else ""
    paths = list(dict.fromkeys(i.source_ref for i in manifest.items))
    missing = [Path(p).name for p in paths if not Path(p).is_file()]
    log(f"{prefix}conform '{tl_name}': {len(manifest.items)} takes at {manifest.fps:g} fps")
    for n, it in enumerate(manifest.items, start=1):
        log(f"{prefix}  {n:>2}. {it.shot or '-':<6} {it.clip_name} {it.in_s:.2f}-{it.out_s:.2f}s")
    if missing:
        msg = f"{len(missing)} clip(s) not found on this machine: {', '.join(missing)}"
        if not dry_run:
            raise RunnerError(msg)
        log(f"warning: {msg}")
    if dry_run:
        log("[dry-run] source frame rates are read at --execute")
        return {"dry_run": True, "timeline": tl_name, "takes": len(manifest.items)}
    if resolve_factory is None:
        raise RunnerError("--execute needs a Resolve adapter")
    items, markers = build_items(manifest, probe)
    resolve = resolve_factory()
    resolve.ensure_project(manifest.project_name)
    resolve.create_folders([FOLDER])
    resolve.import_media(paths, FOLDER)
    resolve.create_timeline(tl_name, manifest.fps)
    resolve.name_tracks({"1": "V1 Takes"}, {"1": "A1 Takes"})
    cursor = 0
    placements: list[Placed] = []
    for item in items:  # one by one: where a take really ends is where the next one starts
        item["record_frame"] = cursor
        (placed,) = resolve.append([item])
        placements.append(placed)
        if placed.duration_frames != item["duration_frames"]:
            log(
                f"note: {Path(item['path']).name} lasts {placed.duration_frames} frames "
                f"(planned {item['duration_frames']}): Resolve counts whole timeline frames"
            )
        cursor = placed.record_frame + placed.duration_frames
    for (_, label, note, dur), placed in zip(markers, placements, strict=True):
        resolve.add_marker(placed.record_frame, MARKER_COLOR, label, note, dur)
    return {"dry_run": False, "timeline": tl_name, "takes": len(items)}
