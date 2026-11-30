# SPDX-License-Identifier: AGPL-3.0-or-later
"""Quality bench of the renditions (ADR-028) on a real project folder, read in place.

    LIGHTWAKE_BENCH_DIR=/path/to/project uv run --package lightwake-worker python scripts/bench_derivatives.py

Reads `00_GUION/storyboard/*.png` (current frames only, never `antes-*` folders) and, if present,
the voice, music and effect files listed below; nothing is copied into the repository. Reports per
profile: bytes vs original, the chosen quality, SSIMULACRA2 (and, when libjxl's `ssimulacra2` tool
is installed, the reference score of the same pair to check the Python implementation), loudness
and true peak for audio, time and the process' peak memory. Only a project of the owner's own
choosing is used as the bench (never private family material).
"""

import os
from pathlib import Path
import resource
import shutil
import statistics
import subprocess
import sys
import tempfile
import time

from lightwake_domain import derivatives
from lightwake_worker import media_audio, media_image

AUDIO_PATTERNS = {
    "voice": ("02_PROXY/animatic/voice*/*.wav", 2),
    "music": ("04_AUDIO/MUSICA/*.wav", 1),
    "sfx": ("04_AUDIO/SFX/**/*.mp3", 2),
}


def reference_ssim2(ref_png: bytes, encoded: bytes) -> float | None:
    """libjxl's reference SSIMULACRA2 of the same pair, if its tool is installed."""
    tool = shutil.which("ssimulacra2")
    if tool is None:
        return None
    import pyvips

    with tempfile.TemporaryDirectory() as tmp:
        a, b = os.path.join(tmp, "a.png"), os.path.join(tmp, "b.png")
        Path(a).write_bytes(ref_png)
        pyvips.Image.new_from_buffer(encoded, "").pngsave(b)
        out = subprocess.run([tool, a, b], capture_output=True, text=True, check=True)
        return float(out.stdout.strip().split()[-1])


def bench_images(root: Path) -> None:
    import pyvips

    frames = sorted((root / "00_GUION/storyboard").glob("*.png"))
    print(f"\n## Images: {len(frames)} storyboard frames\n")
    totals: dict[str, list] = {p.name: [] for p in derivatives.IMAGE_PROFILES}
    original_bytes = 0
    diffs: list[float] = []
    started = time.perf_counter()
    for f in frames:
        data = f.read_bytes()
        original_bytes += len(data)
        for profile, encoded, width, _h, m in media_image.render(data, derivatives.IMAGE_PROFILES):
            totals[profile.name].append(m)
            if profile.name in ("img.avif.w640", "img.avif.guide"):
                ref = pyvips.Image.thumbnail_buffer(data, width, size="down").pngsave_buffer()
                r = reference_ssim2(ref, encoded)
                if r is not None:
                    diffs.append(abs(r - m["ssimulacra2"]))
    elapsed = time.perf_counter() - started
    print(f"originals: {original_bytes / 1e6:.1f} MB")
    print("| profile | total | vs originals | Q median | SSIM2 min / median | s per frame |")
    print("| --- | --- | --- | --- | --- | --- |")
    for name, ms in totals.items():
        b = sum(m["bytes"] for m in ms)
        q = statistics.median(m["q"] for m in ms)
        s2 = [m["ssimulacra2"] for m in ms]
        t = statistics.mean(m["seconds"] for m in ms)
        print(f"| {name} | {b / 1e3:.0f} KB | {100 * b / original_bytes:.1f} % | {q:.0f} | "
              f"{min(s2):.1f} / {statistics.median(s2):.1f} | {t:.2f} |")  # fmt: skip
    print(
        f"\nall profiles for all frames: {elapsed:.0f} s ({elapsed / len(frames):.1f} s per frame)"
    )
    if diffs:
        print(f"Python SSIMULACRA2 vs libjxl reference: mean |diff| {statistics.mean(diffs):.2f}, "
              f"max {max(diffs):.2f} over {len(diffs)} pairs")  # fmt: skip


def bench_audio(root: Path) -> None:
    print("\n## Audio\n")
    print("| file | profile | original | rendition | LUFS in -> out | true peak in -> out | trim |")
    print("| --- | --- | --- | --- | --- | --- | --- |")
    for kind, (pattern, limit) in AUDIO_PATTERNS.items():
        for path in sorted(root.glob(pattern))[:limit]:
            data = path.read_bytes()
            for p, encoded, _w, _h, m in media_audio.render(
                data, derivatives.AUDIO_PROFILES_BY_KIND[kind]
            ):
                print(f"| {path.name} | {p.name} | {len(data) / 1e3:.0f} KB | {len(encoded) / 1e3:.0f} KB | "
                      f"{m['lufs_in']:.1f} -> {m['lufs_out']:.1f} | {m['true_peak_in']:.1f} -> "
                      f"{m['true_peak_out']:.1f} | {m['peak_trim_db']} |")  # fmt: skip


def main() -> int:
    root = Path(os.environ.get("LIGHTWAKE_BENCH_DIR", ""))
    if not (root / "00_GUION/storyboard").is_dir():
        print(
            "set LIGHTWAKE_BENCH_DIR to a project folder with 00_GUION/storyboard", file=sys.stderr
        )
        return 2
    bench_images(root)
    bench_audio(root)
    peak = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
    print(
        f"\npeak memory of the bench process: {peak / (1024 * 1024 if sys.platform == 'darwin' else 1024):.0f} MB"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
