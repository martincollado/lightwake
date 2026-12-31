# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deterministic findings per specialist (ADR-025 §3). No model, no network, no AI key.

Every finding names its source; a `Finding` without one cannot be built. Where an input is
missing (no coordinates, no dates, no camera heading) the result says what is missing, never a
guess. Functions are pure over a project export (`exchange.export_project`) plus a few extras the
export does not carry (shoot dates, month spend).
"""

from collections.abc import Iterable, Sequence
from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from typing import Any, Final, Literal

from lightwake_domain import criteria, frame_styles, sun
from lightwake_domain.assistant import messages
from lightwake_domain.assistant.profiles import SpecialistId, get_specialist

Severity = Literal["warning", "note"]
SEVERITIES: Final = ("warning", "note")
MAX_SUN_DATES: Final = 3
DURATION_TOLERANCE: Final = 0.05
VOICE_OVERLAP_MIN_S: Final = 0.05


@dataclass(frozen=True)
class Finding:
    id: str
    severity: Severity
    title_key: str
    params: dict[str, Any]
    figure: float | int | None
    unit: str | None
    source: str
    entity: dict[str, Any]

    def __post_init__(self) -> None:
        if not self.source or not self.source.strip():
            raise ValueError("a finding without a source cannot exist")
        if self.severity not in SEVERITIES:
            raise ValueError(f"bad severity {self.severity!r}")
        if "kind" not in self.entity:
            raise ValueError("a finding anchors on an entity with a kind")

    def display_params(self, locale: str) -> dict[str, Any]:
        """`params` hold keys and ISO dates, never prose; they are formatted for the locale here."""
        shown = dict(self.params)
        if isinstance(shown.get("date"), str):
            shown["date"] = messages.fmt_date(date.fromisoformat(shown["date"]), locale)
        if isinstance(shown.get("missing"), str):
            shown["missing"] = ", ".join(
                messages.text(f"missing.{k}", locale) for k in shown["missing"].split(",") if k
            )
        return shown

    def as_dict(self, locale: str = "es") -> dict[str, Any]:
        return {
            "id": self.id,
            "severity": self.severity,
            "title_key": self.title_key,
            "title": messages.text(self.title_key, locale, **self.display_params(locale)),
            "params": self.params,
            "figure": self.figure,
            "unit": self.unit,
            "source": self.source,
            "source_label": messages.text(f"source.{self.source}", locale),
            "entity": self.entity,
        }


@dataclass(frozen=True)
class Extras:
    """What the export does not carry."""

    shoot_dates: Sequence[date] = ()
    criteria_keys: Iterable[str] | None = None  # None: every built-in criterion
    month_spend: Decimal | None = None
    month_cap: Decimal | None = None
    thresholds: sun.Thresholds = field(default_factory=sun.Thresholds)


def _entity_of(codes: list[str]) -> dict[str, Any]:
    if len(codes) == 1:
        return {"kind": "shot", "code": codes[0]}
    if codes:
        return {"kind": "shots", "codes": codes}
    return {"kind": "project"}


def _num(v: Any) -> float | None:
    return None if v is None else float(v)


def _shots(doc: dict[str, Any]) -> list[dict[str, Any]]:
    return list(doc.get("shots") or [])


def _project(doc: dict[str, Any]) -> dict[str, Any]:
    return doc.get("project") or {}


def _is_video(doc: dict[str, Any]) -> bool:
    return _project(doc).get("kind", "video") == "video"


def _status(shot: dict[str, Any]) -> str:
    return (shot.get("reality") or {}).get("status", "to_check")


def _hhmm(dt: Any) -> str:
    return dt.strftime("%H:%M") if dt is not None else "-"


# ── Director ────────────────────────────────────────────────────────────────


def _criterion_findings(
    prefix: str, doc: dict[str, Any], keys: Iterable[str] | None
) -> list[Finding]:
    out: list[Finding] = []
    for f in criteria.evaluate(doc, keys):
        key, shots, detail = f["criterion"], f["shots"], f["detail"]
        figure: float | None
        if key == "breathe":
            figure, unit = round(float(detail["ratio"]) * 100, 1), "%"
        elif key == "coverage":
            figure, unit = len(detail["missing"]), "sizes"
        elif shots:
            figure, unit = len(shots), "shots"
        else:
            figure, unit = None, None
        suffix = f".{detail['part']}" if "part" in detail else ""
        out.append(
            Finding(
                id=f"{prefix}.criteria.{key}{suffix}",
                severity="note" if f["severity"] == "info" else "warning",
                title_key=f"criteria.{key}.name",
                params={"criterion": key, "shots": ", ".join(shots)},
                figure=figure,
                unit=unit,
                source="criteria",
                entity=_entity_of(shots),
            )
        )
    return out


def _timeline_end(doc: dict[str, Any]) -> float | None:
    ends = [float(s["end_s"]) for s in _shots(doc) if s.get("end_s") is not None]
    return max(ends) if ends else None


def _duration_vs_target(prefix: str, doc: dict[str, Any]) -> list[Finding]:
    target = _num(_project(doc).get("target_duration_s"))
    actual = _timeline_end(doc)
    if not _is_video(doc) or not target or actual is None:
        return []
    if abs(actual - target) / target <= DURATION_TOLERANCE:
        return []
    return [
        Finding(
            id=f"{prefix}.duration_vs_target",
            severity="warning" if abs(actual - target) / target > 0.15 else "note",
            title_key="finding.duration_vs_target",
            params={"actual": round(actual, 1), "target": round(target, 1)},
            figure=round(actual - target, 1),
            unit="s",
            source="timeline.duration",
            entity={"kind": "project"},
        )
    ]


def _director(doc: dict[str, Any], x: Extras) -> list[Finding]:
    return [
        *_criterion_findings("director", doc, x.criteria_keys),
        *_duration_vs_target("director", doc),
    ]


# ── Sound editor ────────────────────────────────────────────────────────────


def _voice_overlaps(doc: dict[str, Any]) -> list[Finding]:
    if not _is_video(doc):
        return []
    timed = sorted(
        (s for s in _shots(doc) if s.get("spoken") and s.get("start_s") is not None),
        key=lambda s: float(s["start_s"]),
    )
    out: list[Finding] = []
    last: dict[str, Any] | None = None
    for s in timed:
        if last is not None:
            overlap = float(last["end_s"]) - float(s["start_s"])
            if overlap > VOICE_OVERLAP_MIN_S:
                a, b = last["code"], s["code"]
                out.append(
                    Finding(
                        id=f"sound_editor.voice_overlap.{a}-{b}",
                        severity="warning",
                        title_key="finding.voice_overlap",
                        params={"a": a, "b": b, "overlap": round(overlap, 1)},
                        figure=round(overlap, 1),
                        unit="s",
                        source="timeline.voice",
                        entity={"kind": "shots", "codes": [a, b]},
                    )
                )
        if last is None or float(s["end_s"]) > float(last["end_s"]):
            last = s
    return out


def _cues_beyond_end(doc: dict[str, Any]) -> list[Finding]:
    p = _project(doc)
    total = _num(p.get("target_duration_s")) or _num(p.get("content_end_s")) or _timeline_end(doc)
    if not total:
        return []
    return [
        Finding(
            id=f"sound_editor.cue_beyond_end.{c['name']}",
            severity="warning",
            title_key="finding.cue_beyond_end",
            params={"name": c["name"], "end": round(float(c["end_s"]), 1)},
            figure=round(float(c["end_s"]) - total, 1),
            unit="s",
            source="timeline.cues",
            entity={"kind": "cue", "name": c["name"]},
        )
        for c in doc.get("sound_cues") or []
        if c.get("end_s") is not None and float(c["end_s"]) > total
    ]


def _voice_unused(doc: dict[str, Any]) -> list[Finding]:
    used = {s.get("voice_block") for s in _shots(doc)}
    return [
        Finding(
            id=f"sound_editor.voice_unused.{b['code']}",
            severity="note",
            title_key="finding.voice_unused",
            params={"code": b["code"]},
            figure=None,
            unit=None,
            source="voice_blocks.usage",
            entity={"kind": "voice_block", "code": b["code"]},
        )
        for b in doc.get("voice_blocks") or []
        if b["code"] not in used
    ]


def _sound_editor(doc: dict[str, Any], x: Extras) -> list[Finding]:
    return [
        *_voice_overlaps(doc),
        *_duration_vs_target("sound_editor", doc),
        *_cues_beyond_end(doc),
        *_voice_unused(doc),
    ]


# ── Sun (location scout and first AD) ───────────────────────────────────────


def _located(doc: dict[str, Any]) -> list[dict[str, Any]]:
    return [
        loc
        for loc in doc.get("locations") or []
        if loc.get("lat") is not None and loc.get("lon") is not None
    ]


def _no_shoot_dates(prefix: str, doc: dict[str, Any], x: Extras) -> list[Finding]:
    if x.shoot_dates:
        return []
    return [
        Finding(
            id=f"{prefix}.no_shoot_dates",
            severity="note",
            title_key="finding.no_shoot_dates",
            params={},
            figure=None,
            unit=None,
            source="project.shoot_dates",
            entity={"kind": "project"},
        )
    ]


def _sun_days(prefix: str, doc: dict[str, Any], x: Extras) -> list[Finding]:
    out: list[Finding] = []
    for loc in _located(doc):
        for d in list(x.shoot_dates)[:MAX_SUN_DATES]:
            day = sun.solar_day(
                d,
                float(loc["lat"]),
                float(loc["lon"]),
                loc.get("timezone") or "Europe/Madrid",
                x.thresholds,
            )
            hours = (
                round((day.sunset - day.sunrise).total_seconds() / 3600, 1)
                if day.sunrise and day.sunset
                else None
            )
            out.append(
                Finding(
                    id=f"{prefix}.sun_day.{loc['name']}.{d.isoformat()}",
                    severity="note",
                    title_key="finding.sun_day",
                    params={
                        "name": loc["name"],
                        "date": d.isoformat(),
                        "sunrise": _hhmm(day.sunrise),
                        "sunset": _hhmm(day.sunset),
                    },
                    figure=hours,
                    unit="h",
                    source="sun.solar_day",
                    entity={"kind": "location", "name": loc["name"]},
                )
            )
    return out


_HEADING_KEYS = ("camera_heading_deg", "rumbo_camara_grados")
_BEHIND_KEYS = ("sun_behind_camera", "sol_a_la_espalda")
_DATES_KEYS = ("dates", "fechas")


def _first(window: dict[str, Any], keys: tuple[str, ...]) -> Any:
    return next((window[k] for k in keys if window.get(k) is not None), None)


def _parse_dates(raw: Any) -> list[date]:
    out: list[date] = []
    for v in raw or []:
        try:
            out.append(date.fromisoformat(str(v)[:10]))
        except ValueError:
            continue
    return out


def _sun_behind_camera(doc: dict[str, Any], x: Extras) -> list[Finding]:
    by_name = {loc["name"]: loc for loc in _located(doc)}
    out: list[Finding] = []
    for s in _shots(doc):
        w = s.get("window") or {}
        if not isinstance(w, dict) or not _first(w, _BEHIND_KEYS):
            continue
        code = s["code"]
        heading = _first(w, _HEADING_KEYS)
        dates = _parse_dates(_first(w, _DATES_KEYS)) or list(x.shoot_dates)
        loc = next((by_name[n] for n in s.get("locations") or [] if n in by_name), None)
        missing = [
            name
            for name, ok in (
                ("camera_heading", heading is not None),
                ("coordinates", loc is not None),
                ("dates", bool(dates)),
            )
            if not ok
        ]
        entity = {"kind": "shot", "code": code}
        if missing or loc is None:
            out.append(
                Finding(
                    id=f"location_scout.sun_cannot_compute.{code}",
                    severity="note",
                    title_key="finding.sun_cannot_compute",
                    params={"code": code, "missing": ",".join(missing)},
                    figure=None,
                    unit=None,
                    source="sun.sun_behind_camera",
                    entity=entity,
                )
            )
            continue
        spans: list[str] = []
        minutes = 0.0
        for d in dates[:MAX_SUN_DATES]:
            for a, b in sun.sun_behind_camera(
                d,
                float(loc["lat"]),
                float(loc["lon"]),
                loc.get("timezone") or "Europe/Madrid",
                float(heading),
            ):
                minutes += (b - a).total_seconds() / 60
                spans.append(f"{_hhmm(a)}-{_hhmm(b)} ({d.isoformat()})")
        out.append(
            Finding(
                id=f"location_scout.sun_behind_camera.{code}",
                severity="note" if spans else "warning",
                title_key="finding.sun_behind_camera"
                if spans
                else "finding.sun_behind_camera_none",
                params={"code": code, "spans": "; ".join(spans)},
                figure=round(minutes),
                unit="min",
                source="sun.sun_behind_camera",
                entity=entity,
            )
        )
    return out


# ── Location scout ──────────────────────────────────────────────────────────


def _reality_to_check(doc: dict[str, Any]) -> list[Finding]:
    groups: dict[str | None, list[str]] = {}
    for s in _shots(doc):
        if _status(s) == "to_check":
            locs = s.get("locations") or []
            groups.setdefault(locs[0] if locs else None, []).append(s["code"])
    out: list[Finding] = []
    for name, codes in sorted(groups.items(), key=lambda kv: (kv[0] is None, kv[0] or "")):
        out.append(
            Finding(
                id=f"location_scout.reality_to_check.{name or '-'}",
                severity="warning",
                title_key="finding.reality_to_check",
                params={"n": len(codes), "where": name or ", ".join(codes)},
                figure=len(codes),
                unit="shots",
                source="reality",
                entity={"kind": "location", "name": name} if name else _entity_of(codes),
            )
        )
    return out


def _no_coords(doc: dict[str, Any]) -> list[Finding]:
    return [
        Finding(
            id=f"location_scout.no_coords.{loc['name']}",
            severity="warning",
            title_key="finding.no_coords",
            params={"name": loc["name"]},
            figure=None,
            unit=None,
            source="locations.coords",
            entity={"kind": "location", "name": loc["name"]},
        )
        for loc in doc.get("locations") or []
        if (loc.get("lat") is None or loc.get("lon") is None) and loc.get("setting") != "interior"
    ]


def _permits(doc: dict[str, Any]) -> list[Finding]:
    out: list[Finding] = []
    for p in doc.get("permits") or []:
        if p.get("status") not in ("not_requested", "denied"):
            continue
        n = sum(1 for s in _shots(doc) if p["entity"] in (s.get("permits") or []))
        if not n:
            continue
        denied = p["status"] == "denied"
        out.append(
            Finding(
                id=f"location_scout.permit_{p['status']}.{p['entity']}",
                severity="warning",
                title_key="finding.permit_denied" if denied else "finding.permit_not_requested",
                params={"entity": p["entity"], "n": n},
                figure=n,
                unit="shots",
                source="permits.status",
                entity={"kind": "permit", "name": p["entity"]},
            )
        )
    return out


def _location_scout(doc: dict[str, Any], x: Extras) -> list[Finding]:
    return [
        *_reality_to_check(doc),
        *_no_coords(doc),
        *_permits(doc),
        *_no_shoot_dates("location_scout", doc, x),
        *_sun_days("location_scout", doc, x),
        *_sun_behind_camera(doc, x),
    ]


# ── Art director ────────────────────────────────────────────────────────────


def _art_director(doc: dict[str, Any], x: Extras) -> list[Finding]:
    out: list[Finding] = []
    shots = _shots(doc)
    missing = [s for s in shots if not s.get("frame")]
    if missing:
        out.append(
            Finding(
                id="art_director.no_frame",
                severity="warning" if any(s.get("essential") for s in missing) else "note",
                title_key="finding.no_frame",
                params={"n": len(missing)},
                figure=len(missing),
                unit="shots",
                source="frames.active",
                entity=_entity_of([s["code"] for s in missing]),
            )
        )
    project = _project(doc)
    if not frame_styles.style_text(project.get("frame_style_preset"), project.get("frame_style")):
        out.append(
            Finding(
                id="art_director.no_style",
                severity="warning",
                title_key="finding.no_style",
                params={},
                figure=None,
                unit=None,
                source="project.frame_style",
                entity={"kind": "project"},
            )
        )
    if x.month_spend is not None and (x.month_spend > 0 or x.month_cap is not None):
        spent = float(x.month_spend)
        capped = x.month_cap is not None
        out.append(
            Finding(
                id="art_director.spend_month",
                severity="warning" if capped and spent >= 0.8 * float(x.month_cap or 0) else "note",
                title_key="finding.spend_month" if capped else "finding.spend_month_open",
                params={"spent": f"{spent:.2f}", "cap": f"{float(x.month_cap or 0):.2f}"},
                figure=round(spent, 2),
                unit="USD",
                source="generations.monthly_spend",
                entity={"kind": "project"},
            )
        )
    return out


# ── First AD ────────────────────────────────────────────────────────────────


def _first_ad(doc: dict[str, Any], x: Extras) -> list[Finding]:
    out: list[Finding] = []
    before = [c for c in doc.get("checklists") or [] if c.get("list") == "before_leaving"]
    if not before:
        out.append(
            Finding(
                id="first_ad.no_before_leaving",
                severity="warning",
                title_key="finding.no_before_leaving",
                params={},
                figure=0,
                unit="items",
                source="checklists.before_leaving",
                entity={"kind": "checklist", "name": "before_leaving"},
            )
        )
    essential = [s["code"] for s in _shots(doc) if s.get("essential") and _status(s) == "to_check"]
    if essential:
        out.append(
            Finding(
                id="first_ad.essential_unchecked",
                severity="warning",
                title_key="finding.essential_unchecked",
                params={"n": len(essential)},
                figure=len(essential),
                unit="shots",
                source="reality",
                entity=_entity_of(essential),
            )
        )
    return [*out, *_no_shoot_dates("first_ad", doc, x), *_sun_days("first_ad", doc, x)]


# ── Writer ──────────────────────────────────────────────────────────────────


def _writer(doc: dict[str, Any], x: Extras) -> list[Finding]:
    out: list[Finding] = []
    if not (_project(doc).get("angle") or "").strip():
        out.append(
            Finding(
                id="writer.no_angle",
                severity="note",
                title_key="finding.no_angle",
                params={},
                figure=None,
                unit=None,
                source="project.angle",
                entity={"kind": "project"},
            )
        )
    bare = [s["code"] for s in _shots(doc) if s.get("spoken") and not s.get("voice_block")]
    if bare:
        out.append(
            Finding(
                id="writer.spoken_without_block",
                severity="warning",
                title_key="finding.spoken_without_block",
                params={"n": len(bare)},
                figure=len(bare),
                unit="shots",
                source="shots.voice_block",
                entity=_entity_of(bare),
            )
        )
    out += [
        Finding(
            id=f"writer.voice_block_empty.{b['code']}",
            severity="warning",
            title_key="finding.voice_block_empty",
            params={"code": b["code"]},
            figure=None,
            unit=None,
            source="voice_blocks.usage",
            entity={"kind": "voice_block", "code": b["code"]},
        )
        for b in doc.get("voice_blocks") or []
        if not (b.get("text") or "").strip()
    ]
    if not doc.get("documents"):
        out.append(
            Finding(
                id="writer.no_documents",
                severity="note",
                title_key="finding.no_documents",
                params={},
                figure=None,
                unit=None,
                source="documents",
                entity={"kind": "project"},
            )
        )
    return out


_COMPUTE = {
    SpecialistId.WRITER: _writer,
    SpecialistId.DIRECTOR: _director,
    SpecialistId.LOCATION_SCOUT: _location_scout,
    SpecialistId.ART_DIRECTOR: _art_director,
    SpecialistId.SOUND_EDITOR: _sound_editor,
    SpecialistId.FIRST_AD: _first_ad,
}


def compute(specialist: str, doc: dict[str, Any], extras: Extras | None = None) -> list[Finding]:
    """The findings of one specialist over a project export. Warnings first, then notes."""
    spec = get_specialist(specialist)
    found = _COMPUTE[spec.id](doc, extras or Extras())
    return sorted(found, key=lambda f: (f.severity != "warning", f.id))


def counts(found: Iterable[Finding]) -> dict[str, int]:
    items = list(found)
    return {s: sum(1 for f in items if f.severity == s) for s in SEVERITIES}
