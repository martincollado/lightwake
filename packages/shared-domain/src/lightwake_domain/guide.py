# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shooting guide: one self-contained HTML file for the phone (spec §6.4, §9.1, ADR-012).

Everything travels inside: data as JSON, frames as base64, system fonts only (nothing is loaded
from the network, because there is no coverage on a cliff). Progress lives in localStorage and
can be exported back to the app as JSON.
"""

import base64
from datetime import date
from decimal import Decimal
from importlib import resources
import json
import re
from typing import Any

from jinja2 import Environment, select_autoescape

from lightwake_domain import gear, sun
from lightwake_domain.audio import subtract_spans
from lightwake_domain.errors import ValidationError
from lightwake_domain.examples import without_examples
from lightwake_domain.guide_tides import Snapshot as TideSnapshot
from lightwake_domain.guide_tides import tide_rows
from lightwake_domain.guide_weather import Snapshot, weather_rows
from lightwake_domain.messages import CATALOGUE, locale_of
from lightwake_domain.messages_gear import GEAR_MESSAGES
from lightwake_domain.tides import ATTRIBUTION as TIDE_ATTRIBUTION

NEUTRAL_THEME = {
    "bg": "#F4F4F4",
    "paper": "#FFFFFF",
    "ink": "#111111",
    "muted": "#5B6166",
    "line": "#E2E2E2",
    "accent": "#0E6B75",
    "night": "#13232A",
    "voice": "#3B7D91",
    "music": "#6D73B5",
    "real": "#B07A12",
    "done": "#2C7556",
    "serif": 'Georgia, "Iowan Old Style", serif',
    "sans": 'system-ui, -apple-system, "Segoe UI", sans-serif',
}

# Presets the export screen offers (E16). Generic on purpose: no place names, no personal palettes.
# A client sends only the id; the colours come from here, never from the request. Fonts stay the
# system ones. `scheme` tells the template whether the paper is dark (it adjusts the few fixed
# colours that assume a light one).
DEFAULT_THEME_ID = "neutral"
PROJECT_THEME_ID = "project"
GUIDE_THEMES: dict[str, dict[str, Any]] = {
    "neutral": {
        "label": {"es": "Neutro", "en": "Neutral"},
        "scheme": "light",
        "colors": {},
    },
    "night": {
        "label": {"es": "Noche", "en": "Night"},
        "scheme": "dark",
        "colors": {
            "bg": "#0C1114",
            "paper": "#151D22",
            "ink": "#EDF1F2",
            "muted": "#9AA6AB",
            "line": "#27333A",
            "accent": "#4FB6BF",
            "night": "#0A1418",
            "voice": "#5FA4BA",
            "music": "#8C93D6",
            "real": "#D9A53A",
            "done": "#56D980",
        },
    },
    "dawn": {
        "label": {"es": "Amanecer", "en": "Dawn"},
        "scheme": "light",
        "colors": {
            "bg": "#F6F1E8",
            "paper": "#FFFBF3",
            "ink": "#1A1612",
            "muted": "#6B6258",
            "line": "#E6DCCB",
            "accent": "#B4561E",
            "night": "#2A2118",
            "voice": "#3C7F8F",
            "music": "#7B6FB0",
            "real": "#A56A0B",
            "done": "#2E7A52",
        },
    },
}


def theme_ids() -> list[str]:
    return list(GUIDE_THEMES)


def resolve_theme(theme_id: str | None, project_theme: dict[str, Any] | None) -> dict[str, Any]:
    """The palette for a guide. No id (or `project`): the neutral one with the project's own
    overrides, as before. A preset id: that preset over the neutral one, ignoring the project's
    overrides (the person chose it on purpose). An unknown id is a validation error."""
    if theme_id in (None, PROJECT_THEME_ID):
        return {**NEUTRAL_THEME, "scheme": "light", **(project_theme or {})}
    preset = GUIDE_THEMES.get(theme_id)
    if preset is None:
        raise ValidationError("unknown guide theme", theme=theme_id, allowed=theme_ids())
    return {**NEUTRAL_THEME, **preset["colors"], "scheme": preset["scheme"]}


def _fmt(seconds: float) -> str:
    return f"{int(seconds // 60)}:{round(seconds % 60):02d}"


def _before_leaving(
    manual: list[str], shots: list[dict[str, Any]], locale: str
) -> tuple[list[str], list[str]]:
    """The «before leaving» texts and a stable key per line: the lines written by hand first, then
    the ones generated from the gear of the shots still pending (ADR-031). The guide keeps ticks
    by key, so a changed list never moves a tick onto another line."""
    texts, keys, seen = list(manual), [], set()
    for text in manual:
        key = f"m:{text}"
        while key in seen:  # the same sentence twice still gets two keys
            key += "+"
        seen.add(key)
        keys.append(key)
    by_id = {
        g["id"]: g for s in shots if s.get("shoot_status") == "pending" for g in s.get("gear") or []
    }
    facts = [
        gear.ItemFacts(
            id=g["id"],
            category=g["category"],
            name=g["name"],
            status=g["status"],
            drone_class=g.get("drone_class"),
            weight_g=g.get("weight_g"),
            charge_cycles=g.get("charge_cycles"),
            cycle_limit=g.get("cycle_limit"),
            specs=dict(g.get("specs") or {}),
        )
        for g in by_id.values()
    ]
    messages = GEAR_MESSAGES[locale]
    for line in gear.checklist(facts):
        texts.append(messages[f"gear.check.{line.text_key}"].format_map(_Safe(line.params)))
        keys.append(f"g:{line.key}")
    return texts, keys


def _music_lane(doc: dict[str, Any]) -> tuple[list[list[Any]], list[dict[str, Any]]]:
    """The audible music of the active piece: its segments minus the NO_MUSIC spans (spec §9.1),
    as `[start_s, end_s, title]`, plus the pieces that actually sound, for the credits."""
    cuts = [
        (Decimal(str(m["start_s"])), Decimal(str(m["end_s"])))
        for m in doc.get("mix_spans", [])
        if m["kind"] == "no_music"
    ]
    lane: list[list[Any]] = []
    sounding: list[dict[str, Any]] = []
    for piece in doc.get("music") or []:
        before = len(lane)
        for seg in piece["segments"]:
            base = (Decimal(str(seg["start_s"])), Decimal(str(seg["end_s"])))
            lane += [[float(a), float(b), piece["title"]] for a, b in subtract_spans(base, cuts)]
        if len(lane) > before:
            sounding.append(piece)
    lane.sort(key=lambda m: (m[0], m[1]))
    return lane, sounding


def _credits(doc: dict[str, Any], music: list[dict[str, Any]], locale: str) -> dict[str, list[str]]:
    """Footer credits (spec §6.4): the texts and their licence from the SOURCE documents, and the
    music that sounds with its licence. Only what is recorded: an unknown field is left out, and
    links and file paths never travel (the guide shows no URL and loads none)."""
    messages = CATALOGUE[locale]

    def pick(source: dict[str, Any], *keys: str) -> str:
        for k in keys:
            v = source.get(k)
            if isinstance(v, str) and v.strip():
                return v.strip()
        return ""

    texts: list[str] = []
    for d in doc.get("documents", []):
        if d["kind"] != "source":
            continue
        src = d.get("source") or {}
        by = pick(src, "author", "autor")
        work = pick(src, "work", "obra")
        edition = pick(src, "edition", "edicion", "edición")
        licence = pick(src, "license", "licence", "licencia")
        line = d["title"]
        line += f" · {by}" if by else ""
        line += f" · {work}" if work and work != d["title"] else ""
        line += f" ({edition})" if edition else ""
        line += " · " + messages["guide.credit_licence"].format(licence=licence) if licence else ""
        texts.append(line)
    pieces = [
        p["title"]
        + (
            " · " + messages["guide.credit_licence"].format(licence=p["license"])
            if p.get("license")
            else ""
        )
        for p in music
    ]
    return {"texts": texts, "music": pieces}


class _Safe(dict[str, str]):
    def __missing__(self, key: str) -> str:
        return "{" + key + "}"


def _short_date(value: str, locale: str) -> str:
    """`2026-12-12` as «12 dic» / «12 Dec»: the month names travel in the catalogue."""
    _y, m, d = value.split("-")
    months = CATALOGUE[locale]["guide.months"].split(",")
    return f"{int(d)} {months[int(m) - 1]}"


def _brief_card(brief: dict[str, Any] | None, locale: str) -> dict[str, Any] | None:
    """The read-only brief card at the top of the guide: a title, a one-line summary and the
    blocks that have something. Only what was written: no empty field travels."""
    if not brief or not brief.get("written"):
        return None
    t = CATALOGUE[locale]
    title = (
        t["guide.brief"]
        + " · "
        + (brief["client"] or (t["guide.brief_self"] if brief["self_initiated"] else ""))
    )
    title = title.rstrip(" ·")
    bits: list[str] = []
    if brief["due_date"]:
        bits.append(t["guide.brief_due"].format(date=_short_date(brief["due_date"], locale)))
    n = len(brief["deliverables"])
    if n:
        bits.append(
            t["guide.brief_deliverables_one" if n == 1 else "guide.brief_deliverables"].format(n=n)
        )
    if brief["tone"]:
        bits.append(
            t["guide.brief_tone"].format(tone=re.split(r"[,.;]", brief["tone"])[0].strip().lower())
        )
    c = brief["constraints"]
    limits = [
        t["guide.brief_max_duration"].format(s=c["max_duration_s"]) if c["max_duration_s"] else "",
        ", ".join(c["formats"]),
        "; ".join(c["mandatory"]),
    ]
    deliverables = []
    for d in brief["deliverables"]:
        orient = t.get(f"orientation.{d['orientation']}", "") if d["orientation"] else ""
        deliverables.append(
            " · ".join(
                x
                for x in (
                    d["name"],
                    d["format"],
                    f"{d['duration_s']} s" if d["duration_s"] else "",
                    orient,
                )
                if x
            )
        )
    blocks: list[dict[str, Any]] = []

    def add(label_key: str, text: str = "", items: list[str] | None = None) -> None:
        if text or items:
            blocks.append({"label": t[label_key], "text": text, "items": items or []})

    add("guide.brief_objective", brief["objective"])
    add("guide.brief_key_points", items=brief["key_points"])
    add("guide.brief_audience", brief["audience"])
    add("guide.brief_tone_label", brief["tone"])
    add("guide.brief_constraints", " · ".join(x for x in limits if x))
    add("guide.brief_deliverables_label", items=deliverables)
    return {"title": title, "line": " · ".join(bits), "blocks": blocks}


def guide_duration(doc: dict[str, Any]) -> float:
    """Length of the guide's clock; the reference mix is rendered to exactly this."""
    project = doc["project"]
    return (
        project.get("content_end_s")
        or project.get("target_duration_s")
        or (max((s["end_s"] or 0) for s in doc["shots"]) if doc["shots"] else 0)
    )


def build_guide_data(
    doc: dict[str, Any],
    *,
    brief: dict[str, Any] | None = None,
    frames: dict[str, tuple[bytes, str]] | None = None,
    sun_dates: list[date] | None = None,
    checklists: dict[str, list[str]] | None = None,
    checklist_done: dict[str, list[str]] | None = None,
    guide_id: str = "",
    shots: list[str] | None = None,
    thresholds: sun.Thresholds | None = None,
    forecast: Snapshot | None = None,
    tides: TideSnapshot | None = None,
    audio: tuple[bytes, str] | None = None,
    theme: str | None = None,
) -> dict[str, Any]:
    """Pure: from the project export (+ frame bytes) to what the template renders.

    `checklist_done` has the ticked texts of each list; `guide_id` is new for every generated
    guide (the caller makes it), so the ticks made on the phone are not overwritten on reload.

    `shots` (visible codes) narrows the guide to those shots: parts without a selected shot,
    their voice, and their sounds drop out; project-wide lists (permits, markers) stay.
    """
    frames = frames or {}
    doc = without_examples(doc)  # template examples never go on a shoot (ADR-043)
    project = doc["project"]
    photo = project.get("kind") == "photo"
    if shots:
        wanted = set(shots)
        kept = [s for s in doc["shots"] if s["code"] in wanted]
        part_codes = {s["code"].split(".")[0] for s in kept}
        doc = {
            **doc,
            "shots": kept,
            "parts": [p for p in doc["parts"] if str(p["order"]) in part_codes],
        }
    locale = locale_of(project.get("language"))
    loc_by_name = {loc["name"]: loc for loc in doc["locations"]}
    block_by_code = {b["code"]: b for b in doc["voice_blocks"]}

    def label(group: str, value: str | None) -> str:
        return CATALOGUE[locale][f"{group}.{value}"] if value else ""

    def pairs(*items: tuple[str, str]) -> list[list[str]]:
        return [[CATALOGUE[locale][k], v] for k, v in items if v]

    cards: list[dict[str, Any]] = []
    for s in doc["shots"]:
        img = None
        if s["code"] in frames:
            data, mime = frames[s["code"]]
            img = f"data:{mime};base64,{base64.b64encode(data).decode()}"
        loc = loc_by_name.get(s["locations"][0]) if s["locations"] else None
        suns = []
        if loc and loc.get("lat") is not None and loc.get("lon") is not None:
            for d in sun_dates or []:
                day = sun.solar_day(
                    d, float(loc["lat"]), float(loc["lon"]), loc["timezone"], thresholds
                )
                golden = [w for w in day.windows if w.kind == "golden"]
                suns.append(
                    {
                        "date": d.isoformat(),
                        "sunrise": day.sunrise.strftime("%H:%M") if day.sunrise else None,
                        "sunset": day.sunset.strftime("%H:%M") if day.sunset else None,
                        "golden": [
                            f"{w.start.strftime('%H:%M')}–{w.end.strftime('%H:%M')}" for w in golden
                        ],
                    }
                )
        cards.append(
            {
                "code": s["code"],
                "part": s["code"].split(".")[0],
                # photo: no screen time and no voice (video-only, ADR-007)
                "t": [None, None] if photo else [s["start_s"], s["end_s"]],
                "group": s["group"] or "",
                "what": s["what"],
                "text": s["text"],
                "spoken": False if photo else s["spoken"],
                "voice": None if photo else s["voice_block"],
                "site": s["site"],
                "map": (loc or {}).get("map_query") or (loc or {}).get("name") or s["site"],
                "coords": [loc["lat"], loc["lon"]] if loc and loc.get("lat") is not None else None,
                "camera": s["camera"],
                "height": s["height"],
                "light": s["light"],
                "sound": "" if photo else s["sound"],
                "orientation": s.get("orientation") if photo else None,
                "framing": pairs(
                    (
                        "guide.framing",
                        ", ".join(
                            x
                            for x in (
                                label("shot_size", s.get("shot_size")),
                                label("movement", s.get("movement")),
                                label("rig", s.get("rig")),
                            )
                            if x
                        ),
                    )
                ),
                "extra": pairs(
                    ("guide.orientation", label("orientation", s.get("orientation"))),
                    ("guide.takes", str(s["takes_target"]) if s.get("takes_target") else ""),
                    (
                        "guide.delivery",
                        " · ".join(
                            x
                            for x in (
                                label("delivery_target", s.get("delivery_target")),
                                s.get("delivery"),
                            )
                            if x
                        ),
                    ),
                )
                if photo
                else [],
                "essential": bool(s.get("essential")),
                # what the app already knows: shot shots start ticked, discarded ones are not asked
                "status": s.get("shoot_status") or "pending",
                "when": s["when"],
                "permit": ", ".join(s["permits"]),
                "reality": s["reality"],
                "why": s["why"],
                "img": img,
                "sun": suns,
                # names and the neutral summary only: no serial, no registration, no photo
                "gear": [
                    {"name": g["name"], "summary": g.get("summary") or ""}
                    for g in s.get("gear") or []
                ],
            }
        )

    voice = []
    for s in [] if photo else doc["shots"]:
        if s["voice_block"] and s["start_s"] is not None:
            voice.append([s["start_s"], s["end_s"], block_by_code[s["voice_block"]]["text"]])
    spans = [] if photo else doc.get("mix_spans", [])
    total = 0 if photo else guide_duration(doc)
    voice_s = sum(b - a for a, b, _ in voice)
    music_lane, sounding = ([], []) if photo else _music_lane(doc)
    lists = checklists or {}
    sounds = (
        [] if photo else [s["sound"] for s in doc["shots"] if s["sound"]] + lists.get("sounds", [])
    )
    permits = [
        f"{p['entity']}: {p['scope']}" if p["scope"] else p["entity"] for p in doc["permits"]
    ]

    before, before_keys = _before_leaving(lists.get("before_leaving", []), doc["shots"], locale)
    ticked = checklist_done or {}
    # hand-written lines come first in `before`, so their keys line up with their texts
    before_done = [
        key
        for key, text in zip(before_keys, lists.get("before_leaving", []), strict=False)
        if text in ticked.get("before_leaving", [])
    ]
    sounds = list(dict.fromkeys(sounds))

    return {
        "locale": locale,
        "is_photo": photo,
        "fps": float(project.get("fps") or 25),
        "audio": f"data:{audio[1]};base64,{base64.b64encode(audio[0]).decode()}" if audio else None,
        "t": CATALOGUE[locale],
        "project": {
            "title": project["title"],
            "subtitle": project.get("subtitle"),
            # identity travels in the progress export: «1.1» exists in every project
            "id": project.get("id"),
            "slug": project.get("slug"),
        },
        "theme": resolve_theme(theme, project.get("guide_theme")),
        "parts": doc["parts"],
        "shots": cards,
        "duration": total,
        "voice": voice,
        "music": music_lane,
        "credits": _credits(doc, sounding, locale),
        "real": [[m["start_s"], m["end_s"]] for m in spans if m["kind"] != "no_music"],
        "moments": [
            {"when": _fmt(m["time_s"]), "name": m["name"], "text": m.get("long_text") or ""}
            for m in ([] if photo else doc.get("markers", []))
            if m.get("highlighted")
        ],
        "voice_share": {"voice": _fmt(voice_s), "total": _fmt(float(total or 0))},
        "sounds": sounds,
        "sounds_done": [s for s in sounds if s in ticked.get("sounds", [])],
        "permits": permits + lists.get("permits", []),
        "before": before,
        "before_keys": before_keys,
        "before_done": before_done,
        # the phone merges the server's ticks once per guide id
        "guide_id": guide_id,
        "brief": _brief_card(brief, locale),
        "storage_key": f"lightwake-{project.get('slug', 'guide')}-",
        "weather": weather_rows(forecast, doc, sun_dates or [], locale)
        if forecast is not None
        else [],
        "weather_attribution": weather_credit(forecast),
        # same row shape as `weather`; empty without a tide snapshot (the guide then says nothing)
        "tides": tide_rows(tides, doc, sun_dates or [], locale) if tides is not None else [],
        "tides_attribution": TIDE_ATTRIBUTION,
    }


def weather_credit(forecast: dict[str, dict[str, dict[str, Any]]] | None) -> str:
    """The credit of every provider whose forecast the guide shows (each stored day carries its
    own), so the data is never credited to anyone else. Empty when no forecast is shown."""
    found = {
        entry["attribution"]
        for days in (forecast or {}).values()
        for entry in days.values()
        if entry.get("attribution")
    }
    return " · ".join(sorted(found))


def render_guide(data: dict[str, Any]) -> str:
    template = (
        resources.files("lightwake_domain").joinpath("templates/guide.html").read_text("utf-8")
    )
    env = Environment(autoescape=select_autoescape(["html"]))
    # the reference mix travels once, in the <audio> element, not again inside the JSON
    payload = json.dumps(
        {k: v for k, v in data.items() if k != "audio"}, ensure_ascii=False
    ).replace("</", "<\\/")
    return env.from_string(template).render(
        data=data, payload=payload, theme=data["theme"], t=data["t"], locale=data["locale"]
    )
