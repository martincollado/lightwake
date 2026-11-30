# SPDX-License-Identifier: AGPL-3.0-or-later
"""EXIF of scouting photos, the instant of the shot and the sun at that moment (pure, no database).

The JPEGs are synthetic (`exif_fixtures`): invented camera, an invented point in a public square.
"""

from datetime import date

import pytest

from lightwake_domain import scouting
from lightwake_domain.errors import ValidationError

from .exif_fixtures import make_jpeg

LAT, LON = 43.7623, -3.8100
TAKEN = "2026:11:14 08:41:00"


def _full(**over):
    args = {
        "lat": LAT,
        "lon": LON,
        "altitude": 12.5,
        "taken": TAKEN,
        "offset": "+01:00",
        "heading": 312.0,
        "make": "Acme",
        "model": "X1",
        "lens": "Acme 24-70",
        "focal": 40,
    }
    return make_jpeg(**{**args, **over})


def test_reads_gps_time_heading_camera_and_lens():
    f = scouting.extract(_full())
    assert (f.lat, f.lon, f.altitude_m) == (LAT, LON, 12.5)
    assert f.taken_local == "2026-11-14T08:41:00"
    assert (f.utc_offset, f.offset_source) == ("+01:00", "exif")
    assert (f.heading, f.heading_ref) == (312.0, "true")
    assert (f.make, f.model, f.lens, f.focal_mm) == ("Acme", "X1", "Acme 24-70", 40.0)


def test_southern_western_hemispheres_are_negative_and_altitude_can_be_below_sea_level():
    f = scouting.extract(_full(lat=-33.9, lon=151.2, altitude=-3.0))
    assert (f.lat, f.lon, f.altitude_m) == (-33.9, 151.2, -3.0)
    assert scouting.extract(_full()).lon == LON  # west = negative


def test_magnetic_heading_is_reported_as_magnetic():
    assert scouting.extract(_full(heading_ref="M")).heading_ref == "magnetic"


def test_a_photo_without_exif_is_the_no_gps_state_not_an_error():
    f = scouting.extract(make_jpeg())
    assert f.lat is None and f.lon is None and f.taken_local is None and f.heading is None
    assert scouting.sun_at_photo(f.as_dict()) is None


def test_gps_only_has_no_time_and_no_sun():
    f = scouting.extract(make_jpeg(lat=LAT, lon=LON)).as_dict()
    assert f["lat"] == LAT and f["taken_local"] is None
    assert scouting.sun_at_photo(f, "Europe/Madrid") is None


def test_offset_is_derived_from_the_gps_utc_stamp_when_the_camera_wrote_none():
    f = scouting.extract(_full(offset=None, gps_utc=("2026:11:14", (7, 41, 3))))
    assert (f.utc_offset, f.offset_source) == ("+01:00", "gps")


def test_a_gps_stamp_that_disagrees_with_the_camera_clock_is_not_trusted():
    f = scouting.extract(
        _full(offset=None, gps_utc=("2026:11:14", (7, 36, 0)))
    )  # 5 min off the 15-min grid
    assert f.utc_offset is None and f.offset_source is None and f.taken_local


def test_no_offset_and_no_gps_time_means_local_time_without_zone():
    f = scouting.extract(_full(offset=None)).as_dict()
    assert f["utc_offset"] is None
    assert scouting.instant(f) is None
    assert scouting.sun_at_photo(f) is None  # no sun until somebody says which zone
    assert scouting.sun_at_photo(f, "Europe/Madrid") is not None


def test_a_picked_zone_follows_dst_never_a_fixed_offset():
    winter = scouting.extract(_full(offset=None, taken="2026:11:14 08:41:00")).as_dict()
    summer = scouting.extract(_full(offset=None, taken="2026:07:14 08:41:00")).as_dict()
    assert scouting.instant(winter, "Europe/Madrid").utcoffset().total_seconds() == 3600
    assert scouting.instant(summer, "Europe/Madrid").utcoffset().total_seconds() == 7200
    with pytest.raises(ValidationError):
        scouting.instant(winter, "Mars/Olympus")


def test_sun_at_the_photo_and_behind_the_camera():
    f = scouting.extract(_full()).as_dict()
    sun = scouting.sun_at_photo(f)
    assert sun["at"].endswith("+01:00")
    assert 115 < sun["azimuth"] < 140  # south-east, a little after sunrise in November
    assert 0 < sun["elevation"] < 8
    assert sun["behind_camera"] is True  # heading 312 → back of the camera at 132
    facing = scouting.sun_at_photo(scouting.extract(_full(heading=130.0)).as_dict())
    assert facing["behind_camera"] is False  # shooting into the sun


def test_no_heading_means_unknown_not_false():
    f = scouting.extract(_full(heading=None)).as_dict()
    assert scouting.sun_at_photo(f)["behind_camera"] is None


def test_sun_below_the_horizon_is_never_behind_the_camera():
    night = scouting.extract(_full(taken="2026:11:14 03:00:00", heading=0.0)).as_dict()
    sun = scouting.sun_at_photo(night)
    assert sun["elevation"] < 0 and sun["behind_camera"] is False and sun["kind"] == "night"


def test_the_same_light_on_the_shoot_day():
    f = scouting.extract(_full()).as_dict()
    spans = scouting.behind_camera_on(f, date(2026, 11, 25), "Europe/Madrid")
    assert spans and all(a < b for a, b in spans)
    assert spans[0][0].hour in (8, 9)
    assert (
        scouting.behind_camera_on(
            scouting.extract(_full(heading=None)).as_dict(), date(2026, 11, 25), "Europe/Madrid"
        )
        is None
    )


def test_heic_is_refused_with_a_clear_message():
    heic = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic"
    with pytest.raises(ValidationError, match="HEIC"):
        scouting.extract(heic)


def test_nearest_within_150_metres():
    here = ("a", LAT, LON)
    assert scouting.nearest(LAT, LON + 0.001, [here]) is not None  # ~80 m
    assert scouting.nearest(LAT, LON + 0.003, [here]) is None  # ~240 m
    near = scouting.nearest(LAT, LON + 0.001, [here, ("b", LAT, LON + 0.0012)])
    assert near is not None and near[0] == "b"


def test_the_save_time_is_never_taken_for_the_shot_time():
    f = scouting.extract(make_jpeg(lat=LAT, lon=LON, modified="2026:11:20 10:00:00"))
    assert f.taken_local is None and f.utc_offset is None
    assert scouting.sun_at_photo(f.as_dict(), "Europe/Madrid") is None
