# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shoot day of the invented example («Marea baja»): always ahead of today, light from the sun."""

from datetime import UTC, date, datetime
import json

import pytest

from lightwake_domain import example_day, exchange
from lightwake_domain.services.day_plan import day_plan
from lightwake_domain.services.weather import WeatherSource
from lightwake_domain.weather import _LIGHT_ALIASES

from .conftest import ROOT

OVERLAY = json.loads((ROOT / "fixtures/example/rodaje.json").read_text(encoding="utf-8"))
NOW = datetime(2026, 11, 29, 10, 0, tzinfo=UTC)


def test_the_date_is_today_plus_the_offset_in_the_projects_zone():
    assert example_day.shoot_date(OVERLAY, NOW) == date(2026, 12, 2)
    # 23:30 UTC on the 29th is already the 30th in Madrid (UTC+1 in winter).
    late = datetime(2026, 11, 29, 23, 30, tzinfo=UTC)
    assert example_day.shoot_date(OVERLAY, late) == date(2026, 12, 3)


@pytest.mark.parametrize("offset", [0, 1, 17, 400])
def test_an_offset_outside_the_forecast_window_is_refused(offset):
    with pytest.raises(ValueError, match="between"):
        example_day.shoot_date({**OVERLAY, "dias_desde_hoy": offset}, NOW)


def test_the_overlay_matches_the_example_and_is_invented():
    example = json.loads((ROOT / "fixtures/example/planos.json").read_text(encoding="utf-8"))
    codes = {p["id"] for p in example["planos"]}
    assert set(OVERLAY["planos"]) == codes
    essential = [c for c, p in OVERLAY["planos"].items() if p.get("imprescindible")]
    assert 2 <= len(essential) <= 3
    assert all(k in _LIGHT_ALIASES for p in OVERLAY["planos"].values() for k in p["luz"])
    # every place a shot points at has coordinates, and the notes say they are not checked
    assert {p["mapa"] for p in example["planos"]} == set(OVERLAY["sitios"])
    assert "POR_COMPROBAR" in OVERLAY["notas_sitio"]
    day = example_day.build(OVERLAY, NOW)
    assert {s.code for s in day.shots if s.essential} == set(essential)
    assert all(loc.notes == OVERLAY["notas_sitio"] for loc in day.locations)


async def test_the_example_gets_a_day_with_proposed_light_and_essentials(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        slug = project.slug
        day = await exchange.apply_shoot_day(s, owner, slug, OVERLAY, now=NOW)
    async with scope(owner) as s:
        plan = await day_plan(s, owner, slug, WeatherSource(), on=None, now=NOW)
    assert plan["date"] == day.day.isoformat() == "2026-12-02"
    assert plan["status"] == "ok" and plan["timezone"] == "Europe/Madrid"
    by_code = {x["code"]: x for x in plan["shots"]}
    assert set(by_code) == set(OVERLAY["planos"])
    # blue and golden hour come from the sun, in the place's zone, never from a stored time
    assert by_code["1.1"]["state"] == "proposed" and by_code["1.1"]["light_kind"] == "blue"
    assert by_code["1.2"]["state"] == "proposed" and by_code["1.2"]["light_kind"] == "golden"
    assert by_code["2.1"]["state"] == "daylight" and by_code["2.1"]["proposed_at"] is None
    assert plan["essentials"] == {"total": 3, "shot": 0, "pending": ["1.3", "1.1", "2.1"]}
    assert all(x["shoot_status"] == "pending" for x in plan["shots"])
    assert all(loc["lat"] is not None for loc in plan["locations"].values())
