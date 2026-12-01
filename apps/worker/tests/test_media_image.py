# SPDX-License-Identifier: AGPL-3.0-or-later
"""Image renditions with real codecs on a synthetic image (no project media in tests)."""

from pathlib import Path

import pyvips

from lightwake_domain import derivatives
from lightwake_worker import media_image


def test_search_finds_the_lowest_quality_that_meets_the_target():
    calls = []

    def encode(q: int) -> bytes:
        calls.append(q)
        return bytes([q])

    q, data, score, tries = media_image.search_quality(encode, lambda b: float(b[0]), 61)
    assert (q, data, score) == (61, bytes([61]), 61.0) and tries == len(calls) <= 8
    # unreachable target: the top quality comes back with its best score
    q, _, score, _ = media_image.search_quality(encode, lambda b: 10.0, 99)
    assert q == media_image.Q_MAX and score == 10.0


def _synthetic_png(width: int = 900, height: int = 500) -> bytes:
    """A gradient with hard-edged shapes: flat areas and strokes, like a drawn storyboard."""
    xyz = pyvips.Image.xyz(width, height)
    r = (xyz[0] * 255 / width).cast("uchar")
    g = (xyz[1] * 255 / height).cast("uchar")
    b = ((xyz[0] + xyz[1]) % 64 * 4).cast("uchar")
    img = r.bandjoin([g, b]).copy(interpretation="srgb")
    img = img.draw_rect([20, 20, 20], 100, 100, 300, 200, fill=True)
    return img.pngsave_buffer()


def test_renditions_meet_their_targets_and_never_upscale():
    data = _synthetic_png()
    wanted = [
        derivatives.PROFILES_BY_NAME[n]
        for n in ("img.avif.w640", "img.webp.w320", "img.avif.w1920")
    ]
    out = media_image.render(data, wanted)
    assert [p.name for p, *_ in out] == [p.name for p in wanted]
    for profile, encoded, width, height, metrics in out:
        assert metrics["ssimulacra2"] >= profile.min_ssim2 or metrics["q"] == media_image.Q_MAX
        assert width == min(profile.width, 900) and height > 0
        decoded = pyvips.Image.new_from_buffer(encoded, "")
        assert decoded.width == width
        assert decoded.get("vips-loader").startswith("heif" if profile.fmt == "avif" else "webp")
        assert len(encoded) < len(data)


HEIC = Path(__file__).parent / "fixtures" / "sample.heic"  # 320x240, HEVC (x265), brand `heic`


def test_a_heic_original_gets_avif_and_webp_renditions():
    """ADR-044 open question 3: iPhones write HEVC HEIC, which the libvips of pyvips-binary cannot
    decode (its libheif has no HEVC decoder), so the worker decodes it with pillow-heif first."""
    data = HEIC.read_bytes()
    assert data[4:12] == b"ftypheic"
    wanted = [derivatives.PROFILES_BY_NAME[n] for n in ("img.avif.w320", "img.webp.w320")]
    out = media_image.render(data, wanted)
    assert [p.name for p, *_ in out] == [p.name for p in wanted]
    for profile, encoded, width, height, _metrics in out:
        assert (width, height) == (320, 240)  # not upscaled, aspect kept
        decoded = pyvips.Image.new_from_buffer(encoded, "")
        assert decoded.get("vips-loader").startswith("heif" if profile.fmt == "avif" else "webp")
        assert len(encoded) > 0


def test_a_corrupt_heic_is_reported_unreadable_not_retried():
    import pytest

    data = HEIC.read_bytes()
    for broken in (data[:80], data[:300]):  # headers only / truncated payload
        with pytest.raises(media_image.UnreadableImageError):
            media_image.render(broken, [derivatives.PROFILES_BY_NAME["img.avif.w320"]])


def test_an_unreadable_original_is_reported_not_retried():
    import pytest

    with pytest.raises(media_image.UnreadableImageError):
        media_image.render(
            b"\x89PNG\r\n\x1a\nnot really", [derivatives.PROFILES_BY_NAME["img.avif.w320"]]
        )


def test_warm_search_keeps_the_answer_and_widens_when_it_must():
    def run(optimum: int, hint: int | None):
        tried = []

        def encode(q: int) -> bytes:
            tried.append(q)
            return bytes([q])

        q, *_rest, tries = media_image.warm_search(
            encode, lambda b: 100.0 if b[0] >= optimum else 0.0, 50, hint
        )
        return q, tries

    assert run(67, 66) == (67, run(67, 66)[1]) and run(67, 66)[1] <= 5  # inside the window
    assert run(67, None)[0] == 67
    assert run(30, 70)[0] == 30  # optimum below the window: widened, still exact
    assert run(94, 60)[0] == 94  # above the window: widened


def _profiles(*names: str) -> list:
    return [derivatives.PROFILES_BY_NAME[n] for n in names]


def _one_profile_at_a_time(data: bytes, wanted: list) -> list[tuple]:
    """The pre-grouping algorithm, as the reference: profiles in the order given, every resized
    image kept, one Q hint per format (the Q of the previous profile of that format)."""
    import os
    import tempfile

    import pyvips

    out, resized, last_q = [], {}, {}
    with tempfile.TemporaryDirectory() as tmp:
        ref, dist = os.path.join(tmp, "ref.png"), os.path.join(tmp, "dist.png")
        for profile in wanted:
            if profile.width not in resized:
                img = pyvips.Image.thumbnail_buffer(data, profile.width, size="down")
                resized[profile.width] = img.colourspace("srgb").copy_memory()
            img = resized[profile.width]
            img.pngsave(ref, compression=1)

            def score(encoded: bytes) -> float:
                pyvips.Image.new_from_buffer(encoded, "").pngsave(dist, compression=1)
                return media_image.ssimulacra2_score(ref, dist)

            q, encoded, s, tries = media_image.warm_search(
                media_image._encoder(img, profile.fmt),
                score,
                profile.min_ssim2,
                last_q.get(profile.fmt),
            )
            last_q[profile.fmt] = q
            out.append((profile, encoded, img.width, img.height, q, tries))
    return out


def test_grouping_by_width_gives_the_same_renditions_in_the_same_order():
    """Every real profile (web widths, both formats, and the guide's 640 at its own target): the
    bytes, size and chosen Q equal the one-profile-at-a-time result, in the order of `wanted`."""
    data = _synthetic_png(1500, 900)
    wanted = list(derivatives.IMAGE_PROFILES)
    grouped = media_image.render(data, wanted, vips_concurrency=2)
    import pyvips

    getattr(pyvips, "concurrency_set")(2)  # noqa: B009 - the reference runs with the same threads
    reference = _one_profile_at_a_time(data, wanted)
    assert [p.name for p, *_ in grouped] == [p.name for p in wanted]
    for (profile, encoded, width, height, metrics), (_p, ref_bytes, rw, rh, rq, rtries) in zip(
        grouped, reference, strict=True
    ):
        assert (encoded, width, height, metrics["q"]) == (ref_bytes, rw, rh, rq), profile.name
        if profile.name != "img.avif.guide":  # its hint source changed: same Q, fewer searches
            assert metrics["tries"] == rtries, profile.name


def test_profiles_sharing_a_width_share_its_resize():
    wanted = _profiles("img.avif.w640", "img.webp.w640", "img.avif.guide")
    sizes = {(w, h) for _p, _e, w, h, _m in media_image.render(_synthetic_png(), wanted)}
    assert len(sizes) == 1


def test_each_width_is_decoded_and_resized_once(monkeypatch):
    import pyvips

    widths = []
    original = pyvips.Image.thumbnail_buffer

    def counting(data, width, **kwargs):
        widths.append(width)
        return original(data, width, **kwargs)

    monkeypatch.setattr(pyvips.Image, "thumbnail_buffer", staticmethod(counting))
    media_image.render(
        _synthetic_png(),
        _profiles("img.avif.w320", "img.avif.w640", "img.webp.w320", "img.webp.w640"),
    )
    assert widths == [320, 640]  # one resize per width, widths in first-seen order


def test_is_heif_tells_hevc_heif_from_avif():
    def ftyp(major: bytes, *compatible: bytes) -> bytes:
        body = major + b"\x00\x00\x00\x00" + b"".join(compatible)
        return (8 + len(body)).to_bytes(4, "big") + b"ftyp" + body

    assert media_image.is_heif(ftyp(b"heic", b"mif1", b"heic"))
    assert media_image.is_heif(ftyp(b"mif1", b"mif1", b"heic"))
    assert not media_image.is_heif(ftyp(b"mif1", b"mif1", b"avif"))
    assert not media_image.is_heif(ftyp(b"avif", b"mif1", b"avif"))
    assert not media_image.is_heif(b"\x89PNG\r\n\x1a\n" + b"\x00" * 16)
