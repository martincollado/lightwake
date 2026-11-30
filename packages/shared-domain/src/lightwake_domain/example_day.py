# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shoot day of the invented example project («Marea baja»), as data the seeds apply.

Pure: no I/O and no clock (the caller passes `today`). The overlay (`fixtures/example/rodaje.json`)
says how many days from today the shoot falls, which light each shot wants, which shots are
essential, and where each place is. The date is computed here, never stored in the fixture, so the
example never ends up in the past. Clock times are NOT stored anywhere: the day plan proposes them
from the light and the coordinates (`day_plan.py`).

Everything in the overlay is invented. The coordinates are not any real place's and are marked
unchecked in the place's notes.
"""

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from lightwake_domain.schemas import LocationIn, ProjectPatch, ShotIn

# The forecast reaches 16 days ahead and a plan needs a day or two of margin, so the offset is
# kept inside 2..16: the example shows weather and never lands on a day already gone.
MIN_DAYS, MAX_DAYS = 2, 16


@dataclass(frozen=True)
class ShootDay:
    day: date
    project: ProjectPatch
    locations: list[LocationIn]
    shots: list[ShotIn]


def shoot_date(overlay: Mapping[str, Any], now: datetime) -> date:
    """Today in the overlay's zone plus its offset in days."""
    zone = ZoneInfo(str(overlay.get("zona") or "Europe/Madrid"))
    offset = int(overlay.get("dias_desde_hoy", MIN_DAYS))
    if not MIN_DAYS <= offset <= MAX_DAYS:
        raise ValueError(f"dias_desde_hoy must be between {MIN_DAYS} and {MAX_DAYS}")
    return now.astimezone(zone).date() + timedelta(days=offset)


def build(overlay: Mapping[str, Any], now: datetime) -> ShootDay:
    """The project patch, places and shots that turn the imported example into a shoot day."""
    day = shoot_date(overlay, now)
    zone = str(overlay.get("zona") or "Europe/Madrid")
    notes = overlay.get("notas_sitio") or None
    locations = [
        LocationIn(
            name=name,
            lat=site["lat"],
            lon=site["lon"],
            timezone=str(site.get("zona") or zone),
            notes=notes,
        )
        for name, site in (overlay.get("sitios") or {}).items()
    ]
    shots = [
        ShotIn(
            code=code,
            window={"dates": [day.isoformat()], "light": list(plan.get("luz") or [])},
            essential=bool(plan.get("imprescindible", False)),
        )
        for code, plan in (overlay.get("planos") or {}).items()
    ]
    return ShootDay(
        day,
        ProjectPatch(timezone=zone, shoot_from=day, shoot_to=day),
        locations,
        shots,
    )
