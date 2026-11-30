# SPDX-License-Identifier: AGPL-3.0-or-later
"""Audio listening renditions (ADR-028): Opus (Ogg) and AAC-LC (M4A) through ffmpeg.

The original stays as uploaded (WAV/FLAC/MP3). For voice and music the rendition is normalised to
the listening loudness with a two-pass EBU R128 loudnorm (measure, then apply with the measured
values, linear mode), so every take and piece plays at the same level without touching the
original. Effects keep their level. Each rendition records the loudness and true peak measured
before and after, so the quality claim is checked, not assumed.

ffmpeg (9.0, pinned static build in the worker image; LGPL/GPL, compatible with AGPL) does the work.
Synchronous and CPU-bound: the job runs it in a thread.
"""

from collections.abc import Sequence
import json
import os
import re
import subprocess
import tempfile
import time

from lightwake_domain import derivatives

FFMPEG = os.environ.get("FFMPEG", "ffmpeg")
# Lossy encoders overshoot peaks (Opus at 64 kb/s by up to ~3 dB): a rendition whose decoded true
# peak ends above this is encoded again with less gain, measured again (at most five retries).
MAX_TRUE_PEAK = -1.0


class UnreadableAudioError(ValueError):
    """The original cannot be decoded: it gets no renditions and is served as it is."""


def _run(args: list[str]) -> str:
    done = subprocess.run(
        [FFMPEG, "-hide_banner", "-nostdin", *args], capture_output=True, text=True, check=False
    )
    if done.returncode != 0:
        raise UnreadableAudioError(done.stderr.strip()[-300:])
    return done.stderr


def measure(path: str) -> dict[str, float]:
    """Integrated loudness (LUFS), true peak (dBTP) and loudness range of a file."""
    err = _run(["-i", path, "-af", "loudnorm=print_format=json", "-f", "null", "-"])
    data = json.loads(re.findall(r"\{[^{}]*\}", err, re.S)[-1])
    return {
        "lufs": float(data["input_i"]),
        "true_peak_db": float(data["input_tp"]),
        "lra": float(data["input_lra"]),
        "threshold": float(data["input_thresh"]),
    }


def _filters(
    profile: derivatives.AudioProfile, before: dict[str, float], trim_db: float = 0.0
) -> list[str]:
    trim = f",volume={trim_db:.2f}dB" if trim_db else ""
    if not profile.normalize:
        return ["-af", f"volume={trim_db:.2f}dB"] if trim_db else []
    f = (
        f"loudnorm=I={derivatives.LISTEN_LUFS}:TP={derivatives.LISTEN_TRUE_PEAK}:LRA=11"
        f":measured_I={before['lufs']}:measured_TP={before['true_peak_db']}"
        f":measured_LRA={before['lra']}:measured_thresh={before['threshold']}:linear=true"
    )
    # loudnorm resamples to 192 kHz internally: bring it back to 48 kHz (Opus' native rate)
    return ["-af", f + ",aresample=48000" + trim]


def _codec(profile: derivatives.AudioProfile) -> list[str]:
    channels = ["-ac", str(profile.channels)] if profile.channels else []
    if profile.codec == "opus":
        return [*channels, "-c:a", "libopus", "-b:a", f"{profile.bitrate_k}k", "-vbr", "on",
                "-application", "audio", "-ar", "48000", "-f", "ogg"]  # fmt: skip
    return [*channels, "-c:a", "aac", "-b:a", f"{profile.bitrate_k}k", "-ar", "48000",
            "-movflags", "+faststart", "-f", "mp4"]  # fmt: skip


def render(data: bytes, wanted: Sequence[derivatives.Profile]) -> list[tuple]:
    """Renditions for `profiles` from the original bytes (see derive.Rendition)."""
    profiles = [p for p in wanted if isinstance(p, derivatives.AudioProfile)]
    out = []
    with tempfile.TemporaryDirectory(prefix="derive-audio-") as tmp:
        src = os.path.join(tmp, "original")
        with open(src, "wb") as fh:
            fh.write(data)
        before = measure(src)
        for profile in profiles:
            started = time.perf_counter()
            dst = os.path.join(tmp, profile.name + profile.suffix)
            trim = 0.0
            for _ in range(6):
                _run(["-y", "-i", src, "-map", "0:a:0", "-map_metadata", "-1",
                      *_filters(profile, before, trim), *_codec(profile), dst])  # fmt: skip
                after = measure(dst)
                over = after["true_peak_db"] - MAX_TRUE_PEAK
                if over <= 0:
                    break
                # AAC's overshoot is erratic: step down at least half a dB each time
                trim -= max(over + 0.1, 0.5)
            with open(dst, "rb") as fh:
                encoded = fh.read()
            out.append(
                (
                    profile,
                    encoded,
                    None,
                    None,
                    {
                        "codec": profile.codec,
                        "bitrate_k": profile.bitrate_k,
                        "normalized": profile.normalize,
                        "peak_trim_db": round(trim, 2),
                        "lufs_in": before["lufs"],
                        "lufs_out": after["lufs"],
                        "true_peak_in": before["true_peak_db"],
                        "true_peak_out": after["true_peak_db"],
                        "bytes": len(encoded),
                        "seconds": round(time.perf_counter() - started, 3),
                    },
                )
            )
    return out
