# SPDX-License-Identifier: AGPL-3.0-or-later
"""Golden tests for the sun engine at a neutral public point (Royal Observatory, Greenwich).

Expected times are the published sunrise/sunset for London (rounded to the minute); the
low-precision algorithm must land within a few minutes and must honour daylight saving time.
"""

from datetime import date, datetime
from zoneinfo import ZoneInfo

import pytest

from lightwake_domain import sun

LAT, LON, TZ = 51.4769, -0.0005, "Europe/London"


def _minutes(dt: datetime) -> int:
    return dt.hour * 60 + dt.minute


@pytest.mark.parametrize(
    ("on", "sunrise", "sunset"),
    [
        (date(2026, 6, 21), "04:43", "21:21"),  # British Summer Time (UTC+1)
        (date(2026, 12, 21), "08:04", "15:54"),  # GMT (UTC+0)
        (date(2026, 3, 20), "06:03", "18:14"),  # equinox, before the clocks change
    ],
)
def test_sunrise_and_sunset_match_published_times(on, sunrise, sunset):
    day = sun.solar_day(on, LAT, LON, TZ)
    assert day.sunrise is not None
    assert day.sunset is not None
    for got, want in ((day.sunrise, sunrise), (day.sunset, sunset)):
        h, m = map(int, want.split(":"))
        assert abs(_minutes(got) - (h * 60 + m)) <= 4, (got, want)


def test_local_times_follow_daylight_saving():
    summer = sun.solar_day(date(2026, 6, 21), LAT, LON, TZ)
    assert summer.noon.utcoffset().total_seconds() == 3600
    assert 12 * 60 + 50 <= _minutes(summer.noon) <= 13 * 60 + 10  # solar noon ~13:02 BST


def test_windows_cover_the_whole_day_in_order():
    day = sun.solar_day(date(2026, 11, 25), LAT, LON, TZ)
    kinds = [w.kind for w in day.windows]
    assert kinds[0] == "night"
    assert kinds[-1] == "night"
    assert "blue" in kinds
    assert "golden" in kinds
    for a, b in zip(day.windows, day.windows[1:], strict=False):
        assert a.end == b.start


def test_position_requires_aware_datetime():
    with pytest.raises(ValueError):
        sun.position(datetime(2026, 6, 21, 12), LAT, LON)


def test_noon_azimuth_is_south():
    az, el = sun.position(datetime(2026, 6, 21, 13, 2, tzinfo=ZoneInfo(TZ)), LAT, LON)
    assert 170 < az < 190
    assert el > 55


def test_sun_behind_camera_facing_west_is_in_the_morning():
    spans = sun.sun_behind_camera(date(2026, 6, 21), LAT, LON, TZ, camera_heading=270)
    assert spans
    assert all(start.hour < 12 for start, _ in spans)


def test_unknown_time_zone_is_a_validation_error():
    from datetime import date

    from lightwake_domain.errors import ValidationError

    with pytest.raises(ValidationError):
        sun.solar_day(date(2026, 6, 21), LAT, LON, "Not/AZone")
    with pytest.raises(ValidationError):
        sun.solar_day(date(2026, 6, 21), LAT, LON, "../etc/passwd")
