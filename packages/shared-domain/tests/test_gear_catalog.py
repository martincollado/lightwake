# SPDX-License-Identifier: AGPL-3.0-or-later
"""Seed catalogue and pasted-list parsing (ADR-031). Pure, no DB."""

import pytest

from lightwake_domain import gear, gear_catalog
from lightwake_domain.enums import GearCategory

#: (model, weight_g, eas_class) copied from Aerset `scripts/seed.py` EQUIPMENT_MODELS (and the Mini 5 Pro
#: row of its migration 0131). A None class stays None: it is unknown, not "legacy".
AERSET_DJI_DRONES: list[tuple[str, int, str | None]] = [
    ("Neo", 135, "C0"),
    ("Flip", 195, "C0"),
    ("Mini 2 SE", 246, "C0"),
    ("Mini 3", 248, "C0"),
    ("Mini 3 Pro", 249, "C0"),
    ("Mini 4K", 246, None),
    ("Mini 4 Pro", 249, "C0"),
    ("Mini 5 Pro", 249, "C0"),
    ("Air 2S", 595, "C1"),
    ("Air 3", 720, "C1"),
    ("Air 3S", 724, "C1"),
    ("Mavic 4 Pro", 1063, "C2"),
    ("Mavic 3", 895, None),
    ("Mavic 3 Classic", 895, "C1"),
    ("Mavic 3 Cine", 899, None),
    ("Mavic 3 Pro", 958, "C2"),
    ("Mavic 2 Pro", 907, None),
    ("Mavic 2 Zoom", 905, None),
    ("Mavic Air 2", 570, None),
    ("Phantom 4 Pro V2.0", 1375, None),
    ("Inspire 2", 3440, None),
    ("Avata", 410, "C1"),
    ("Avata 2", 377, "C1"),
    ("FPV", 795, None),
]

AERSET_DJI_CAMERAS: list[tuple[str, int]] = [
    ("Osmo Action", 124),
    ("Osmo Action 2", 56),
    ("Osmo Action 3", 145),
    ("Osmo Action 4", 145),
    ("Osmo Action 5 Pro", 146),
    ("Osmo Action 6", 149),
    ("Osmo Pocket", 116),
    ("Pocket 2", 117),
    ("Osmo Pocket 3", 179),
    ("Osmo Pocket 4", 191),
]

CATALOG = gear_catalog.CATALOG


def by_name(brand: str, model: str) -> gear_catalog.CatalogModel:
    return next(m for m in CATALOG if m.brand == brand and m.model == model)


# ── Catalogue integrity ─────────────────────────────────────────────────────


def test_keys_are_unique_and_lowercase_ascii() -> None:
    keys = [m.key for m in CATALOG]
    assert len(keys) == len(set(keys))
    assert all(k.isascii() and k == k.lower() and " " not in k for k in keys)
    assert len(CATALOG) >= 60


def test_categories_are_valid() -> None:
    valid = {c.value for c in GearCategory}
    assert {m.category for m in CATALOG} <= valid


def test_spec_keys_are_only_the_allowed_ones() -> None:
    for m in CATALOG:
        assert set(m.specs) <= gear_catalog.ALLOWED_SPEC_KEYS, m.key


@pytest.mark.parametrize(("model", "weight", "cls"), AERSET_DJI_DRONES)
def test_dji_drone_matches_aerset(model: str, weight: int, cls: str | None) -> None:
    m = by_name("DJI", model)
    assert m.category == "drone"
    assert (m.weight_g, m.drone_class) == (weight, cls)
    assert m.source_url is None or m.source_url.startswith("https://www.dji.com/")


def test_every_drone_is_in_the_aerset_list() -> None:
    assert sorted(m.model for m in CATALOG if m.category == "drone") == sorted(
        t[0] for t in AERSET_DJI_DRONES
    )


@pytest.mark.parametrize(("model", "weight"), AERSET_DJI_CAMERAS)
def test_dji_camera_weight_matches_aerset(model: str, weight: int) -> None:
    m = by_name("DJI", model)
    assert (m.category, m.weight_g, m.drone_class) == ("camera", weight, None)


def test_only_dji_rows_carry_weight_or_class_or_a_source() -> None:
    for m in CATALOG:
        if m.brand != "DJI":
            assert m.weight_g is None and m.drone_class is None and m.source_url is None, m.key
        if m.category != "drone":
            assert m.drone_class is None, m.key


def test_lens_specs_come_from_the_name() -> None:
    m = gear_catalog.by_key("sony-fe-24-70-f2-8-gm-ii")
    assert m is not None
    assert m.specs == {
        "focal_min_mm": 24,
        "focal_max_mm": 70,
        "aperture_max": "2.8",
        "mount": "sony-e",
    }
    assert gear.summary("lens", m.specs) == "24–70 mm f/2.8"
    for lens in (x for x in CATALOG if x.category == "lens"):
        digits = f"{lens.specs['focal_min_mm']}-{lens.specs['focal_max_mm']}"
        prime = (
            str(lens.specs["focal_min_mm"])
            if lens.specs["focal_min_mm"] == lens.specs["focal_max_mm"]
            else digits
        )
        assert prime in lens.model, lens.key
        assert f"F{lens.specs['aperture_max']}" in lens.model, lens.key


def test_batteries_point_at_real_drones() -> None:
    for m in (x for x in CATALOG if x.category == "battery" and "compatible_with" in x.specs):
        target = gear_catalog.by_key(m.specs["compatible_with"])
        assert target is not None and target.category == "drone", m.key


def test_by_key_and_search() -> None:
    assert gear_catalog.by_key("nope") is None
    assert gear_catalog.by_key("dji-mini-4-pro") is not None
    found = gear_catalog.search("mini 4 pro")
    assert found[0].key == "dji-mini-4-pro"
    assert all(m.category == "lens" for m in gear_catalog.search("", "lens", limit=100))
    assert len(gear_catalog.search("", limit=5)) == 5
    assert gear_catalog.search("zzzz") == []
    assert [m.key for m in gear_catalog.search("a7 iv")] == ["sony-a7-iv"]


def test_as_item_in() -> None:
    item = gear_catalog.as_item_in(by_name("DJI", "Mini 4 Pro"), serial_number="SN1")
    assert item.category == GearCategory.DRONE
    assert (item.name, item.brand, item.model) == ("DJI Mini 4 Pro", "DJI", "Mini 4 Pro")
    assert item.catalog_key == "dji-mini-4-pro"
    assert (item.weight_g, item.drone_class, item.serial_number) == (249, "C0", "SN1")
    renamed = gear_catalog.as_item_in(by_name("Zoom", "F6"), name="F6 de sonido")
    assert renamed.name == "F6 de sonido" and renamed.specs == {}


# ── parse_paste ─────────────────────────────────────────────────────────────


def one(text: str) -> gear.ImportLine:
    lines = gear.parse_paste(text)
    assert len(lines) == 1
    return lines[0]


@pytest.mark.parametrize(
    ("typed", "key"),
    [
        ("a7 iv", "sony-a7-iv"),
        ("Sony a7iv", "sony-a7-iv"),
        ("Sony α7 IV", "sony-a7-iv"),
        ("alpha 7 iv", "sony-a7-iv"),
        ("mini 4 pro", "dji-mini-4-pro"),
        ("DJI Mini 4 Pro", "dji-mini-4-pro"),
        ("MINI 3 PRO", "dji-mini-3-pro"),
        ("mini 3", "dji-mini-3"),
        ("Mavic 3 Pro", "dji-mavic-3-pro"),
        ("mavic 3", "dji-mavic-3"),
        ("24-70 gm ii", "sony-fe-24-70-f2-8-gm-ii"),
        ("Rode Wireless GO II", "rode-wireless-go-ii"),
        ("zoom h6essential", "zoom-h6essential"),
        ("NP-FZ100", "sony-np-fz100"),
        ("canon r6 mark ii", "canon-eos-r6-mark-ii"),
        ("Osmo Pocket 3", "dji-osmo-pocket-3"),
    ],
)
def test_aliases_resolve(typed: str, key: str) -> None:
    line = one(typed)
    assert line.matched and line.catalog_key == key


def test_every_alias_resolves_to_its_own_model_or_a_longer_one() -> None:
    """No alias may land on an unrelated model."""
    for m in CATALOG:
        for alias in m.aliases:
            got = one(alias)
            assert got.matched, alias
            target = gear_catalog.by_key(got.catalog_key or "")
            assert target is not None
            if target.key != m.key:  # only a more specific model of the same brand may win
                assert target.brand == m.brand, (alias, target.key)
                assert gear.normalize(alias) in gear.normalize(target.name) or gear.normalize(
                    target.name
                ) in gear.normalize(alias), (alias, target.key)


def test_matched_line_carries_the_catalogue_identity() -> None:
    line = one("Sony A7 IV SN 1234567")
    assert (line.category, line.name, line.brand, line.model) == (
        "camera",
        "Sony α7 IV",
        "Sony",
        "α7 IV",
    )
    assert line.serial_number == "1234567"
    assert line.quantity == 1 and line.matched


@pytest.mark.parametrize(
    ("typed", "qty"),
    [
        ("2x mini 4 pro", 2),
        ("2 x mini 4 pro", 2),
        ("3 × mini 4 pro", 3),
        ("mini 4 pro x2", 2),
        ("mini 4 pro x 4", 4),
    ],
)
def test_quantity(typed: str, qty: int) -> None:
    line = one(typed)
    assert line.quantity == qty
    assert line.catalog_key == "dji-mini-4-pro"


def test_a_focal_length_is_not_a_quantity() -> None:
    line = one("50 mm f1.8 sony")
    assert line.quantity == 1


@pytest.mark.parametrize(
    "typed",
    [
        "tripode SN 123",
        "tripode S/N: 123",
        "tripode serie 123",
        "tripode nº serie 123",
        "tripode N.º de serie 123",
        "tripode serial 123",
    ],
)
def test_serial_forms(typed: str) -> None:
    line = one(typed)
    assert line.serial_number == "123"
    assert line.name == "tripode"
    assert line.category == "tripod"


def test_a_serial_with_dashes_and_letters() -> None:
    assert one("Canon EOS R5 sn: 12-AB9").serial_number == "12-AB9"


def test_battery_of_a_drone_is_the_battery_not_the_drone() -> None:
    line = one("2x batería Mini 4 Pro")
    assert (line.quantity, line.catalog_key, line.category, line.matched) == (
        2,
        "dji-mini-4-pro-flight-battery",
        "battery",
        True,
    )
    other = one("battery for Air 3S")
    assert other.catalog_key == "dji-air-3s-flight-battery"


def test_battery_of_a_drone_without_a_catalogue_battery_is_unmatched() -> None:
    line = one("bateria Mavic Air 2")
    assert not line.matched and line.category == "battery" and line.catalog_key is None


def test_bullets_and_blank_lines() -> None:
    text = "\n- mini 4 pro\n\n* Sony FX3\n• trípode\n   \n–  Zoom F6\n-\n"
    lines = gear.parse_paste(text)
    assert [x.catalog_key for x in lines] == ["dji-mini-4-pro", "sony-fx3", None, "zoom-f6"]
    assert lines[2].name == "trípode"


@pytest.mark.parametrize(
    ("typed", "category"),
    [
        ("Batería extra", "battery"),
        ("tarjeta SD 128", "card"),
        ("tarjeta micro SD", "card"),
        ("Filtro ND 1000", "filter"),
        ("CPL 82", "filter"),
        ("trípode de vídeo", "tripod"),
        ("micro de corbata", "microphone"),
        ("Aputure LED panel", "light"),
        ("luz de relleno", "light"),
        ("gimbal pequeño", "gimbal"),
        ("cable USB-C", "accessory"),
        ("Matte box", "accessory"),
    ],
)
def test_unmatched_lines_guess_a_category_and_invent_nothing(typed: str, category: str) -> None:
    line = one(typed)
    assert not line.matched
    assert line.category == category
    assert (line.brand, line.model, line.catalog_key) == (None, None, None)
    assert line.name == typed
    assert line.raw == typed


def test_unmatched_keeps_quantity_and_serial() -> None:
    line = one("2x Aputure LED SN 55")
    assert (line.quantity, line.serial_number, line.name, line.category) == (
        2,
        "55",
        "Aputure LED",
        "light",
    )


def test_longest_alias_wins() -> None:
    assert one("mavic 3 pro").catalog_key == "dji-mavic-3-pro"
    assert one("avata 2").catalog_key == "dji-avata-2"
    assert one("air 3s").catalog_key == "dji-air-3s"
    assert one("air 3").catalog_key == "dji-air-3"


def test_empty_text() -> None:
    assert gear.parse_paste("") == []
    assert gear.parse_paste("\n \n") == []
