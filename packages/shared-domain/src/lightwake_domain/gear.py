# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gear rules (ADR-031): pure functions over facts the service reads, no I/O and no clock.

Nothing here is stored. The drone regime, the maintenance alerts, the «before leaving» lines and the
day-plan conflicts are computed on read from a handful of facts, so a changed catalogue row or a new
document is reflected at once and nothing goes stale.

The regime copy NAMES the open-category subcategory a weight and a class marking fall into and what
that subcategory demands. It never grants permission: the airspace over the point, protected areas,
the night and the operation itself are not known here, and no wording can add them. It is planning
guidance, not legal advice (ported from Aerset's ``open_category_profile``).
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date
import re
from typing import Final, Literal
import unicodedata

from lightwake_domain import day_plan, gear_catalog
from lightwake_domain.enums import GearCategory

EXPIRING_SOON_DAYS: Final = 30
SERVICE_SOON_DAYS: Final = 30
FIRMWARE_STALE_DAYS: Final = 90
CYCLES_WARN_RATIO: Final = 0.9
FIRMWARE_CATEGORIES: Final = frozenset({"drone", "camera", "gimbal"})
OPEN_CATEGORY_MAX_G: Final = 25_000
UNAVAILABLE_STATUSES: Final = frozenset({"in_repair", "lost", "retired"})

_CATEGORY_ORDER: Final = {c.value: n for n, c in enumerate(GearCategory)}
_SEVERITY_ORDER: Final = {"error": 0, "warn": 1, "note": 2}


@dataclass(frozen=True)
class ItemFacts:
    """What the rules need from a gear item (the service builds it)."""

    id: str
    category: str
    name: str
    status: str
    drone_class: str | None = None
    weight_g: int | None = None
    charge_cycles: int | None = None
    cycle_limit: int | None = None
    firmware_checked_on: date | None = None
    next_service_on: date | None = None
    specs: dict = field(default_factory=dict)
    has_camera: bool = True
    firmware_version: str | None = None  # what the piece runs
    latest_firmware: str | None = None  # the instance catalogue's current version for its model


@dataclass(frozen=True)
class DocumentFacts:
    id: str
    kind: str
    valid_until: date | None
    item_id: str | None = None


# ── The drone regime ────────────────────────────────────────────────────────


@dataclass(frozen=True)
class DroneProfile:
    """Port of Aerset's ``open_category_profile``, with i18n keys instead of prose."""

    subcategories: tuple[str, ...]  # ("A1",), ("A2", "A3"), ("A3",); () = outside the open category
    outside_open: bool
    requirements: tuple[str, ...]
    summary_key: str  # a1_light | a1_c1 | a2_a3_c2 | a3_only | outside_open


def open_category(
    weight_g: int | None, drone_class: str | None, *, has_camera: bool = True
) -> DroneProfile | None:
    """The regime a weight and a class marking fall into; None when the weight is unknown."""
    if weight_g is None:
        return None

    cls = (drone_class or "").upper()
    # Registration is required from 250 g or when the aircraft carries a camera or sensor.
    reg: tuple[str, ...] = ("operator_registration",) if (weight_g >= 250 or has_camera) else ()

    # C5 and C6 are the class markings of the specific category's standard scenarios (STS-01/02):
    # they say how the aircraft is flown there, not an open-category subcategory.
    if weight_g >= OPEN_CATEGORY_MAX_G or cls in {"C5", "C6"}:
        return DroneProfile(
            subcategories=(),
            outside_open=True,
            # Aerset lists the registration here whatever the camera says.
            requirements=("operator_registration", "operational_authorisation"),
            summary_key="outside_open",
        )
    if weight_g < 250:
        return DroneProfile(
            subcategories=("A1",),
            outside_open=False,
            requirements=(*reg, "no_pilot_cert_under_250"),
            summary_key="a1_light",
        )
    if cls == "C1":
        # No insurance: a C1 flies A1, and RD 517/2024 art. 8.2 names A2, specific and certified.
        return DroneProfile(
            subcategories=("A1",),
            outside_open=False,
            requirements=(*reg, "pilot_a1_a3", "remote_id"),
            summary_key="a1_c1",
        )
    if cls == "C2":
        return DroneProfile(
            subcategories=("A2", "A3"),
            outside_open=False,
            requirements=(*reg, "pilot_a2_or_a1_a3", "remote_id", "insurance"),
            summary_key="a2_a3_c2",
        )
    # C3, C4 or an unmarked aircraft of 250 g or more: A3 only. Direct remote id only on C3.
    return DroneProfile(
        subcategories=("A3",),
        outside_open=False,
        requirements=(*reg, "pilot_a1_a3", *(("remote_id",) if cls == "C3" else ())),
        summary_key="a3_only",
    )


# ── Documents ───────────────────────────────────────────────────────────────


def doc_state(valid_until: date | None, on: date) -> str:
    """valid | expiring | expired | undated. A document valid until `on` still holds that day.

    Undated never counts as in force.
    """
    if valid_until is None:
        return "undated"
    if valid_until < on:
        return "expired"
    if (valid_until - on).days <= EXPIRING_SOON_DAYS:
        return "expiring"
    return "valid"


# ── Alerts ──────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class GearAlert:
    id: str  # stable: "service_due.<item_id>", "doc_expired.<doc_id>"
    kind: str
    severity: str  # error | warn | note
    item_id: str | None = None
    document_id: str | None = None
    params: dict[str, str] = field(default_factory=dict)


def _version(text: str) -> str:
    """A firmware version for comparing: case and a leading 'v' do not matter."""
    return text.strip().casefold().removeprefix("v").strip()


def alerts(
    items: Sequence[ItemFacts],
    documents: Sequence[DocumentFacts],
    today: date,
    *,
    assigned_pending: Mapping[str, int] | None = None,
) -> list[GearAlert]:
    """Maintenance, cycle, firmware, document and availability alerts, most severe first.

    Retired items produce none. A battery without a cycle limit produces none: no limit is invented.
    """
    pending = assigned_pending or {}
    out: list[GearAlert] = []
    live = {i.id: i for i in items if i.status != "retired"}

    for item in live.values():
        base = {"name": item.name}
        if item.next_service_on is not None:
            days = (item.next_service_on - today).days
            params = {**base, "date": item.next_service_on.isoformat(), "days": str(abs(days))}
            if days < 0:
                out.append(
                    GearAlert(
                        f"service_due.{item.id}", "service_due", "error", item.id, None, params
                    )
                )
            elif days <= SERVICE_SOON_DAYS:
                out.append(
                    GearAlert(
                        f"service_soon.{item.id}", "service_soon", "warn", item.id, None, params
                    )
                )

        if item.category in FIRMWARE_CATEGORIES:
            if item.firmware_checked_on is None:
                out.append(
                    GearAlert(
                        f"firmware_unknown.{item.id}",
                        "firmware_unknown",
                        "note",
                        item.id,
                        None,
                        base,
                    )
                )
            else:
                days = (today - item.firmware_checked_on).days
                if days >= FIRMWARE_STALE_DAYS:
                    params = {
                        **base,
                        "days": str(days),
                        "date": item.firmware_checked_on.isoformat(),
                    }
                    out.append(
                        GearAlert(
                            f"firmware_stale.{item.id}",
                            "firmware_stale",
                            "warn",
                            item.id,
                            None,
                            params,
                        )
                    )

        if (
            item.latest_firmware
            and item.firmware_version
            and _version(item.latest_firmware) != _version(item.firmware_version)
        ):
            out.append(
                GearAlert(
                    f"firmware_outdated.{item.id}",
                    "firmware_outdated",
                    "warn",
                    item.id,
                    None,
                    {**base, "current": item.firmware_version, "latest": item.latest_firmware},
                )
            )

        if item.cycle_limit and item.charge_cycles is not None:
            params = {**base, "cycles": str(item.charge_cycles), "limit": str(item.cycle_limit)}
            if item.charge_cycles >= item.cycle_limit:
                out.append(
                    GearAlert(
                        f"cycles_over_limit.{item.id}",
                        "cycles_over_limit",
                        "error",
                        item.id,
                        None,
                        params,
                    )
                )
            elif item.charge_cycles >= item.cycle_limit * CYCLES_WARN_RATIO:
                out.append(
                    GearAlert(
                        f"cycles_near_limit.{item.id}",
                        "cycles_near_limit",
                        "warn",
                        item.id,
                        None,
                        params,
                    )
                )

        shots = pending.get(item.id, 0)
        if item.status in {"in_repair", "lost"} and shots > 0:
            params = {**base, "status": item.status, "shots": str(shots)}
            out.append(
                GearAlert(
                    f"unavailable_assigned.{item.id}",
                    "unavailable_assigned",
                    "error",
                    item.id,
                    None,
                    params,
                )
            )

    for doc in documents:
        if (
            doc.item_id is not None
            and doc.item_id not in live
            and any(i.id == doc.item_id for i in items)
        ):
            continue  # the document belongs to a retired item
        state = doc_state(doc.valid_until, today)
        if state == "valid":
            continue
        kind = {"expired": "doc_expired", "expiring": "doc_expiring", "undated": "doc_undated"}[
            state
        ]
        severity = {"expired": "error", "expiring": "warn", "undated": "note"}[state]
        params = {"kind": doc.kind}
        if doc.valid_until is not None:
            params["date"] = doc.valid_until.isoformat()
            params["days"] = str(abs((doc.valid_until - today).days))
        out.append(GearAlert(f"{kind}.{doc.id}", kind, severity, doc.item_id, doc.id, params))

    out.sort(key=lambda a: (_SEVERITY_ORDER[a.severity], a.kind, a.id))
    return out


# ── The «before leaving» checklist ──────────────────────────────────────────


@dataclass(frozen=True)
class ChecklistLine:
    key: str  # stable: the guide keeps ticks by it
    text_key: str
    params: dict[str, str] = field(default_factory=dict)
    item_ids: tuple[str, ...] = ()


_PER_ITEM_LINE: Final = {
    "camera": ("camera", "camera_ready"),
    "microphone": ("mic", "mic_power"),
    "recorder": ("recorder", "recorder_power"),
    "light": ("light", "light_power"),
    "gimbal": ("gimbal", "gimbal_balance"),
    "card": ("format", "format_card"),
    "filter": ("pack", "pack_filter"),
}


def checklist(items: Sequence[ItemFacts]) -> list[ChecklistLine]:
    """«Before leaving» lines for the gear of some shots.

    Ordered by category (GearCategory order), then name, then id; deduplicated by key. Pieces in
    repair, lost or retired are skipped: the day-plan conflict already says they cannot be used.
    """
    usable = [i for i in items if i.status not in UNAVAILABLE_STATUSES]
    ordered = sorted(
        usable,
        key=lambda i: (
            _CATEGORY_ORDER.get(i.category, len(_CATEGORY_ORDER)),
            i.name.casefold(),
            i.id,
        ),
    )
    lines: dict[str, ChecklistLine] = {}

    def add(key: str, text_key: str, params: dict[str, str], item_id: str) -> None:
        existing = lines.get(key)
        if existing is None:
            lines[key] = ChecklistLine(key, text_key, params, (item_id,))
        elif item_id not in existing.item_ids:
            lines[key] = ChecklistLine(
                key, text_key, existing.params, (*existing.item_ids, item_id)
            )

    for item in ordered:
        name = {"name": item.name}
        if item.category == "battery":
            if item.charge_cycles is None:
                add(f"charge.{item.id}", "charge_battery", name, item.id)
            else:
                params = {**name, "cycles": str(item.charge_cycles)}
                add(f"charge.{item.id}", "charge_battery_cycles", params, item.id)
        elif item.category == "drone":
            add(f"drone_firmware.{item.id}", "drone_firmware", name, item.id)
            add(f"drone_props.{item.id}", "drone_props", name, item.id)
            profile = open_category(item.weight_g, item.drone_class, has_camera=item.has_camera)
            if profile is None or "operator_registration" in profile.requirements:
                add(f"drone_operator_id.{item.id}", "drone_operator_id", name, item.id)
            add("drone_zones", "drone_zones", {}, item.id)
            add("drone_docs", "drone_docs", {}, item.id)
        elif item.category in _PER_ITEM_LINE:
            prefix, text_key = _PER_ITEM_LINE[item.category]
            add(f"{prefix}.{item.id}", text_key, name, item.id)
        else:  # lens, tripod, accessory and anything unknown: just pack it
            add(f"pack.{item.id}", "pack_item", name, item.id)
    return list(lines.values())


# ── Day-plan conflicts ──────────────────────────────────────────────────────


@dataclass(frozen=True)
class ShotGearFacts:
    code: str
    items: tuple[ItemFacts, ...]
    has_drone_permit: bool


_PILOT_KINDS: Final = {
    "pilot_a1_a3": ("pilot_a1_a3",),
    "pilot_a2_or_a1_a3": ("pilot_a2", "pilot_a1_a3"),
}


def _in_force(
    documents: Sequence[DocumentFacts], kinds: Sequence[str], item_id: str, on: date
) -> str:
    """ok | expired | missing for the documents of these kinds that cover this item on that date."""
    covering = [d for d in documents if d.kind in kinds and d.item_id in (None, item_id)]
    states = [doc_state(d.valid_until, on) for d in covering]
    if any(s in {"valid", "expiring"} for s in states):
        return "ok"
    return "expired" if "expired" in states else "missing"


def gear_conflicts(
    shots: Sequence[ShotGearFacts], documents: Sequence[DocumentFacts], on: date
) -> list[day_plan.Conflict]:
    """Conflicts of the gear of the shots, judged at the SHOOT date `on` and never today."""
    out: list[day_plan.Conflict] = []
    for shot in shots:
        drones: list[ItemFacts] = []
        for item in shot.items:
            if item.status in UNAVAILABLE_STATUSES:
                out.append(
                    day_plan.Conflict(
                        f"gear_unavailable.{shot.code}.{item.id}",
                        "gear_unavailable",
                        "error",
                        (shot.code,),
                        {"name": item.name, "status": item.status},
                    )
                )
            elif item.category == "drone":
                drones.append(item)

        for drone in drones:
            out.extend(_drone_conflicts(shot.code, drone, documents, on))
        if drones and not shot.has_drone_permit:
            out.append(
                day_plan.Conflict(
                    f"drone_permit_unlinked.{shot.code}",
                    "drone_permit_unlinked",
                    "note",
                    (shot.code,),
                    {},
                )
            )
    return out


def _drone_conflicts(
    code: str, drone: ItemFacts, documents: Sequence[DocumentFacts], on: date
) -> list[day_plan.Conflict]:
    name = {"name": drone.name, "date": on.isoformat()}

    def conflict(
        kind: str, severity: Literal["error", "warn", "note"], extra: dict[str, str] | None = None
    ) -> day_plan.Conflict:
        return day_plan.Conflict(
            f"{kind}.{code}.{drone.id}",
            kind,
            severity,
            (code,),
            {**name, **(extra or {})},
        )

    out: list[day_plan.Conflict] = []
    if drone.drone_class is None or drone.weight_g is None:
        out.append(conflict("drone_unknown", "note"))
    profile = open_category(drone.weight_g, drone.drone_class, has_camera=drone.has_camera)
    if profile is None:
        return out
    reqs = profile.requirements

    if "operator_registration" in reqs:
        state = _in_force(documents, ("operator_registration",), drone.id, on)
        if state == "expired":
            out.append(conflict("drone_registration_expired", "error"))
        elif state == "missing":
            out.append(conflict("drone_registration_missing", "warn"))

    pilot_kinds = next((_PILOT_KINDS[r] for r in reqs if r in _PILOT_KINDS), None)
    if pilot_kinds is not None and _in_force(documents, pilot_kinds, drone.id, on) != "ok":
        out.append(conflict("drone_pilot_missing", "warn", {"profile": profile.summary_key}))

    needs_insurance = "insurance" in reqs or profile.outside_open
    if needs_insurance and _in_force(documents, ("insurance",), drone.id, on) != "ok":
        warn = profile.outside_open or profile.subcategories == ("A2",)
        severity: Literal["warn", "note"] = "warn" if warn else "note"
        out.append(conflict("drone_insurance_missing", severity, {"profile": profile.summary_key}))
    return out


# ── Chips ───────────────────────────────────────────────────────────────────


def _num(value: object) -> str:
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def _range(low: object, high: object) -> str:
    if low is None and high is None:
        return ""
    if low is None or high is None or low == high:
        return _num(low if low is not None else high)
    return f"{_num(low)}–{_num(high)}"


def summary(
    category: str, specs: dict, drone_class: str | None = None, weight_g: int | None = None
) -> str:
    """A short neutral string for chips; "" when nothing is known. Never invents a value."""
    if category == "lens":
        focal = _range(specs.get("focal_min_mm"), specs.get("focal_max_mm"))
        aperture = specs.get("aperture_max")
        parts = [f"{focal} mm" if focal else "", f"f/{_num(aperture)}" if aperture else ""]
        return " ".join(p for p in parts if p)
    if category == "drone":
        parts = [drone_class or "", f"{weight_g} g" if weight_g else ""]
        return " · ".join(p for p in parts if p)
    if category == "filter":
        kind = str(specs.get("filter_kind") or "").lower()
        if kind == "nd":
            stops = _range(specs.get("nd_stops_min"), specs.get("nd_stops_max"))
            if stops:
                return f"ND {stops}"
        elif kind == "cpl":
            pass
        else:
            return ""
        diameter = specs.get("diameter_mm")
        label = kind.upper()
        return f"{label} {_num(diameter)} mm" if diameter else label
    if category == "card":
        capacity = specs.get("capacity_gb")
        return f"{_num(capacity)} GB" if capacity else ""
    if category == "battery":
        capacity = specs.get("capacity_wh")
        return f"{_num(capacity)} Wh" if capacity else ""
    return ""


# ── Pasted lists ────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ImportLine:
    raw: str
    quantity: int
    category: str
    name: str
    brand: str | None
    model: str | None
    catalog_key: str | None
    serial_number: str | None
    matched: bool


def normalize(text: str) -> str:
    """Lowercase, accents stripped, every run of non-alphanumerics a single space."""
    text = text.replace("α", "a").replace("Α", "a")
    text = unicodedata.normalize("NFKD", text)
    text = "".join(c for c in text if not unicodedata.combining(c)).casefold()
    return re.sub(r"[^a-z0-9]+", " ", text).strip()


_BULLET = re.compile(r"^\s*(?:[-*•·–—]+\s+|[-*•·]+(?=\S))")
_QTY_LEAD = re.compile(r"^\s*(\d{1,3})\s*[x×]\s*(?=\S)", re.IGNORECASE)
_QTY_TRAIL = re.compile(r"\s+[x×]\s*(\d{1,3})\s*$", re.IGNORECASE)
_SERIAL = re.compile(
    r"(?<![\w])(?:n\.?\s*[º°o]\.?\s*(?:de\s+)?serie|s\s*/\s*n|sn|serie|serial(?:\s+number)?)"
    r"[\s:#.]*([A-Za-z0-9][A-Za-z0-9\-]*)",
    re.IGNORECASE,
)

#: Checked in this order: «tarjeta micro SD» is a card before it is a microphone.
_CATEGORY_KEYWORDS: Final = (
    ("battery", {"bateria", "baterias", "battery", "batteries", "pila", "pilas"}),
    ("card", {"tarjeta", "tarjetas", "card", "cards", "sd", "microsd", "cfexpress", "cfast"}),
    ("filter", {"nd", "cpl", "filtro", "filtros", "filter", "filters", "polarizador"}),
    ("tripod", {"tripode", "tripodes", "tripod", "monopie", "monopod"}),
    ("gimbal", {"gimbal", "estabilizador"}),
    ("microphone", {"micro", "microfono", "microfonos", "mic", "microphone", "lavalier"}),
    ("light", {"luz", "luces", "light", "led", "panel"}),
    ("recorder", {"grabadora", "recorder"}),
    ("lens", {"objetivo", "lente", "lens"}),
    ("drone", {"dron", "drone"}),
    ("camera", {"camara", "camera"}),
)
_BATTERY_WORDS: Final = _CATEGORY_KEYWORDS[0][1]


def _guess_category(normalized: str) -> str:
    tokens = set(normalized.split())
    for category, words in _CATEGORY_KEYWORDS:
        if tokens & words:
            return category
    return "accessory"


def _alias_table() -> list[tuple[str, gear_catalog.CatalogModel]]:
    table: list[tuple[str, gear_catalog.CatalogModel]] = []
    for model in gear_catalog.CATALOG:
        aliases = {normalize(a) for a in model.aliases}
        aliases.add(normalize(model.name))
        aliases.add(normalize(model.model))
        # A bare one-word model («Neo», «Flip», «F3») would match any sentence.
        aliases = {
            a
            for a in aliases
            if a and (len(a.split()) >= 2 or a in {normalize(x) for x in model.aliases})
        }
        table.extend((a, model) for a in aliases)
    table.sort(key=lambda pair: -len(pair[0]))
    return table


_ALIASES: Final = _alias_table()


def _match(normalized: str) -> gear_catalog.CatalogModel | None:
    padded = f" {normalized} "
    for alias, model in _ALIASES:
        if f" {alias} " in padded:
            return model
    return None


def parse_paste(text: str) -> list[ImportLine]:
    """One line per piece. Quantity, serial and catalogue model are recognised; the rest is kept
    as an accessory-like line with its own name and no specs (matched=False)."""
    out: list[ImportLine] = []
    for raw in text.splitlines():
        line = _BULLET.sub("", raw).strip()
        if not line:
            continue
        quantity = 1
        if m := _QTY_LEAD.match(line):
            quantity, line = int(m.group(1)), line[m.end() :]
        elif m := _QTY_TRAIL.search(line):
            quantity, line = int(m.group(1)), line[: m.start()]
        serial: str | None = None
        if m := _SERIAL.search(line):
            serial = m.group(1)
            line = f"{line[: m.start()]} {line[m.end() :]}"
        line = re.sub(r"\s+", " ", line).strip(" ,;:-")
        if not line or quantity < 1:
            continue

        normalized = normalize(line)
        model = _match(normalized)
        if (
            model is not None
            and model.category == "drone"
            and set(normalized.split()) & _BATTERY_WORDS
        ):
            # «batería Mini 4 Pro» is the drone's battery, not the drone.
            model = next(
                (
                    c
                    for c in gear_catalog.CATALOG
                    if c.category == "battery" and c.specs.get("compatible_with") == model.key
                ),
                None,
            )
        if model is not None:
            out.append(
                ImportLine(
                    raw.strip(),
                    quantity,
                    model.category,
                    model.name,
                    model.brand,
                    model.model,
                    model.key,
                    serial,
                    True,
                )
            )
        else:
            out.append(
                ImportLine(
                    raw.strip(),
                    quantity,
                    _guess_category(normalized),
                    line,
                    None,
                    None,
                    None,
                    serial,
                    False,
                )
            )
    return out
