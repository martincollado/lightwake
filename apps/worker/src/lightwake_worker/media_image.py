# SPDX-License-Identifier: AGPL-3.0-or-later
"""Image renditions (ADR-028): AVIF and WebP at several widths, quality chosen by measurement.

For each profile the original is resized once (never upscaled) and the lossless resized image is
the reference. The encoder quality is found by binary search: the lowest Q whose decoded result
scores at least the profile's SSIMULACRA2 target. A simple drawing needs a low Q, a detailed one a
higher Q; a fixed Q would waste bytes on the first and lose detail on the second.

libvips (pyvips + the pyvips-binary wheel, LGPL) encodes and decodes. The score comes from libjxl's
reference `ssimulacra2` tool (BSD-3, pinned static build in the worker image): native, ~0.1 s and
~200 MB per comparison. Where it is not installed (development, CI) the pure-Python `ssimulacra2`
package stands in (within ~0.3 points on real frames, but ~800 MB per comparison at 1376x768).
CPU-bound and synchronous: the job runs it in a thread.
"""

from collections.abc import Callable, Sequence
import io
import os
import shutil
import subprocess
import tempfile
import time
from typing import Any

from lightwake_domain import derivatives
from lightwake_worker import isolation

Q_MIN, Q_MAX = 20, 95
SSIMULACRA2_TOOL = os.environ.get("SSIMULACRA2", "ssimulacra2")


def ssimulacra2_score(ref_path: str, dist_path: str) -> float:
    """SSIMULACRA2 of two PNGs: libjxl's reference tool when present, the Python port otherwise."""
    tool = shutil.which(SSIMULACRA2_TOOL)
    if tool:
        out = subprocess.run(
            [tool, ref_path, dist_path], capture_output=True, text=True, check=True
        )
        return float(out.stdout.strip().split()[-1])
    from ssimulacra2 import compute_ssimulacra2

    return float(compute_ssimulacra2(ref_path, dist_path))


class UnreadableImageError(ValueError):
    """The original cannot be decoded: it gets no renditions and is served as it is."""


# ISO-BMFF `ftyp` brands of HEVC-coded HEIF (what iPhones write). AVIF is left to libvips: the
# generic `mif1`/`msf1` major brands count only when an HEVC brand is among the compatible ones,
# because AVIF files also use them.
_HEVC_BRANDS = (b"heic", b"heix", b"hevc", b"hevx", b"heim", b"heis")
_GENERIC_BRANDS = (b"mif1", b"msf1")
MAX_HEIF_PIXELS = 150_000_000  # a 48 MP phone photo is a third of this; guards decode memory


def is_heif(data: bytes) -> bool:
    if data[4:8] != b"ftyp":
        return False
    major = data[8:12]
    if major in _HEVC_BRANDS:
        return True
    if major not in _GENERIC_BRANDS:
        return False
    box = int.from_bytes(data[0:4], "big")
    compatible = data[16 : min(box, len(data))]
    brands = {compatible[i : i + 4] for i in range(0, len(compatible) - 3, 4)}
    return bool(brands & set(_HEVC_BRANDS))


def heif_to_png(data: bytes) -> bytes:
    """A HEIC/HEIF original as a lossless PNG for the rendition pipeline.

    The libvips shipped in pyvips-binary has libheif without an HEVC decoder (measured: "Support
    for this compression format has not been built in: HEVC"), so it reads AVIF but not an iPhone
    HEIC. pillow-heif bundles libheif with libde265 (LGPL) and applies the rotation/mirroring of
    the file, so the pixels come out upright. The ICC profile is kept (iPhones write Display P3).
    The original in storage is never touched: this is only the decode step."""
    import pillow_heif

    try:
        heif = pillow_heif.open_heif(io.BytesIO(data), convert_hdr_to_8bit=True)
        if heif.size[0] * heif.size[1] > MAX_HEIF_PIXELS:
            raise UnreadableImageError(f"image too large: {heif.size[0]}x{heif.size[1]}")
        image = heif.to_pillow()
        out = io.BytesIO()
        image.save(out, "PNG", compress_level=1, icc_profile=image.info.get("icc_profile"))
    except UnreadableImageError:
        raise
    except Exception as exc:  # pillow-heif raises ValueError/OSError/its own error types
        raise UnreadableImageError(str(exc).splitlines()[0] if str(exc) else "heif") from exc
    return out.getvalue()


def search_quality(
    encode: Callable[[int], bytes],
    score: Callable[[bytes], float],
    target: float,
    lo: int = Q_MIN,
    hi: int = Q_MAX,
) -> tuple[int, bytes, float, int]:
    """Lowest Q in [lo, hi] whose encoding scores >= target, as (q, data, score, tries).
    If even `hi` misses the target, `hi` is returned with its (best available) score."""
    best: tuple[int, bytes, float] | None = None
    top = hi
    tries = 0
    while lo <= hi:
        mid = (lo + hi) // 2
        data = encode(mid)
        s = score(data)
        tries += 1
        if s >= target:
            best = (mid, data, s)
            hi = mid - 1
        else:
            lo = mid + 1
    if best is None:
        data = encode(top)
        best = (top, data, score(data))
        tries += 1
    return best[0], best[1], best[2], tries


def warm_search(
    encode: Callable[[int], bytes],
    score: Callable[[bytes], float],
    target: float,
    hint: int | None,
    window: int = 8,
) -> tuple[int, bytes, float, int]:
    """`search_quality` started around `hint` (the Q a sibling width needed): renditions of one
    format at neighbouring widths land within a few points of each other. If the answer sits on an
    edge of the window (the true optimum may lie outside it), the full range is searched."""
    if hint is None:
        return search_quality(encode, score, target)
    lo, hi = max(Q_MIN, hint - window), min(Q_MAX, hint + window)
    q, data, s, tries = search_quality(encode, score, target, lo, hi)
    on_edge = (q == lo and lo > Q_MIN) or (s < target and hi < Q_MAX)
    if not on_edge:
        return q, data, s, tries
    q, data, s, more = search_quality(encode, score, target)
    return q, data, s, tries + more


def _encoder(image: Any, fmt: str) -> Callable[[int], bytes]:
    if fmt == "avif":
        return lambda q: image.heifsave_buffer(Q=q, compression="av1", effort=4, keep="none")
    if fmt == "webp":
        return lambda q: image.webpsave_buffer(Q=q, effort=4, keep="none", smart_subsample=True)
    raise ValueError(f"unknown image format {fmt!r}")


class _Config:
    vips_concurrency = 2  # libvips threads per image operation


_config = _Config()


def configure(*, vips_concurrency: int) -> None:
    """Worker settings -> this module (called once at startup, like mail.configure)."""
    _config.vips_concurrency = vips_concurrency


def render_isolated(data: bytes, wanted: Sequence[derivatives.Profile]) -> list[tuple]:
    """`render` in a short-lived child process when isolation is on (see `isolation`), so the
    job's peak memory returns to the system when it ends; in this process otherwise."""
    if not isolation.enabled():
        return render(data, wanted)
    return isolation.run_isolated(
        render, data, list(wanted), _config.vips_concurrency, name="image-renditions"
    )


def render(
    data: bytes, wanted: Sequence[derivatives.Profile], vips_concurrency: int | None = None
) -> list[tuple]:
    """Renditions for `profiles` from the original bytes (see derive.Rendition), in the order of
    `wanted`. They are made one WIDTH at a time (all the profiles of a width share its resized
    reference) and the resized image is dropped before the next width, so memory holds one
    resized image instead of all of them. The Q hint of a (format, target) is the Q of the previous
    profile with that format and target, as it always was between widths."""
    profiles = [p for p in wanted if isinstance(p, derivatives.ImageProfile)]
    if is_heif(data):
        data = heif_to_png(data)
    import pyvips

    pyvips.cache_set_max(0)  # nothing kept between jobs: the worker's memory stays flat
    # getattr: pyvips adds this name at import time, where the type checker cannot see it
    getattr(pyvips, "concurrency_set")(vips_concurrency or _config.vips_concurrency)  # noqa: B009

    by_width: dict[
        int, list[int]
    ] = {}  # width -> indexes into `profiles`, widths in first-seen order
    for index, profile in enumerate(profiles):
        by_width.setdefault(profile.width, []).append(index)

    made: dict[int, tuple] = {}
    with tempfile.TemporaryDirectory(prefix="derive-") as tmp:
        ref_path, dist_path = os.path.join(tmp, "ref.png"), os.path.join(tmp, "dist.png")
        # (format, target) -> Q of the previous profile with that format and target: the next search's
        # hint. Keyed by target too: the guide profile (target 70) sits between two web widths in
        # width order and its Q (~22) would be a bad hint for the next web width (~75).
        last_q: dict[tuple[str, float], int] = {}
        for width, indexes in by_width.items():
            # size="down": a narrower original keeps its own width (never upscaled)
            try:
                img = pyvips.Image.thumbnail_buffer(data, width, size="down")
            except pyvips.Error as exc:
                raise UnreadableImageError(str(exc).splitlines()[0]) from exc
            if img.hasalpha():
                img = img.flatten(background=[255, 255, 255])
            # materialised: libvips streams, and the image is encoded several times
            img = img.colourspace("srgb").copy_memory()
            img.pngsave(ref_path, compression=1)

            def score(encoded: bytes) -> float:
                pyvips.Image.new_from_buffer(encoded, "").pngsave(dist_path, compression=1)
                return ssimulacra2_score(ref_path, dist_path)

            for index in indexes:
                profile = profiles[index]
                started = time.perf_counter()
                q, encoded, s, tries = warm_search(
                    _encoder(img, profile.fmt),
                    score,
                    profile.min_ssim2,
                    last_q.get((profile.fmt, profile.min_ssim2)),
                )
                last_q[(profile.fmt, profile.min_ssim2)] = q
                made[index] = (
                    profile,
                    encoded,
                    img.width,
                    img.height,
                    {
                        "q": q,
                        "ssimulacra2": round(s, 2),
                        "target": profile.min_ssim2,
                        "tries": tries,
                        "bytes": len(encoded),
                        "seconds": round(time.perf_counter() - started, 3),
                        "metric": "libjxl" if shutil.which(SSIMULACRA2_TOOL) else "python",
                        "encoder": f"libvips {pyvips.version(0)}.{pyvips.version(1)}.{pyvips.version(2)}",
                    },
                )
            del img  # this width is done: its pixels go before the next width is decoded
    return [made[i] for i in range(len(profiles))]
