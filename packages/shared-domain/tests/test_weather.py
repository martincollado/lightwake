# SPDX-License-Identifier: AGPL-3.0-or-later
"""Weather: pure parsing, horizon rules, window aggregation and findings. No network, no DB."""

from datetime import UTC, date, datetime, timedelta
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from lightwake_domain import messages, sun, weather
from lightwake_domain.ai.transport import ProviderError

ROOT = Path(__file__).resolve().parents[3]
TZ = "Europe/Madrid"
LAT, LON = 43.76, -3.80
FETCHED = datetime(2026, 11, 22, 8, 0, tzinfo=UTC)
NOW = datetime(2026, 11, 22, 9, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def body() -> dict:
    return json.loads((ROOT / "fixtures/weather/open_meteo_forecast.json").read_text())


@pytest.fixture(scope="module")
def forecast(body) -> weather.Forecast:
    return weather.parse_open_meteo(body, lat_e2=4376, lon_e2=-380, fetched_at=FETCHED)


def _summary(forecast, on: date, start_h: int, end_h: int):
    base = datetime(on.year, on.month, on.day, tzinfo=UTC)
    return weather.summarize_window(
        forecast, base + timedelta(hours=start_h), base + timedelta(hours=end_h)
    )


def _prov(forecast, now=NOW):
    return weather.provenance_of(forecast, now, weather.Thresholds())


def test_request_is_rounded_utc_unixtime_and_keyless_by_default():
    key = weather.grid_key(43.7623, -3.8099)
    assert key == (4376, -381)
    req = weather.build_request(weather.OPEN_METEO, *key, user_agent="test/1")
    url = urlparse(req.url)
    q = parse_qs(url.query)
    assert url.netloc == "api.open-meteo.com"
    assert q["latitude"] == ["43.76"] and q["longitude"] == ["-3.81"]
    assert q["timeformat"] == ["unixtime"] and q["timezone"] == ["GMT"]
    assert q["forecast_days"] == ["16"] and q["wind_speed_unit"] == ["ms"]
    assert {"cloud_cover_low", "cloud_cover_mid", "cloud_cover_high"} <= set(
        q["hourly"][0].split(",")
    )
    assert "apikey" not in q and req.method == "GET"
    keyed = weather.build_request(
        weather.OPEN_METEO,
        *key,
        user_agent="test/1",
        base_url="https://customer-api.example/v1/forecast",
        api_key="k",
    )
    assert parse_qs(urlparse(keyed.url).query)["apikey"] == ["k"]


def test_parse_fixture_keeps_unknown_as_none(forecast):
    assert len(forecast.hours) == 16 * 24
    assert forecast.hours[0].at == datetime(2026, 11, 22, tzinfo=UTC)
    assert forecast.model == "best_match" and forecast.provider == "open-meteo"
    late = forecast.hours[12 * 24]
    assert late.precip_prob_pct is None  # not published that far out: unknown, not 0
    assert len(forecast.sunrises) == 16 and len(forecast.sunsets) == 16


def test_missing_column_is_unknown_and_garbage_is_a_provider_error(body):
    no_cloud = {
        **body,
        "hourly": {k: v for k, v in body["hourly"].items() if k != "cloud_cover_low"},
    }
    f = weather.parse_open_meteo(no_cloud, lat_e2=1, lon_e2=1, fetched_at=FETCHED)
    assert all(h.cloud_low_pct is None for h in f.hours)
    short = {**body, "hourly": {**body["hourly"], "visibility": [1.0]}}
    for bad in ({"error": True, "reason": "x"}, {}, [], short, {"hourly": {"time": []}}):
        with pytest.raises(ProviderError):
            weather.parse_open_meteo(bad, lat_e2=1, lon_e2=1, fetched_at=FETCHED)


def test_payload_roundtrip(forecast):
    payload = json.loads(json.dumps(weather.forecast_to_payload(forecast)))
    back = weather.forecast_from_payload(
        payload, provider="open-meteo", fetched_at=FETCHED, lat_e2=4376, lon_e2=-380
    )
    assert back == forecast


def test_horizon_rules():
    st = lambda d: weather.day_status(d, NOW, TZ, 16)  # noqa: E731
    assert st(date(2026, 11, 21)) == "past"
    assert st(date(2026, 11, 22)) == "ok"
    assert st(date(2026, 11, 29)) == "ok"  # 7 days ahead
    assert st(date(2026, 11, 30)) == "low_confidence"
    assert st(date(2026, 12, 7)) == "low_confidence"  # 15 days ahead: the last covered day
    assert st(date(2026, 12, 8)) == "beyond_horizon"  # 16 days ahead: never extrapolated


def test_horizon_uses_the_location_zone_not_utc():
    late = datetime(2026, 11, 22, 23, 30, tzinfo=UTC)  # already the 23rd in Madrid
    assert weather.day_status(date(2026, 11, 22), late, TZ, 16) == "past"
    assert weather.day_status(date(2026, 11, 22), late, "America/New_York", 16) == "ok"


def test_freshness_and_staleness(forecast):
    t = weather.Thresholds()
    assert weather.is_fresh(forecast, FETCHED + timedelta(hours=2), t)
    assert not weather.is_fresh(forecast, FETCHED + timedelta(hours=4), t)
    assert not weather.provenance_of(forecast, FETCHED + timedelta(hours=5), t).stale
    stale = weather.provenance_of(forecast, FETCHED + timedelta(hours=7), t)
    assert stale.stale and stale.age_h == 7.0 and "open-meteo (best_match)" in stale.label()


def test_gusty_day_raises_wind_and_gust_findings(forecast):
    s = _summary(forecast, date(2026, 11, 23), 8, 18)
    assert s and s.gust_max_ms == 13.0 and s.wind_max_ms == 9.0
    found = {f["title_key"]: f for f in weather.weather_findings(s, _prov(forecast))}
    assert found["weather.finding.gusts"]["severity"] == "error"  # 13 >= 12 m/s
    assert found["weather.finding.wind"]["severity"] == "warn"  # 9 >= 8, < 11
    assert found["weather.finding.wind_sound"]["severity"] == "info"
    assert found["weather.finding.gusts"]["unit"] == "m/s"
    assert "open-meteo (best_match)" in found["weather.finding.gusts"]["source"]
    assert weather.level_of(found.values()) == "warn"


def test_rain_window(forecast):
    s = _summary(forecast, date(2026, 11, 24), 10, 22)
    assert s and s.precip_prob_max_pct == 75 and s.precip_mm_total == 10.8
    keys = {f["title_key"]: f["severity"] for f in weather.weather_findings(s, _prov(forecast))}
    assert (
        keys["weather.finding.rain_prob"] == "error"
        and keys["weather.finding.rain_amount"] == "warn"
    )


def test_low_cloud_matters_in_the_golden_window_only(forecast):
    kind, spans = weather.shot_spans(
        {"light": ["golden_hour_evening"]}, date(2026, 11, 25), LAT, LON, TZ
    )
    assert kind == "shot_window" and [s.kind for s in spans] == ["golden"]
    s = weather.summarize_window(forecast, spans[0].start, spans[0].end)
    assert s and s.cloud_low_mean_pct == 85.0
    keys = {
        f["title_key"] for f in weather.weather_findings(s, _prov(forecast), light_kind="golden")
    }
    assert "weather.finding.cloud_low_golden" in keys
    assert "weather.finding.cloud_overcast" not in keys  # the sharper finding replaces it
    plain = {f["title_key"] for f in weather.weather_findings(s, _prov(forecast), light_kind="day")}
    assert (
        "weather.finding.cloud_low_golden" not in plain
        and "weather.finding.cloud_overcast" in plain
    )


def test_high_cloud_in_golden_window_is_info(forecast):
    _, spans = weather.shot_spans(
        {"light": ["hora_dorada_tarde"]}, date(2026, 11, 26), LAT, LON, TZ
    )
    s = weather.summarize_window(forecast, spans[0].start, spans[0].end)
    got = [
        f
        for f in weather.weather_findings(s, _prov(forecast), light_kind="golden")
        if f["title_key"].endswith("cloud_high_golden")
    ]
    assert got and got[0]["severity"] == "info" and got[0]["figure"] == 75.0


def test_unknown_values_produce_no_finding(forecast):
    s = _summary(forecast, date(2026, 12, 4), 8, 18)  # rain probability unpublished that far out
    assert s and s.precip_prob_max_pct is None
    keys = {f["title_key"] for f in weather.weather_findings(s, _prov(forecast))}
    assert "weather.finding.rain_prob" not in keys
    assert weather.weather_findings(None, _prov(forecast)) == []


def test_window_outside_the_series_is_none_and_partial_is_flagged(forecast):
    assert _summary(forecast, date(2026, 12, 9), 0, 24) is None
    edge = weather.summarize_window(
        forecast, datetime(2026, 12, 7, 12, tzinfo=UTC), datetime(2026, 12, 8, 12, tzinfo=UTC)
    )
    assert edge and edge.partial and edge.hours == 12


def test_thresholds_are_configurable_and_sanitised(forecast):
    t = weather.thresholds_from_settings(
        {
            "gust_limit_ms": 20,
            "wind_caution_ms": "lots",
            "nope": 1,
            "temp_cold_c": -5,
            "rain_mm_caution": True,
        }
    )
    assert t.gust_limit_ms == 20.0 and t.wind_caution_ms == 8.0 and t.temp_cold_c == -5.0
    assert t.rain_mm_caution == 1.0
    s = _summary(forecast, date(2026, 11, 23), 8, 18)
    keys = {f["title_key"]: f["severity"] for f in weather.weather_findings(s, _prov(forecast), t)}
    assert keys["weather.finding.gusts"] == "warn"  # 13 < 20 limit, >= 10 caution
    assert weather.thresholds_from_settings(None) == weather.Thresholds()


def test_shot_spans_never_imply_a_time_without_a_window():
    basis, spans = weather.shot_spans(None, date(2026, 11, 25), LAT, LON, TZ)
    day = sun.solar_day(date(2026, 11, 25), LAT, LON, TZ)
    assert basis == "daylight" and spans[0].kind == "daylight"
    assert (spans[0].start, spans[0].end) == (day.sunrise, day.sunset)
    assert weather.shot_spans({"light": ["???"]}, date(2026, 11, 25), LAT, LON, TZ)[0] == "daylight"
    assert (
        weather.shot_spans({"light": ["any"]}, date(2026, 11, 25), LAT, LON, TZ)[1][0].kind == "any"
    )


def test_sun_crosscheck_reports_the_gap_to_our_sun(forecast):
    on = date(2026, 11, 25)
    ours = sun.solar_day(on, LAT, LON, TZ)
    check = weather.sun_crosscheck(forecast, on, TZ, ours)
    assert check["sunrise_gap_min"] == pytest.approx(3.0, abs=0.1)
    assert check["sunset_gap_min"] == pytest.approx(1.0, abs=0.1)


def test_every_finding_key_exists_in_both_catalogues():
    for locale, catalogue in messages.CATALOGUE.items():
        for key in weather.FINDING_KEYS:
            assert key in catalogue, (locale, key)
        for key in ("guide.weather", "guide.weather_note"):
            assert key in catalogue
    assert set(messages.ES) == set(messages.EN)
