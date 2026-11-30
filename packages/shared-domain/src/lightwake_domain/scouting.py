# SPDX-License-Identifier: AGPL-3.0-or-later
"""Scouting photos (README §4.3, E12): what the file says about where and when it was taken.

Pure: bytes in, plain facts out. Nothing here is a guess dressed as data:
- a position exists only if the file carries GPS; otherwise there is none;
- the instant of the photo is known only from `OffsetTimeOriginal`, or from the GPS UTC stamp
  (then the camera's own offset is derived from it). With neither, the time stays «local time
  without zone» and no sun is computed until somebody picks the zone of the place;
- the compass heading is what the camera recorded, and says whether it is magnetic or true.
The sun is never stored: it is computed on read with `sun.position()`.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
import io
import math
from typing import Any
from zoneinfo import ZoneInfo

import exifread

from lightwake_domain import sun
from lightwake_domain.errors import ValidationError

NEAR_LOCATION_M = 150.0
BEHIND_TOLERANCE = 30.0  # same rule as sun.sun_behind_camera

_HEIC_BRANDS = (b"heic", b"heix", b"hevc", b"hevx", b"mif1", b"msf1", b"heim", b"heis", b"avif")


@dataclass(frozen=True)
class PhotoFacts:
    """JSON-safe facts read from a photo. `lat`/`lon` are None when the file has no GPS."""

    lat: float | None
    lon: float | None
    altitude_m: float | None
    taken_local: str | None  # naive local wall-clock time, ISO (what the camera showed)
    utc_offset: str | None  # "+01:00" when the instant is known
    offset_source: str | None  # "exif" | "gps" | None
    heading: float | None  # degrees clockwise from north
    heading_ref: str | None  # "magnetic" | "true" | None
    make: str | None
    model: str | None
    lens: str | None
    focal_mm: float | None
    focal_35mm: float | None

    def as_dict(self) -> dict[str, Any]:
        return {
            "lat": self.lat,
            "lon": self.lon,
            "altitude_m": self.altitude_m,
            "taken_local": self.taken_local,
            "utc_offset": self.utc_offset,
            "offset_source": self.offset_source,
            "heading": self.heading,
            "heading_ref": self.heading_ref,
            "make": self.make,
            "model": self.model,
            "lens": self.lens,
            "focal_mm": self.focal_mm,
            "focal_35mm": self.focal_35mm,
        }


def _ratio(value: Any) -> float | None:
    try:
        return float(value.num) / float(value.den) if value.den else None
    except AttributeError, TypeError, ValueError:
        return None


def _ratios(tag: Any) -> list[float] | None:
    try:
        out = [_ratio(v) for v in tag.values]
    except AttributeError, TypeError:
        return None
    return None if any(v is None for v in out) else [v for v in out if v is not None]


def _text(tags: dict[str, Any], key: str) -> str | None:
    tag = tags.get(key)
    if tag is None:
        return None
    clean = str(tag).replace("\x00", "").strip()
    return clean or None


def _dms(tags: dict[str, Any], key: str, ref_key: str, negative: str) -> float | None:
    parts = _ratios(tags.get(key)) if key in tags else None
    ref = _text(tags, ref_key)
    if not parts or len(parts) != 3 or ref is None:
        return None
    value = parts[0] + parts[1] / 60 + parts[2] / 3600
    return -value if ref.upper().startswith(negative) else value


def _offset_label(minutes: int) -> str:
    sign = "+" if minutes >= 0 else "-"
    hours, rest = divmod(abs(minutes), 60)
    return f"{sign}{hours:02d}:{rest:02d}"


def _parse_offset(text: str | None) -> int | None:
    """ "+01:00" → minutes. Anything else (empty, garbage, out of range) is unknown."""
    if not text or len(text) != 6 or text[0] not in "+-" or text[3] != ":":
        return None
    try:
        minutes = int(text[1:3]) * 60 + int(text[4:6])
    except ValueError:
        return None
    if minutes > 14 * 60 or int(text[4:6]) > 59:
        return None
    return -minutes if text[0] == "-" else minutes


def _gps_utc(tags: dict[str, Any]) -> datetime | None:
    stamp = _ratios(tags.get("GPS GPSTimeStamp")) if "GPS GPSTimeStamp" in tags else None
    day = _text(tags, "GPS GPSDate")
    if not stamp or len(stamp) != 3 or not day:
        return None
    try:
        when = datetime.strptime(day, "%Y:%m:%d").replace(tzinfo=UTC)
        return when + timedelta(seconds=stamp[0] * 3600 + stamp[1] * 60 + stamp[2])
    except ValueError:
        return None


def _taken(tags: dict[str, Any]) -> tuple[str | None, int | None, str | None]:
    """(naive local time ISO, offset minutes, source of the offset)."""
    # Only the moment of the shot. `Image DateTime` is when the file was last saved, so it is
    # never a substitute: without DateTimeOriginal the time is unknown.
    raw = _text(tags, "EXIF DateTimeOriginal")
    if raw is None:
        return None, None, None
    try:
        local = datetime.strptime(raw, "%Y:%m:%d %H:%M:%S")
    except ValueError:
        return None, None, None
    offset = _parse_offset(_text(tags, "EXIF OffsetTimeOriginal"))
    if offset is not None:
        return local.isoformat(), offset, "exif"
    utc = _gps_utc(tags)
    if utc is not None:
        diff = (local - utc.replace(tzinfo=None)).total_seconds() / 60
        snapped = round(diff / 15) * 15
        # the camera clock and the GPS clock should agree within a few minutes (time zones come in 15-minute steps); if not, trust neither
        if abs(diff - snapped) <= 3 and abs(snapped) <= 14 * 60:
            return local.isoformat(), int(snapped), "gps"
    return local.isoformat(), None, None


def reject_heic() -> None:
    raise ValidationError("HEIC/AVIF photos are not supported: export them as JPEG")


def extract(data: bytes) -> PhotoFacts:
    """Reads the EXIF of a JPEG, PNG or WebP. A file without EXIF gives all-None facts (the
    «no GPS» state), not an error. HEIC/AVIF are refused: we do not store what browsers cannot show."""
    if data[4:12].startswith(b"ftyp") and data[8:12] in _HEIC_BRANDS:
        reject_heic()
    try:
        tags = exifread.process_file(io.BytesIO(data), details=False, extract_thumbnail=False)
    except Exception as exc:  # exifread raises assorted errors on truncated/odd files
        raise ValidationError("the photo metadata could not be read") from exc

    lat = _dms(tags, "GPS GPSLatitude", "GPS GPSLatitudeRef", "S")
    lon = _dms(tags, "GPS GPSLongitude", "GPS GPSLongitudeRef", "W")
    if lat is None or lon is None or not (-90 <= lat <= 90 and -180 <= lon <= 180):
        lat = lon = None
    if lat == 0 and lon == 0:  # the «null island» some cameras write when they had no fix
        lat = lon = None

    alt = _ratios(tags.get("GPS GPSAltitude")) if "GPS GPSAltitude" in tags else None
    altitude = None
    if lat is not None and alt:
        below = tags.get("GPS GPSAltitudeRef")
        altitude = -alt[0] if below is not None and below.values == [1] else alt[0]

    heading_tag = (
        _ratios(tags.get("GPS GPSImgDirection")) if "GPS GPSImgDirection" in tags else None
    )
    heading = round(heading_tag[0] % 360, 1) if heading_tag else None
    ref = _text(tags, "GPS GPSImgDirectionRef")
    heading_ref = (
        {"M": "magnetic", "T": "true"}.get((ref or "").upper()[:1]) if heading is not None else None
    )

    taken, offset, source = _taken(tags)
    focal = _ratios(tags.get("EXIF FocalLength")) if "EXIF FocalLength" in tags else None
    focal35 = tags.get("EXIF FocalLengthIn35mmFilm")
    return PhotoFacts(
        lat=round(lat, 6) if lat is not None else None,
        lon=round(lon, 6) if lon is not None else None,
        altitude_m=round(altitude, 1) if altitude is not None else None,
        taken_local=taken,
        utc_offset=_offset_label(offset) if offset is not None else None,
        offset_source=source,
        heading=heading,
        heading_ref=heading_ref,
        make=_text(tags, "Image Make"),
        model=_text(tags, "Image Model"),
        lens=_text(tags, "EXIF LensModel"),
        focal_mm=round(focal[0], 1) if focal else None,
        focal_35mm=float(focal35.values[0]) if focal35 is not None and focal35.values else None,
    )


def instant(facts: dict[str, Any], tz: str | None = None) -> datetime | None:
    """The aware instant of the photo: from the recorded offset, else from a zone the user
    picked (IANA, through zoneinfo, so DST is right). None when neither exists."""
    local = facts.get("taken_local")
    if not local:
        return None
    naive = datetime.fromisoformat(local)
    offset = _parse_offset(facts.get("utc_offset"))
    if offset is not None:
        return naive.replace(tzinfo=timezone(timedelta(minutes=offset)))
    if tz:
        try:
            return naive.replace(tzinfo=ZoneInfo(tz))
        except (KeyError, ValueError, OSError) as exc:
            raise ValidationError("unknown time zone", tz=tz) from exc
    return None


def _angle_diff(a: float, b: float) -> float:
    return abs((a - b + 180) % 360 - 180)


def sun_at_photo(facts: dict[str, Any], tz: str | None = None) -> dict[str, Any] | None:
    """Where the sun was when the photo was taken, and whether it was behind the camera.
    None without GPS or without a known instant; `behind_camera` None without a heading."""
    lat, lon = facts.get("lat"), facts.get("lon")
    when = instant(facts, tz)
    if lat is None or lon is None or when is None:
        return None
    azimuth, elevation = sun.position(when, lat, lon)
    heading = facts.get("heading")
    behind = None
    if heading is not None:
        diff = _angle_diff(azimuth, (heading + 180) % 360)
        behind = elevation > 0 and diff <= BEHIND_TOLERANCE
    return {
        "at": when.isoformat(),
        "azimuth": round(azimuth, 1),
        "elevation": round(elevation, 1),
        "kind": sun._kind(elevation, sun.Thresholds()),
        "behind_camera": behind,
    }


def behind_camera_on(
    facts: dict[str, Any], on: date, tz: str
) -> list[tuple[datetime, datetime]] | None:
    """Spans of another day (the shoot) when the sun is behind the camera again."""
    lat, lon, heading = facts.get("lat"), facts.get("lon"), facts.get("heading")
    if lat is None or lon is None or heading is None:
        return None
    return sun.sun_behind_camera(on, lat, lon, tz, heading, BEHIND_TOLERANCE)


def distance_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Great-circle distance in metres (haversine)."""
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = p2 - p1, math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * 6371008.8 * math.asin(math.sqrt(a))


def nearest(
    lat: float,
    lon: float,
    places: list[tuple[str, float, float]],
    within_m: float = NEAR_LOCATION_M,
) -> tuple[str, float] | None:
    """(key, metres) of the closest place within the radius."""
    best: tuple[str, float] | None = None
    for key, plat, plon in places:
        d = distance_m(lat, lon, plat, plon)
        if d <= within_m and (best is None or d < best[1]):
            best = (key, d)
    return best
