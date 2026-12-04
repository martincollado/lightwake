# SPDX-License-Identifier: AGPL-3.0-or-later
"""MET Norway (Locationforecast 2.0) and the provider seam: pure, no network, no DB.

The fixture is a real `complete` answer for a coastal cell in Cantabria, trimmed to the step
kinds that matter: hourly steps, the last hourly one, the 6-hour steps and the final step that
has no period. MET Norway data, CC BY 4.0 (https://api.met.no/doc/License).
"""

from datetime import UTC, date, datetime, timedelta
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest

from lightwake_domain import weather
from lightwake_domain.ai.transport import ProviderError

ROOT = Path(__file__).resolve().parents[3]
FETCHED = datetime(2026, 12, 4, 10, 40, tzinfo=UTC)
NOW = datetime(2026, 12, 4, 11, 0, tzinfo=UTC)


@pytest.fixture(scope="module")
def body() -> dict:
    return json.loads((ROOT / "fixtures/weather/met_norway_complete.json").read_text())


@pytest.fixture(scope="module")
def forecast(body) -> weather.Forecast:
    return weather.parse_met_norway(body, lat_e2=4346, lon_e2=-380, fetched_at=FETCHED)


def test_hourly_and_six_hour_steps_are_kept_as_they_come(forecast):
    steps = [h.step_h for h in forecast.hours]
    assert steps == [1, 1, 1, 1, 6, 6, 6]  # the last step has no period: dropped, not guessed
    assert forecast.provider == "met-norway" and forecast.model == "locationforecast-2.0"
    assert forecast.hours[0].at == datetime(2026, 12, 4, 10, tzinfo=UTC)
    assert forecast.last_end == datetime(2026, 12, 7, 18, tzinfo=UTC)
    first = forecast.hours[0]
    assert first.temperature_c == 11.5 and first.wind_ms == 2.5
    assert first.cloud_low_pct == 7.0 and first.cloud_high_pct == 0.0  # `complete` has layers
    assert first.precip_mm == 0.0 and first.weather_code == 0  # clearsky_day
    # what MET Norway does not publish for this area stays unknown, never 0
    assert all(h.visibility_m is None for h in forecast.hours)
    assert all(h.gust_ms is None and h.precip_prob_pct is None for h in forecast.hours)
    assert forecast.sunrises == () and forecast.sunsets == ()


def test_a_six_hour_step_is_never_split_and_marks_the_window_coarse(forecast):
    six = next(h for h in forecast.hours if h.step_h == 6)
    inside = weather.summarize_window(
        forecast, six.at + timedelta(hours=2), six.at + timedelta(hours=3)
    )
    assert inside is not None and inside.hours == 1 and inside.coarse
    assert inside.precip_mm_total == six.precip_mm  # the whole step, not a sixth of it
    hourly = weather.summarize_window(
        forecast, forecast.hours[0].at, forecast.hours[0].at + timedelta(hours=2)
    )
    assert hourly is not None and not hourly.coarse and hourly.hours == 2
    assert weather.summary_to_dict(inside)["coarse"] is True


def test_periods_symbols_gusts_and_chance_of_rain_when_published():
    step = {
        "time": "2026-12-04T10:00:00Z",
        "data": {
            "instant": {"details": {"air_temperature": 3.0, "wind_speed_of_gust": 14.2}},
            "next_1_hours": {
                "summary": {"symbol_code": "heavyrainandthunder"},
                "details": {"precipitation_amount": 4.1, "probability_of_precipitation": 90.0},
            },
        },
    }

    def one(symbol: str) -> weather.HourlyPoint:
        data = json.loads(json.dumps(step))
        data["data"]["next_1_hours"]["summary"]["symbol_code"] = symbol
        body = {"properties": {"timeseries": [data]}}
        return weather.parse_met_norway(body, lat_e2=1, lon_e2=1, fetched_at=FETCHED).hours[0]

    p = one("heavyrainandthunder")
    assert p.gust_ms == 14.2 and p.precip_prob_pct == 90.0 and p.weather_code == 95
    assert one("lightsleet_night").weather_code == 71  # sleet reads as snow of its strength
    assert one("fog").weather_code == 45 and one("partlycloudy_polartwilight").weather_code == 2
    assert one("something_new").weather_code is None


@pytest.mark.parametrize(
    "bad",
    [
        {},
        [],
        {"properties": {"timeseries": []}},
        {"properties": {"timeseries": [{"time": "x", "data": {"next_1_hours": {}}}]}},
        {"properties": {"timeseries": [{"data": {}}]}},
        {"properties": {"timeseries": [{"time": "2026-12-04T10:00:00Z", "data": {}}]}},
    ],
)
def test_unreadable_answers_are_a_provider_error(bad):
    with pytest.raises(ProviderError):
        weather.parse_met_norway(bad, lat_e2=1, lon_e2=1, fetched_at=FETCHED)


@pytest.mark.parametrize(
    "data",
    [
        {"instant": [], "next_1_hours": {"details": "x", "summary": 3}},
        {"instant": {"details": "x"}, "next_1_hours": {"details": []}},
    ],
)
def test_nested_values_of_the_wrong_shape_read_as_unknown(data):
    body = {"properties": {"timeseries": [{"time": "2026-12-04T10:00:00Z", "data": data}]}}
    point = weather.parse_met_norway(body, lat_e2=1, lon_e2=1, fetched_at=FETCHED).hours[0]
    assert point.temperature_c is None and point.precip_mm is None and point.weather_code is None


def test_met_request_names_the_instance_and_never_carries_a_key():
    req = weather.build_request(
        weather.MET_NORWAY, 4346, -380, user_agent="Studio/1 (+https://studio.example)", api_key="k"
    )
    url = urlparse(req.url)
    assert url.netloc == "api.met.no" and url.path.endswith("/locationforecast/2.0/complete")
    assert parse_qs(url.query) == {"lat": ["43.46"], "lon": ["-3.80"]}  # at most 4 decimals
    assert req.headers["User-Agent"] == "Studio/1 (+https://studio.example)"
    assert "k" not in req.url and "apikey" not in req.url


def test_the_instance_picks_one_provider_and_an_upgrade_keeps_open_meteo():
    assert weather.resolve_provider(None) is weather.MET_NORWAY
    assert weather.resolve_provider("metno", api_key="k") is weather.MET_NORWAY
    assert weather.resolve_provider("OpenMeteo") is weather.OPEN_METEO
    # before MET Norway existed a key or a host could only be Open-Meteo's: it stays there
    assert weather.resolve_provider(None, api_key="k") is weather.OPEN_METEO
    assert weather.resolve_provider(None, base_url="https://om.internal/v1") is weather.OPEN_METEO
    with pytest.raises(ValueError, match="unknown weather provider"):
        weather.resolve_provider("yr")


def test_the_credit_and_horizon_follow_the_forecast_provider(forecast):
    prov = weather.provenance_of(forecast, NOW, weather.Thresholds())
    assert prov.attribution == "Based on data from MET Norway (CC BY 4.0)"
    assert prov.attribution_url == weather.MET_NORWAY.attribution_url
    assert "Open-Meteo" not in json.dumps(weather.provenance_to_dict(prov))
    today = date(2026, 12, 4)
    horizon = weather.MET_NORWAY.horizon_days
    assert weather.day_status(today + timedelta(days=8), NOW, "Europe/Madrid", horizon) != (
        "beyond_horizon"
    )
    assert weather.day_status(today + timedelta(days=9), NOW, "Europe/Madrid", horizon) == (
        "beyond_horizon"
    )


def test_cache_rows_roundtrip_and_an_old_row_reads_as_a_miss(forecast):
    payload = json.loads(json.dumps(weather.forecast_to_payload(forecast)))
    back = weather.forecast_from_payload(
        payload, provider="met-norway", fetched_at=FETCHED, lat_e2=4346, lon_e2=-380
    )
    assert back == forecast
    old = {**payload, "hours": [row[:-1] for row in payload["hours"]]}  # before `step_h`
    with pytest.raises(ValueError):
        weather.forecast_from_payload(
            old, provider="met-norway", fetched_at=FETCHED, lat_e2=4346, lon_e2=-380
        )
