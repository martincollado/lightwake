# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gear rules (ADR-031): the drone regime, alerts, checklist, conflicts and chips. Pure, no DB."""

from datetime import date, timedelta

import pytest

from lightwake_domain import gear
from lightwake_domain.messages_gear import GEAR_MESSAGES

TODAY = date(2026, 11, 23)


def item(id="i1", category="camera", name="Cam", status="ready", **kw) -> gear.ItemFacts:
    return gear.ItemFacts(id=id, category=category, name=name, status=status, **kw)


def doc(id, kind, valid_until, item_id=None) -> gear.DocumentFacts:
    return gear.DocumentFacts(id=id, kind=kind, valid_until=valid_until, item_id=item_id)


# ── open_category (ported from Aerset test_open_category) ───────────────────


def test_249g_c0_is_a1_light() -> None:
    p = gear.open_category(249, "C0")
    assert p is not None
    assert p.subcategories == ("A1",)
    assert p.summary_key == "a1_light"
    assert p.requirements == ("operator_registration", "no_pilot_cert_under_250")


def test_sub_250_without_camera_needs_no_registration() -> None:
    p = gear.open_category(100, None, has_camera=False)
    assert p is not None
    assert "operator_registration" not in p.requirements


def test_c1_is_a1_with_certificate_and_remote_id_and_no_insurance() -> None:
    p = gear.open_category(720, "C1")
    assert p is not None
    assert p.subcategories == ("A1",)
    assert p.requirements == ("operator_registration", "pilot_a1_a3", "remote_id")
    assert "insurance" not in p.requirements


def test_c2_is_a2_or_a3_with_insurance() -> None:
    p = gear.open_category(958, "c2")
    assert p is not None
    assert p.subcategories == ("A2", "A3")
    assert p.summary_key == "a2_a3_c2"
    assert p.requirements == (
        "operator_registration",
        "pilot_a2_or_a1_a3",
        "remote_id",
        "insurance",
    )


def test_c3_is_a3_only_with_remote_id() -> None:
    p = gear.open_category(3000, "C3")
    assert p is not None
    assert p.subcategories == ("A3",)
    assert "remote_id" in p.requirements


@pytest.mark.parametrize("cls", [None, "legacy", "C4", "C0"])
def test_unmarked_heavy_is_a3_only_without_remote_id_or_insurance(cls) -> None:
    p = gear.open_category(907, cls)
    assert p is not None
    assert p.subcategories == ("A3",)
    assert p.summary_key == "a3_only"
    assert p.requirements == ("operator_registration", "pilot_a1_a3")


def test_exactly_250g_is_not_light() -> None:
    p = gear.open_category(250, "C0")
    assert p is not None
    assert p.summary_key == "a3_only"


def test_25kg_leaves_the_open_category() -> None:
    p = gear.open_category(25_000, None)
    assert p is not None
    assert p.outside_open
    assert p.subcategories == ()
    assert p.requirements == ("operator_registration", "operational_authorisation")
    below = gear.open_category(24_999, None)
    assert below is not None and not below.outside_open


def test_unknown_weight_is_none() -> None:
    assert gear.open_category(None, "C1") is None


# ── doc_state ───────────────────────────────────────────────────────────────


def test_doc_state_edges() -> None:
    assert gear.doc_state(None, TODAY) == "undated"
    assert gear.doc_state(TODAY - timedelta(days=1), TODAY) == "expired"
    assert gear.doc_state(TODAY, TODAY) == "expiring"  # still holds that day
    assert gear.doc_state(TODAY + timedelta(days=30), TODAY) == "expiring"
    assert gear.doc_state(TODAY + timedelta(days=31), TODAY) == "valid"


# ── alerts ──────────────────────────────────────────────────────────────────


def kinds(found: list[gear.GearAlert]) -> list[str]:
    return [a.kind for a in found]


def test_service_due_and_soon() -> None:
    due = item("a", "lens", next_service_on=TODAY - timedelta(days=1))
    soon = item("b", "lens", next_service_on=TODAY + timedelta(days=30))
    later = item("c", "lens", next_service_on=TODAY + timedelta(days=31))
    found = gear.alerts([due, soon, later], [], TODAY)
    assert {(a.item_id, a.kind) for a in found} >= {("a", "service_due"), ("b", "service_soon")}
    assert not [a for a in found if a.item_id == "c" and a.kind.startswith("service")]
    assert found[0].kind == "service_due"  # errors first
    assert [a.id for a in found if a.item_id == "a"] == ["service_due.a"]


def test_retired_items_produce_nothing_even_with_documents() -> None:
    retired = item(
        "r",
        category="drone",
        status="retired",
        next_service_on=TODAY - timedelta(days=5),
        charge_cycles=999,
        cycle_limit=10,
    )
    expired = doc("d", "insurance", TODAY - timedelta(days=1), item_id="r")
    assert gear.alerts([retired], [expired], TODAY, assigned_pending={"r": 3}) == []


def test_cycles_need_a_limit() -> None:
    assert gear.alerts([item("b", "battery", charge_cycles=500)], [], TODAY) == []
    assert gear.alerts([item("b", "battery", charge_cycles=500, cycle_limit=None)], [], TODAY) == []


def test_cycles_near_and_over() -> None:
    def run(cycles: int) -> list[str]:
        return kinds(
            gear.alerts([item("b", "battery", charge_cycles=cycles, cycle_limit=100)], [], TODAY)
        )

    assert run(89) == []
    assert run(90) == ["cycles_near_limit"]
    assert run(99) == ["cycles_near_limit"]
    assert run(100) == ["cycles_over_limit"]
    assert run(150) == ["cycles_over_limit"]


def test_firmware_only_for_drone_camera_gimbal() -> None:
    for category in ("drone", "camera", "gimbal"):
        assert kinds(gear.alerts([item("x", category)], [], TODAY)) == ["firmware_unknown"]
    for category in ("lens", "battery", "card", "microphone", "tripod"):
        assert gear.alerts([item("x", category)], [], TODAY) == []


def test_firmware_stale_after_90_days() -> None:
    fresh = item("a", "camera", firmware_checked_on=TODAY - timedelta(days=89))
    stale = item("b", "camera", firmware_checked_on=TODAY - timedelta(days=90))
    future = item("c", "camera", firmware_checked_on=TODAY + timedelta(days=2))
    found = gear.alerts([fresh, stale, future], [], TODAY)
    assert [(a.item_id, a.kind) for a in found] == [("b", "firmware_stale")]
    assert found[0].params["days"] == "90"


def test_document_alerts() -> None:
    docs = [
        doc("e", "operator_registration", TODAY - timedelta(days=3)),
        doc("s", "insurance", TODAY + timedelta(days=10)),
        doc("u", "pilot_a2", None),
        doc("v", "pilot_a1_a3", TODAY + timedelta(days=200)),
    ]
    found = gear.alerts([], docs, TODAY)
    assert [(a.id, a.severity) for a in found] == [
        ("doc_expired.e", "error"),
        ("doc_expiring.s", "warn"),
        ("doc_undated.u", "note"),
    ]
    assert found[0].document_id == "e"
    assert found[0].params["kind"] == "operator_registration"


def test_unavailable_assigned_needs_pending_shots_and_a_bad_status() -> None:
    repair = item("r", status="in_repair")
    lost = item("l", status="lost")
    ready = item("k")
    found = gear.alerts([repair, lost, ready], [], TODAY, assigned_pending={"r": 2, "l": 0, "k": 5})
    assert [(a.item_id, a.kind, a.severity) for a in found if a.kind == "unavailable_assigned"] == [
        ("r", "unavailable_assigned", "error")
    ]
    assert found[0].params["shots"] == "2"


def test_alerts_are_deterministic() -> None:
    items = [item("b", "camera"), item("a", "drone")]
    assert gear.alerts(items, [], TODAY) == gear.alerts(list(reversed(items)), [], TODAY)


# ── checklist ───────────────────────────────────────────────────────────────


def test_checklist_order_keys_and_params() -> None:
    items = [
        item("f", "filter", "ND 8"),
        item("b2", "battery", "Batt B", charge_cycles=37),
        item("b1", "battery", "Batt A"),
        item("c", "camera", "Cam"),
        item("sd", "card", "Card"),
        item("l", "lens", "Lens"),
        item("m", "microphone", "Mic"),
    ]
    lines = gear.checklist(items)
    assert [(ln.key, ln.text_key) for ln in lines] == [
        ("camera.c", "camera_ready"),
        ("pack.l", "pack_item"),
        ("charge.b1", "charge_battery"),
        ("charge.b2", "charge_battery_cycles"),
        ("format.sd", "format_card"),
        ("mic.m", "mic_power"),
        ("pack.f", "pack_filter"),
    ]
    assert lines[3].params == {"name": "Batt B", "cycles": "37"}
    assert lines[3].item_ids == ("b2",)
    assert gear.checklist(list(reversed(items))) == lines


def test_checklist_dedupes_the_same_piece_and_shares_drone_lines() -> None:
    d1 = item("d1", "drone", "Mini", weight_g=249, drone_class="C0")
    d2 = item("d2", "drone", "Air", weight_g=720, drone_class="C1")
    lines = gear.checklist([d1, d2, d1])
    keys = [ln.key for ln in lines]
    assert len(keys) == len(set(keys))
    zones = next(ln for ln in lines if ln.key == "drone_zones")
    assert zones.item_ids == ("d2", "d1")  # name order: Air before Mini
    assert {"drone_firmware.d1", "drone_props.d2", "drone_operator_id.d1", "drone_docs"} <= set(
        keys
    )


def test_checklist_skips_retired_and_lost() -> None:
    assert gear.checklist([item("a", status="retired"), item("b", "battery", status="lost")]) == []


def test_light_drone_without_camera_has_no_operator_line() -> None:
    d = item("d", "drone", weight_g=100, has_camera=False)
    assert "drone_operator_id.d" not in [ln.key for ln in gear.checklist([d])]
    unknown = item("u", "drone")
    assert "drone_operator_id.u" in [ln.key for ln in gear.checklist([unknown])]


# ── gear_conflicts ──────────────────────────────────────────────────────────


def shot(*items: gear.ItemFacts, permit: bool = True, code: str = "1.1") -> gear.ShotGearFacts:
    return gear.ShotGearFacts(code=code, items=tuple(items), has_drone_permit=permit)


C1_DRONE = item("d", "drone", "Air", weight_g=720, drone_class="C1")


def conflict_kinds(shots, docs, on) -> list[str]:
    return [c.kind for c in gear.gear_conflicts(shots, docs, on)]


def test_unavailable_gear() -> None:
    for status in ("in_repair", "lost", "retired"):
        found = gear.gear_conflicts([shot(item("x", status=status))], [], TODAY)
        assert [(c.kind, c.severity) for c in found] == [("gear_unavailable", "error")]
        assert found[0].shots == ("1.1",)
        assert found[0].params["status"] == status
    assert gear.gear_conflicts([shot(item("x"))], [], TODAY) == []


def test_drone_unknown_when_class_or_weight_missing() -> None:
    assert conflict_kinds([shot(item("d", "drone", weight_g=500))], [], TODAY)[0] == "drone_unknown"
    only = conflict_kinds([shot(item("d", "drone"))], [], TODAY)
    assert only == ["drone_unknown"]  # no profile, nothing more can be judged


def test_registration_missing_then_expired_at_the_shoot_date_not_today() -> None:
    pilot = doc("p", "pilot_a1_a3", date(2030, 1, 1))
    assert conflict_kinds([shot(C1_DRONE)], [pilot], TODAY) == ["drone_registration_missing"]

    reg = doc("r", "operator_registration", date(2026, 12, 1))
    assert conflict_kinds([shot(C1_DRONE)], [reg, pilot], date(2026, 11, 30)) == []
    # In force today, expired on the shoot date.
    found = gear.gear_conflicts([shot(C1_DRONE)], [reg, pilot], date(2026, 12, 2))
    assert [(c.kind, c.severity) for c in found] == [("drone_registration_expired", "error")]
    assert found[0].params["date"] == "2026-12-02"


def test_undated_registration_never_counts() -> None:
    reg = doc("r", "operator_registration", None)
    pilot = doc("p", "pilot_a1_a3", date(2030, 1, 1))
    assert conflict_kinds([shot(C1_DRONE)], [reg, pilot], TODAY) == ["drone_registration_missing"]


def test_document_bound_to_another_item_does_not_cover() -> None:
    reg = doc("r", "operator_registration", date(2030, 1, 1), item_id="other")
    pilot = doc("p", "pilot_a1_a3", date(2030, 1, 1))
    assert conflict_kinds([shot(C1_DRONE)], [reg, pilot], TODAY) == ["drone_registration_missing"]
    bound = doc("r", "operator_registration", date(2030, 1, 1), item_id="d")
    assert conflict_kinds([shot(C1_DRONE)], [bound, pilot], TODAY) == []


def test_pilot_missing_and_a2_certificate_covers_c2() -> None:
    reg = doc("r", "operator_registration", date(2030, 1, 1))
    assert conflict_kinds([shot(C1_DRONE)], [reg], TODAY) == ["drone_pilot_missing"]
    c2 = item("c", "drone", "Mavic", weight_g=958, drone_class="C2")
    ins = doc("i", "insurance", date(2030, 1, 1))
    a2 = doc("a", "pilot_a2", date(2030, 1, 1))
    assert conflict_kinds([shot(c2)], [reg, ins, a2], TODAY) == []
    a1 = doc("b", "pilot_a1_a3", date(2030, 1, 1))
    assert conflict_kinds([shot(c2)], [reg, ins, a1], TODAY) == []


def test_insurance_is_a_note_for_c2_and_a_warning_outside_open() -> None:
    reg = doc("r", "operator_registration", date(2030, 1, 1))
    pilot = doc("p", "pilot_a2", date(2030, 1, 1))
    c2 = item("c", "drone", "Mavic", weight_g=958, drone_class="C2")
    found = gear.gear_conflicts([shot(c2)], [reg, pilot], TODAY)
    assert [(c.kind, c.severity) for c in found] == [("drone_insurance_missing", "note")]

    heavy = item("h", "drone", "Big", weight_g=26_000, drone_class="legacy")
    found = gear.gear_conflicts([shot(heavy)], [reg], TODAY)
    assert [(c.kind, c.severity) for c in found] == [("drone_insurance_missing", "warn")]


def test_light_drone_needs_only_registration() -> None:
    mini = item("m", "drone", "Mini", weight_g=249, drone_class="C0")
    assert conflict_kinds([shot(mini)], [], TODAY) == ["drone_registration_missing"]
    reg = doc("r", "operator_registration", date(2030, 1, 1))
    assert conflict_kinds([shot(mini)], [reg], TODAY) == []


def test_permit_unlinked_once_per_shot_with_drones() -> None:
    reg = doc("r", "operator_registration", date(2030, 1, 1))
    pilot = doc("p", "pilot_a1_a3", date(2030, 1, 1))
    two = item("d2", "drone", "Air 2", weight_g=720, drone_class="C1")
    found = gear.gear_conflicts([shot(C1_DRONE, two, permit=False)], [reg, pilot], TODAY)
    assert [(c.kind, c.severity) for c in found] == [("drone_permit_unlinked", "note")]
    assert gear.gear_conflicts([shot(item("c"), permit=False)], [], TODAY) == []


def test_conflict_ids_are_unique() -> None:
    found = gear.gear_conflicts(
        [shot(C1_DRONE, code="1.1", permit=False), shot(C1_DRONE, code="1.2", permit=False)],
        [],
        TODAY,
    )
    ids = [c.id for c in found]
    assert len(ids) == len(set(ids))


# ── summary ─────────────────────────────────────────────────────────────────


def test_summary_formats() -> None:
    assert (
        gear.summary("lens", {"focal_min_mm": 24, "focal_max_mm": 70, "aperture_max": "2.8"})
        == "24–70 mm f/2.8"
    )
    assert (
        gear.summary("lens", {"focal_min_mm": 50, "focal_max_mm": 50, "aperture_max": "1.8"})
        == "50 mm f/1.8"
    )
    assert gear.summary("lens", {"focal_min_mm": 50.0, "aperture_max": 4}) == "50 mm f/4"
    assert gear.summary("lens", {"aperture_max": "1.8"}) == "f/1.8"
    assert gear.summary("lens", {}) == ""
    assert gear.summary("drone", {}, "C0", 249) == "C0 · 249 g"
    assert gear.summary("drone", {}, None, 907) == "907 g"
    assert gear.summary("drone", {}, "C1", None) == "C1"
    assert gear.summary("drone", {}) == ""
    assert (
        gear.summary("filter", {"filter_kind": "nd", "nd_stops_min": 6, "nd_stops_max": 9})
        == "ND 6–9"
    )
    assert (
        gear.summary("filter", {"filter_kind": "nd", "nd_stops_min": 3, "nd_stops_max": 3})
        == "ND 3"
    )
    assert gear.summary("filter", {"filter_kind": "cpl", "diameter_mm": 82}) == "CPL 82 mm"
    assert gear.summary("filter", {"filter_kind": "cpl"}) == "CPL"
    assert gear.summary("filter", {}) == ""
    assert gear.summary("card", {"capacity_gb": 128}) == "128 GB"
    assert gear.summary("battery", {"capacity_wh": 16}) == "16 Wh"
    assert gear.summary("battery", {}) == ""
    assert gear.summary("tripod", {"capacity_gb": 1}) == ""


# ── messages ────────────────────────────────────────────────────────────────


def test_every_key_exists_in_both_locales_with_the_same_placeholders() -> None:
    import re

    es, en = GEAR_MESSAGES["es"], GEAR_MESSAGES["en"]
    assert es.keys() == en.keys()
    for key in es:
        assert set(re.findall(r"{(\w+)}", es[key])) == set(re.findall(r"{(\w+)}", en[key])), key


def test_messages_cover_every_key_the_rules_emit() -> None:
    es = GEAR_MESSAGES["es"]
    for req in [
        "operator_registration",
        "pilot_a1_a3",
        "pilot_a2_or_a1_a3",
        "remote_id",
        "insurance",
        "operational_authorisation",
        "no_pilot_cert_under_250",
    ]:
        assert f"gear.req.{req}" in es
    for key in ["a1_light", "a1_c1", "a2_a3_c2", "a3_only", "outside_open"]:
        assert f"gear.profile.{key}" in es
    for kind in [
        "service_due",
        "service_soon",
        "firmware_stale",
        "firmware_unknown",
        "cycles_near_limit",
        "cycles_over_limit",
        "doc_expired",
        "doc_expiring",
        "doc_undated",
        "unavailable_assigned",
    ]:
        assert f"gear.alert.{kind}" in es
    for kind in [
        "gear_unavailable",
        "drone_unknown",
        "drone_registration_missing",
        "drone_registration_expired",
        "drone_pilot_missing",
        "drone_insurance_missing",
        "drone_permit_unlinked",
    ]:
        assert f"gear.conflict.{kind}" in es
    emitted = {
        ln.text_key
        for ln in gear.checklist(
            [
                item("c", "camera"),
                item("l", "lens"),
                item("d", "drone", weight_g=720),
                item("b", "battery"),
                item("b2", "battery", charge_cycles=1),
                item("s", "card"),
                item("m", "microphone"),
                item("r", "recorder"),
                item("g", "gimbal"),
                item("li", "light"),
                item("f", "filter"),
            ]
        )
    }
    assert emitted <= {k.removeprefix("gear.check.") for k in es if k.startswith("gear.check.")}
    assert len(emitted) >= 13


def test_regime_copy_never_grants_permission() -> None:
    banned = (
        "puedes volar",
        "sin problema",
        "está permitido",
        "es legal",
        "you can fly",
        "allowed to fly",
    )
    for messages in GEAR_MESSAGES.values():
        for key, text in messages.items():
            if key.startswith(("gear.req.", "gear.profile.")):
                assert not any(b in text.lower() for b in banned), key


def test_c5_and_c6_are_specific_category_markings():
    from lightwake_domain.gear import open_category

    for cls in ("C5", "C6"):
        profile = open_category(3000, cls)
        assert profile is not None
        assert profile.outside_open and profile.subcategories == ()
        assert "operational_authorisation" in profile.requirements


def test_checklist_skips_pieces_in_repair():
    from lightwake_domain.gear import ItemFacts, checklist

    lens = ItemFacts(id="l1", category="lens", name="FE 50mm F1.8", status="in_repair")
    ok = ItemFacts(id="l2", category="lens", name="FE 24-70mm F2.8 GM II", status="ready")
    lines = checklist([lens, ok])
    assert all("l1" not in line.item_ids for line in lines)
    assert any("l2" in line.item_ids for line in lines)
