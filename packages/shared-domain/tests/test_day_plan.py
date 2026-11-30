# SPDX-License-Identifier: AGPL-3.0-or-later
"""The pure rules of the day plan: membership, placement, order, visits and conflicts."""

from datetime import date, datetime
from zoneinfo import ZoneInfo

from lightwake_domain import day_plan as dp
from lightwake_domain import sun

TZ = "Europe/Madrid"
LAT, LON = 43.76, -3.80
DAY = date(2026, 11, 25)
LOCAL = ZoneInfo(TZ)
GOLD_PM = {"light": ["golden_hour_evening"]}


def noon() -> datetime:
    return sun.solar_day(DAY, LAT, LON, TZ).noon


def placed(window, located: bool = True) -> dp.Placement:
    if not located:
        return dp.place(window, DAY, None, None, None, None)
    return dp.place(window, DAY, LAT, LON, TZ, noon())


def item(code: str, window, place_id: str | None = "a", **kw) -> dp.Item:
    part, order = (int(x) for x in code.split("."))
    kw.setdefault("reality_status", "safe")
    return dp.Item(
        code,
        (part, order),
        place_id,
        (place_id or "").upper(),
        placed(window, located=place_id is not None),
        located=place_id is not None,
        **kw,
    )


# ── membership ──


def test_dates_win_and_are_exclusive():
    w = {"dates": ["2026-11-25"], "weekdays": [0]}
    assert dp.scope_on(w, DAY) == "dated"
    assert dp.scope_on(w, date(2026, 11, 26)) is None  # a Thursday does not rescue it


def test_spanish_aliases_and_weekdays():
    assert dp.scope_on({"fechas": ["2026-11-25"]}, DAY) == "dated"
    assert dp.scope_on({"dias_semana": [2]}, DAY) == "weekday"  # 2026-11-25 is a Wednesday
    assert dp.scope_on({"dias_semana": [0, 1]}, DAY) is None


def test_no_declaration_is_open_never_scheduled():
    assert dp.scope_on(None, DAY) == "open"
    assert dp.scope_on({"light": ["golden_hour_evening"]}, DAY) == "open"
    assert dp.scope_on({"dates": ["not-a-date"]}, DAY) == "open"


def test_tide_is_a_condition_never_a_figure():
    assert dp.tide_condition({"tide": "high"}) == "high"
    assert dp.tide_condition({"marea": {"condition": "low", "minutes": 30}}) == "low"
    assert dp.tide_condition({"light": ["day"]}) is None


# ── placement ──


def test_evening_golden_is_proposed_in_the_evening_local_time():
    p = placed(GOLD_PM)
    assert p.state == "proposed" and p.kind == "golden" and p.start is not None
    local = p.start.astimezone(LOCAL)
    assert 16 <= local.hour <= 17


def test_before_sunrise_ignores_the_dead_of_night():
    p = placed({"light": ["before_sunrise"]})
    assert p.state == "proposed" and p.start is not None
    assert 6 <= p.start.astimezone(LOCAL).hour <= 8  # the blue hour, not 00:00


def test_night_proposes_the_evening_not_midnight():
    p = placed({"light": ["night"]})
    assert p.state == "proposed" and p.start is not None
    assert p.start.astimezone(LOCAL).hour >= 17


def test_day_any_and_empty_have_no_clock_time_and_sit_at_noon():
    for window in ({"light": ["day"]}, {"light": ["any"]}, None, {}):
        p = placed(window)
        assert (p.state, p.start, p.sort_at) == ("daylight", None, noon())


def test_no_coordinates_is_no_sun():
    p = placed(GOLD_PM, located=False)
    assert (p.state, p.start, p.sort_at) == ("no_sun", None, None)


# ── order and visits ──


def test_order_is_morning_then_daylight_then_evening_then_no_sun():
    items = [
        item("1.4", None, place_id=None),
        item("1.3", GOLD_PM),
        item("1.2", {"light": ["day"]}),
        item("1.1", {"light": ["golden_hour_morning"]}),
    ]
    assert [i.code for i in dp.order_items(items)] == ["1.1", "1.2", "1.3", "1.4"]
    assert dp.order_items(items) == dp.order_items(list(reversed(items)))  # deterministic


def test_equal_instants_break_by_place_then_shot_order():
    w = {"light": ["day"]}
    items = [item("2.1", w, "a"), item("1.2", w, "a"), item("1.1", w, "a")]
    assert [i.code for i in dp.order_items(items)] == ["1.1", "1.2", "2.1"]


def test_visits_merge_only_consecutive_shots_at_one_place():
    morning = {"light": ["golden_hour_morning"]}
    ordered = dp.order_items(
        [
            item("1.1", morning, "a"),
            item("1.2", morning, "a"),
            item("1.3", {"light": ["day"]}, "b"),
            item("1.4", GOLD_PM, "a"),
        ]
    )
    visits = dp.build_visits(ordered)
    assert [(v.location_name, v.codes) for v in visits] == [
        ("A", ("1.1", "1.2")),
        ("B", ("1.3",)),
        ("A", ("1.4",)),
    ]
    assert visits[0].start is not None and visits[1].start is None


# ── conflicts ──


def kinds(conflicts) -> list[str]:
    return [c.kind for c in conflicts]


def test_same_scarce_window_at_two_places_clashes():
    a, b = item("1.1", GOLD_PM, "a"), item("2.5", GOLD_PM, "b")
    out = dp.detect_conflicts(dp.order_items([a, b]), DAY)
    assert kinds(out) == ["same_window"]
    assert out[0].shots == ("1.1", "2.5") and out[0].params["window"] == "golden"


def test_same_place_or_wide_day_light_never_clashes():
    same_place = [item("1.1", GOLD_PM, "a"), item("1.2", GOLD_PM, "a")]
    assert dp.detect_conflicts(dp.order_items(same_place), DAY) == []
    day = [item("1.1", {"light": ["day"]}, "a"), item("1.2", {"light": ["day"]}, "b")]
    assert dp.detect_conflicts(dp.order_items(day), DAY) == []


def test_only_the_proposed_span_competes():
    both = {"light": ["golden_hour_morning", "golden_hour_evening"]}
    flexible, evening = item("1.1", both, "a"), item("1.2", GOLD_PM, "b")
    assert flexible.placement.start is not None and evening.placement.start is not None
    assert flexible.placement.start < evening.placement.start  # proposed for the morning
    assert dp.detect_conflicts(dp.order_items([flexible, evening]), DAY) == []
    morning = item("1.3", {"light": ["golden_hour_morning"]}, "b")
    assert kinds(dp.detect_conflicts(dp.order_items([flexible, morning]), DAY)) == ["same_window"]


def test_blue_and_golden_do_not_compete():
    a = item("1.1", GOLD_PM, "a")
    b = item("1.2", {"light": ["blue_hour_evening"]}, "b")
    assert "same_window" not in kinds(dp.detect_conflicts(dp.order_items([a, b]), DAY))


def test_done_shots_never_conflict():
    a = item("1.1", GOLD_PM, "a", shoot_status="shot")
    b = item("1.2", GOLD_PM, "b", reality_status="to_check")
    assert kinds(dp.detect_conflicts(dp.order_items([a, b]), DAY)) == ["reality_to_check"]


def test_permit_reality_release_and_tide_rules():
    assert dp.detect_conflicts([item("1.1", {"light": ["day"]})], DAY) == []
    bad = item(
        "1.2",
        {"light": ["day"]},
        reality_status="changed",
        tide="high",
        permits=(
            dp.PermitFact("Renfe", "requested"),
            dp.PermitFact("ENAIRE", "denied"),
            dp.PermitFact("Parque", "granted", date(2026, 11, 26)),
            dp.PermitFact("Ayuntamiento", "granted", DAY),
            dp.PermitFact("Nada", "not_needed"),
        ),
        persons=(
            dp.PersonFact("Ana", "character", "requested"),
            dp.PersonFact("Luis", "crew", "requested"),
        ),
    )
    out = dp.detect_conflicts([bad], DAY)
    assert sorted(kinds(out)) == sorted(
        [
            "reality_changed",
            "permit_not_granted",
            "permit_denied",
            "permit_other_date",
            "release_missing",
            "tide_check",
        ]
    )
    sev = {c.kind: c.severity for c in out}
    assert sev["permit_denied"] == "error" and sev["tide_check"] == "note"


def test_places_without_sun_are_notes():
    out = dp.detect_conflicts([item("1.1", None, place_id=None)], DAY)
    assert kinds(out) == ["no_location"] and out[0].severity == "note"
    no_coords = dp.Item(
        "1.2",
        (1, 2),
        "x",
        "Sin coords",
        dp.Placement("no_sun", None, None, None),
        reality_status="safe",
    )
    assert kinds(dp.detect_conflicts([no_coords], DAY)) == ["no_coordinates"]
