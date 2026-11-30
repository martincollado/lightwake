# SPDX-License-Identifier: AGPL-3.0-or-later
"""The guide's reference mix with the real ffmpeg on synthetic tones (no project media)."""

import array
import shutil
import subprocess

import pytest

from lightwake_domain import guide_mix as gm
from lightwake_worker import media_mix

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")


def _tone(path, freq=1000, seconds=2.0, db=-12.0):
    subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-y",
            "-f",
            "lavfi",
            "-i",
            f"sine=frequency={freq}:duration={seconds}:sample_rate=48000",
            "-af",
            f"volume={db}dB",
            "-c:a",
            "pcm_s16le",
            str(path),
        ],
        check=True,
    )


def _decode(data: bytes, tmp_path) -> array.array:
    src = tmp_path / "out.m4a"
    src.write_bytes(data)
    done = subprocess.run(
        [
            "ffmpeg",
            "-hide_banner",
            "-loglevel",
            "error",
            "-i",
            str(src),
            "-f",
            "s16le",
            "-ac",
            "1",
            "-ar",
            "8000",
            "-",
        ],
        capture_output=True,
        check=True,
    )
    samples = array.array("h")
    samples.frombytes(done.stdout)
    return samples


def _plan(events, duration=10.0, **kw):
    return gm.MixPlan(
        duration_s=duration,
        events=tuple(events),
        voices=kw.get("voices", ()),
        no_music=kw.get("no_music", ()),
        ramp_before_s=2.5,
        ramp_after_s=3.0,
        out_in_s=2.0,
        out_out_s=2.5,
        limiter=0.89,
        mix_lufs=-16.0,
        true_peak_db=-1.5,
    )


def _rms(samples, a, b, rate=8000):
    chunk = samples[int(a * rate) : int(b * rate)]
    return (sum(x * x for x in chunk) / max(len(chunk), 1)) ** 0.5


def test_a_voice_starts_within_one_frame_of_where_the_plan_puts_it(tmp_path):
    _tone(tmp_path / "v.wav", 1000, 2.0)
    ev = gm.Event(gm.LANE_VOICE, "V1", "v", "sha", 3.0, 0.0, None, 0.0)
    out = media_mix.render(_plan([ev]), {"v": str(tmp_path / "v.wav")})
    assert out is not None and out.mime == "audio/mp4"
    assert abs(out.duration_s - 10.0) < 0.05  # as long as the guide's clock
    samples = _decode(out.data, tmp_path)
    onset = next(i for i, x in enumerate(samples) if abs(x) > 1500) / 8000
    assert abs(onset - 3.0) <= 1 / 25  # +-1 frame at 25 fps, AAC priming included
    assert _rms(samples, 0.0, 2.8) < 50 and _rms(samples, 3.2, 4.8) > 1000
    assert _rms(samples, 5.5, 9.9) < 50  # silence after, up to the full length


def test_music_is_ducked_under_the_voice_and_a_no_music_span_is_silent(tmp_path):
    _tone(tmp_path / "m.wav", 300, 10.0)
    _tone(tmp_path / "v.wav", 1000, 3.0)
    music = gm.Event(gm.LANE_MUSIC, "Tema", "m", "s1", 0.0, 0.0, 10.0, 0.0)
    voice = gm.Event(gm.LANE_VOICE, "V1", "v", "s2", 2.0, 0.0, None, -40.0)  # near silent
    plan = _plan([music, voice], voices=((2.0, 5.0, -20.0),), no_music=((8.0, 10.0),))
    out = media_mix.render(plan, {"m": str(tmp_path / "m.wav"), "v": str(tmp_path / "v.wav")})
    assert out is not None
    samples = _decode(out.data, tmp_path)
    open_level, ducked, cut = (
        _rms(samples, 0.2, 1.0),
        _rms(samples, 3.0, 4.5),
        _rms(samples, 9.3, 9.9),
    )
    assert ducked < open_level * 0.25  # -20 dB under the voice, plus the ramp's slack
    assert cut < open_level * 0.05


def test_a_looped_cue_fills_its_window(tmp_path):
    _tone(tmp_path / "c.wav", 500, 1.0)
    cue = gm.Event(gm.LANE_CUE, "C1", "c", "s", 2.0, 0.0, 4.0, 0.0, loop=True)
    out = media_mix.render(_plan([cue]), {"c": str(tmp_path / "c.wav")})
    assert out is not None
    samples = _decode(out.data, tmp_path)
    assert _rms(samples, 3.5, 5.8) > 500 and _rms(samples, 6.5, 9.0) < 50


def test_a_mix_too_long_for_the_cap_is_not_rendered(tmp_path):
    ev = gm.Event(gm.LANE_VOICE, "V1", "v", "sha", 0.0, 0.0, None, 0.0)
    assert media_mix.render(_plan([ev], duration=5000.0), {"v": "unused"}) is None


def test_the_file_fits_the_budget_at_the_first_bitrate(tmp_path):
    _tone(tmp_path / "m.wav", 300, 30.0)
    music = gm.Event(gm.LANE_MUSIC, "Tema", "m", "s", 0.0, 0.0, 30.0, 0.0)
    out = media_mix.render(_plan([music], duration=30.0), {"m": str(tmp_path / "m.wav")})
    assert out is not None and out.bitrate_k == 64
    assert len(out.data) < gm.estimate_bytes(30.0, 64) * 1.3
    assert out.true_peak_db is not None and out.true_peak_db <= -1.0
