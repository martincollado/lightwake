# SPDX-License-Identifier: AGPL-3.0-or-later
"""Spanish -> English glossary for the third search leg (ADR-032). Pure and synchronous.

The idea comes from Aerset; this is not a copy of its list. multilingual-e5-small
shares one space for both languages, but against a mixed corpus a Spanish question has a lower
distance floor to Spanish passages, so the English ones never surface. Measured on the first corpus
(ADR-030): «¿qué pasa si la cámara cruza el eje?» did not reach «180-degree rule», «tono de sala»
did not reach «Presence (sound recording)» and «micrófono de corbata» did not reach «Lavalier
microphone».

The rule for an entry, which keeps this from adding noise: **only a concept whose best source in
the corpus is in English goes in.** Craft vocabulary that the Spanish Wikipedia already explains
well (hora dorada, plano secuencia, profundidad de campo) stays out, and so does drone regulation,
whose authoritative texts here are Spanish (EU regulations in Spanish, BOE, AESA), except EASA's
AMC and GM, which only exist in English. When nothing
matches, `to_english` returns None and the search runs exactly as before.

Matching is accent- and case-insensitive, on word boundaries, longest phrase first; the result is
the English terms only (not a sentence translation), which is what the English keyword leg and the
English embedding need.
"""

from functools import lru_cache
import re
import unicodedata

#: Spanish phrase (written naturally, folded at load) -> English terms.
TERMS: dict[str, str] = {
    # continuity and the axis
    "eje de accion": "axis of action 180-degree rule",
    "cruzar el eje": "crossing the line 180-degree rule",
    "cruza el eje": "crossing the line 180-degree rule",
    "salto de eje": "crossing the line 180-degree rule",
    "regla de los 180 grados": "180-degree rule",
    "180 grados": "180-degree rule",
    "raccord de mirada": "eyeline match",
    "raccord de direccion": "screen direction continuity",
    "raccord": "continuity editing",
    "plano contraplano": "shot reverse shot",
    "salto de imagen": "jump cut",
    "corte en movimiento": "match on action cut",
    "plano recurso": "cutaway shot",
    "plano de recurso": "cutaway shot",
    "plano de situacion": "establishing shot",
    "plano de establecimiento": "establishing shot",
    # location sound
    "tono de sala": "room tone presence",
    "sonido de sala": "room tone presence",
    "ambiente de sala": "room tone presence",
    "silencio de sala": "room tone presence",
    "microfono de corbata": "lavalier microphone",
    "microfono de solapa": "lavalier microphone",
    "microfono lavalier": "lavalier microphone",
    "pertiga": "boom pole boom operator",
    "pertiguista": "boom operator",
    "microfonista": "boom operator",
    "jefe de sonido": "production sound mixer",
    "sonidista": "production sound mixer",
    "claqueta": "clapperboard slate",
    # light
    "luz dura": "hard light",
    "luz suave": "soft light",
    "luz de clave alta": "high-key lighting",
    "clave alta": "high-key lighting",
    "luz de clave baja": "low-key lighting",
    "clave baja": "low-key lighting",
    "luz de recorte": "backlight rim light",
    "contraluz": "backlighting",
    "luz principal": "key light",
    "luz de relleno": "fill light",
    # lenses and exposure
    "objetivo fijo": "prime lens",
    "focal fija": "prime lens",
    "obturacion": "shutter speed",
    "velocidad de obturacion": "shutter speed",
    "regla de los 180 grados de obturacion": "180-degree shutter rule shutter speed",
    # movement
    "camara en mano": "hand-held camera",
    "plano grua": "crane shot",
    "grua": "crane shot",
    "plano cenital": "overhead shot bird's-eye view",
    "inclinacion de camara": "tilt camera",
    "paneo": "pan shot",
    # editing
    "corte en salto": "jump cut",
    "fundido encadenado": "dissolve",
    "encadenado": "dissolve",
    "etalonaje": "color grading",
    "gradacion de color": "color grading",
    # drone: only what has no Spanish source here (EASA's AMC/GM exist only in English)
    "medios aceptables de cumplimiento": "acceptable means of compliance AMC",
    "material guia": "guidance material GM",
    "material de orientacion": "guidance material GM",
}


def fold(text: str) -> str:
    """Lowercase, accents removed (ñ survives as n, which is fine for matching)."""
    nfkd = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in nfkd if not unicodedata.combining(c))


@lru_cache(maxsize=1)
def _pattern() -> tuple[re.Pattern[str], dict[str, str]]:
    folded = {fold(k): v for k, v in TERMS.items()}
    alternatives = sorted(folded, key=len, reverse=True)  # longest phrase wins
    pattern = re.compile(r"\b(" + "|".join(re.escape(a) for a in alternatives) + r")\b")
    return pattern, folded


def to_english(query: str) -> str | None:
    """The English terms for the glossary phrases in `query`, or None when none appears."""
    pattern, folded = _pattern()
    seen: list[str] = []
    for match in pattern.finditer(fold(query)):
        english = folded[match.group(1)]
        if english not in seen:
            seen.append(english)
    return " ".join(seen) if seen else None
