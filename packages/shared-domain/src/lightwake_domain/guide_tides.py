# SPDX-License-Identifier: AGPL-3.0-or-later
"""The tides section of the shooting guide. Pure: text from a snapshot taken at export time.

Same row shape as `guide_weather.weather_rows` (`date`, `place`, `lines`, `findings`, `notes`) so
the template can render both the same way. The snapshot comes from the cache
(`services.tides.guide_snapshot`), so the HTML never loads anything. A located day with no figure
says «compruébalo»; a figure always carries that it is a table prediction and where it comes from.
"""

from datetime import date
from typing import Any

from lightwake_domain.messages import t

Snapshot = dict[str, dict[str, dict[str, Any]]]


def _n(value: float) -> str:
    return f"{value:.2f}".rstrip("0").rstrip(".")


def tide_rows(
    snapshot: Snapshot, doc: dict[str, Any], dates: list[date], locale: str
) -> list[dict[str, Any]]:
    """One row per day and place with coordinates or a tide station."""
    rows: list[dict[str, Any]] = []
    for day in sorted(set(dates)):
        for loc in sorted(doc["locations"], key=lambda x: x["name"]):
            if loc.get("lat") is None and not loc.get("tide_station"):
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
                row["notes"].append(t(locale, "guide.tides_none"))
            else:
                row["lines"] = [
                    f"{t(locale, 'guide.tides_' + e['type'])} {e['time']} {e['tz']} · "
                    f"{_n(e['height_m'])} m"
                    for e in entry["extremes"]
                ]
                st = entry["station"]
                row["notes"].append(
                    t(
                        locale,
                        "guide.tides_station_nearest",
                        station=st["name"],
                        km=st["distance_km"],
                    )
                    if st["match"] == "nearest"
                    else t(locale, "guide.tides_station", station=st["name"])
                )
                row["notes"].append(t(locale, "guide.tides_note"))
            rows.append(row)
    return rows


__all__ = ["Snapshot", "tide_rows"]
