# SPDX-License-Identifier: AGPL-3.0-or-later
"""Seed catalogue of gear models (ADR-031): a quick way to add a piece, never a source of reality.

Every fact here is one of two kinds, and nothing else:

* stated by the model NAME (a lens' focal range and maximum aperture, its mount; a camera's mount
  and sensor format where the line is unambiguous), or
* taken from public manufacturer specifications, reviewed (DJI weights and EASA classes, with the
  spec page each row cites).

No weight, capacity or class is invented. A DJI row whose class the specifications leave empty
keeps ``None`` (a class is a fact about an airframe and the model's own page may not publish one).
Where the source for a row is only the maker's home page, that is not a source and ``source_url`` is ``None``.
Rode, Zoom, Sony and Canon rows carry category and name only (plus what the name states), with no
``source_url``: no product-page address is guessed.
"""

from dataclasses import dataclass, field
from datetime import date
import re
from typing import Any, Final

from lightwake_domain.enums import DroneClass, GearCategory
from lightwake_domain.schemas import GearItemIn

#: The only spec keys a catalogue row may use (the chips and the rules read these).
ALLOWED_SPEC_KEYS: Final = frozenset(
    {
        "focal_min_mm",
        "focal_max_mm",
        "aperture_max",
        "mount",
        "sensor",
        "compatible_with",
        "filter_kind",
        "nd_stops_min",
        "nd_stops_max",
        "diameter_mm",
        "capacity_gb",
        "capacity_wh",
    }
)


@dataclass(frozen=True)
class CatalogModel:
    key: str
    brand: str
    model: str
    category: str
    specs: dict[str, Any] = field(default_factory=dict)
    weight_g: int | None = None
    drone_class: str | None = None
    source_url: str | None = None
    aliases: tuple[str, ...] = ()

    @property
    def name(self) -> str:
        return f"{self.brand} {self.model}"


def _specs_page(slug: str) -> str:
    """A live DJI spec sheet (``dji_specs``)."""
    return f"https://www.dji.com/global/{slug}/specs"


def _support_page(slug: str) -> str:
    """A retired DJI product's spec sheet (``dji_support``)."""
    return f"https://www.dji.com/es/support/product/{slug}"


def _slug(text: str) -> str:
    text = re.sub(r"(?<=\d)mm", "", text.lower().replace("α", "a"))
    out = "".join(c if c.isalnum() else "-" for c in text)
    return "-".join(p for p in out.split("-") if p)


def _dji(
    category: str,
    model: str,
    weight_g: int,
    drone_class: str | None,
    source_url: str | None,
    aliases: tuple[str, ...] = (),
) -> CatalogModel:
    return CatalogModel(
        key=f"dji-{_slug(model)}",
        brand="DJI",
        model=model,
        category=category,
        weight_g=weight_g,
        drone_class=drone_class,
        source_url=source_url,
        aliases=aliases,
    )


def _drone(model, weight, cls, url, aliases=()):
    return _dji("drone", model, weight, cls, url, aliases)


def _cam(model, weight, url, aliases=()):
    return _dji("camera", model, weight, None, url, aliases)


def _battery_for(drone_key: str, model: str, aliases: tuple[str, ...] = ()) -> CatalogModel:
    return CatalogModel(
        key=f"{drone_key}-flight-battery",
        brand="DJI",
        model=f"{model} flight battery",
        category="battery",
        specs={"compatible_with": drone_key},
        aliases=aliases,
    )


def _lens(brand, mount, model, low, high, aperture, aliases=()) -> CatalogModel:
    return CatalogModel(
        key=f"{brand.lower()}-{_slug(model)}",
        brand=brand,
        model=model,
        category="lens",
        specs={
            "focal_min_mm": low,
            "focal_max_mm": high,
            "aperture_max": aperture,
            "mount": mount,
        },
        aliases=aliases,
    )


def _body(brand, model, mount, sensor, aliases=()) -> CatalogModel:
    return CatalogModel(
        key=f"{brand.lower()}-{_slug(model)}",
        brand=brand,
        model=model,
        category="camera",
        specs={"mount": mount, "sensor": sensor},
        aliases=aliases,
    )


def _plain(brand, model, category, aliases=()) -> CatalogModel:
    return CatalogModel(
        key=f"{brand.lower()}-{_slug(model)}",
        brand=brand,
        model=model,
        category=category,
        aliases=aliases,
    )


_SONY, _CANON = "sony-e", "canon-rf"

# Weights and classes: public manufacturer specifications, reviewed. Rows whose source is only
# the maker's home page (Mini 4K, Mavic 2 Pro, Mavic 2 Zoom) get no source_url.
_DJI_DRONES: tuple[CatalogModel, ...] = (
    _drone("Neo", 135, "C0", _specs_page("neo")),
    _drone("Flip", 195, "C0", _specs_page("flip")),
    _drone("Mini 2 SE", 246, "C0", _specs_page("mini-2-se"), ("mini 2 se",)),
    _drone("Mini 3", 248, "C0", _specs_page("mini-3"), ("mini 3",)),
    _drone("Mini 3 Pro", 249, "C0", _support_page("mini-3-pro"), ("mini 3 pro",)),
    _drone("Mini 4K", 246, None, None, ("mini 4k",)),
    _drone(
        "Mini 4 Pro", 249, "C0", _specs_page("mini-4-pro"), ("mini 4 pro", "mini4 pro", "mini4pro")
    ),
    # 249 g (floored from 249.9), C0 with the standard battery.
    _drone(
        "Mini 5 Pro", 249, "C0", _specs_page("mini-5-pro"), ("mini 5 pro", "mini5 pro", "mini5pro")
    ),
    _drone("Air 2S", 595, "C1", _support_page("air-2s"), ("air 2s",)),
    _drone("Air 3", 720, "C1", _support_page("air-3"), ("air 3",)),
    _drone("Air 3S", 724, "C1", _specs_page("air-3s"), ("air 3s",)),
    _drone("Mavic 4 Pro", 1063, "C2", _specs_page("mavic-4-pro"), ("mavic 4 pro",)),
    _drone("Mavic 3", 895, None, _support_page("mavic-3"), ("mavic 3",)),
    _drone("Mavic 3 Classic", 895, "C1", _support_page("mavic-3-classic"), ("mavic 3 classic",)),
    _drone("Mavic 3 Cine", 899, None, _support_page("mavic-3"), ("mavic 3 cine",)),
    _drone("Mavic 3 Pro", 958, "C2", _specs_page("mavic-3-pro"), ("mavic 3 pro",)),
    _drone("Mavic 2 Pro", 907, None, None, ("mavic 2 pro",)),
    _drone("Mavic 2 Zoom", 905, None, None, ("mavic 2 zoom",)),
    _drone("Mavic Air 2", 570, None, _support_page("mavic-air-2"), ("mavic air 2",)),
    _drone(
        "Phantom 4 Pro V2.0",
        1375,
        None,
        _support_page("phantom-4-pro-v2"),
        ("phantom 4 pro", "phantom 4 pro v2"),
    ),
    _drone("Inspire 2", 3440, None, _support_page("inspire-2"), ("inspire 2",)),
    _drone("Avata", 410, "C1", _support_page("avata"), ("avata",)),
    _drone("Avata 2", 377, "C1", _specs_page("avata-2"), ("avata 2",)),
    _drone("FPV", 795, None, _support_page("dji-fpv"), ("dji fpv",)),
)

# Osmo Action and Pocket: filed as cameras; weights are the camera body.
_DJI_CAMERAS: tuple[CatalogModel, ...] = (
    _cam("Osmo Action", 124, _support_page("osmo-action")),
    _cam("Osmo Action 2", 56, _support_page("dji-action-2"), ("action 2",)),
    _cam("Osmo Action 3", 145, _specs_page("osmo-action-3"), ("action 3",)),
    _cam("Osmo Action 4", 145, _specs_page("osmo-action-4"), ("action 4",)),
    _cam("Osmo Action 5 Pro", 146, _specs_page("osmo-action-5-pro"), ("action 5 pro",)),
    _cam("Osmo Action 6", 149, _specs_page("osmo-action-6"), ("action 6",)),
    _cam("Osmo Pocket", 116, _specs_page("osmo-pocket")),
    _cam("Pocket 2", 117, _specs_page("pocket-2"), ("osmo pocket 2",)),
    _cam("Osmo Pocket 3", 179, _specs_page("osmo-pocket-3"), ("pocket 3",)),
    _cam("Osmo Pocket 4", 191, _specs_page("osmo-pocket-4"), ("pocket 4",)),
)

# Flight batteries by name only: no capacity, weight or cycle limit is stated by the name.
_DJI_BATTERIES: tuple[CatalogModel, ...] = tuple(
    _battery_for(f"dji-{_slug(m)}", m)
    for m in (
        "Neo",
        "Flip",
        "Mini 3",
        "Mini 3 Pro",
        "Mini 4 Pro",
        "Mini 5 Pro",
        "Air 3",
        "Air 3S",
        "Mavic 3",
        "Mavic 3 Pro",
        "Mavic 4 Pro",
        "Avata 2",
    )
)

_SONY_BODIES: tuple[CatalogModel, ...] = (
    _body(
        "Sony",
        "α7 IV",
        _SONY,
        "full-frame",
        ("a7 iv", "a7iv", "a7 4", "alpha 7 iv", "alpha7 iv", "ilce 7m4"),
    ),
    _body("Sony", "α7S III", _SONY, "full-frame", ("a7s iii", "a7siii", "a7s 3", "alpha 7s iii")),
    _body("Sony", "FX3", _SONY, "full-frame", ("fx3", "ilme fx3")),
    _body("Sony", "FX30", _SONY, "aps-c", ("fx30", "ilme fx30")),
    _body("Sony", "ZV-E1", _SONY, "full-frame", ("zv e1", "zve1")),
    _body("Sony", "α6700", _SONY, "aps-c", ("a6700", "alpha 6700", "ilce 6700")),
)

_SONY_LENSES: tuple[CatalogModel, ...] = (
    _lens(
        "Sony",
        _SONY,
        "FE 24-70mm F2.8 GM II",
        24,
        70,
        "2.8",
        ("24-70 gm ii", "24-70 gm 2", "fe 24-70 gm ii", "24-70mm f2.8 gm ii"),
    ),
    _lens(
        "Sony",
        _SONY,
        "FE PZ 16-35mm F4 G",
        16,
        35,
        "4",
        ("16-35 f4 pz", "16-35 pz", "fe 16-35 f4 g pz", "fe 16-35mm f4 g pz", "16-35mm f4 pz"),
    ),
    _lens(
        "Sony",
        _SONY,
        "FE 20mm F1.8 G",
        20,
        20,
        "1.8",
        ("fe 20 f1.8", "fe 20mm f1.8", "fe 20 1.8 g"),
    ),
    _lens(
        "Sony", _SONY, "FE 35mm F1.8", 35, 35, "1.8", ("fe 35 f1.8", "fe 35mm f1.8", "sony 35 1.8")
    ),
    _lens(
        "Sony", _SONY, "FE 50mm F1.8", 50, 50, "1.8", ("fe 50 f1.8", "fe 50mm f1.8", "sony 50 1.8")
    ),
    _lens(
        "Sony", _SONY, "FE 85mm F1.8", 85, 85, "1.8", ("fe 85 f1.8", "fe 85mm f1.8", "sony 85 1.8")
    ),
    _lens(
        "Sony",
        _SONY,
        "FE 70-200mm F4 Macro G OSS II",
        70,
        200,
        "4",
        ("70-200 f4 macro", "fe 70-200 f4 g oss ii", "70-200mm f4 oss ii"),
    ),
    _lens(
        "Sony",
        _SONY,
        "FE 24-105mm F4 G OSS",
        24,
        105,
        "4",
        ("24-105 f4 g", "24-105 g oss", "fe 24-105 f4"),
    ),
)

_CANON_BODIES: tuple[CatalogModel, ...] = (
    _body("Canon", "EOS R5", _CANON, "full-frame", ("r5", "canon r5")),
    _body(
        "Canon",
        "EOS R6 Mark II",
        _CANON,
        "full-frame",
        ("r6 ii", "r6 mark ii", "r6 mk ii", "r6ii", "r6 mark 2", "canon r6 ii"),
    ),
    _body("Canon", "EOS R8", _CANON, "full-frame", ("r8", "canon r8")),
    _body("Canon", "EOS C70", _CANON, "super-35", ("c70", "canon c70")),
)

_CANON_LENSES: tuple[CatalogModel, ...] = (
    _lens(
        "Canon",
        _CANON,
        "RF 24-70mm F2.8L IS USM",
        24,
        70,
        "2.8",
        ("rf 24-70 f2.8", "rf 24-70 2.8", "canon 24-70 2.8"),
    ),
    _lens(
        "Canon",
        _CANON,
        "RF 15-35mm F2.8L IS USM",
        15,
        35,
        "2.8",
        ("rf 15-35 f2.8", "rf 15-35 2.8", "canon 15-35 2.8"),
    ),
    _lens(
        "Canon",
        _CANON,
        "RF 50mm F1.8 STM",
        50,
        50,
        "1.8",
        ("rf 50 f1.8", "rf 50 1.8", "canon 50 1.8"),
    ),
    _lens(
        "Canon",
        _CANON,
        "RF 35mm F1.8 Macro IS STM",
        35,
        35,
        "1.8",
        ("rf 35 f1.8", "rf 35 1.8", "rf 35 macro"),
    ),
    _lens(
        "Canon",
        _CANON,
        "RF 70-200mm F2.8L IS USM",
        70,
        200,
        "2.8",
        ("rf 70-200 f2.8", "rf 70-200 2.8", "canon 70-200 2.8"),
    ),
)

_AUDIO: tuple[CatalogModel, ...] = (
    _plain("Rode", "VideoMic NTG", "microphone", ("videomic ntg",)),
    _plain("Rode", "VideoMicro II", "microphone", ("videomicro ii", "videomicro 2")),
    _plain(
        "Rode",
        "Wireless GO II",
        "microphone",
        ("wireless go ii", "wireless go 2", "wireless go2", "wgo ii"),
    ),
    _plain("Rode", "Wireless PRO", "microphone", ("wireless pro",)),
    _plain("Rode", "NTG5", "microphone", ("ntg5", "ntg 5")),
    _plain("Zoom", "H1essential", "recorder", ("h1essential", "h1 essential")),
    _plain("Zoom", "H4essential", "recorder", ("h4essential", "h4 essential")),
    _plain("Zoom", "H6essential", "recorder", ("h6essential", "h6 essential")),
    _plain("Zoom", "F3", "recorder", ("zoom f3",)),
    _plain("Zoom", "F6", "recorder", ("zoom f6",)),
)

_BATTERIES: tuple[CatalogModel, ...] = (
    _plain("Sony", "NP-FZ100", "battery", ("np-fz100", "np fz100", "npfz100")),
    _plain("Canon", "LP-E6NH", "battery", ("lp-e6nh", "lp e6nh", "lpe6nh")),
)

CATALOG: tuple[CatalogModel, ...] = (
    *_DJI_DRONES,
    *_DJI_BATTERIES,
    *_DJI_CAMERAS,
    *_SONY_BODIES,
    *_SONY_LENSES,
    *_CANON_BODIES,
    *_CANON_LENSES,
    *_AUDIO,
    *_BATTERIES,
)

_BY_KEY: Final = {m.key: m for m in CATALOG}


def by_key(key: str) -> CatalogModel | None:
    return _BY_KEY.get(key)


def _norm(text: str) -> str:
    from lightwake_domain.gear import normalize  # late: gear imports this module

    return normalize(text)


def search(q: str = "", category: str | None = None, limit: int = 30) -> list[CatalogModel]:
    """Models whose name, key or aliases contain every word of `q`, best matches first."""
    words = _norm(q).split()
    hits: list[tuple[int, int, CatalogModel]] = []
    for n, model in enumerate(CATALOG):
        if category and model.category != category:
            continue
        haystack = " ".join(_norm(t) for t in (model.name, model.key, *model.aliases))
        if all(w in haystack for w in words):
            starts = 0 if words and _norm(model.name).startswith(words[0]) else 1
            hits.append((starts, n, model))
    hits.sort(key=lambda t: (t[0], t[1]))
    return [m for _, _, m in hits[: max(limit, 0)]]


def as_item_in(
    model: CatalogModel,
    *,
    name: str | None = None,
    serial_number: str | None = None,
    purchased_on: date | None = None,
) -> GearItemIn:
    return GearItemIn(
        category=GearCategory(model.category),
        name=name or model.name,
        brand=model.brand,
        model=model.model,
        catalog_key=model.key,
        serial_number=serial_number,
        purchased_on=purchased_on,
        specs=dict(model.specs),
        drone_class=DroneClass(model.drone_class) if model.drone_class else None,
        weight_g=model.weight_g,
    )
