# SPDX-License-Identifier: AGPL-3.0-or-later
"""Golden tests for the sun engine around the world, with `astral` as an independent oracle.

`astral` is a dev dependency only (ADR-027): the engine itself stays pure. Tolerances:
sunrise/sunset ±1 min, light-window boundaries ±2 min, elevation ±0.15°, azimuth ±0.5°.
Where the sun does not rise or set, the engine must say so (`state`), not invent times.
"""

from datetime import UTC, date, datetime, timedelta
import itertools
from zoneinfo import ZoneInfo

from astral import Observer, SunDirection
from astral.sun import azimuth, elevation, sun, time_at_elevation
import pytest

from lightwake_domain import sun as engine

# name: (lat, lon, IANA zone)
PLACES = {
    "quito": (-0.18, -78.47, "America/Guayaquil"),  # equator
    "singapore": (1.35, 103.82, "Asia/Singapore"),  # equator
    "greenwich": (51.4769, -0.0005, "Europe/London"),
    "madrid": (40.42, -3.70, "Europe/Madrid"),
    "new_york": (40.71, -74.01, "America/New_York"),
    "tokyo": (35.68, 139.69, "Asia/Tokyo"),
    "ushuaia": (-54.80, -68.30, "America/Argentina/Ushuaia"),
    "sydney": (-33.87, 151.21, "Australia/Sydney"),
    "cape_town": (-33.92, 18.42, "Africa/Johannesburg"),
    "santiago": (-33.45, -70.67, "America/Santiago"),
    "auckland": (-36.85, 174.76, "Pacific/Auckland"),
    "kiritimati": (1.87, -157.40, "Pacific/Kiritimati"),  # UTC+14
}
DATES = [date(2026, 3, 20), date(2026, 6, 21), date(2026, 9, 23), date(2026, 12, 21)]
RISE_SET_TOL = timedelta(minutes=1)
WINDOW_TOL = timedelta(minutes=2)

POLAR = {
    "tromso": (69.65, 18.96, "Europe/Oslo"),
    "longyearbyen": (78.22, 15.65, "Arctic/Longyearbyen"),
    "utqiagvik": (71.29, -156.79, "America/Anchorage"),
}

CASES = [(name, d) for name in PLACES for d in DATES]
CASES += [("tromso", date(2026, 3, 20)), ("tromso", date(2026, 9, 23))]


def _lookup(name: str) -> tuple[float, float, str]:
    return PLACES.get(name) or POLAR[name]


def _case_id(case) -> str:
    return f"{case[0]}-{case[1].isoformat()}"


@pytest.mark.parametrize("case", CASES, ids=_case_id)
def test_rise_and_set_match_oracle(case):
    name, on = case
    lat, lon, tz = _lookup(name)
    zone = ZoneInfo(tz)
    day = engine.solar_day(on, lat, lon, tz)
    ref = sun(Observer(lat, lon), date=on, tzinfo=zone)
    assert day.state == "normal"
    assert day.sunrise is not None and day.sunset is not None
    assert abs(day.sunrise - ref["sunrise"]) <= RISE_SET_TOL
    assert abs(day.sunset - ref["sunset"]) <= RISE_SET_TOL


@pytest.mark.parametrize("case", CASES, ids=_case_id)
def test_position_matches_oracle(case):
    name, on = case
    lat, lon, tz = _lookup(name)
    day = engine.solar_day(on, lat, lon, tz)
    obs = Observer(lat, lon)
    assert day.sunrise is not None and day.sunset is not None
    for at in (day.sunrise + timedelta(hours=1), day.noon, day.sunset - timedelta(hours=1)):
        az, el = engine.position(at, lat, lon)
        assert el == pytest.approx(elevation(obs, at), abs=0.15), at
        if el < 85:  # azimuth is meaningless at the zenith (equator at the equinox)
            diff = abs((az - azimuth(obs, at) + 180) % 360 - 180)
            assert diff <= 0.5, at
    assert day.noon_elevation == pytest.approx(elevation(obs, day.noon), abs=0.15)


@pytest.mark.parametrize(
    "case",
    [
        ("greenwich", date(2026, 6, 21)),
        ("sydney", date(2026, 12, 21)),
        ("ushuaia", date(2026, 6, 21)),
        ("tromso", date(2026, 3, 20)),
    ],
    ids=_case_id,
)
def test_blue_and_night_boundaries_match_oracle(case):
    name, on = case
    lat, lon, tz = _lookup(name)
    zone = ZoneInfo(tz)
    obs = Observer(lat, lon)
    day = engine.solar_day(on, lat, lon, tz)
    morning = next(w for w in day.windows if w.kind == "blue")
    dawn = time_at_elevation(obs, -6, on, SunDirection.RISING, zone, with_refraction=False)
    dawn -= timedelta(
        days=round((dawn - morning.start) / timedelta(days=1))
    )  # astral may pick a neighbouring day
    assert abs(morning.start - dawn) <= WINDOW_TOL
    golden = next(w for w in day.windows if w.kind == "golden")
    mid = time_at_elevation(obs, -4, on, SunDirection.RISING, zone, with_refraction=False)
    mid -= timedelta(days=round((mid - golden.start) / timedelta(days=1)))
    assert abs(golden.start - mid) <= WINDOW_TOL


def test_windows_tile_the_local_day_exactly():
    for name in ("greenwich", "sydney", "kiritimati"):
        lat, lon, tz = PLACES[name]
        zone = ZoneInfo(tz)
        day = engine.solar_day(date(2026, 6, 21), lat, lon, tz)
        assert day.windows[0].start == datetime(2026, 6, 21, tzinfo=zone)
        assert day.windows[-1].end == datetime(2026, 6, 22, tzinfo=zone)
        assert all(a.end == b.start for a, b in itertools.pairwise(day.windows))


# --- the sun does not rise or set -------------------------------------------------------


@pytest.mark.parametrize("name", POLAR)
def test_midnight_sun_at_the_june_solstice(name):
    lat, lon, tz = POLAR[name]
    day = engine.solar_day(date(2026, 6, 21), lat, lon, tz)
    assert day.state == "midnight_sun"
    assert day.sunrise is None and day.sunset is None
    assert day.sunrise_azimuth is None and day.sunset_azimuth is None
    assert day.noon_elevation > 0
    assert "night" not in {w.kind for w in day.windows}


@pytest.mark.parametrize("name", POLAR)
def test_polar_night_at_the_december_solstice(name):
    lat, lon, tz = POLAR[name]
    day = engine.solar_day(date(2026, 12, 21), lat, lon, tz)
    assert day.state == "polar_night"
    assert day.sunrise is None and day.sunset is None
    assert day.noon_elevation < 0
    assert "day" not in {w.kind for w in day.windows}


def test_oracle_agrees_there_is_no_sunrise_in_the_polar_cases():
    for name, on in (("tromso", date(2026, 6, 21)), ("longyearbyen", date(2026, 12, 21))):
        lat, lon, tz = POLAR[name]
        with pytest.raises(ValueError):
            sun(Observer(lat, lon), date=on, tzinfo=ZoneInfo(tz))


def test_the_polar_transition_is_found_day_by_day():
    lat, lon, tz = POLAR["tromso"]
    assert engine.solar_day(date(2026, 5, 10), lat, lon, tz).state == "normal"
    assert engine.solar_day(date(2026, 5, 25), lat, lon, tz).state == "midnight_sun"
    assert engine.solar_day(date(2026, 8, 10), lat, lon, tz).state == "normal"
    lat, lon, tz = POLAR["longyearbyen"]
    assert engine.solar_day(date(2026, 10, 10), lat, lon, tz).state == "normal"
    assert engine.solar_day(date(2026, 11, 20), lat, lon, tz).state == "polar_night"
    assert engine.solar_day(date(2027, 3, 10), lat, lon, tz).state == "normal"


def test_states_are_consistent_with_the_crossings_every_day_of_a_polar_year():
    lat, lon, tz = POLAR["utqiagvik"]
    seen = set()
    for offset in range(0, 365, 3):
        day = engine.solar_day(date(2026, 1, 1) + timedelta(days=offset), lat, lon, tz)
        seen.add(day.state)
        if day.state != "normal":
            assert day.sunrise is None and day.sunset is None
        else:
            assert day.sunrise is not None or day.sunset is not None
    assert seen == {"normal", "midnight_sun", "polar_night"}


# --- daylight saving time and the date line ---------------------------------------------


@pytest.mark.parametrize(
    ("name", "on", "hours"),
    [
        ("greenwich", date(2026, 3, 29), 23),  # spring forward
        ("greenwich", date(2026, 10, 25), 25),  # fall back
        ("madrid", date(2026, 10, 25), 25),
        ("sydney", date(2026, 10, 4), 23),  # southern hemisphere spring forward
        ("sydney", date(2026, 4, 5), 25),
        ("santiago", date(2026, 9, 6), 23),  # midnight itself does not exist
        ("santiago", date(2026, 4, 4), 25),
        ("auckland", date(2026, 9, 27), 23),
        ("auckland", date(2026, 4, 5), 25),
    ],
)
def test_dst_transition_days_match_oracle_and_have_the_right_length(name, on, hours):
    lat, lon, tz = PLACES[name]
    zone = ZoneInfo(tz)
    day = engine.solar_day(on, lat, lon, tz)
    span = day.windows[-1].end.astimezone(UTC) - day.windows[0].start.astimezone(UTC)
    assert span == timedelta(hours=hours)
    ref = sun(Observer(lat, lon), date=on, tzinfo=zone)
    assert day.sunrise is not None and day.sunset is not None
    assert abs(day.sunrise - ref["sunrise"]) <= RISE_SET_TOL
    assert abs(day.sunset - ref["sunset"]) <= RISE_SET_TOL
    assert day.sunrise.utcoffset() == ref["sunrise"].utcoffset()
    assert day.sunset.utcoffset() == ref["sunset"].utcoffset()


def test_sunrise_wall_clock_jumps_with_dst():
    lat, lon, tz = PLACES["greenwich"]
    before = engine.solar_day(date(2026, 3, 28), lat, lon, tz)
    after = engine.solar_day(date(2026, 3, 30), lat, lon, tz)
    assert before.sunrise is not None and after.sunrise is not None
    gap = (after.sunrise.hour * 60 + after.sunrise.minute) - (
        before.sunrise.hour * 60 + before.sunrise.minute
    )
    assert 50 <= gap <= 65  # 1 h of clock change, minus a few minutes of daylight gained


def test_date_line_kiritimati_is_utc_plus_14():
    lat, lon, tz = PLACES["kiritimati"]
    day = engine.solar_day(date(2026, 6, 21), lat, lon, tz)
    assert day.noon.utcoffset() == timedelta(hours=14)
    assert day.sunrise is not None and day.sunset is not None
    assert day.sunrise.date() == date(2026, 6, 21) and day.sunset.date() == date(2026, 6, 21)
    assert 11 <= day.noon.hour <= 12
    assert day.noon.astimezone(UTC).date() == date(2026, 6, 20)


def test_date_line_neighbours_have_different_calendar_days_for_the_same_instant():
    instant = datetime(2026, 12, 31, 12, 0, tzinfo=UTC)
    assert instant.astimezone(ZoneInfo("Pacific/Auckland")).date() == date(2027, 1, 1)
    assert instant.astimezone(ZoneInfo("Pacific/Pago_Pago")).date() == date(2026, 12, 31)
    nz = engine.solar_day(date(2027, 1, 1), -36.85, 174.76, "Pacific/Auckland")
    ws = engine.solar_day(date(2026, 12, 31), -14.28, -170.70, "Pacific/Pago_Pago")
    assert nz.state == ws.state == "normal"
    assert nz.sunrise is not None and ws.sunrise is not None


def test_sun_behind_camera_on_a_dst_day_uses_real_instants():
    lat, lon, tz = PLACES["greenwich"]
    spans = engine.sun_behind_camera(date(2026, 3, 29), lat, lon, tz, camera_heading=270)
    assert spans
    for start, end in spans:
        assert start < end
        assert start.date() == date(2026, 3, 29)
