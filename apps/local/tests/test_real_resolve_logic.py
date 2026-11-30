# SPDX-License-Identifier: AGPL-3.0-or-later
"""RealResolve logic that needs no Resolve: a stub of the scripting objects stands in for it."""

from pathlib import Path
from types import SimpleNamespace

import pytest

from lightwake_local.resolve import RealResolve


def bare(lut_dir: Path) -> RealResolve:
    real = RealResolve.__new__(RealResolve)
    real._lut_dir = lut_dir
    real._luts = {}
    real._project = SimpleNamespace(RefreshLUTList=lambda: calls.append("refresh"))
    return real


calls: list[str] = []


def test_a_lut_outside_resolves_folder_is_copied_once_and_the_list_refreshed(tmp_path):
    calls.clear()
    lut_dir = tmp_path / "LUT"
    lut_dir.mkdir()
    cube = tmp_path / "match.cube"
    cube.write_text("LUT_3D_SIZE 2\n")
    real = bare(lut_dir)
    name = real._lut_name(str(cube))
    assert name.startswith("Lightwake/") and name.endswith("-match.cube")
    assert (lut_dir / name).read_text() == cube.read_text()
    assert real._lut_name(str(cube)) == name  # remembered
    assert calls == ["refresh"]


def test_a_lut_inside_resolves_folder_is_used_as_it_is(tmp_path):
    calls.clear()
    lut_dir = tmp_path / "LUT"
    (lut_dir / "Mine").mkdir(parents=True)
    cube = lut_dir / "Mine" / "look.cube"
    cube.write_text("x")
    assert bare(lut_dir)._lut_name(str(cube)) == "Mine/look.cube"
    assert calls == []


def test_a_lut_folder_that_cannot_be_written_says_what_to_do(tmp_path):
    cube = tmp_path / "match.cube"
    cube.write_text("x")
    locked = tmp_path / "locked"
    locked.mkdir()
    locked.chmod(0o500)
    try:
        with pytest.raises(RuntimeError, match="RESOLVE_LUT_DIR"):
            bare(locked)._lut_name(str(cube))
    finally:
        locked.chmod(0o700)


def test_a_dropped_clip_is_an_error_not_a_silent_loss():
    dead = SimpleNamespace(GetStart=lambda: None)
    pool = SimpleNamespace(AppendToTimeline=lambda info: [dead])
    media = SimpleNamespace(GetClipProperty=lambda key: {"Type": "Audio", "FPS": 25.0}[key])
    real = RealResolve.__new__(RealResolve)
    real._timeline = SimpleNamespace(GetStartFrame=lambda: 90000)
    real._pool = pool
    real._items = {"/a.wav": media}
    real._fps = 25.0
    item = {"path": "/a.wav", "start_frame": 0, "end_frame": 30, "record_frame": 10,
            "track_index": 1, "media_type": 2}  # fmt: skip
    with pytest.raises(RuntimeError, match="dropped"):
        real.append([item])


def test_ensure_project_refuses_to_switch_away_from_another_open_project():
    opened = SimpleNamespace(GetName=lambda: "Martin's film")
    pm = SimpleNamespace(
        GetCurrentProject=lambda: opened,
        LoadProject=lambda name: pytest.fail("must not switch"),
    )
    real = RealResolve.__new__(RealResolve)
    real._resolve = SimpleNamespace(GetProjectManager=lambda: pm)
    real._template = None
    with pytest.raises(RuntimeError, match="save and close"):
        real.ensure_project("Animatic project")
    # the target itself, or an untitled project, is fine
    for current in ("Animatic project", "Untitled Project"):
        loaded = SimpleNamespace(GetMediaPool=lambda: "pool")
        pm2 = SimpleNamespace(
            GetCurrentProject=lambda current=current: SimpleNamespace(GetName=lambda: current),
            LoadProject=lambda name, loaded=loaded: loaded,
        )
        real._resolve = SimpleNamespace(GetProjectManager=lambda pm2=pm2: pm2)
        real.ensure_project("Animatic project")
