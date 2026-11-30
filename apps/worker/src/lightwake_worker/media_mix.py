# SPDX-License-Identifier: AGPL-3.0-or-later
"""Renders the guide's reference mix (`lightwake_domain.guide_mix`) with ffmpeg.

Pass 1 mixes every event and the sampled ducking envelope into a float WAV exactly as long as the
guide's clock. Pass 2 measures it and encodes AAC-LC (mono) with one static gain to the
project's mix loudness, at the first bitrate of the ladder that keeps the file under the byte cap.
ffmpeg is run with argument lists, never through a shell. Synchronous: the job runs it in a thread.
"""

import os
import subprocess
import tempfile

from lightwake_domain import guide_mix as gm
from lightwake_worker import media_audio

_FFPROBE = os.environ.get("FFPROBE") or os.path.join(os.path.dirname(media_audio.FFMPEG), "ffprobe")
if not os.path.dirname(media_audio.FFMPEG):
    _FFPROBE = "ffprobe"


def _ffmpeg(args: list[str]) -> None:
    media_audio._run(["-y", *args])


def _encode(
    wav: str, dst: str, plan: gm.MixPlan, before: dict[str, float] | None, kbps: int, trim_db: float
) -> None:
    chain = []
    if before is not None:
        # One static gain, not loudnorm: loudnorm falls back to a dynamic mode when the peak limits
        # the gain, and that would lift the ducked passages back up. The gain brings the mix to the
        # target loudness unless that would push the true peak over its ceiling.
        gain = min(plan.mix_lufs - before["lufs"], plan.true_peak_db - before["true_peak_db"])
        chain.append(f"volume={gain:.3f}dB")
    if trim_db:
        chain.append(f"volume={trim_db:.2f}dB")
    af = ["-af", ",".join(chain)] if chain else []
    _ffmpeg(
        [
            "-i",
            wav,
            *af,
            "-map_metadata",
            "-1",
            "-ac",
            str(gm.CHANNELS),
            "-c:a",
            "aac",
            "-b:a",
            f"{kbps}k",
            "-ar",
            str(gm.SAMPLE_RATE),
            "-movflags",
            "+faststart",
            "-f",
            "mp4",
            dst,
        ]
    )


def render(plan: gm.MixPlan, paths: dict[str, str]) -> gm.Rendered | None:
    """`paths` maps a source's `read_id` to a file on disk. None when even the lowest bitrate
    cannot fit the cap (the guide then ships without sound)."""
    kbps = gm.bitrate_for(plan.duration_s)
    if kbps is None:
        return None
    graph, env_index = gm.build_graph(plan)
    with tempfile.TemporaryDirectory(prefix="guide-mix-") as tmp:
        env_path = os.path.join(tmp, "envelope.f32")
        with open(env_path, "wb") as fh:
            fh.write(gm.sample_envelope(plan).tobytes())
        args: list[str] = []
        for event, opts in zip(plan.events, gm.inputs_for(plan), strict=True):
            args += [*opts, "-i", paths[event.source]]
        args += ["-f", "f32le", "-ar", str(gm.ENVELOPE_HZ), "-ac", "1", "-i", env_path]
        assert env_index == len(plan.events)
        wav = os.path.join(tmp, "mix.wav")
        _ffmpeg(
            [
                *args,
                "-filter_complex",
                graph,
                "-map",
                "[out]",
                "-ar",
                str(gm.SAMPLE_RATE),
                "-c:a",
                "pcm_f32le",
                wav,
            ]
        )
        try:
            before: dict[str, float] | None = media_audio.measure(wav)
            if before["lufs"] < -69:  # digital silence: nothing to normalise
                before = None
        except media_audio.UnreadableAudioError, ValueError, IndexError, KeyError:
            before = None
        dst = os.path.join(tmp, "mix.m4a")
        trim = 0.0
        after = None
        while True:
            _encode(wav, dst, plan, before, kbps, trim)
            if before is None or os.path.getsize(dst) > gm.MAX_BYTES:
                break
            after = media_audio.measure(dst)
            over = after["true_peak_db"] - media_audio.MAX_TRUE_PEAK
            if over <= 0 or trim <= -6:
                break
            trim -= max(over + 0.1, 0.5)  # AAC overshoots peaks a little: step the level down
        # a bigger-than-estimated file still has to fit: step down the ladder
        while os.path.getsize(dst) > gm.MAX_BYTES:
            lower = [k for k in gm.BITRATE_LADDER_K if k < kbps]
            if not lower:
                return None
            kbps = lower[0]
            _encode(wav, dst, plan, before, kbps, trim)
        with open(dst, "rb") as fh:
            data = fh.read()
        probe = subprocess.run(
            [
                _FFPROBE,
                "-v",
                "error",
                "-show_entries",
                "format=duration",
                "-of",
                "default=nw=1:nk=1",
                dst,
            ],
            capture_output=True,
            text=True,
            check=False,
        )
        try:
            duration = float(probe.stdout.strip())
        except ValueError:
            duration = plan.duration_s
    return gm.Rendered(
        data=data,
        mime="audio/mp4",
        duration_s=duration,
        bitrate_k=kbps,
        lufs=None if after is None else after["lufs"],
        true_peak_db=None if after is None else after["true_peak_db"],
    )
