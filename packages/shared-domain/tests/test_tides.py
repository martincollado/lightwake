# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tide parsing and the local-day maths: pure, fixtures recorded from the IHM service shape."""

from datetime import UTC, date, datetime, timedelta
import json
from pathlib import Path

import pytest

from lightwake_domain import tides
from lightwake_domain.ai.transport import ProviderError

ROOT = Path(__file__).resolve().parents[3]
FIX = ROOT / "fixtures/tides"


def _day(d: str):
    body = json.loads((FIX / f"ihm_port3_{d}.json").read_text())
    return tides.parse_day(
        body, station_id="3", day=date.fromisoformat(f"{d[:4]}-{d[4:6]}-{d[6:]}")
    )


def test_parse_day_gives_utc_instants_and_kinds():
    got = _day("20261025")
    assert [e.kind for e in got] == ["high", "low", "high", "low"]
    assert got[0].at == datetime(2026, 10, 25, 2, 25, tzinfo=UTC) and got[0].height_m == 4.186


@pytest.mark.parametrize(
    "mutate",
    [
        lambda b: b["mareas"].update(fecha="2026-10-26"),  # another day
        lambda b: b["mareas"].update(id="2"),  # another port
        lambda b: b["mareas"]["datos"]["marea"][0].update(tipo="mitad"),
        lambda b: b["mareas"]["datos"]["marea"][0].update(hora="25:99"),
        lambda b: b["mareas"]["datos"]["marea"][0].update(altura="nan"),
        lambda b: b.pop("mareas"),
    ],
)
def test_parse_day_refuses_what_it_cannot_read(mutate):
    body = json.loads((FIX / "ihm_port3_20261025.json").read_text())
    mutate(body)
    with pytest.raises(ProviderError):
        tides.parse_day(body, station_id="3", day=date(2026, 10, 25))


def test_clock_change_day_is_25_hours_and_spans_two_utc_days():
    """Madrid, 2026-10-25: the clocks go back. The local day is 25 h; no fixed offset."""
    start, end = tides.day_window(date(2026, 10, 25), "Europe/Madrid")
    assert end.astimezone(UTC) - start.astimezone(UTC) == timedelta(hours=25)
    assert tides.utc_days(start, end) == [date(2026, 10, 24), date(2026, 10, 25)]
    ext = [*_day("20261024"), *_day("20261025")]
    day = tides.in_window(ext, start, end)
    # the local day runs from 22:00 UTC of the 24th to 23:00 UTC of the 25th
    assert day[0].at == datetime(2026, 10, 25, 2, 25, tzinfo=UTC)
    assert day[-1].at == datetime(2026, 10, 25, 20, 48, tzinfo=UTC)
    out = [tides.extreme_out(e, "Europe/Madrid") for e in day]
    # 02:25 UTC is 03:25 CET: after the change the offset is +1, before it was +2
    assert out[0]["time"] == "03:25" and out[0]["at"].endswith("+01:00")
    before = tides.extreme_out(_day("20261024")[-1], "Europe/Madrid")  # 20:13 UTC, 22:13 CEST
    assert before["time"] == "22:13" and before["at"].endswith("+02:00")


def test_summer_day_is_in_local_time_not_utc():
    """23:xx UTC extremes belong to the NEXT local day in summer."""
    start, end = tides.day_window(date(2026, 7, 10), "Europe/Madrid")
    assert start == datetime(2026, 7, 9, 22, tzinfo=UTC)
    late = tides.Extreme(datetime(2026, 7, 9, 22, 30, tzinfo=UTC), "high", 4.0)
    assert tides.in_window([late], start, end) == [late]
    assert tides.extreme_out(late, "Europe/Madrid")["time"] == "00:30"


def test_state_between_extremes_is_rising_or_falling_and_approximate():
    ext = _day("20261025")
    rising = tides.state_at(ext, datetime(2026, 10, 25, 6, 0, tzinfo=UTC))  # low 08:30 next
    assert rising is None or rising.state == "falling"  # 02:25 high -> 08:30 low: falling
    falling = tides.state_at(ext, datetime(2026, 10, 25, 5, 27, tzinfo=UTC))
    assert falling and falling.state == "falling" and 0.8 < falling.height_m < 4.19
    mid = tides.state_at(ext, datetime(2026, 10, 25, 5, 27, 30, tzinfo=UTC))
    assert mid and abs(mid.height_m - (4.186 + 0.804) / 2) < 0.05  # halfway: the mean
    up = tides.state_at(ext, datetime(2026, 10, 25, 11, 30, tzinfo=UTC))  # low 08:30 -> high 14:42
    assert up and up.state == "rising" and up.previous.kind == "low" and up.next.kind == "high"
    at_high = tides.state_at(ext, ext[0].at)  # exactly on the extreme
    assert at_high and at_high.height_m == pytest.approx(4.186) and at_high.state == "falling"


def test_state_never_extrapolates():
    ext = _day("20261025")
    assert tides.state_at(ext, datetime(2026, 10, 25, 1, 0, tzinfo=UTC)) is None  # before first
    assert tides.state_at(ext, datetime(2026, 10, 25, 23, 0, tzinfo=UTC)) is None  # after last
    hole = [ext[0], tides.Extreme(ext[0].at + timedelta(hours=12), "low", 0.7)]
    assert tides.state_at(hole, ext[0].at + timedelta(hours=6)) is None  # too far apart


def test_ports_assigned_and_nearest():
    body = json.loads((FIX / "ihm_getlist.json").read_text())
    ports = tides.parse_ports(body)
    assert tides.match_assigned("Puerto Norte", ports).id == "3"
    assert tides.match_assigned("  puerto norte ", ports).id == "3"
    assert tides.match_assigned("3", ports).name == "Puerto Norte"
    assert tides.match_assigned("Puerto Oeste", ports).id == "7"  # the part before the parenthesis
    assert tides.match_assigned("Nowhere", ports) is None
    found = tides.nearest(43.76, -3.80, ports)
    assert found and found[0].id == "3" and found[1] < 3
    assert tides.nearest(40.4, -3.7, ports) is None  # Madrid: no port speaks for it
    with pytest.raises(ProviderError):
        tides.parse_ports({"estaciones": {"puertos": []}})


def test_request_has_user_agent_and_the_date():
    req = tides.build_day_request("3", date(2026, 11, 25), user_agent="lightwake-test")
    assert "id=3" in req.url and "date=20261125" in req.url and "request=gettide" in req.url
    assert req.headers["User-Agent"] == "lightwake-test"
    assert tides.is_no_data(b"No existen datos para esa fecha\n###")
    assert not tides.is_no_data(b'{"mareas": {}}')


def test_guide_rows_say_prediction_and_check_it_without_a_figure():
    from lightwake_domain.guide_tides import tide_rows

    doc = {
        "locations": [
            {"name": "Faro", "lat": 43.76, "tide_station": None},
            {"name": "Sin nada", "lat": None, "tide_station": None},
        ]
    }
    snap = {
        "Faro": {
            "2026-10-25": {
                "extremes": [
                    {"type": "high", "time": "03:25", "tz": "CET", "height_m": 4.19},
                    {"type": "low", "time": "09:30", "tz": "CET", "height_m": 0.8},
                ],
                "station": {"name": "Puerto Norte", "match": "nearest", "distance_km": 0.8},
            }
        }
    }
    rows = tide_rows(snap, doc, [date(2026, 10, 25), date(2026, 10, 26)], "en")
    assert [r["place"] for r in rows] == ["Faro", "Faro"]  # the place without coordinates is out
    assert rows[0]["lines"] == ["high tide 03:25 CET · 4.19 m", "low tide 09:30 CET · 0.8 m"]
    assert any("Nearest port: Puerto Norte" in n for n in rows[0]["notes"])
    assert any("not a measurement" in n for n in rows[0]["notes"])
    assert rows[1]["lines"] == [] and rows[1]["notes"] == [
        "No tide forecast stored: check the tide table."
    ]
