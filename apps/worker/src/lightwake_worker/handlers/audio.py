# SPDX-License-Identifier: AGPL-3.0-or-later
"""Measures a stored audio file: duration (ffprobe) and integrated loudness (ffmpeg ebur128)."""

import asyncio
from decimal import Decimal
from pathlib import Path
import re
import shutil
import tempfile
from typing import Any
import uuid

from lightwake_domain.persistence.models import Asset
from lightwake_worker.runner import Context

_LUFS = re.compile(r"^\s*I:\s*(-?\d+(?:\.\d+)?)\s*LUFS", re.MULTILINE)


async def _run(*argv: str) -> tuple[int, str, str]:
    proc = await asyncio.create_subprocess_exec(
        *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE
    )
    out, err = await proc.communicate()
    return proc.returncode or 0, out.decode(errors="replace"), err.decode(errors="replace")


async def measure_file(path: Path) -> tuple[float | None, float | None]:
    code, out, err = await _run(
        "ffprobe", "-v", "error", "-show_entries", "format=duration",
        "-of", "default=nw=1:nk=1", str(path),
    )  # fmt: skip
    if code != 0:
        raise RuntimeError(f"ffprobe failed: {err.strip()[:300]}")
    duration = float(out.strip()) if out.strip() not in ("", "N/A") else None
    code, _, err = await _run(
        "ffmpeg", "-nostats", "-hide_banner", "-i", str(path), "-af", "ebur128", "-f", "null", "-"
    )
    if code != 0:
        raise RuntimeError(f"ffmpeg failed: {err.strip()[-300:]}")
    found = _LUFS.findall(err)  # the last match is the Summary (integrated loudness)
    return duration, float(found[-1]) if found else None


async def measure_audio(ctx: Context) -> dict[str, Any]:
    """payload: {asset_id}"""
    if not (shutil.which("ffmpeg") and shutil.which("ffprobe")):
        return {"skipped": "ffmpeg is not installed"}
    asset = await ctx.session.get(Asset, uuid.UUID(str(ctx.payload["asset_id"])))
    if asset is None:
        raise LookupError("asset not found")
    data = await ctx.storage.get(asset.key)
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / f"audio{Path(asset.key).suffix}"
        path.write_bytes(data)
        duration, lufs = await measure_file(path)
    asset.duration_s = Decimal(f"{duration:.3f}") if duration is not None else None
    asset.lufs = Decimal(f"{lufs:.2f}") if lufs is not None else None
    return {"duration_s": duration, "lufs": lufs}
