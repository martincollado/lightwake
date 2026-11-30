# SPDX-License-Identifier: AGPL-3.0-or-later
"""The client dossier (spec §9.4): one self-contained, printable HTML that the worker turns into PDF.

Pure: from the allow-listed dossier document (`services/dossier.collect`) plus the image bytes to
this module's template data. Nothing here touches the network, the database or a PDF library, so it
is testable without Pango (the renderer lives in the worker, see ADR in the README).

What it never carries (spec: «sin notas internas ni costes»): the project note, why-notes, reality
notes, frame prompts, shoot progress, permit contacts, location notes and access, person contacts,
generation costs. The theme is the guide's (`guide.NEUTRAL_THEME` + the project's `guide_theme`) but
filtered: `guide_theme` is user JSON, and a `url(...)` in it would make the renderer fetch something.
"""

import base64
from datetime import date
from importlib import resources
import re
from typing import Any

from jinja2 import Environment, select_autoescape

from lightwake_domain import sun
from lightwake_domain.examples import without_examples
from lightwake_domain.guide import NEUTRAL_THEME
from lightwake_domain.messages import CATALOGUE, locale_of

MAX_SUN_DAYS = 7
_COLOUR = re.compile(r"^#[0-9a-fA-F]{3,8}$")
# A font stack: words, spaces, commas, quotes and hyphens. No parentheses, semicolons or braces.
_FONTS = re.compile(r"^[A-Za-z0-9 ,\"'\-]{1,200}$")
_FONT_FALLBACK = ', "DejaVu Sans", sans-serif'
_SERIF_FALLBACK = ', "DejaVu Serif", serif'
_COLOUR_KEYS = ("bg", "paper", "ink", "muted", "line", "accent", "night", "real", "done")
SOURCE_URL_MAX = 200


def safe_theme(custom: dict[str, Any] | None) -> dict[str, str]:
    """The guide's neutral theme with the project's overrides that are safe to put in a stylesheet:
    hex colours and plain font names only."""
    theme = {k: NEUTRAL_THEME[k] for k in (*_COLOUR_KEYS, "serif", "sans")}
    for key, value in (custom or {}).items():
        if not isinstance(value, str):
            continue
        valid = _COLOUR if key in _COLOUR_KEYS else _FONTS if key in ("serif", "sans") else None
        if valid is not None and valid.match(value):
            theme[key] = value
    theme["serif"] += _SERIF_FALLBACK
    theme["sans"] += _FONT_FALLBACK
    return theme


def _data_uri(data: bytes, mime: str) -> str:
    return f"data:{mime};base64,{base64.b64encode(data).decode()}"


def _fmt_date(d: date, locale: str) -> str:
    return d.strftime("%d/%m/%Y") if locale == "es" else d.strftime("%d %b %Y")


def _fmt_duration(seconds: float | int | None) -> str | None:
    if seconds is None:
        return None
    s = round(float(seconds))
    return f"{s // 60}:{s % 60:02d}"


def _photo_rows(s: dict[str, Any], t: dict[str, str]) -> list[list[str]]:
    """The photo-only fields of a shot (ADR-007) as [label, value] rows; empty ones are left out."""
    delivery = " · ".join(
        x
        for x in (t.get(f"delivery_target.{s.get('delivery_target')}", ""), s.get("delivery") or "")
        if x
    )
    rows = [
        (t["guide.orientation"], t.get(f"orientation.{s.get('orientation')}", "")),
        (t["guide.takes"], str(s["takes_target"]) if s.get("takes_target") else ""),
        (t["guide.delivery"], delivery),
    ]
    return [[k, v] for k, v in rows if v]


def _sun_rows(
    loc: dict[str, Any], dates: list[date], thresholds: sun.Thresholds | None
) -> list[dict[str, Any]]:
    if loc.get("lat") is None or loc.get("lon") is None:
        return []
    rows = []
    for d in dates[:MAX_SUN_DAYS]:
        day = sun.solar_day(d, float(loc["lat"]), float(loc["lon"]), loc["timezone"], thresholds)
        golden = [w for w in day.windows if w.kind == "golden"]
        rows.append(
            {
                "date": d,
                "sunrise": day.sunrise.strftime("%H:%M") if day.sunrise else None,
                "sunset": day.sunset.strftime("%H:%M") if day.sunset else None,
                "golden": [
                    f"{w.start.strftime('%H:%M')}–{w.end.strftime('%H:%M')}" for w in golden
                ],
            }
        )
    return rows


def build_dossier_data(
    doc: dict[str, Any],
    *,
    frames: dict[str, tuple[bytes, str]] | None = None,
    reference_images: dict[str, tuple[bytes, str]] | None = None,
    cover_image: tuple[bytes, str] | None = None,
    today: date,
    thresholds: sun.Thresholds | None = None,
) -> dict[str, Any]:
    """`doc` is `services.dossier.collect`'s output. Only the keys below are read from it, so a
    field added to the export later does not reach the dossier unless it is added here too."""
    frames = frames or {}
    reference_images = reference_images or {}
    doc = without_examples(doc)  # template examples never go in a dossier (ADR-043)
    project = doc["project"]
    locale = locale_of(project.get("language"))
    t = CATALOGUE[locale]
    dates: list[date] = doc["dates"]

    photo = project["kind"] == "photo"
    shots_by_part: dict[int, list[dict[str, Any]]] = {}
    shots_by_place: dict[str, list[str]] = {}
    for s in doc["shots"]:
        part_order = int(s["code"].split(".")[0])
        img = _data_uri(*frames[s["code"]]) if s["code"] in frames else None
        shots_by_part.setdefault(part_order, []).append(
            {
                "code": s["code"],
                "start": _fmt_duration(s["start_s"]),
                "end": _fmt_duration(s["end_s"]),
                "what": s["what"],
                "site": s["site"],
                "camera": s["camera"],
                "height": s["height"],
                "light": s["light"],
                "sound": "" if photo else s["sound"],
                "photo": _photo_rows(s, t) if photo else [],
                "when": s["when"],
                "reality": s["reality"]["status"],
                "reality_label": t.get(f"reality.{s['reality']['status']}", ""),
                "permits": ", ".join(s["permits"]),
                "spoken": s["text"] if s["spoken"] and s["text"] else None,
                "img": img,
            }
        )
        for name in s["locations"]:
            shots_by_place.setdefault(name, []).append(s["code"])

    places = []
    for loc in doc["locations"]:
        has_coords = loc.get("lat") is not None and loc.get("lon") is not None
        places.append(
            {
                "name": loc["name"],
                "coords": f"{float(loc['lat']):.5f}, {float(loc['lon']):.5f}"
                if has_coords
                else None,
                "sun": _sun_rows(loc, dates, thresholds),
                "shots": shots_by_place.get(loc["name"], []),
            }
        )

    references = []
    for r in doc["references"]:
        image = reference_images.get(r["asset"]) if r.get("asset") else None
        references.append(
            {
                "title": r["title"],
                "source": (r["source"] or "")[:SOURCE_URL_MAX] or None,
                "img": _data_uri(*image) if image else None,
            }
        )

    start, end = doc.get("shoot_from"), doc.get("shoot_to")
    shoot = None
    if start and end:
        shoot = t["dossier.shoot_dates_range"].format(
            start=_fmt_date(start, locale), end=_fmt_date(end, locale)
        )
    elif (only := start or end) is not None:
        shoot = _fmt_date(only, locale)

    return {
        "locale": locale,
        "t": t,
        "theme": safe_theme(project.get("guide_theme")),
        "private": project["privacy"] == "private",
        "cover_img": _data_uri(*cover_image) if cover_image else None,
        "project": {
            "title": project["title"],
            "subtitle": project.get("subtitle"),
            "kind": t["dossier.kind_photo" if project["kind"] == "photo" else "dossier.kind_video"],
            "duration": _fmt_duration(project.get("target_duration_s")),
            "angle": project.get("angle"),
            "contrasts": [c for c in (project.get("contrasts") or []) if isinstance(c, str)],
            "shoot": shoot,
        },
        "prepared": t["dossier.prepared"].format(date=_fmt_date(today, locale)),
        "counts": {
            "shots": len(doc["shots"]),
            "parts": len(doc["parts"]),
            "places": len(places),
        },
        "parts": [
            {
                "order": p["order"],
                "name": p["name"],
                "subtitle": p.get("subtitle"),
                "shots": shots_by_part.get(p["order"], []),
            }
            for p in doc["parts"]
        ],
        "places": places,
        "has_dates": bool(dates),
        "permits": [
            {
                "entity": p["entity"],
                "scope": p["scope"],
                "kind": t.get(f"dossier.permit_kind.{p['kind']}", p["kind"]),
                "status": t.get(f"dossier.permit_status.{p['status']}", p["status"]),
            }
            for p in doc["permits"]
        ],
        "people": [
            {"name": p["name"], "role": t.get(f"dossier.person_role.{p['role']}", p["role"])}
            for p in doc["people"]
        ],
        "references": references,
    }


def render_dossier(data: dict[str, Any]) -> str:
    template = (
        resources.files("lightwake_domain").joinpath("templates/dossier.html").read_text("utf-8")
    )
    env = Environment(autoescape=select_autoescape(["html"]))
    return env.from_string(template).render(
        data=data, theme=data["theme"], t=data["t"], locale=data["locale"]
    )
