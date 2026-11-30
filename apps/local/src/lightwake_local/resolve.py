# SPDX-License-Identifier: AGPL-3.0-or-later
"""Thin adapter over DaVinci Resolve's scripting API, plus a fake for tests.

The scripting module (`DaVinciResolveScript`) is imported lazily and is optional.
"""

from __future__ import annotations

from dataclasses import dataclass
import hashlib
import importlib
import math
import os
from pathlib import Path
import shutil
import sys
from typing import Any, Protocol

from lightwake_local import plan as pl


class ResolveUnavailableError(RuntimeError):
    """Resolve (or its scripting module) cannot be reached."""


@dataclass(frozen=True)
class Placed:
    """Where Resolve really put an appended clip (frames relative to the timeline start)."""

    record_frame: int
    duration_frames: int
    path: str


class ResolveAdapter(Protocol):
    def ensure_project(self, name: str) -> None: ...
    def create_folders(self, names: list[str]) -> None: ...
    def import_media(self, paths: list[str], folder: str | None = None) -> None: ...
    def create_timeline(self, name: str, fps: float) -> None: ...
    def name_tracks(self, video: dict[str, str], audio: dict[str, str]) -> None: ...
    def append(self, items: list[dict[str, Any]]) -> list[Placed]: ...
    def add_marker(
        self, frame: int, color: str, name: str, note: str, duration_frames: int
    ) -> int: ...
    def read_clip_markers(self) -> list[dict[str, Any]]: ...


UNTITLED_PROJECT = "Untitled Project"
DEFAULT_LUT_DIR = "/Library/Application Support/Blackmagic Design/DaVinci Resolve/LUT"
LUT_SUBFOLDER = "Lightwake"
MARKER_NUDGE_LIMIT = 24  # frames to look ahead for a free marker slot


_DEFAULT_SCRIPT_DIRS = (
    "/Library/Application Support/Blackmagic Design/DaVinci Resolve/Developer/Scripting/Modules",
)


def load_resolve_module() -> Any:
    """Import `DaVinciResolveScript` or raise ResolveUnavailableError with a clear message."""
    api = os.environ.get("RESOLVE_SCRIPT_API")
    dirs = [str(Path(api) / "Modules")] if api else []
    dirs += list(_DEFAULT_SCRIPT_DIRS)
    for d in dirs:
        if Path(d).is_dir() and d not in sys.path:
            sys.path.append(d)
    try:
        return importlib.import_module("DaVinciResolveScript")
    except ImportError as exc:
        raise ResolveUnavailableError(
            "DaVinci Resolve scripting module not found. Install Resolve Studio, enable "
            "external scripting (Preferences > General) and set RESOLVE_SCRIPT_API "
            f"(tried: {', '.join(dirs)})."
        ) from exc


def resolve_available() -> bool:
    try:
        load_resolve_module()
    except ResolveUnavailableError:
        return False
    return True


def _rate_setting(fps: float) -> str:
    return f"{fps:g}"


def _same_rate(setting: Any, fps: float) -> bool:
    try:
        return abs(float(setting) - fps) < 0.01
    except TypeError, ValueError:
        return False


class RealResolve:
    """Adapter over the real scripting API (Resolve Studio 21.2, verified end to end).

    Quirks of the API that shape this class, all measured against a real Resolve:

    - `AppendToTimeline`: `endFrame` is EXCLUSIVE (see `plan.end_frame`); source frames count in
      the clip's own rate and Resolve converts the span to timeline frames rounding DOWN; stills
      ignore `endFrame`; an appended clip that overlaps an existing one on the same track keeps
      its place but loses its HEAD (starts where the other ends).
    - `AddSubFolder` makes the new folder the *current* one, and `ImportMedia` imports into the
      current folder, so media must be filed with `SetCurrentFolder`. Importing a path twice
      creates a duplicate clip, so the pool is searched first.
    - `Project.SetSetting("timelineFrameRate")` works only while the project has no timeline; a
      later timeline at another rate needs `useCustomSettings` on the timeline.
    - Audio files count frames at the rate they report in `FPS` (the project's rate when they
      were imported), not at the timeline's: on a 30 fps timeline in a 25 fps project, 180 frames
      of a WAV lasted 7.2 s. `_source_span` converts every clip, audio included.
    - `AddTrack("audio")` makes MONO tracks; the plan's audio is stereo, so ask for stereo.
    - `CreateEmptyTimeline` returns None for a name already in use.
    - Timeline marker frames are relative to the timeline start (frame 0 = first frame); clip
      marker frames are relative to the clip start, not to its timecode. `AddMarker` returns
      False when the frame already holds a marker or the colour is unknown.
    - `TimelineItem.SetLUT` only accepts LUTs inside Resolve's LUT folder (returns False for any
      other path); a LUT elsewhere is copied into `<LUT folder>/Lightwake/` and the list refreshed.
    """

    def __init__(self, template_drp: str | None = None) -> None:
        module = load_resolve_module()
        self._resolve = module.scriptapp("Resolve")
        if self._resolve is None:
            raise ResolveUnavailableError("Resolve is not running or external scripting is off.")
        self._template = template_drp
        self._project: Any = None
        self._pool: Any = None
        self._timeline: Any = None
        self._folders: dict[str, Any] = {}
        self._items: dict[str, Any] = {}
        self._fps = 25.0
        self._lut_dir = Path(os.environ.get("RESOLVE_LUT_DIR") or DEFAULT_LUT_DIR)
        self._luts: dict[str, str] = {}
        self.timeline_name: str | None = None

    # -- project and media pool ------------------------------------------------------------

    def ensure_project(self, name: str) -> None:
        pm = self._resolve.GetProjectManager()
        current = pm.GetCurrentProject()
        current_name = current.GetName() if current else None
        if current_name and current_name not in (name, UNTITLED_PROJECT):
            # Not measured: whether LoadProject keeps unsaved changes of the project it closes.
            # Never risk someone's open work: the user closes or saves it first.
            raise RuntimeError(
                f"Resolve has the project {current_name!r} open; save and close it (or open "
                f"{name!r}) and run again. The runner does not switch away from a project."
            )
        project = pm.LoadProject(name)
        if project is None and self._template:
            if not pm.ImportProject(self._template, name):
                raise RuntimeError(f"could not import template {self._template}")
            project = pm.LoadProject(name)
        if project is None:
            project = pm.CreateProject(name)
        if project is None:
            raise RuntimeError(f"could not open or create project {name!r}")
        self._project = project
        self._pool = project.GetMediaPool()

    def _attach_current_project(self) -> None:
        """Use the open project as it is (read-only commands such as `rushes --resolve`)."""
        if self._pool is not None:
            return
        project = self._resolve.GetProjectManager().GetCurrentProject()
        if project is None:
            raise RuntimeError("Resolve has no project open")
        self._project = project
        self._pool = project.GetMediaPool()

    def _root(self) -> Any:
        return self._pool.GetRootFolder()

    def create_folders(self, names: list[str]) -> None:
        root = self._root()
        existing: dict[str, Any] = {}
        for f in root.GetSubFolderList() or []:
            existing.setdefault(f.GetName(), f)
        for n in names:
            folder = existing.get(n) or self._pool.AddSubFolder(root, n)
            if folder is None:
                raise RuntimeError(f"could not create the media pool folder {n!r}")
            existing[n] = self._folders[n] = folder
        self._pool.SetCurrentFolder(root)  # AddSubFolder moved us into the new folder

    def _pool_index(self) -> dict[str, Any]:
        """Every file-backed clip already in the pool, by real path (timelines have no path)."""
        index: dict[str, Any] = {}

        def walk(folder: Any) -> None:
            for clip in folder.GetClipList() or []:
                path = clip.GetClipProperty("File Path")
                if path:
                    index.setdefault(os.path.realpath(path), clip)
            for sub in folder.GetSubFolderList() or []:
                walk(sub)

        walk(self._root())
        return index

    def import_media(self, paths: list[str], folder: str | None = None) -> None:
        if folder and folder not in self._folders:
            self.create_folders([folder])
        target = self._folders[folder] if folder else self._root()
        index: dict[str, Any] | None = None
        for path in paths:
            if path in self._items:
                continue
            if path.lower().endswith((".cube", ".3dl")):
                continue  # LUTs are applied by path, not imported
            if index is None:
                index = self._pool_index()
            known = index.get(os.path.realpath(path))
            if known is not None:  # a re-run reuses the clip instead of importing a duplicate
                self._items[path] = known
                continue
            self._pool.SetCurrentFolder(target)
            try:
                imported = self._pool.ImportMedia([path])
            finally:
                self._pool.SetCurrentFolder(self._root())
            if not imported:
                raise RuntimeError(f"Resolve could not import {path}")
            self._items[path] = imported[0]

    # -- timeline -------------------------------------------------------------------------------

    def _timeline_names(self) -> set[str]:
        count = self._project.GetTimelineCount()
        return {self._project.GetTimelineByIndex(i).GetName() for i in range(1, count + 1)}

    def create_timeline(self, name: str, fps: float) -> None:
        self._fps = fps
        rate = _rate_setting(fps)
        if self._project.GetTimelineCount() == 0:
            self._project.SetSetting("timelineFrameRate", rate)  # refused once a timeline exists
        taken = self._timeline_names()
        final, n = name, 1
        while final in taken:  # never replace a timeline, and CreateEmptyTimeline refuses a dup
            n += 1
            final = f"{name} ({n})"
        self._pool.SetCurrentFolder(self._root())
        timeline = self._pool.CreateEmptyTimeline(final)
        if timeline is None:
            raise RuntimeError(f"could not create timeline {final!r}")
        if not _same_rate(timeline.GetSetting("timelineFrameRate"), fps):
            timeline.SetSetting("useCustomSettings", "1")
            timeline.SetSetting("timelineFrameRate", rate)
            if not _same_rate(timeline.GetSetting("timelineFrameRate"), fps):
                raise RuntimeError(
                    f"timeline {final!r} runs at {timeline.GetSetting('timelineFrameRate')} fps "
                    f"and Resolve would not change it to {rate}"
                )
        self._timeline = timeline
        self.timeline_name = final
        self._project.SetCurrentTimeline(timeline)

    def name_tracks(self, video: dict[str, str], audio: dict[str, str]) -> None:
        for kind, names in (("video", video), ("audio", audio)):
            for idx, name in names.items():
                while self._timeline.GetTrackCount(kind) < int(idx):
                    ok = (
                        self._timeline.AddTrack(kind, {"audioType": "stereo"})
                        if kind == "audio"
                        else self._timeline.AddTrack(kind)
                    )
                    if not ok:
                        raise RuntimeError(f"could not add the {kind} track {idx}")
                if not self._timeline.SetTrackName(kind, int(idx), name):
                    raise RuntimeError(f"could not name the {kind} track {idx} {name!r}")

    # -- clips ------------------------------------------------------------------------------------

    def _source_span(self, media_item: Any, it: dict[str, Any]) -> tuple[int, int]:
        """`startFrame`/`endFrame` in the clip's own frame rate."""
        start, end = int(it["start_frame"]), int(it["end_frame"])
        if it.get("source_fps") is not None:
            return start, end  # the plan already counted source frames
        kind = str(media_item.GetClipProperty("Type") or "")
        clip_fps = float(media_item.GetClipProperty("FPS") or 0)
        if "Still" in kind or clip_fps <= 0 or abs(clip_fps - self._fps) < 1e-6:
            return start, end  # stills ignore endFrame; same rate: nothing to convert
        new_start = round(start * clip_fps / self._fps)
        return new_start, new_start + pl.source_frames_for(end - start, self._fps, clip_fps)

    def _lut_name(self, path: str) -> str:
        """Name of `path` as Resolve's LUT folder knows it (copied there when it is elsewhere)."""
        if path in self._luts:
            return self._luts[path]
        real = Path(os.path.realpath(path))
        lut_dir = Path(os.path.realpath(self._lut_dir))
        if real.is_relative_to(lut_dir):
            name = real.relative_to(lut_dir).as_posix()
        else:
            digest = hashlib.sha1(real.read_bytes(), usedforsecurity=False).hexdigest()[:10]
            name = f"{LUT_SUBFOLDER}/{digest}-{real.name}"
            dest = lut_dir / name
            try:
                dest.parent.mkdir(parents=True, exist_ok=True)
                if not dest.exists():
                    shutil.copy2(real, dest)
            except OSError as exc:
                raise RuntimeError(
                    f"Resolve only takes LUTs from its LUT folder and {lut_dir} is not writable "
                    f"({exc}); copy {real.name} there, or set RESOLVE_LUT_DIR."
                ) from exc
            self._project.RefreshLUTList()
        self._luts[path] = name
        return name

    def append(self, items: list[dict[str, Any]]) -> list[Placed]:
        # Frames in the plan are relative to the timeline start (01:00:00:00 by default).
        offset = self._timeline.GetStartFrame()
        out: list[Placed] = []
        for it in items:
            media_item = self._items[it["path"]]
            start, end = self._source_span(media_item, it)
            clip_info = {
                "mediaPoolItem": media_item,
                "startFrame": start,
                "endFrame": end,
                "recordFrame": offset + it["record_frame"],
                "trackIndex": it["track_index"],
            }
            if it.get("media_type") is not None:  # absent = the clip's picture and its sound
                clip_info["mediaType"] = it["media_type"]
            placed = self._pool.AppendToTimeline([clip_info])
            if not placed:
                raise RuntimeError(f"AppendToTimeline failed for {it['path']}")
            ti = placed[0]
            if ti.GetStart() is None:  # a clip that lands inside another one comes back dead
                raise RuntimeError(
                    f"Resolve dropped {it['path']}: it overlaps a clip already on track "
                    f"{it['track_index']}"
                )
            if it.get("color") and not ti.SetClipColor(it["color"]):
                raise RuntimeError(f"Resolve rejected the clip colour {it['color']!r}")
            if it.get("lut") and not ti.SetLUT(1, self._lut_name(it["lut"])):
                raise RuntimeError(f"Resolve rejected the LUT {it['lut']}")
            out.append(Placed(ti.GetStart() - offset, ti.GetDuration(), it["path"]))
        return out

    def add_marker(self, frame: int, color: str, name: str, note: str, duration_frames: int) -> int:
        """Adds a timeline marker at `frame` (relative to the timeline start). A frame that
        already holds a marker is refused by Resolve, so the next free frame is used. Returns
        the frame used."""
        for shift in range(MARKER_NUDGE_LIMIT + 1):
            if self._timeline.AddMarker(frame + shift, color, name, note, duration_frames):
                return frame + shift
            if frame + shift in (self._timeline.GetMarkers() or {}):
                continue
            raise RuntimeError(f"Resolve rejected the marker {name!r} (colour {color!r}?)")
        raise RuntimeError(f"no free marker frame near {frame} for {name!r}")

    def read_clip_markers(self) -> list[dict[str, Any]]:
        """Markers on the media pool clips (not the timeline), each with its file path and rate.
        Marker frames are relative to the clip start (measured: a marker at frame 10 of a clip
        that starts at timecode 10:00:00:00 is keyed 10). Reads the project that is open."""
        self._attach_current_project()
        out: list[dict[str, Any]] = []

        def walk(folder: Any) -> None:
            for clip in folder.GetClipList() or []:
                path = clip.GetClipProperty("File Path")
                if not path:
                    continue  # timelines and generators have no file
                fps = float(clip.GetClipProperty("FPS") or 0)
                for frame, m in (clip.GetMarkers() or {}).items():
                    out.append(
                        {
                            "clip": path,
                            "fps": fps,
                            "frame": int(frame),
                            "duration_frames": int(m.get("duration") or 1),
                            "name": m.get("name") or "",
                        }
                    )
            for sub_folder in folder.GetSubFolderList() or []:
                walk(sub_folder)

        walk(self._root())
        return out


class FakeResolve:
    """Records calls; used by tests and for dry integration checks.

    It models what the real API does to a placed clip (see `RealResolve`): `append` returns where
    each clip lands, the span converted to timeline frames rounding down for a source at another
    rate, audio files included (`clip_fps` maps a path to its rate), and the head trimmed when it overlaps a clip on
    the same track. Markers refuse a frame that is taken and the timeline names stay unique.
    """

    def __init__(
        self,
        clip_markers: list[dict[str, Any]] | None = None,
        clip_fps: dict[str, float] | None = None,
    ) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.clip_markers = clip_markers or []
        self.clip_fps = clip_fps or {}
        self.fps = 25.0
        self.timelines: list[str] = []
        self.timeline_name: str | None = None
        self.placed: list[tuple[str, int, Placed]] = []  # (kind, track, placement)
        self.marker_frames: set[int] = set()

    def read_clip_markers(self) -> list[dict[str, Any]]:
        return list(self.clip_markers)

    def _rec(self, op: str, **kw: Any) -> None:
        self.calls.append((op, kw))

    def ensure_project(self, name: str) -> None:
        self._rec("ensure_project", name=name)

    def create_folders(self, names: list[str]) -> None:
        self._rec("create_folders", names=names)

    def import_media(self, paths: list[str], folder: str | None = None) -> None:
        self._rec("import_media", paths=paths, folder=folder)

    def create_timeline(self, name: str, fps: float) -> None:
        self._rec("create_timeline", name=name, fps=fps)
        self.fps = fps
        final, n = name, 1
        while final in self.timelines:
            n += 1
            final = f"{name} ({n})"
        self.timelines.append(final)
        self.timeline_name = final
        self.placed, self.marker_frames = [], set()

    def name_tracks(self, video: dict[str, str], audio: dict[str, str]) -> None:
        self._rec("name_tracks", video=video, audio=audio)

    def append(self, items: list[dict[str, Any]]) -> list[Placed]:
        self._rec("append", items=items)
        out: list[Placed] = []
        for it in items:
            clip_fps = it.get("source_fps") or self.clip_fps.get(it["path"]) or self.fps
            start, end = it["start_frame"], it["end_frame"]
            if it.get("source_fps") is None and clip_fps != self.fps:
                start = round(start * clip_fps / self.fps)
                end = start + pl.source_frames_for(end - it["start_frame"], self.fps, clip_fps)
            duration = max(1, math.floor((end - start) * self.fps / clip_fps + 1e-9))
            media = it.get("media_type")
            kinds = (
                ("video", "audio") if media is None else (("video",) if media == 1 else ("audio",))
            )
            record = it["record_frame"]
            for kind in kinds:  # an overlapped head is trimmed
                for k, track, p in self.placed:
                    if k != kind or track != it["track_index"]:
                        continue
                    taken_end = p.record_frame + p.duration_frames
                    if p.record_frame < record + duration and taken_end > record:
                        duration -= taken_end - record
                        record = taken_end
            if duration <= 0:
                raise RuntimeError(f"AppendToTimeline failed for {it['path']}")
            placement = Placed(record, duration, it["path"])
            for kind in kinds:
                self.placed.append((kind, it["track_index"], placement))
            out.append(placement)
        return out

    def add_marker(self, frame: int, color: str, name: str, note: str, duration_frames: int) -> int:
        self._rec(
            "add_marker",
            frame=frame,
            color=color,
            name=name,
            note=note,
            duration_frames=duration_frames,
        )
        for shift in range(MARKER_NUDGE_LIMIT + 1):
            if frame + shift not in self.marker_frames:
                self.marker_frames.add(frame + shift)
                return frame + shift
        raise RuntimeError(f"no free marker frame near {frame} for {name!r}")
