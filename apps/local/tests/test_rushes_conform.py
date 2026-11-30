# SPDX-License-Identifier: AGPL-3.0-or-later
"""Rushes and conform. Media is synthetic (ffmpeg lavfi in a temp dir), never real footage."""

import json
from pathlib import Path
import shutil
import subprocess

import httpx
import pytest

from lightwake_local import rushes
from lightwake_local.__main__ import main
from lightwake_local.client import RunnerClient
from lightwake_local.conform import build_items, parse_manifest, run_conform
from lightwake_local.resolve import FakeResolve
from lightwake_local.runner import RunnerError

HAS_FFMPEG = shutil.which("ffmpeg") is not None and shutil.which("ffprobe") is not None
needs_ffmpeg = pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg/ffprobe not installed")


def make_clip(path: Path, seconds: float = 2.0, fps: int = 25) -> Path:
    subprocess.run(
        ["ffmpeg", "-hide_banner", "-nostdin", "-y", "-v", "error", "-f", "lavfi", "-i",
         f"testsrc=duration={seconds}:size=320x240:rate={fps}", "-pix_fmt", "yuv420p", str(path)],
        check=True,
    )  # fmt: skip
    return path


@pytest.fixture
def folder(tmp_path):
    media = tmp_path / "rushes"
    media.mkdir()
    return media


def test_shot_code_is_read_from_the_start_of_the_name():
    assert rushes.shot_from_name("1.1_take2.mov") == "1.1"
    assert rushes.shot_from_name("12.3-wide.mp4") == "12.3"
    assert rushes.shot_from_name("A001_C002.mov") is None
    assert rushes.shot_from_name("2.1 wide, good take") == "2.1"  # a marker name, not a file
    assert rushes.shot_from_name("1.12345.mov") == "1.12345"  # no separator needed after digits


def test_markers_give_in_and_out_from_seconds_or_frames():
    got = rushes.takes_from_markers(
        [
            {"clip": "/x/a.mov", "in_s": 1.5, "out_s": 4, "shot": "2.1"},
            {"clip": "/x/1.2_b.mov", "frame": 50, "fps": 25, "duration_frames": 25},
        ]
    )
    assert (got[0].in_s, got[0].out_s, got[0].shot) == (1.5, 4.0, "2.1")
    assert (got[1].in_s, got[1].out_s, got[1].shot) == (2.0, 3.0, "1.2")
    with pytest.raises(RunnerError):
        rushes.takes_from_markers([{"in_s": 1}])
    with pytest.raises(RunnerError):
        rushes.takes_from_markers([{"clip": "/x/a.mov", "frame": 3}])


def test_resolve_markers_come_through_the_adapter():
    fake = FakeResolve(
        clip_markers=[{"clip": "/x/1.1_a.mov", "fps": 25.0, "frame": 25, "duration_frames": 50}]
    )
    (t,) = rushes.takes_from_resolve(fake)
    assert (t.in_s, t.out_s, t.shot) == (1.0, 3.0, "1.1")


def test_still_command_is_an_argument_list_with_the_middle_of_the_take():
    t = rushes.TakeFound("/x/a b.mov", "a b.mov", 2.0, 6.0)
    argv = rushes.still_argv("ffmpeg", t.source_ref, t.mid_s, "/w/s.jpg")
    assert isinstance(argv, list) and "/x/a b.mov" in argv
    assert argv[argv.index("-ss") + 1] == "4.000"


def test_dry_run_prints_the_plan_and_writes_nothing(folder, tmp_path, capsys):
    (folder / "1.1_take.mov").write_bytes(b"not a real video")
    work = tmp_path / "work"
    code = main(["rushes", "--project", "demo", "--folder", str(folder), "--workdir", str(work)])
    out = capsys.readouterr().out
    assert code == 0
    assert "[dry-run]" in out and "1.1_take.mov" in out and "shot=1.1" in out
    assert "nothing was written" in out
    assert not work.exists()


@needs_ffmpeg
def test_execute_takes_one_still_per_take_and_uploads_in_chunks(folder, tmp_path, monkeypatch):
    make_clip(folder / "1.1_a.mp4", 2)
    make_clip(folder / "A001.mp4", 3)
    (folder / "notes.txt").write_text("x")
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        return httpx.Response(200, json={"created": 2, "updated": 0, "unmatched_shots": []})

    monkeypatch.setattr(rushes, "CHUNK", 1)
    takes = rushes.scan_folder(folder, rushes.make_probe())
    assert [t.clip_name for t in takes] == ["1.1_a.mp4", "A001.mp4"]
    assert takes[1].out_s == pytest.approx(3.0, abs=0.1) and takes[0].shot == "1.1"
    result = rushes.extract_stills(takes, tmp_path / "work", dry_run=False, log=lambda _: None)
    assert len(result.stills) == 2
    for path in result.stills.values():
        assert path.read_bytes()[:3] == b"\xff\xd8\xff"  # a JPEG
    client = RunnerClient("http://localhost:8000", "tok", transport=httpx.MockTransport(handler))
    for chunk in rushes.chunks(takes):
        client.put_rushes("demo", [t.as_report() for t in chunk], result.stills)
    assert len(calls) == 2
    first = calls[0]
    assert first.method == "PUT" and first.url.path == "/v1/runner/rushes/demo"
    assert first.headers["authorization"] == "Bearer tok"
    body = first.read()
    assert b'name="stills"' in body and b"\xff\xd8\xff" in body and b"1.1_a.mp4" in body


def manifest(paths: list[Path], fps: float = 25.0, **over) -> dict:
    return {
        "format": "lightwake-conform-package/1",
        "package_id": "0123456789abcdef",
        "project": "demo",
        "project_name": "Demo",
        "fps": fps,
        "items": [
            {
                "take_id": f"t{i}",
                "shot": f"1.{i + 1}",
                "clip_name": p.name,
                "source_ref": str(p),
                "in_s": 0.5,
                "out_s": 1.5,
                "metaphor": "a held breath",
                **over,
            }
            for i, p in enumerate(paths)
        ],
    }


def test_conform_rejects_other_formats_and_empty_packages(tmp_path):
    with pytest.raises(RunnerError):
        parse_manifest({**manifest([]), "format": "lightwake-conform-package/9"})
    with pytest.raises(RunnerError):
        parse_manifest(manifest([]))


def test_conform_dry_run_does_not_touch_resolve_or_probe(tmp_path, capsys):
    f = tmp_path / "plan.json"
    f.write_text(json.dumps(manifest([tmp_path / "missing.mov"])))
    assert main(["conform", "--package", str(f)]) == 0
    out = capsys.readouterr().out
    assert "[dry-run]" in out and "missing.mov" in out and "not found on this machine" in out
    assert "nothing was written" in out


@needs_ffmpeg
def test_conform_builds_the_timeline_in_montage_order(tmp_path):
    a = make_clip(tmp_path / "a.mp4", 3)
    b = make_clip(tmp_path / "b.mp4", 3)
    m = parse_manifest(manifest([b, a]))
    fake = FakeResolve()
    report = run_conform(
        m,
        dry_run=False,
        resolve_factory=lambda: fake,
        probe=rushes.make_probe(),
        log=lambda _: None,
    )
    ops = [op for op, _ in fake.calls]
    assert ops == [
        "ensure_project", "create_folders", "import_media", "create_timeline",
        "name_tracks", "append", "append", "add_marker", "add_marker",
    ]  # fmt: skip
    kw = dict(fake.calls)
    assert kw["import_media"]["paths"] == [str(b), str(a)]
    assert kw["create_timeline"] == {"name": "Montage 01234567", "fps": 25.0}
    first, second = (items for op, kw2 in fake.calls if op == "append" for items in kw2["items"])
    assert first["path"] == str(b) and second["path"] == str(a)
    assert (first["start_frame"], first["end_frame"], first["record_frame"]) == (12, 37, 0)
    assert second["record_frame"] == 25  # the first take lasts 25 timeline frames
    assert "media_type" not in first or first["media_type"] is None
    assert report["takes"] == 2
    markers = [c for c in fake.calls if c[0] == "add_marker"]
    assert markers[0][1]["name"] == "1.1" and markers[0][1]["note"] == "a held breath"
    assert markers[1][1]["frame"] == 25


@needs_ffmpeg
def test_source_frames_follow_the_clips_own_rate_not_the_timeline(tmp_path):
    fast = make_clip(tmp_path / "fast.mp4", 3, fps=50)
    m = parse_manifest(manifest([fast], fps=25.0))
    items, _ = build_items(m, rushes.make_probe())
    (it,) = items
    assert (it["start_frame"], it["end_frame"]) == (25, 75)  # 0.5 s .. 1.5 s at 50 fps (exclusive)
    assert it["source_fps"] == 50
    assert it["duration_frames"] == 25  # and 25 frames on the 25 fps timeline


def test_execute_refuses_when_clips_are_missing(tmp_path):
    m = parse_manifest(manifest([tmp_path / "gone.mov"]))
    fake = FakeResolve()
    with pytest.raises(RunnerError, match=r"gone\.mov"):
        run_conform(m, dry_run=False, resolve_factory=lambda: fake, probe=None, log=lambda _: None)
    assert fake.calls == []


def test_conform_package_fetch_uses_the_runner_token():
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        return httpx.Response(200, json=manifest([Path("/x/a.mov")]))

    client = RunnerClient("http://localhost:8000", "tok", transport=httpx.MockTransport(handler))
    data = client.get_conform("abc")
    assert data["project"] == "demo"
    assert seen[0].url.path == "/v1/runner/conform/abc"
    assert seen[0].headers["authorization"] == "Bearer tok"


@needs_ffmpeg
def test_conform_follows_where_resolve_really_places_each_take(tmp_path):
    # 30 fps takes of 2.5 s on a 25 fps timeline: 62.5 frames. The plan asks for 62 and the
    # span rounds up, so Resolve (modelled by FakeResolve: floor) lands on 62, and the next
    # take starts right where this one ended.
    a = make_clip(tmp_path / "a.mp4", 3, fps=30)
    b = make_clip(tmp_path / "b.mp4", 3, fps=30)
    data = manifest([a, b])
    for it in data["items"]:
        it["in_s"], it["out_s"] = 0.0, 2.5
    fake = FakeResolve(clip_fps={str(a): 30.0, str(b): 30.0})
    run_conform(
        parse_manifest(data),
        dry_run=False,
        resolve_factory=lambda: fake,
        probe=rushes.make_probe(),
        log=lambda _: None,
    )
    placed = [p for _, _, p in fake.placed if p.path == str(a)] + [
        p for _, _, p in fake.placed if p.path == str(b)
    ]
    assert placed[0].record_frame + placed[0].duration_frames == placed[-1].record_frame
    markers = [kw["frame"] for op, kw in fake.calls if op == "add_marker"]
    assert markers == [0, placed[0].duration_frames]
