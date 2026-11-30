# SPDX-License-Identifier: AGPL-3.0-or-later
"""Audio listening renditions with the real ffmpeg on a synthetic tone (no project media)."""

import shutil
import subprocess

import pytest

from lightwake_domain import derivatives
from lightwake_worker import media_audio

pytestmark = pytest.mark.skipif(not shutil.which("ffmpeg"), reason="ffmpeg is not installed")


def _tone(seconds: int = 4, db: float = -26.0) -> bytes:
    """A quiet 440 Hz tone with a louder burst: something to normalise, as a WAV."""
    done = subprocess.run(
        ["ffmpeg", "-hide_banner", "-loglevel", "error", "-f", "lavfi",
         "-i", f"sine=frequency=440:duration={seconds}:sample_rate=48000",
         "-af", f"volume={db}dB", "-c:a", "pcm_s24le", "-f", "wav", "-"],
        capture_output=True, check=True,
    )  # fmt: skip
    return done.stdout


def test_voice_is_normalised_in_the_rendition_and_peaks_stay_safe():
    data = _tone()
    out = media_audio.render(data, derivatives.AUDIO_PROFILES_BY_KIND["voice"])
    assert [p.codec for p, *_ in out] == ["opus", "aac"]
    for _, encoded, _, _, m in out:
        assert m["lufs_in"] < -25
        assert -19.5 <= m["lufs_out"] <= -15.5  # listening level, minus any peak trim
        assert m["true_peak_out"] <= media_audio.MAX_TRUE_PEAK
        assert len(encoded) < len(data)
    assert out[0][1][:4] == b"OggS"


def test_effects_keep_their_level():
    out = media_audio.render(_tone(db=-40.0), derivatives.AUDIO_PROFILES_BY_KIND["sfx"][:1])
    m = out[0][4]
    assert abs(m["lufs_out"] - m["lufs_in"]) < 1.0 and m["normalized"] is False


def test_an_unreadable_original_is_reported():
    with pytest.raises(media_audio.UnreadableAudioError):
        media_audio.render(b"RIFF....nope", derivatives.AUDIO_PROFILES_BY_KIND["voice"][:1])
