# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sun position and the named light windows of a day (spec §4.1). Pure, no dependencies.

Low-precision solar algorithm (days from J2000.0 → mean anomaly and longitude → ecliptic
longitude → right ascension and declination → hour angle → elevation and azimuth), with an
atmospheric refraction correction above -1°. Error is minutes, not hours: enough to plan.
Local times always go through zoneinfo, never a fixed offset (ADR-016).
"""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta
import itertools
import math
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from lightwake_domain.errors import ValidationError

J2000 = datetime(2000, 1, 1, 12, tzinfo=UTC)


@dataclass(frozen=True)
class Thresholds:
    """Elevation limits in degrees. Configurable per instance (spec E20)."""

    night: float = -6.0  # below: night
    blue: float = -4.0  # blue hour: night..blue
    golden: float = 6.0  # golden hour: blue..golden
    low: float = 10.0  # raking light: golden..low


def _geometric(when: datetime, lat: float, lon: float) -> tuple[float, float]:
    """Azimuth and geometric (unrefracted) elevation of the sun's centre, in degrees."""
    if when.tzinfo is None:
        raise ValueError("when must be timezone-aware")
    d = (when.astimezone(UTC) - J2000).total_seconds() / 86400
    g = math.radians((357.529 + 0.98560028 * d) % 360)
    q = (280.459 + 0.98564736 * d) % 360
    ecl = math.radians((q + 1.915 * math.sin(g) + 0.020 * math.sin(2 * g)) % 360)
    eps = math.radians(23.439 - 0.00000036 * d)
    ra = math.atan2(math.cos(eps) * math.sin(ecl), math.cos(ecl))
    dec = math.asin(math.sin(eps) * math.sin(ecl))
    gmst = (18.697374558 + 24.06570982441908 * d) % 24
    hour_angle = math.radians(gmst * 15 + lon) - ra
    la = math.radians(lat)
    el = math.asin(
        math.sin(la) * math.sin(dec) + math.cos(la) * math.cos(dec) * math.cos(hour_angle)
    )
    az = math.atan2(
        -math.sin(hour_angle),
        math.tan(dec) * math.cos(la) - math.sin(la) * math.cos(hour_angle),
    )
    return math.degrees(az) % 360, math.degrees(el)


def _refract(el_deg: float) -> float:
    if el_deg > -1:
        el_deg += 1.02 / math.tan(math.radians(el_deg + 10.3 / (el_deg + 5.11))) / 60
    return el_deg


def position(when: datetime, lat: float, lon: float) -> tuple[float, float]:
    """Azimuth (degrees from north, clockwise) and apparent elevation (degrees) at an aware datetime."""
    az, el = _geometric(when, lat, lon)
    return az, _refract(el)


@dataclass(frozen=True)
class Window:
    kind: str  # night, blue, golden, low, day
    start: datetime
    end: datetime


# Standard definition of sunrise/sunset: the centre of the sun 0.833° below the geometric
# horizon (solar radius + mean refraction), as used by NOAA and the usual libraries.
HORIZON = -0.833

STATE_NORMAL = "normal"  # at least one sunrise or sunset happens in the local day
STATE_MIDNIGHT_SUN = "midnight_sun"  # the sun stays above the horizon all day
STATE_POLAR_NIGHT = "polar_night"  # the sun stays below the horizon all day


@dataclass(frozen=True)
class SolarDay:
    """`sunrise`/`sunset` are None when the sun does not cross the horizon that day; `state`
    says why: midnight sun, polar night, or normal (a day with only a rise or only a set,
    near the polar circles, also has the missing one as None)."""

    date: date
    timezone: str
    sunrise: datetime | None
    sunrise_azimuth: float | None
    sunset: datetime | None
    sunset_azimuth: float | None
    noon: datetime
    noon_elevation: float
    windows: list[Window] = field(default_factory=list)
    state: str = STATE_NORMAL


def _kind(el: float, t: Thresholds) -> str:
    if el < t.night:
        return "night"
    if el < t.blue:
        return "blue"
    if el < t.golden:
        return "golden"
    if el < t.low:
        return "low"
    return "day"


def _zone(tz: str) -> ZoneInfo:
    try:
        return ZoneInfo(tz)
    except (ZoneInfoNotFoundError, ValueError, OSError) as exc:  # bad key, path-like key, ...
        raise ValidationError("unknown time zone", tz=tz) from exc


def _day_bounds(on: date, zone: ZoneInfo) -> tuple[datetime, datetime]:
    """UTC instants of the local midnights that open and close `on` (23 h, 24 h or 25 h)."""
    start = datetime.combine(on, time(0, 0), tzinfo=zone).astimezone(UTC)
    end = datetime.combine(on + timedelta(days=1), time(0, 0), tzinfo=zone).astimezone(UTC)
    return start, end


def _crossing(a: datetime, ea: float, b: datetime, eb: float, level: float) -> datetime:
    """Instant, to the second, where the elevation crosses `level` between two samples."""
    frac = (level - ea) / (eb - ea)
    return (a + (b - a) * frac).replace(microsecond=0)


def solar_day(
    on: date, lat: float, lon: float, tz: str, thresholds: Thresholds | None = None
) -> SolarDay:
    """Minute scan of the local day (23-25 h around DST changes): sunrise, sunset, solar noon
    and light windows. Never invents a sunrise or sunset the sun does not have (see `state`)."""
    t = thresholds or Thresholds()
    zone = _zone(tz)
    start, end = _day_bounds(on, zone)
    minutes = int((end - start).total_seconds() // 60)
    samples: list[tuple[datetime, float, float, float]] = []  # utc, az, geometric, apparent
    for minute in range(minutes + 1):
        at = start + timedelta(minutes=minute)
        az, geo = _geometric(at, lat, lon)
        samples.append((at, az, geo, _refract(geo)))
    body = samples[:-1] if len(samples) > 1 else samples

    rises: list[tuple[datetime, float]] = []
    sets: list[tuple[datetime, float]] = []
    for (a, _, ga, _), (b, bz, gb, _) in itertools.pairwise(samples):
        if ga <= HORIZON < gb:
            rises.append((_crossing(a, ga, b, gb, HORIZON), bz))
        elif ga > HORIZON >= gb:
            sets.append((_crossing(a, ga, b, gb, HORIZON), bz))

    top = max(body, key=lambda s: s[3])
    if not rises and not sets:
        state = STATE_MIDNIGHT_SUN if top[2] > HORIZON else STATE_POLAR_NIGHT
    else:
        state = STATE_NORMAL

    windows: list[Window] = []
    current = _kind(body[0][3], t)
    w_start = body[0][0]
    for at, _, _, el in body[1:]:
        k = _kind(el, t)
        if k != current:
            windows.append(Window(current, w_start.astimezone(zone), at.astimezone(zone)))
            current, w_start = k, at
    windows.append(Window(current, w_start.astimezone(zone), end.astimezone(zone)))

    def az_at(when: datetime, lat_: float = lat, lon_: float = lon) -> float:
        return round(_geometric(when, lat_, lon_)[0], 1)

    sunrise = rises[0][0] if rises else None
    sunset = sets[-1][0] if sets else None
    return SolarDay(
        date=on,
        timezone=tz,
        sunrise=sunrise.astimezone(zone) if sunrise else None,
        sunrise_azimuth=az_at(sunrise) if sunrise else None,
        sunset=sunset.astimezone(zone) if sunset else None,
        sunset_azimuth=az_at(sunset) if sunset else None,
        noon=top[0].astimezone(zone),
        noon_elevation=round(top[3], 1),
        windows=windows,
        state=state,
    )


def sun_behind_camera(
    on: date, lat: float, lon: float, tz: str, camera_heading: float, tolerance: float = 30.0
) -> list[tuple[datetime, datetime]]:
    """Spans of the day when the sun is up and within ±tolerance of the back of the camera."""
    back = (camera_heading + 180) % 360
    zone = _zone(tz)
    start, end = _day_bounds(on, zone)
    spans: list[tuple[datetime, datetime]] = []
    open_at: datetime | None = None
    for minute in range(int((end - start).total_seconds() // 60)):
        at = start + timedelta(minutes=minute)
        az, el = position(at, lat, lon)
        diff = abs((az - back + 180) % 360 - 180)
        ok = el > 0 and diff <= tolerance
        if ok and open_at is None:
            open_at = at
        elif not ok and open_at is not None:
            spans.append((open_at.astimezone(zone), at.astimezone(zone)))
            open_at = None
    if open_at is not None:
        spans.append((open_at.astimezone(zone), end.astimezone(zone)))
    return spans
