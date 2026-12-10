# SPDX-License-Identifier: AGPL-3.0-or-later
"""Measures a recorded voice take (ADR-029): speech window, noise floor, peaks, loudness, clipping.

Reads the original asset bytes and never writes them back. Idempotent: the result depends only on
the bytes (and `capture.preroll_s`), so a second run stores the same numbers."""

import array
import asyncio
from datetime import UTC, datetime
from decimal import Decimal
import math
from pathlib import Path
import re
import shutil
import sys
import tempfile
from typing import Any
import uuid

import structlog

from lightwake_domain import live
from lightwake_domain.persistence.models import Asset, VoiceBlock, VoiceTake
from lightwake_worker.runner import Context

log = structlog.get_logger()

SILENCE_MIN_S = 0.25
SILENCE_FLOOR_DB = -50.0
NOISE_MARGIN_DB = 12.0
DEFAULT_PREROLL_S = 4.0
CLIP_LEVEL = 0.999
_EDGE_S = 0.05  # a silence that starts/ends this close to an edge touches it

_SIL_START = re.compile(r"silence_start:\s*(-?\d+(?:\.\d+)?)")
_SIL_END = re.compile(r"silence_end:\s*(-?\d+(?:\.\d+)?)")
_LUFS = re.compile(r"^\s*I:\s*(-?\d+(?:\.\d+)?|-inf)\s*LUFS", re.MULTILINE)
_TRUE_PEAK = re.compile(r"^\s*Peak:\s*(-?\d+(?:\.\d+)?|-inf)\s*dBFS", re.MULTILINE)


async def _run(*argv: str) -> tuple[int, bytes, str]:
    proc = await asyncio.create_subprocess_exec(
        *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    out, err = await proc.communicate()
    return proc.returncode or 0, out, err.decode(errors="replace")


def _db(x: float) -> float | None:
    return round(20 * math.log10(x), 2) if x > 0 else None


def _num(s: str) -> float | None:
    return None if s == "-inf" else float(s)


async def _probe(path: Path) -> tuple[float, int, int]:
    code, out, err = await _run(
        "ffprobe", "-v", "error", "-select_streams", "a:0",
        "-show_entries", "stream=sample_rate,channels:format=duration",
        "-of", "default=nw=1", str(path),
    )  # fmt: skip
    if code != 0:
        raise RuntimeError(f"ffprobe failed: {err.strip()[:300]}")
    found = dict(line.split("=", 1) for line in out.decode().split() if "=" in line)
    try:
        return float(found["duration"]), int(found["sample_rate"]), int(found["channels"])
    except (KeyError, ValueError) as exc:
        raise RuntimeError("ffprobe found no audio stream") from exc


def _pcm_stats(raw: bytes, channels: int, rate: int, preroll_s: float) -> dict[str, Any]:
    """Peak, clipped samples and pre-roll RMS from float32 PCM (interleaved, native rate)."""
    samples = array.array("f")
    samples.frombytes(raw[: len(raw) // 4 * 4])
    if sys.byteorder == "big":
        samples.byteswap()
    peak = max(max(samples), -min(samples)) if samples else 0.0
    clipped = sum(1 for x in samples if x >= CLIP_LEVEL or x <= -CLIP_LEVEL)
    head = samples[: int(preroll_s * rate) * channels]
    # The room's floor is the quiet part of the pre-roll: the count-in beeps bleed into it, so a
    # plain RMS over it would raise the threshold. Low percentile of 50 ms windows instead.
    win = max(int(0.05 * rate) * channels, 1)
    blocks = sorted(
        math.sqrt(sum(x * x for x in head[i : i + win]) / win)
        for i in range(0, len(head) - win + 1, win)
    )
    noise = blocks[len(blocks) // 5] if blocks else 0.0
    return {"peak": peak, "clipped": clipped, "noise_db": _db(noise)}


def _speech_window(
    stderr: str, duration: float, after_s: float = 0.0
) -> tuple[float | None, float | None]:
    """(start, end) from silencedetect lines; None when the whole file is silence.

    Sound that ends before `after_s` is the pre-roll (the count-in beeps bleeding from the
    speakers, a cough before the cue): it is never the voice, so the window starts after it."""
    silences: list[list[float]] = []
    for line in stderr.splitlines():
        if (m := _SIL_START.search(line)) and "silence_start" in line:
            silences.append([max(float(m.group(1)), 0.0), duration])
        if (m := _SIL_END.search(line)) and silences:
            silences[-1][1] = float(m.group(1))
    # the sounding stretches are the gaps between silences
    sounds: list[tuple[float, float]] = []
    cursor = 0.0
    for a, b in silences:
        if a - cursor > _EDGE_S:
            sounds.append((cursor, a))
        cursor = max(cursor, b)
    if duration - cursor > _EDGE_S:
        sounds.append((cursor, duration))
    sounds = [(max(a, after_s), b) for a, b in sounds if b > after_s]
    if not sounds:
        return None, None
    start, end = sounds[0][0], min(sounds[-1][1], duration)
    if end <= start:
        return None, None
    return start, end


async def measure_voice_file(
    path: Path, preroll_s: float, speech_after_s: float = 0.0
) -> dict[str, Any]:
    duration, rate, channels = await _probe(path)
    code, raw, err = await _run(
        "ffmpeg", "-nostdin", "-v", "error", "-i", str(path), "-vn", "-f", "f32le",
        "-acodec", "pcm_f32le", "-",
    )  # fmt: skip
    if code != 0:
        raise RuntimeError(f"ffmpeg decode failed: {err.strip()[-300:]}")
    stats = await asyncio.to_thread(_pcm_stats, raw, channels, rate, preroll_s)
    noise_db = stats["noise_db"]
    threshold = max(
        (noise_db if noise_db is not None else -90.0) + NOISE_MARGIN_DB, SILENCE_FLOOR_DB
    )
    code, _, err = await _run(
        "ffmpeg", "-nostdin", "-nostats", "-hide_banner", "-i", str(path), "-vn", "-af",
        f"silencedetect=noise={threshold}dB:d={SILENCE_MIN_S},ebur128=peak=true", "-f", "null", "-",
    )  # fmt: skip
    if code != 0:
        raise RuntimeError(f"ffmpeg failed: {err.strip()[-300:]}")
    start, end = _speech_window(err, duration, speech_after_s)
    lufs = _LUFS.findall(err)  # the last match is the Summary
    true_peak = _TRUE_PEAK.findall(err)
    return {
        "duration": duration,
        "speech_start": start,
        "speech_end": end,
        "peak_dbfs": _db(stats["peak"]),
        "true_peak_dbfs": _num(true_peak[-1]) if true_peak else None,
        "lufs": _num(lufs[-1]) if lufs else None,
        "noise_floor_dbfs": noise_db,
        "clipped_samples": stats["clipped"],
    }


def _d3(x: float) -> Decimal:
    return Decimal(f"{x:.3f}")


async def measure_voice_take(ctx: Context) -> dict[str, Any]:
    """payload: {take_id}"""
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        return {"skipped": "ffmpeg is not installed"}
    take = await ctx.session.get(VoiceTake, uuid.UUID(str(ctx.payload["take_id"])))
    if take is None:
        log.info("measure_voice_take.skipped", reason="take not found", job_id=str(ctx.job_id))
        return {"skipped": "take not found"}
    asset = await ctx.session.get(Asset, take.asset_id) if take.asset_id else None
    if asset is None:
        log.info("measure_voice_take.skipped", reason="asset not found", take_id=str(take.id))
        return {"skipped": "asset not found"}
    preroll = DEFAULT_PREROLL_S
    speech_after = 0.0  # a declared pre-roll is never voice: the search starts just before its end
    try:
        if (declared := (take.capture or {}).get("preroll_s")) is not None:
            preroll = max(float(declared) - 0.5, 0.5)
            speech_after = max(float(declared) - 0.5, 0.0)
    except TypeError, ValueError:
        pass
    data = await ctx.storage.get(asset.key)  # read only: the stored bytes are never rewritten
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"take{Path(asset.key).suffix}"
        path.write_bytes(data)
        m = await measure_voice_file(path, preroll, speech_after)
    if asset.duration_s is None:
        asset.duration_s = _d3(m["duration"])
    start, end = m["speech_start"], m["speech_end"]
    if start is None or end is None:
        log.info("measure_voice_take.no_speech", take_id=str(take.id))
        take.speech_start_s = take.speech_end_s = None
    else:
        take.speech_start_s, take.speech_end_s = _d3(start), _d3(end)
        take.duration_s = _d3(end - start)
    take.measurements = {
        "peak_dbfs": m["peak_dbfs"],
        "true_peak_dbfs": m["true_peak_dbfs"],
        "lufs": m["lufs"],
        "noise_floor_dbfs": m["noise_floor_dbfs"],
        "clipped_samples": m["clipped_samples"],
        "speech_start_s": None if start is None else round(start, 3),
        "speech_end_s": None if end is None else round(end, 3),
        "measured_at": datetime.now(UTC).isoformat(),
    }
    block = await ctx.session.get(VoiceBlock, take.block_id)
    if block is not None:
        await live.emit(ctx.session, block.project_id, live.VOICE, [take.id], ctx.actor)
    return {"take_id": str(take.id), "speech_start_s": start, "speech_end_s": end}
