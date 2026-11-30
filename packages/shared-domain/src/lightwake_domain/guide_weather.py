# SPDX-License-Identifier: AGPL-3.0-or-later
"""The forecast section of the shooting guide. Pure: text from a snapshot taken at export time.

The snapshot comes from the cache (`services.weather.guide_snapshot`), so the HTML never loads
anything. A day with no snapshot says so; a day past the horizon says «no forecast yet». The
attribution is plain text on purpose: the guide carries no links but the map ones.
"""

from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from lightwake_domain.messages import t

Snapshot = dict[str, dict[str, dict[str, Any]]]


def _n(value: float | None, digits: int = 1) -> str:
    text = f"{value:.{digits}f}"
    return text.rstrip("0").rstrip(".") if "." in text else text


def _lines(s: dict[str, Any], locale: str) -> list[str]:
    parts: list[str] = []
    if s["cloud_pct"] is not None:
        parts.append(f"{t(locale, 'guide.weather_cloud')} {_n(s['cloud_pct'], 0)}%")
    if s["precip_prob_pct"] is not None or s["precip_mm"] is not None:
        bits = [f"{_n(s['precip_prob_pct'], 0)}%"] if s["precip_prob_pct"] is not None else []
        if s["precip_mm"] is not None:
            bits.append(f"{_n(s['precip_mm'])} mm")
        parts.append(f"{t(locale, 'guide.weather_rain')} {' · '.join(bits)}")
    if s["wind_ms"] is not None:
        parts.append(f"{t(locale, 'guide.weather_wind')} {_n(s['wind_ms'])} m/s")
    if s["gust_ms"] is not None:
        parts.append(f"{t(locale, 'guide.weather_gusts')} {_n(s['gust_ms'])} m/s")
    if s["temp_min_c"] is not None and s["temp_max_c"] is not None:
        parts.append(
            f"{t(locale, 'guide.weather_temp')} {_n(s['temp_min_c'], 0)}–{_n(s['temp_max_c'], 0)} °C"
        )
    return parts


def weather_rows(
    snapshot: Snapshot, doc: dict[str, Any], dates: list[date], locale: str
) -> list[dict[str, Any]]:
    """One row per day and located place: figures, findings and notes, all as text."""
    stored = {date.fromisoformat(k) for per_day in snapshot.values() for k in per_day}
    rows: list[dict[str, Any]] = []
    for day in sorted({*dates, *stored}):
        for loc in sorted(doc["locations"], key=lambda x: x["name"]):
            if loc.get("lat") is None or loc.get("lon") is None:
                continue
            entry = snapshot.get(loc["name"], {}).get(day.isoformat())
            row: dict[str, Any] = {
                "date": day.isoformat(),
                "place": loc["name"],
                "lines": [],
                "findings": [],
                "notes": [],
            }
            if entry is None:
                row["notes"].append(t(locale, "guide.weather_none"))
            elif entry["status"] == "no_forecast_yet":
                row["notes"].append(t(locale, "guide.weather_beyond"))
            else:
                row["lines"] = _lines(entry["summary"], locale)
                row["findings"] = [
                    t(
                        locale,
                        f["title_key"],
                        **{k: _n(v) if isinstance(v, float) else v for k, v in f["params"].items()},
                    )
                    for f in entry["findings"]
                ]
                when = datetime.fromisoformat(entry["fetched_at"]).astimezone(
                    ZoneInfo(loc["timezone"])
                )
                row["notes"].append(
                    t(
                        locale,
                        "guide.weather_fetched",
                        source=entry["source"],
                        when=f"{when:%Y-%m-%d %H:%M} {when.tzname()}",
                    )
                )
                if entry.get("stale"):
                    row["notes"].append(t(locale, "guide.weather_stale"))
                if entry.get("confidence") == "low":
                    row["notes"].append(t(locale, "guide.weather_low"))
            rows.append(row)
    return rows
