# SPDX-License-Identifier: AGPL-3.0-or-later
"""Synthetic JPEGs with hand-written EXIF (no photo of anybody, no library to write EXIF).

Everything in them is invented. The image part is a 96x64 gradient JPEG, so the file really decodes; the EXIF is a
little-endian TIFF block built here, so tests control every tag.
"""

import base64
import struct

_PIXEL = base64.b64decode(
    "/9j/wAARCABAAGADASIAAhEBAxEB/8QAHwAAAQUBAQEBAQEAAAAAAAAAAAECAwQFBgcICQoL/8QAtRAAAgED"
    "AwIEAwUFBAQAAAF9AQIDAAQRBRIhMUEGE1FhByJxFDKBkaEII0KxwRVS0fAkM2JyggkKFhcYGRolJicoKSo0"
    "NTY3ODk6Q0RFRkdISUpTVFVWV1hZWmNkZWZnaGlqc3R1dnd4eXqDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ip"
    "qrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uHi4+Tl5ufo6erx8vP09fb3+Pn6/8QAHwEAAwEBAQEBAQEB"
    "AQAAAAAAAAECAwQFBgcICQoL/8QAtREAAgECBAQDBAcFBAQAAQJ3AAECAxEEBSExBhJBUQdhcRMiMoEIFEKR"
    "obHBCSMzUvAVYnLRChYkNOEl8RcYGRomJygpKjU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3"
    "eHl6goOEhYaHiImKkpOUlZaXmJmaoqOkpaanqKmqsrO0tba3uLm6wsPExcbHyMnK0tPU1dbX2Nna4uPk5ebn"
    "6Onq8vP09fb3+Pn6/9sAQwAJCQkJCQkQCQkQFhAQEBYeFhYWFh4mHh4eHh4mLiYmJiYmJi4uLi4uLi4uNzc3"
    "Nzc3QEBAQEBISEhISEhISEhI/9sAQwELDAwSERIfEREfSzMqM0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tL"
    "S0tLS0tLS0tLS0tLS0tLS0tLS0tLS0tL/90ABAAG/9oADAMBAAIRAxEAPwDigKeBTgKcBXoNnFFjQKcBTgKc"
    "BUtm0WNApwFOApwFS2bRY0CnAU4CnAVLZtFjQKcBTwKcBUtmsWNApwFOApwFS2bRZ//Q5MCnAU4CnAV2Nnmx"
    "Y0CnAU4CnAVLZtFjQKcBTgKeBUtm0WMAp4FOApwFS2bRY0CnAU4CnAVLZtFjQKcBTgKcBUtmsWf/0ebApwFO"
    "ApwFdDZ5EWNApwFOAp4FS2bRY0CnAU4CnAVLZtFjQKcBTgKcBUtm0WNApwFOApwFS2bRY0CnAU4CngVLZtFn"
    "/9LDAp4FOApwFaNniRY0CnAU4CnAVLZrFjQKcBTgKcBUtm0WNApwFOApwFS2bRY0CnAU8CnAVLZtFjQKcBTg"
    "KcBUtm0Wf//Z"
)
ASCII, BYTE, LONG, RATIONAL = 2, 1, 4, 5


def _ascii(text: str) -> tuple[int, int, bytes]:
    raw = text.encode() + b"\x00"
    return ASCII, len(raw), raw


def _rationals(values: list[float], scale: int = 1_000_000) -> tuple[int, int, bytes]:
    raw = b"".join(struct.pack("<II", round(v * scale), scale) for v in values)
    return RATIONAL, len(values), raw


def _dms(deg: float) -> tuple[int, int, bytes]:
    deg = abs(deg)
    d = int(deg)
    m = int((deg - d) * 60)
    s = (deg - d - m / 60) * 3600
    return RATIONAL, 3, struct.pack("<IIIIII", d, 1, m, 1, round(s * 10_000), 10_000)


def _ifd(entries: dict[int, tuple[int, int, bytes]], base: int) -> bytes:
    """An IFD placed at absolute TIFF offset `base`; values over 4 bytes go after the table."""
    table = struct.pack("<H", len(entries))
    tail = b""
    data_at = base + 2 + 12 * len(entries) + 4
    for tag, (typ, count, raw) in sorted(entries.items()):
        if len(raw) <= 4:
            table += struct.pack("<HHI", tag, typ, count) + raw.ljust(4, b"\x00")
        else:
            table += struct.pack("<HHII", tag, typ, count, data_at + len(tail))
            tail += raw + (b"\x00" if len(raw) % 2 else b"")
    return table + struct.pack("<I", 0) + tail


def make_jpeg(
    *,
    lat: float | None = None,
    lon: float | None = None,
    altitude: float | None = None,
    taken: str | None = None,  # "2026:11:14 08:41:00"
    offset: str | None = None,  # "+01:00"
    gps_utc: tuple[str, tuple[int, int, int]] | None = None,  # ("2026:11:14", (7, 41, 0))
    heading: float | None = None,
    heading_ref: str = "T",
    make: str | None = None,
    model: str | None = None,
    lens: str | None = None,
    focal: float | None = None,
    modified: str | None = None,  # IFD0 DateTime: when the file was saved, not the shot
) -> bytes:
    ifd0: dict[int, tuple[int, int, bytes]] = {}
    exif: dict[int, tuple[int, int, bytes]] = {}
    gps: dict[int, tuple[int, int, bytes]] = {}
    if make:
        ifd0[0x010F] = _ascii(make)
    if model:
        ifd0[0x0110] = _ascii(model)
    if modified:
        ifd0[0x0132] = _ascii(modified)
    if taken:
        exif[0x9003] = _ascii(taken)
    if offset:
        exif[0x9011] = _ascii(offset)
    if focal:
        exif[0x920A] = _rationals([focal], 10)
    if lens:
        exif[0xA434] = _ascii(lens)
    if lat is not None and lon is not None:
        gps[1] = _ascii("N" if lat >= 0 else "S")
        gps[2] = _dms(lat)
        gps[3] = _ascii("E" if lon >= 0 else "W")
        gps[4] = _dms(lon)
    if altitude is not None:
        gps[5] = (BYTE, 1, bytes([1 if altitude < 0 else 0]))
        gps[6] = _rationals([abs(altitude)], 100)
    if gps_utc:
        gps[7] = _rationals([float(x) for x in gps_utc[1]], 1)
        gps[0x1D] = _ascii(gps_utc[0])
    if heading is not None:
        gps[0x10] = _ascii(heading_ref)
        gps[0x11] = _rationals([heading], 100)
    if not (ifd0 or exif or gps):
        return _PIXEL

    # Sizes depend on the pointer entries being present, so fix the layout first.
    if exif:
        ifd0[0x8769] = (LONG, 1, struct.pack("<I", 0))
    if gps:
        ifd0[0x8825] = (LONG, 1, struct.pack("<I", 0))
    ifd0_len = len(_ifd(ifd0, 8))
    exif_at = 8 + ifd0_len
    exif_len = len(_ifd(exif, exif_at)) if exif else 0
    gps_at = exif_at + exif_len
    if exif:
        ifd0[0x8769] = (LONG, 1, struct.pack("<I", exif_at))
    if gps:
        ifd0[0x8825] = (LONG, 1, struct.pack("<I", gps_at))
    tiff = b"II*\x00" + struct.pack("<I", 8) + _ifd(ifd0, 8)
    if exif:
        tiff += _ifd(exif, exif_at)
    if gps:
        tiff += _ifd(gps, gps_at)
    payload = b"Exif\x00\x00" + tiff
    app1 = b"\xff\xe1" + struct.pack(">H", len(payload) + 2) + payload
    return _PIXEL[:2] + app1 + _PIXEL[2:]
