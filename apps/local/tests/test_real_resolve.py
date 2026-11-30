# SPDX-License-Identifier: AGPL-3.0-or-later
"""RealResolve against a real DaVinci Resolve Studio. Opt-in: LIGHTWAKE_REAL_RESOLVE=1.

It creates a throwaway project (`lightwake-pytest-<epoch>`), asserts the API behaviour the adapter
and `FakeResolve` rely on, and deletes only that project. Run it with Resolve open on
`Untitled Project` and external scripting on (Preferences > General); `ensure_project` refuses to
switch away from another open project. Media is synthetic (ffmpeg lavfi in a temp dir).
"""

import os
from pathlib import Path
import shutil
import subprocess
import time

import pytest

from lightwake_local.resolve import RealResolve

from . import resolve_scenario

pytestmark = pytest.mark.skipif(
    os.environ.get("LIGHTWAKE_REAL_RESOLVE") != "1" or shutil.which("ffmpeg") is None,
    reason="set LIGHTWAKE_REAL_RESOLVE=1 (needs Resolve Studio running and ffmpeg)",
)


def ffmpeg(*args: str) -> None:
    subprocess.run(["ffmpeg", "-hide_banner", "-nostdin", "-y", "-v", "error", *args], check=True)


@pytest.fixture
def media(tmp_path: Path) -> dict[str, str]:
    out = {}
    for fps in (25, 30):
        path = tmp_path / f"clip{fps}.mov"
        ffmpeg("-f", "lavfi", "-i", f"smptebars=duration=4:size=320x180:rate={fps}",
               "-f", "lavfi", "-i", "sine=duration=4:sample_rate=48000",
               "-c:v", "prores_ks", "-profile:v", "0", "-c:a", "pcm_s16le", "-shortest", str(path))  # fmt: skip
        out[f"clip{fps}"] = str(path)
    wav = tmp_path / "tone.wav"
    ffmpeg("-f", "lavfi", "-i", "sine=duration=6:sample_rate=48000", "-ac", "2", str(wav))
    out["tone"] = str(wav)
    return out


@pytest.fixture
def project():
    name = f"lightwake-pytest-{int(time.time())}"
    resolve = RealResolve()
    yield name, resolve
    pm = resolve._resolve.GetProjectManager()
    current = pm.GetCurrentProject()
    if current is not None and current.GetName() == name:
        pm.CloseProject(current)
    pm.DeleteProject(name)  # only the project this test created


def test_placements_match_what_the_fake_models(project, media):
    name, real = project
    placed = resolve_scenario.run(real, name, media["clip25"], media["clip30"], media["tone"])
    assert [(p.record_frame, p.duration_frames) for p in placed] == resolve_scenario.EXPECTED
    assert real.add_marker(10, "Blue", "a", "", 1) == 10
    assert real.add_marker(10, "Red", "b", "", 1) == 11  # a taken frame: the next free one


def test_real_timeline_layout(project, media):
    name, real = project
    real.ensure_project(name)
    real.create_folders(["Takes"])
    real.import_media([media["clip25"]], "Takes")
    real.create_timeline("t", 25.0)
    real.create_timeline("t", 30.0)  # same name, other rate, project already has a timeline
    assert real.timeline_name == "t (2)"
    tl = real._timeline
    assert float(tl.GetSetting("timelineFrameRate")) == 30.0
    real.name_tracks({"1": "V1 Frames"}, {"1": "A1", "2": "A2"})
    assert tl.GetTrackName("audio", 2) == "A2"
    assert tl.GetTrackSubType("audio", 2) == "stereo"  # AddTrack("audio") alone is mono
    folder = real._folders["Takes"]
    assert [c.GetName() for c in folder.GetClipList()] == ["clip25.mov"]
    real.import_media([media["clip25"]], "Takes")  # a re-run reuses it
    assert len(folder.GetClipList()) == 1


def test_clip_markers_are_read_relative_to_the_clip_start(project, media, tmp_path):
    name, real = project
    tc = tmp_path / "tc.mov"  # starts at timecode 10:00:00:00: the marker frame must not include it
    ffmpeg("-f", "lavfi", "-i", "smptebars=duration=3:size=320x180:rate=25", "-c:v", "prores_ks",
           "-timecode", "10:00:00:00", str(tc))  # fmt: skip
    real.ensure_project(name)
    real.import_media([str(tc)])
    assert real._items[str(tc)].AddMarker(10, "Blue", "2.1 wide", "", 5)
    (m,) = real.read_clip_markers()
    assert (m["frame"], m["duration_frames"], m["fps"], m["name"]) == (10, 5, 25.0, "2.1 wide")
    assert os.path.realpath(m["clip"]) == os.path.realpath(str(tc))
