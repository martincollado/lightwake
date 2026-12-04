# SPDX-License-Identifier: AGPL-3.0-or-later
"""The brief another product sends through a space key (Aerset, F5b), read as untrusted input.

Same allow-list, bounds and cuts as `apps/web/src/lib/aersetBrief.ts` (the link flow, F5a): only
the fields below are read, each one typed and clipped, and anything else the sender adds never
reaches a project. A field that is not what it should be is dropped, not an error; only a title
(and, if given, a sane `external_ref`) is required. Nothing here is verified by Lightwake: the
place becomes a site «por comprobar» and the advice a note that says whose it is and from when.
"""

from dataclasses import dataclass, field
from datetime import date
import math
import re

MAX_TEXT = 200
MAX_ITEMS = 12
MAX_TITLE = 300
MAX_REF = 120

_REF = re.compile(r"^[A-Za-z0-9._:-]{1,120}$")
_HHMM = re.compile(r"^([01]\d|2[0-3]):[0-5]\d$")
_ISO = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _text(value: object, limit: int = MAX_TEXT) -> str | None:
    if not isinstance(value, str):
        return None
    out = " ".join(value.split())[:limit].strip()
    return out or None


def _date(value: object) -> date | None:
    if not isinstance(value, str) or not _ISO.match(value):
        return None
    try:
        return date.fromisoformat(value)
    except ValueError:
        return None


def _num(value: object, lo: float, hi: float) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value) if math.isfinite(value) and lo <= value <= hi else None


def _items(value: object) -> list[object]:
    return value[:MAX_ITEMS] if isinstance(value, list) else []


def _hhmm(value: object) -> str | None:
    return value if isinstance(value, str) and _HHMM.match(value) else None


@dataclass(frozen=True)
class Restriction:
    title: str
    authority: str | None
    status: str | None
    deadline: date | None


@dataclass(frozen=True)
class Brief:
    title: str
    external_ref: str | None
    locale: str
    place_name: str | None
    lat: float | None
    lon: float | None
    date: date | None
    is_night: bool
    window: tuple[str, str] | None
    max_height_m: float | None
    drones: list[str] = field(default_factory=list)
    restrictions: list[Restriction] = field(default_factory=list)
    checked_at: str | None = None
    disclaimer: str = ""

    @property
    def has_place(self) -> bool:
        return self.place_name is not None or self.lat is not None


def parse(raw: object) -> Brief | None:
    """The allow-list out of whatever came over the wire. None: it is not a brief."""
    if not isinstance(raw, dict) or raw.get("source") != "aerset":
        return None
    title = _text(raw.get("title"), MAX_TITLE)
    if not title:
        return None
    ref = raw.get("external_ref")
    if ref is not None and not (isinstance(ref, str) and _REF.match(ref)):
        return None

    name = lat = lon = None
    place = raw.get("place")
    if isinstance(place, dict):
        la, lo = _num(place.get("lat"), -90, 90), _num(place.get("lon"), -180, 180)
        if la is not None and lo is not None:
            lat, lon = la, lo
        name = _text(place.get("name"))

    window = None
    w = raw.get("window")
    if isinstance(w, dict) and (start := _hhmm(w.get("start"))) and (end := _hhmm(w.get("end"))):
        window = (start, end)

    drones: list[str] = []
    for d in _items(raw.get("drones")):
        o = d if isinstance(d, dict) else {}
        label = " ".join(x for x in (_text(o.get("brand"), 60), _text(o.get("model"), 80)) if x)
        if label:
            drones.append(label)

    restrictions: list[Restriction] = []
    for r in _items(raw.get("restrictions")):
        o = r if isinstance(r, dict) else {}
        if t := _text(o.get("title")):
            restrictions.append(
                Restriction(
                    t,
                    _text(o.get("authority"), 100),
                    _text(o.get("status"), 40),
                    _date(o.get("deadline")),
                )
            )

    return Brief(
        title=title,
        external_ref=ref,
        locale="en" if raw.get("locale") == "en" else "es",
        place_name=name,
        lat=lat,
        lon=lon,
        date=_date(raw.get("date")),
        is_night=raw.get("is_night") is True,
        window=window,
        max_height_m=_num(raw.get("max_height_m"), 0, 10000),
        drones=drones,
        restrictions=restrictions,
        checked_at=_text(raw.get("checked_at"), 40),
        disclaimer=_text(raw.get("disclaimer"), 600) or "",
    )


LABELS: dict[str, dict[str, str]] = {
    "es": {
        "source": "Según Aerset",
        "night": "Vuelo nocturno",
        "place": "Por comprobar: lugar y coordenadas según Aerset. Confírmalos en el sitio.",
    },
    "en": {
        "source": "According to Aerset",
        "night": "Night flight",
        "place": "To check: place and coordinates come from Aerset. Confirm them on site.",
    },
}


def _meters(value: float) -> str:
    return str(int(value)) if value == int(value) else str(value)


def note(brief: Brief) -> str:
    """The text of the new project's note: the sender's advice with its date, never a permit."""
    lab = LABELS[brief.locale]
    stamp = f" ({brief.checked_at[:10]})" if brief.checked_at else ""
    lines = [f"{lab['source']}{stamp}"]
    if brief.window:
        lines.append(f"{brief.window[0]}–{brief.window[1]}")
    if brief.is_night:
        lines.append(lab["night"])
    if brief.max_height_m is not None:
        lines.append(f"{_meters(brief.max_height_m)} m")
    if brief.drones:
        lines.append(", ".join(brief.drones))
    for r in brief.restrictions:
        parts = [r.title]
        if r.authority:
            parts.append(r.authority)
        if r.status:
            parts.append(r.status)
        if r.deadline:
            parts.append(r.deadline.isoformat())
        lines.append("- " + " · ".join(parts))
    if brief.disclaimer:
        lines.append(brief.disclaimer)
    return "\n".join(lines)


def place_note(brief: Brief) -> str:
    return f"{LABELS[brief.locale]['place']}\n\n{note(brief)}"
