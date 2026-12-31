# SPDX-License-Identifier: AGPL-3.0-or-later
"""Director criteria (README §6.3.4): the built-in ones and their machine-checkable rules.

`evaluate(doc)` runs over a project export (`exchange.export_project`) and returns findings.
It is pure and never writes. A finding names the criterion, the shot codes involved and a
severity; names and explanations are i18n keys (`criteria.<key>.name` / `.explanation`).
"""

from collections.abc import Iterable
from typing import Any, Final, Literal, TypedDict

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.persistence.models import DirectorCriterion

BUILTIN_KEYS: Final = (
    "breathe",
    "silence_as_shot",
    "j_cut",
    "real_sound_first",
    "site_before_frame",
    "light_with_time",
    "contrast",
    "coverage",
)

Severity = Literal["info", "warn", "error"]


class Finding(TypedDict):
    criterion: str
    shots: list[str]
    severity: Severity
    detail: dict[str, Any]


ES: Final[dict[str, str]] = {
    "criteria.breathe.name": "Respirar",
    "criteria.breathe.explanation": (
        "La voz no ocupa más de la mitad de la duración: el resto es imagen y sonido."
    ),
    "criteria.silence_as_shot.name": "El silencio es un plano",
    "criteria.silence_as_shot.explanation": (
        "Al menos un plano sin texto ni voz que dure lo bastante para sentirse."
    ),
    "criteria.j_cut.name": "El sonido entra antes que la imagen",
    "criteria.j_cut.explanation": (
        "Cada bloque de voz arranca antes del corte (corte en J), no justo con él."
    ),
    "criteria.real_sound_first.name": "Primero el sonido real",
    "criteria.real_sound_first.explanation": (
        "Cada plano dice qué sonido real se graba, antes de pensar en música o efectos."
    ),
    "criteria.site_before_frame.name": "El sitio antes que la viñeta",
    "criteria.site_before_frame.explanation": (
        "No se dibuja un plano cuyo sitio no está comprobado: primero la realidad."
    ),
    "criteria.light_with_time.name": "La luz va con la hora",
    "criteria.light_with_time.explanation": (
        "Un plano de exterior lleva su ventana de luz estructurada, no solo texto."
    ),
    "criteria.contrast.name": "Contraste",
    "criteria.contrast.explanation": "El proyecto nombra sus contrastes: lo que se opone y da ritmo.",
    "criteria.coverage.name": "Cobertura",
    "criteria.coverage.explanation": (
        "Cada parte tiene al menos un plano general, uno medio y uno cercano o de detalle."
    ),
}

EN: Final[dict[str, str]] = {
    "criteria.breathe.name": "Breathe",
    "criteria.breathe.explanation": (
        "Voice takes at most half of the duration: the rest is picture and sound."
    ),
    "criteria.silence_as_shot.name": "Silence is a shot",
    "criteria.silence_as_shot.explanation": (
        "At least one shot with no text and no voice, long enough to be felt."
    ),
    "criteria.j_cut.name": "Sound before picture",
    "criteria.j_cut.explanation": (
        "Every voice block starts before the cut (a J-cut), not exactly on it."
    ),
    "criteria.real_sound_first.name": "Real sound first",
    "criteria.real_sound_first.explanation": (
        "Every shot says which real sound to record, before thinking of music or effects."
    ),
    "criteria.site_before_frame.name": "Site before frame",
    "criteria.site_before_frame.explanation": (
        "Do not draw a frame for a shot whose site is unchecked: reality first."
    ),
    "criteria.light_with_time.name": "Light goes with time",
    "criteria.light_with_time.explanation": (
        "An exterior shot carries a structured light window, not only text."
    ),
    "criteria.contrast.name": "Contrast",
    "criteria.contrast.explanation": "The project names its contrasts: what opposes and gives rhythm.",
    "criteria.coverage.name": "Coverage",
    "criteria.coverage.explanation": (
        "Every part has at least one wide, one medium and one close or detail shot."
    ),
}

MESSAGES: Final = {"es": ES, "en": EN}

SILENCE_MIN_S: Final = 3.0
BREATHE_MAX_RATIO: Final = 0.5
_INTERIOR_WORDS: Final = ("interior", "indoor", "inside", "dentro")
_WIDE: Final = ("wide", "establishing", "general", "aerial", "ews", "ws", "long")
_MEDIUM: Final = ("medium", "mid", "waist", "ms", "cowboy")
_CLOSE: Final = ("close", "detail", "insert", "macro", "cu", "ecu")


def _dur(shot: dict[str, Any]) -> float | None:
    s, e = shot.get("start_s"), shot.get("end_s")
    return None if s is None or e is None else float(e) - float(s)


def _duration(doc: dict[str, Any]) -> float | None:
    p = doc.get("project", {})
    for key in ("content_end_s", "target_duration_s"):
        if p.get(key):
            return float(p[key])
    ends = [float(s["end_s"]) for s in doc.get("shots", []) if s.get("end_s") is not None]
    return max(ends) if ends else None


def _is_video(doc: dict[str, Any]) -> bool:
    return doc.get("project", {}).get("kind", "video") == "video"


def _finding(key: str, shots: Iterable[str], severity: Severity = "warn", **detail: Any) -> Finding:
    return {"criterion": key, "shots": list(shots), "severity": severity, "detail": detail}


def _breathe(doc: dict[str, Any]) -> list[Finding]:
    total = _duration(doc)
    if not _is_video(doc) or not total:
        return []
    spoken = [s for s in doc["shots"] if s.get("spoken") and _dur(s) is not None]
    voice = sum(_dur(s) or 0.0 for s in spoken)
    ratio = voice / total
    if ratio <= BREATHE_MAX_RATIO:
        return []
    return [
        _finding(
            "breathe",
            [s["code"] for s in spoken],
            voice_s=round(voice, 3),
            duration_s=total,
            ratio=round(ratio, 3),
        )
    ]


def _silence_as_shot(doc: dict[str, Any]) -> list[Finding]:
    timed = [s for s in doc["shots"] if _dur(s) is not None]
    if not _is_video(doc) or not timed:
        return []
    for s in timed:
        if not s.get("spoken") and not s.get("text") and (_dur(s) or 0) >= SILENCE_MIN_S:
            return []
    return [_finding("silence_as_shot", [], "info", min_s=SILENCE_MIN_S)]


def _j_cut(doc: dict[str, Any]) -> list[Finding]:
    if not _is_video(doc):
        return []
    late = {b["code"] for b in doc.get("voice_blocks", []) if not b.get("lead_s")}
    shots = [s["code"] for s in doc["shots"] if s.get("voice_block") in late]
    return [_finding("j_cut", shots, "info", blocks=sorted(late))] if shots else []


def _real_sound_first(doc: dict[str, Any]) -> list[Finding]:
    if not _is_video(doc):
        return []
    shots = [s["code"] for s in doc["shots"] if not (s.get("sound") or "").strip()]
    return [_finding("real_sound_first", shots)] if shots else []


def _site_before_frame(doc: dict[str, Any]) -> list[Finding]:
    shots = [
        s["code"]
        for s in doc["shots"]
        if s.get("frame") and (s.get("reality") or {}).get("status", "to_check") == "to_check"
    ]
    return [_finding("site_before_frame", shots)] if shots else []


def _is_exterior(s: dict[str, Any], settings: dict[str, str]) -> bool:
    """What the shot's primary location says wins; the words are only guessed when it says
    nothing."""
    locations = s.get("locations")
    if not locations:
        return False
    if said := settings.get(locations[0]):
        return said == "exterior"
    text = " ".join(str(s.get(k) or "") for k in ("site", "light", "what")).lower()
    return not any(w in text for w in _INTERIOR_WORDS)


def _light_with_time(doc: dict[str, Any]) -> list[Finding]:
    settings = {x["name"]: x["setting"] for x in doc.get("locations") or [] if x.get("setting")}
    shots = [s["code"] for s in doc["shots"] if _is_exterior(s, settings) and not s.get("window")]
    return [_finding("light_with_time", shots)] if shots else []


def _contrast(doc: dict[str, Any]) -> list[Finding]:
    if doc.get("project", {}).get("contrasts"):
        return []
    return [_finding("contrast", [], "info")]


def _size_class(size: str | None) -> str | None:
    if not size:
        return None
    norm = size.lower().replace("-", "_").replace(" ", "_")
    tokens = set(norm.split("_"))
    for cls, words in (("close", _CLOSE), ("medium", _MEDIUM), ("wide", _WIDE)):
        if any(w in tokens or (len(w) > 3 and w in norm) for w in words):
            return cls
    return None


def _coverage(doc: dict[str, Any]) -> list[Finding]:
    by_part: dict[str, list[dict[str, Any]]] = {}
    for s in doc["shots"]:
        by_part.setdefault(s["code"].split(".")[0], []).append(s)
    out: list[Finding] = []
    for part, shots in sorted(by_part.items(), key=lambda kv: int(kv[0])):
        if not any(s.get("shot_size") for s in shots):
            continue  # nothing to judge until sizes are filled in
        have = {_size_class(s.get("shot_size")) for s in shots}
        missing = [c for c in ("wide", "medium", "close") if c not in have]
        if missing:
            out.append(
                _finding("coverage", [s["code"] for s in shots], part=int(part), missing=missing)
            )
    return out


RULES = {
    "breathe": _breathe,
    "silence_as_shot": _silence_as_shot,
    "j_cut": _j_cut,
    "real_sound_first": _real_sound_first,
    "site_before_frame": _site_before_frame,
    "light_with_time": _light_with_time,
    "contrast": _contrast,
    "coverage": _coverage,
}


def evaluate(doc: dict[str, Any], keys: Iterable[str] | None = None) -> list[Finding]:
    """Findings of the given criteria (default: all built-ins) over a project export."""
    out: list[Finding] = []
    for key in keys if keys is not None else BUILTIN_KEYS:
        rule = RULES.get(key)
        if rule is not None:
            out += rule(doc)
    return out


def text(key: str, locale: str = "es") -> str:
    return MESSAGES.get(locale, ES)[key]


async def active_criteria(
    session: AsyncSession, actor: Actor, locale: str = "es"
) -> list[dict[str, str]]:
    """Built-ins (unless switched off) plus the workspace's custom ones, as {key, name, explanation}."""
    actor.read()
    rows = (
        (
            await session.execute(
                select(DirectorCriterion).where(
                    DirectorCriterion.workspace_id == actor.workspace_id
                )
            )
        )
        .scalars()
        .all()
    )
    by_key = {r.key: r for r in rows}
    out: list[dict[str, str]] = []
    for key in BUILTIN_KEYS:
        row = by_key.get(key)
        if row is not None and not row.active:
            continue
        out.append(
            {
                "key": key,
                "name": (
                    row.custom_name
                    if row and row.custom_name
                    else text(f"criteria.{key}.name", locale)
                ),
                "explanation": (
                    row.custom_explanation
                    if row and row.custom_explanation
                    else text(f"criteria.{key}.explanation", locale)
                ),
            }
        )
    for row in rows:
        if row.key not in BUILTIN_KEYS and row.active:
            out.append(
                {
                    "key": row.key,
                    "name": row.custom_name or row.key,
                    "explanation": row.custom_explanation or "",
                }
            )
    return out


def active_keys(criteria: list[dict[str, str]]) -> list[str]:
    return [c["key"] for c in criteria if c["key"] in BUILTIN_KEYS]


async def evaluate_project(
    session: AsyncSession, actor: Actor, ref: str, locale: str | None = None
) -> dict[str, Any]:
    """Findings of the workspace's active criteria over the project, and those criteria."""
    from lightwake_domain import exchange

    doc = await exchange.export_project(session, actor, ref)
    locale = locale or doc["project"].get("language") or "es"
    if locale not in MESSAGES:
        locale = "es"
    active = await active_criteria(session, actor, locale)
    return {
        "locale": locale,
        "criteria": active,
        "findings": evaluate(doc, active_keys(active)),
    }


__all__ = [
    "BUILTIN_KEYS",
    "MESSAGES",
    "Finding",
    "active_criteria",
    "active_keys",
    "evaluate",
    "evaluate_project",
    "text",
]
