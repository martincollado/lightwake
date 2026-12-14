# SPDX-License-Identifier: AGPL-3.0-or-later
import json
from pathlib import Path
import shutil
import struct
import subprocess

import httpx
import pytest

from lightwake_local.__main__ import main
from lightwake_local.client import RunnerClient
from lightwake_local.package import (
    LevelAction,
    PackageManifest,
    ResolveAction,
    build_plan,
)
from lightwake_local.resolve import FakeResolve, ResolveUnavailableError
from lightwake_local.runner import Runner, RunnerError, parse_integrated_lufs

HAS_FFMPEG = shutil.which("ffmpeg") is not None


def manifest_dict(**over):
    base = {
        "package_id": "pkg1",
        "project_name": "Example",
        "version": 3,
        "fps": 25,
        "content_end_s": 30,
        "shots": [
            {"code": "1.1", "start_s": 0, "end_s": 6, "frame": {"local_path": "/in/f11.png"}},
            {"code": "1.2", "start_s": 6, "end_s": 14, "frame": {"url": "https://s/f12.png"}},
            {"code": "2.1", "start_s": 14, "end_s": 24, "frame": None},
        ],
        "voice_blocks": [
            {
                "code": "V1",
                "shot_codes": ["1.1", "1.2"],
                "take": {"duration_s": 8, "asset": {"local_path": "/in/v1.mp3"}},
            },
            {
                "code": "V2",
                "shot_codes": ["2.1"],
                "lead_s": 1,
                "duck_db": -14,
                "take": {"duration_s": 5, "asset": {"local_path": "/in/v2.mp3"}},
            },
        ],
        "cues": [
            {"code": "C1", "kind": "effect", "asset": {"local_path": "/in/c1.wav"},
             "start_s": 2, "end_s": 4},
            {"code": "C2", "kind": "ambience", "asset": {"local_path": "/in/c2.wav"},
             "start_s": 0, "end_s": 12},
            {"code": "C3", "kind": "ambience", "asset": {"local_path": "/in/c3.wav"},
             "start_s": 10, "end_s": 20},
            {"code": "C4", "kind": "room_tone", "start_s": 20, "end_s": 25},
        ],
        "music_segments": [
            {"asset": {"local_path": "/in/m.wav"}, "source_start_s": 0, "source_end_s": 20,
             "start_s": 0, "fade_out_s": 2},
        ],
        "mix": {"voice_lufs": -20},
        "spans": [
            {"kind": "no_music", "start_s": 25, "end_s": 28},
            {"kind": "silence", "start_s": 1, "end_s": 2},
        ],
        "markers": [{"time_s": 6, "name": "Cut", "color": "Red", "note": "n"}],
        "stock_uses": [
            {"shot_code": "2.1", "asset": {"local_path": "/in/s.mov"}, "start_s": 14,
             "end_s": 20, "source_start_s": 3, "lut": {"local_path": "/in/l.cube"}},
        ],
    }  # fmt: skip
    base.update(over)
    return base


@pytest.fixture
def plan(tmp_path):
    return build_plan(PackageManifest.model_validate(manifest_dict()), tmp_path / "wd")


def step(plan, sid):
    return next(s for s in plan.steps if s.id == sid)


def test_step_order(plan):
    assert [s.id for s in plan.steps] == ["0", "1", "2", "2b", "3", "4", "5", "6", "7", "8", "9"]
    assert plan.needs_resolve
    assert any("2.1 has no frame" in w for w in plan.warnings)
    assert any("C4" in w for w in plan.warnings)


def test_frame_clips_alternate_and_download(plan):
    s1 = step(plan, "1")
    assert len(s1.actions) == 2
    assert "z='1+0.04" in " ".join(s1.actions[0].args)
    assert "z='1.04-0.04" in " ".join(s1.actions[1].args)
    assert [a.url for a in step(plan, "0").actions if a] == ["https://s/f12.png"]


def test_voice_placement_in_plan(plan):
    placed = {a["code"]: a for a in step(plan, "3").actions[0].data}
    # hole 0..14, duration 8 -> 0 + 6/3
    assert placed["V1"]["start_s"] == 2.0
    # J-cut: hole starts at 14, lead 1
    assert placed["V2"]["start_s"] == 13.0
    assert placed["V1"]["path"].endswith("voice_level/V1.wav")


def test_voice_level_skipped_without_target(tmp_path):
    m = PackageManifest.model_validate(manifest_dict(mix={}))
    p = build_plan(m, tmp_path)
    assert step(p, "2b").actions == []
    assert step(p, "3").actions[0].data[0]["path"].endswith("voice/V1.wav")


def test_unknown_shot_in_voice_block(tmp_path):
    bad = manifest_dict()
    bad["voice_blocks"][0]["shot_codes"] = ["9.9"]
    with pytest.raises(ValueError, match="unknown shots"):
        build_plan(PackageManifest.model_validate(bad), tmp_path)


def test_ambience_tracks_and_effects(plan):
    s8 = step(plan, "8")
    append = next(a for a in s8.actions if a.op == "append")
    items = append.params["items"]
    tracks = {Path(i["path"]).stem: i["track_index"] for i in items if i["media_type"] == 2}
    assert tracks["C1"] == 2
    assert tracks["C2"] == 3
    assert tracks["C3"] == 5  # overlaps C2
    assert tracks["bed"] == 4
    assert tracks["V1"] == 1
    video = {Path(i["path"]).stem: i for i in items if i["media_type"] == 1}
    assert video["s"]["track_index"] == 2
    assert video["s"]["color"] == "Orange"
    assert video["s"]["start_frame"] == 75
    # the 2 s tail stays a source handle: the clip is placed for the shot only (150 frames)
    assert video["1.1".replace(".", "_")]["duration_frames"] == 150


def test_markers_and_timeline(plan):
    s8 = step(plan, "8")
    ops = [a.op for a in s8.actions]
    assert ops[:2] == ["ensure_project", "create_folders"]
    assert ops[2:-4].count("import_media") == ops[2:].index("create_timeline")
    assert ops[ops.index("create_timeline") + 1 :][:2] == ["name_tracks", "append"]
    assert next(a for a in s8.actions if a.op == "create_timeline").params["name"] == "Animatic v3"
    mk = next(a for a in s8.actions if a.op == "add_marker")
    assert mk.params["frame"] == 150
    folders = {a.params["folder"]: a.params["paths"] for a in s8.actions if a.op == "import_media"}
    assert set(folders) == {"Frames", "Voice", "Sound", "Music", "Stock"}
    assert all(p.endswith("_1.mov") or "_" in Path(p).name for p in folders["Frames"])
    assert any(p.endswith("s.mov") for p in folders["Stock"])
    assert not any(p.endswith(".cube") for paths in folders.values() for p in paths)


def test_envelope_in_step5(plan):
    env = step(plan, "5").actions[0].envelope
    assert env(27) == 0.0  # inside no_music
    # V2 uses its own -14 dB while V1 uses the default -11
    assert env(15) == pytest.approx(10 ** (-14 / 20))
    assert env(6) == pytest.approx(10 ** (-11 / 20))


def test_select_steps(plan):
    assert [s.id for s in plan.select(["3", "1"])] == ["1", "3"]
    with pytest.raises(ValueError):
        plan.select(["99"])


# --- Runner -----------------------------------------------------------------------------


def test_dry_run_runs_nothing(plan, tmp_path):
    calls = []
    out = []
    r = Runner(run=lambda a: calls.append(a), log=out.append)
    res = r.execute(plan)
    assert calls == []
    assert not (tmp_path / "wd").exists()
    assert res.dry_run
    assert any(line.startswith("[dry-run] step 8") for line in out)


def test_execute_without_resolve_fails_clearly(plan):
    r = Runner(dry_run=False, run=lambda a: None, log=lambda s: None)
    with pytest.raises(ResolveUnavailableError, match="Resolve"):
        r.execute(plan)


def test_execute_with_unavailable_resolve_factory(plan):
    def factory():
        raise ResolveUnavailableError("nope")

    r = Runner(dry_run=False, run=lambda a: None, resolve_factory=factory, log=lambda s: None)
    with pytest.raises(ResolveUnavailableError):
        r.execute(plan)


def test_resolve_step_with_fake(plan):
    fake = FakeResolve()
    r = Runner(dry_run=False, run=lambda a: None, resolve_factory=lambda: fake, log=lambda s: None)
    res = r.execute(plan, ["8"])
    ops = [c[0] for c in fake.calls]
    assert ops[0] == "ensure_project"
    assert ops.count("add_marker") == 1
    assert res.steps[-1]["status"] == "done"
    n_items = len(next(c for c in fake.calls if c[0] == "append")[1]["items"])
    assert n_items == 9  # 2 frames, 1 stock, 2 voices, 3 cues, 1 bed


def completed(stderr="", rc=0):
    return subprocess.CompletedProcess([], rc, "", stderr)


def test_runner_uses_arg_lists_and_levels(plan, tmp_path):
    calls = []

    def fake_run(argv):
        assert isinstance(argv, list)
        calls.append(argv)
        return completed("  I:         -30.0 LUFS\n")

    r = Runner(dry_run=False, run=fake_run, resolve_factory=FakeResolve, log=lambda s: None)
    res = r.execute(plan, ["2b", "6"])
    assert res.measurements["voice:V1"] == -30.0
    level_calls = [c for c in calls if "-af" in c]
    voice = next(c for c in level_calls if c[-1].endswith("voice_level/V1.wav"))
    assert voice[voice.index("-af") + 1] == "volume=10dB"  # -20 target - (-30)
    cue = next(c for c in level_calls if c[-1].endswith("cues/C1.wav"))
    # target -36 - (-30) = -6 dB, loop + trim
    assert "volume=-6dB" in cue[cue.index("-af") + 1]
    assert cue[cue.index("-stream_loop") + 1] == "-1"
    assert cue[cue.index("-t") + 1] == "2"


def test_ffmpeg_failure_raises(plan):
    r = Runner(dry_run=False, run=lambda a: completed("boom", 1), log=lambda s: None)
    with pytest.raises(RunnerError, match="boom"):
        r.execute(plan, ["2"])


def plan_env0(plan):
    return step(plan, "5").actions[0].envelope(0)


def test_envelope_written_as_f32(plan, tmp_path):
    r = Runner(dry_run=False, run=lambda a: completed(), resolve_factory=FakeResolve,
               log=lambda s: None)  # fmt: skip
    r.execute(plan, ["5"])
    raw = (tmp_path / "wd" / "music" / "envelope.f32").read_bytes()
    assert len(raw) == 30 * 1000 * 4
    assert struct.unpack("<f", raw[:4])[0] == pytest.approx(plan_env0(plan))


def test_parse_lufs():
    assert parse_integrated_lufs("x\n    I:         -23.4 LUFS\n  LRA: 3") == -23.4
    assert parse_integrated_lufs("  I:         -inf LUFS") == -70.0
    with pytest.raises(RunnerError):
        parse_integrated_lufs("nothing")


def test_report_voice_vs_bed(plan):
    def fake_run(argv):
        return completed("  I:         -20.0 LUFS\n")

    r = Runner(dry_run=False, run=fake_run, resolve_factory=FakeResolve, log=lambda s: None)
    res = r.execute(plan, ["9"])
    rep = res.report(plan)
    assert rep["package_id"] == "pkg1"
    assert {d["block"] for d in rep["voice_vs_bed"]} == {"V1", "V2"}
    assert rep["voice_vs_bed"][0]["voice_minus_bed_db"] == 0.0


def test_level_action_present(plan):
    assert any(isinstance(a, LevelAction) for a in step(plan, "6").actions)
    assert any(isinstance(a, ResolveAction) for a in step(plan, "8").actions)


# --- Client --------------------------------------------------------------------------------


def test_client_get_put_download(tmp_path):
    seen = []

    def handler(req: httpx.Request) -> httpx.Response:
        seen.append((req.method, str(req.url), req.headers.get("authorization")))
        if req.url.path == "/v1/runner/packages/pkg1" and req.method == "GET":
            return httpx.Response(200, json=manifest_dict())
        if req.url.path == "/v1/runner/packages/pkg1/report":
            return httpx.Response(204)
        return httpx.Response(200, content=b"bytes")

    with RunnerClient("https://api.test", "tok", transport=httpx.MockTransport(handler)) as c:
        m = c.get_package("pkg1")
        assert m.project_name == "Example"
        c.put_report("pkg1", {"ok": True})
        c.download("/media/a.png", tmp_path / "a" / "a.png")
        c.download("https://cdn.other/x.png", tmp_path / "x.png")
    assert (tmp_path / "a" / "a.png").read_bytes() == b"bytes"
    assert seen[0][2] == "Bearer tok"
    assert seen[1][0] == "PUT"
    assert seen[2][2] == "Bearer tok"
    assert seen[3][2] is None  # token never goes to another host


def test_client_requires_token():
    with pytest.raises(ValueError):
        RunnerClient("https://api.test", "")


# --- CLI ----------------------------------------------------------------------------------------


def test_cli_dry_run_and_execute_error(tmp_path, capsys, monkeypatch):
    def no_resolve(*_a, **_k):
        raise ResolveUnavailableError("Resolve not available")

    monkeypatch.setattr("lightwake_local.__main__.RealResolve", no_resolve)
    f = tmp_path / "pkg.json"
    f.write_text(json.dumps(manifest_dict()))
    assert main(["resolve", "1", "3", "--package", str(f), "--workdir", str(tmp_path / "w")]) == 0
    out = capsys.readouterr().out
    assert "[dry-run] step 1" in out
    assert "nothing was written" in out
    assert not (tmp_path / "w").exists()
    # --execute with step 8 and no Resolve installed -> clear error, exit 2
    rc = main(["resolve", "8", "--package", str(f), "--workdir", str(tmp_path / "w"), "--execute"])
    assert rc == 2
    assert "Resolve" in capsys.readouterr().err


# --- Real ffmpeg (skipped when missing) --------------------------------------------------------------


@pytest.mark.skipif(not HAS_FFMPEG, reason="ffmpeg not installed")
def test_real_ffmpeg_pipeline(tmp_path):
    src = tmp_path / "in"
    src.mkdir()

    def ff(*a):
        subprocess.run(["ffmpeg", "-hide_banner", "-loglevel", "error", "-y", *a], check=True)

    ff("-f", "lavfi", "-i", "color=c=red:s=640x360", "-frames:v", "1", str(src / "f.png"))
    ff("-f", "lavfi", "-i", "sine=f=440:d=3", str(src / "v.wav"))
    ff("-f", "lavfi", "-i", "sine=f=220:d=10", str(src / "m.wav"))
    ff("-f", "lavfi", "-i", "anoisesrc=d=1:a=0.3", str(src / "c.wav"))
    m = manifest_dict(
        fps=10,
        content_end_s=6,
        shots=[{"code": "1.1", "start_s": 0, "end_s": 1, "frame": {"local_path": str(src / "f.png")}}],
        voice_blocks=[
            {"code": "V1", "shot_codes": ["1.1"],
             "take": {"duration_s": 3, "asset": {"local_path": str(src / "v.wav")}}}
        ],
        cues=[{"code": "C1", "kind": "ambience", "asset": {"local_path": str(src / "c.wav")},
               "start_s": 0, "end_s": 4}],
        music_segments=[{"asset": {"local_path": str(src / "m.wav")}, "source_start_s": 0,
                         "source_end_s": 5, "start_s": 0, "fade_out_s": 1}],
        spans=[],
        markers=[],
        stock_uses=[],
    )  # fmt: skip
    p = build_plan(PackageManifest.model_validate(m), tmp_path / "wd")
    r = Runner(dry_run=False, log=lambda s: None)
    res = r.execute(p, ["1", "2", "2b", "3", "4", "5", "6", "9"])
    wd = tmp_path / "wd"
    for rel in ("frames/1_1.mov", "voice_level/V1.wav", "music/bed.wav", "cues/C1.wav",
                "mix/reference.mp3"):  # fmt: skip
        assert (wd / rel).stat().st_size > 0, rel
    assert "mix:reference" in res.measurements
    probe = subprocess.run(
        ["ffprobe", "-v", "error", "-select_streams", "v:0", "-show_entries",
         "stream=width,height,pix_fmt,nb_frames,codec_name", "-of", "json",
         str(wd / "frames/1_1.mov")],
        capture_output=True, text=True, check=True,
    )  # fmt: skip
    s = json.loads(probe.stdout)["streams"][0]
    assert (s["width"], s["height"], s["codec_name"]) == (1920, 1080, "prores")
    assert s["pix_fmt"] == "yuv422p10le"
    assert int(s["nb_frames"]) == 30  # 1 s + 2 s tail at 10 fps


# --- Voice studio: clips -----------------------------------------------------------


def _clip_manifest(blocks):
    return manifest_dict(voice_blocks=blocks)


def _a1_items(plan):
    res = FakeResolve()
    r = Runner(dry_run=False, run=lambda a: None, resolve_factory=lambda: res, log=lambda s: None)
    r.execute(plan, ["8"])
    items = next(c for c in res.calls if c[0] == "append")[1]["items"]
    # A1 plus the extra track that a punch-in over its mother take is moved to (A6)
    return [i for i in items if i["media_type"] == 2 and i["track_index"] in (1, 6)]


def test_old_manifest_without_clips_unchanged(tmp_path):
    m = PackageManifest.model_validate(manifest_dict())
    assert all(b.clips == [] and b.warnings == [] for b in m.voice_blocks)
    p = build_plan(m, tmp_path / "wd")
    placed = step(p, "3").actions[0].data
    assert placed == [
        {"code": "V1", "start_s": 2.0, "end_s": 10.0, "path": placed[0]["path"]},
        {"code": "V2", "start_s": 13.0, "end_s": 18.0, "path": placed[1]["path"]},
    ]


def test_two_cue_clips_on_a1_at_25fps(tmp_path):
    blk = {
        "code": "V1",
        "shot_codes": ["1.1", "1.2"],
        "take": {"duration_s": 8, "asset": {"local_path": "/in/legacy.mp3"}},  # ignored
        "clips": [
            {
                "cue": "V1.1",
                "take_number": 1,
                "asset": {"local_path": "/in/a.wav"},
                "file_start_s": 1.0,
                "speech_start_s": 0.5,
                "speech_end_s": 2.5,
                "duration_s": 3.0,
            },
            {
                "cue": "V1.2",
                "take_number": 2,
                "asset": {"local_path": "/in/b.wav"},
                "file_start_s": 5.2,
                "duration_s": 2.0,
            },
        ],
    }
    p = build_plan(PackageManifest.model_validate(_clip_manifest([blk])), tmp_path / "wd")
    assert not any("legacy" in str(getattr(a, "args", "")) for a in step(p, "2").actions)
    assert len(step(p, "2").actions) == 2
    assert len(step(p, "2b").actions) == 4  # measure + level per clip
    a1 = _a1_items(p)
    assert [(i["record_frame"], i["duration_frames"]) for i in a1] == [(25, 75), (130, 50)]
    # Ducking uses the speech window when known, the whole file otherwise.
    env = step(p, "5").actions[0].envelope
    assert [(v.start_s, v.end_s) for v in env.voices] == [(1.5, 3.5), (5.2, 7.2)]


def test_punch_child_sits_over_parent_after_it(tmp_path):
    blk = {
        "code": "V1",
        "shot_codes": ["1.1"],
        "clips": [
            {
                "cue": "V1.1",
                "take_number": 2,
                "asset": {"local_path": "/in/p.wav"},
                "file_start_s": 2.0,
                "duration_s": 1.0,
                "punch_of": 1,
            },
            {
                "cue": "V1.1",
                "take_number": 1,
                "asset": {"local_path": "/in/a.wav"},
                "file_start_s": 0.0,
                "duration_s": 5.0,
            },
        ],
    }
    p = build_plan(PackageManifest.model_validate(_clip_manifest([blk])), tmp_path / "wd")
    a1 = _a1_items(p)
    assert [i["record_frame"] for i in a1] == [0, 50]  # parent first, child on top
    assert a1[0]["record_frame"] <= a1[1]["record_frame"]
    assert a1[1]["record_frame"] + a1[1]["duration_frames"] <= a1[0]["duration_frames"]
    # Resolve cannot stack two clips on one track (it would drop the child): it goes to A6
    assert [i["track_index"] for i in a1] == [1, 6]


def test_punch_child_is_trimmed_with_fades_and_mutes_its_mother_under_it(tmp_path):
    blk = {
        "code": "V1",
        "shot_codes": ["1.1"],
        "clips": [
            {
                "cue": "V1.1",
                "take_number": 1,
                "asset": {"local_path": "/in/a.wav"},
                "file_start_s": 10.0,
                "duration_s": 12.0,
            },
            {
                "cue": "V1.1",
                "take_number": None,
                "asset": {"local_path": "/in/p.wav"},
                "file_start_s": 11.0,
                "duration_s": 6.0,
                "punch_of": 1,
                "trim_in_s": 3.0,
                "trim_out_s": 5.0,
            },
        ],
    }
    p = build_plan(PackageManifest.model_validate(_clip_manifest([blk])), tmp_path / "wd")
    conv = {a.label: a.args for a in step(p, "2").actions}
    mother = conv["voice V1.1.t1 to wav"]
    (child_label,) = [k for k in conv if "punch" in k]
    child = conv[child_label]
    # her file second 4..6 is where the child sounds (project 14..16): silent there
    assert mother[mother.index("-af") + 1] == "volume=0:enable='between(t,4.000,6.000)'"
    assert child[child.index("-af") + 1] == (
        "atrim=start=3.000:end=5.000,asetpts=PTS-STARTPTS,"
        "afade=t=in:d=0.010,afade=t=out:st=1.990:d=0.010"
    )
    a1 = _a1_items(p)
    assert [(i["record_frame"], i["duration_frames"]) for i in a1] == [(250, 300), (350, 50)]
    env = step(p, "5").actions[0].envelope
    assert (14.0, 16.0) in [(v.start_s, v.end_s) for v in env.voices]


def test_a_whole_take_plays_only_its_voice_window_with_the_mutes_shifted(tmp_path):
    blk = {
        "code": "V1",
        "shot_codes": ["1.1"],
        "clips": [
            {
                "cue": "V1.1",
                "take_number": 1,
                "asset": {"local_path": "/in/a.wav"},
                "file_start_s": 10.0,
                "speech_start_s": 4.2,
                "speech_end_s": 7.9,
                "duration_s": 12.0,
                "src_in_s": 4.12,
                "src_length_s": 3.86,
                "fade_in_s": 0.01,
                "fade_out_s": 0.01,
            },
            {
                "cue": "V1.1",
                "take_number": None,
                "asset": {"local_path": "/in/p.wav"},
                "file_start_s": 10.0,
                "duration_s": 12.0,
                "punch_of": 1,
                "trim_in_s": 5.0,
                "trim_out_s": 6.0,
            },
        ],
    }
    p = build_plan(PackageManifest.model_validate(_clip_manifest([blk])), tmp_path / "wd")
    conv = {a.label: a.args for a in step(p, "2").actions}
    mother = conv["voice V1.1.t1 to wav"]
    assert mother[mother.index("-af") + 1] == (
        "atrim=start=4.120:end=7.980,asetpts=PTS-STARTPTS,"
        "volume=0:enable='between(t,0.880,1.880)',"
        "afade=t=in:d=0.010,afade=t=out:st=3.850:d=0.010"
    )
    # the clip sits where its trimmed piece starts, and lasts as long as it
    a1 = _a1_items(p)
    assert (a1[0]["record_frame"], a1[0]["duration_frames"]) == (
        353,
        96,
    )  # 14.12 s, 3.86 s at 25 fps


def test_clip_warnings_and_flags_reach_report(tmp_path):
    blk = {
        "code": "V1",
        "shot_codes": ["1.1"],
        "warnings": ["V1.2 without take"],
        "clips": [
            {
                "cue": "V1.1",
                "take_number": 1,
                "asset": {"local_path": "/in/a.wav"},
                "file_start_s": 0.0,
                "duration_s": 2.0,
                "lossy": True,
                "latency_estimated": True,
                "needs_review": True,
            },
        ],
    }
    p = build_plan(PackageManifest.model_validate(_clip_manifest([blk])), tmp_path / "wd")
    assert any("V1.2 without take" in w for w in p.warnings)
    w = next(w for w in p.warnings if "lossy" in w)
    assert "latency estimated" in w and "needs review" in w
    r = Runner(dry_run=True, run=lambda a: None, log=lambda s: None).execute(p)
    assert any("lossy" in x for x in r.report(p)["warnings"])
