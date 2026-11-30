# SPDX-License-Identifier: AGPL-3.0-or-later
"""A whole board from one sentence (README §6.0 E25): the structure of an EMPTY project.

Three pieces, all pure:
- `is_empty`: when the Writer works in this mode (a project with no parts, shots or places);
- `plan_from_sentence`: the deterministic, rule-based structure the offline `FakeSpecialist`
  proposes. It never states reality: places are only names the sentence itself gives, with no
  coordinates, and every shot is `to_check`;
- `order_changes` and `ghost_layout`: how any reply (fake or model) is ordered and drawn, using
  the geometry of `canvas.layout_by_parts`, so accepting the ghosts leaves the board where
  «order by parts» would put it.
"""

from decimal import Decimal
import re
from typing import Any, Final

from lightwake_domain.assistant import messages
from lightwake_domain.canvas_layout import SHOT_W, TOP, part_frame_box, shot_slot
from lightwake_domain.schemas import ChangeIn

MODE_FROM_SENTENCE: Final = "from_sentence"
MIN_WORDS: Final = 3
DEFAULT_TOTAL_S: Final = 180
MAX_TOTAL_S: Final = 3600
MAX_PLACES: Final = 4

# Order in which a structure is applied and drawn: the project, parts, places, then shots.
_RANK: Final = {"update_project": 0, "create_part": 1, "create_location": 2, "upsert_shot": 3}

# Ghost bands outside the part columns: the vision and the places sit above them.
_BAND_Y: Final = TOP - 240
_VISION_W: Final = 320
_PLACE_W: Final = 220


def is_empty(doc: dict[str, Any]) -> bool:
    """A project the Writer may structure from a sentence: nothing laid down yet."""
    return not (doc.get("parts") or doc.get("shots") or doc.get("locations"))


def order_changes(changes: list[ChangeIn]) -> list[ChangeIn]:
    """Project, parts (by order), places, shots (by part and order); the rest keeps its place."""

    def key(item: tuple[int, ChangeIn]) -> tuple[int, int, int, int]:
        i, c = item
        d = c.data
        part = d.get("order") if c.op == "create_part" else d.get("part")
        return (_RANK.get(c.op, 4), int(part or 0), int(d.get("order") or 0), i)

    return [c for _, c in sorted(enumerate(changes), key=key)]


def vision_text(data: dict[str, Any]) -> str:
    """What the vision ghost (and, once accepted, its note) says: the angle and the contrasts."""
    lines = [str(data.get("angle") or "").strip()]
    lines += [f"· {c}" for c in data.get("contrasts") or []]
    return "\n".join(x for x in lines if x)


def _shot_part(change: ChangeIn) -> int | None:
    d = change.data
    if d.get("part"):
        return int(d["part"])
    code = str(d.get("code") or "")
    return int(code.split(".")[0]) if re.fullmatch(r"\d+\.\d+", code) else None


def ghost_layout(changes: list[ChangeIn]) -> list[dict[str, float] | None]:
    """The `_canvas` hint of every change, aligned with `changes`: part frames and a column of
    shots each, like `layout_by_parts`; the vision and the places in a band above the parts."""
    orders = sorted(
        {int(c.data["order"]) for c in changes if c.op == "create_part" and c.data.get("order")}
        | {p for c in changes if c.op == "upsert_shot" and (p := _shot_part(c)) is not None}
    )
    col = {order: i for i, order in enumerate(orders)}
    rows: dict[int, int] = {}
    for c in changes:
        if c.op == "upsert_shot" and (p := _shot_part(c)) is not None:
            rows[p] = rows.get(p, 0) + 1
    out: list[dict[str, float] | None] = []
    seen: dict[int, int] = {}
    places = 0
    for c in changes:
        hint: dict[str, float] | None = None
        if c.op == "create_part" and c.data.get("order"):
            order = int(c.data["order"])
            x, y, w, h = part_frame_box(col[order], rows.get(order, 0))
            hint = {"x": x, "y": y, "width": w, "height": h}
        elif c.op == "upsert_shot" and (p := _shot_part(c)) is not None:
            row = seen[p] = seen.get(p, -1) + 1
            x, y = shot_slot(col[p], row)
            hint = {"x": x, "y": y, "width": SHOT_W}
        elif c.op == "update_project":
            hint = {"x": 40, "y": _BAND_Y, "width": _VISION_W, "height": 160}
        elif c.op == "create_location":
            hint = {"x": 40 + _VISION_W + 20 + places * (_PLACE_W + 20), "y": _BAND_Y}
            places += 1
        out.append(hint)
    return out


# ── The offline structure ───────────────────────────────────────────────────

_DURATION = re.compile(r"(\d{1,3})\s*(?:min(?:utos?|utes?)?|')", re.I)
_PLACE_RUN = re.compile(
    r"(?<![\wáéíóúñü])([A-ZÁÉÍÓÚÑ][\wáéíóúñü'’-]+"
    r"(?:\s+(?:(?:de|del|la|las|los|el|of|the)\s+)*[A-ZÁÉÍÓÚÑ][\wáéíóúñü'’-]+)*)"
)
# Capitalised words that are not places: formats, brands and tools named in a brief.
_NOT_PLACES = frozenset(
    [
        "instagram",
        "tiktok",
        "youtube",
        "vimeo",
        "reels",
        "whatsapp",
        "facebook",
        "dji",
        "davinci",
        "resolve",
        "spotify",
        "netflix",
        "mavic",
        "mini",
        "fpv",
        "lightroom",
        "photoshop",
        "premiere",
        "vídeo",
        "video",
        "foto",
        "fotos",
        "corto",
        "cortometraje",
        "documental",
        "spot",
    ]
)
# A capitalised run is a place only after a word that places things («en», «at»); after a word
# that says what it is about («sobre», «about») it must be two words or more, because one word
# there is as likely a person. Times of day are never places.
_AT = frozenset(["en", "in", "at", "near", "cerca", "junto", "desde", "from", "por", "around"])
_ABOUT = frozenset(["sobre", "about", "on"])
_ARTICLES = frozenset(["el", "la", "los", "las", "un", "una", "the", "a", "an"])
_TIMES = frozenset(
    [
        "amanecer",
        "atardecer",
        "anochecer",
        "noche",
        "mañana",
        "tarde",
        "mediodía",
        "dawn",
        "dusk",
        "sunrise",
        "sunset",
        "night",
        "morning",
        "evening",
        "noon",
        "afternoon",
        "midnight",
    ]
)
_LEADING = _NOT_PLACES | {"el", "la", "los", "las", "un", "una", "the", "a", "an"}
_KINDS_ES = {
    "puerto": "Puerto",
    "playa": "Playa",
    "lonja": "Lonja",
    "mercado": "Mercado",
    "faro": "Faro",
    "mirador": "Mirador",
    "bahía": "Bahía",
    "bahia": "Bahía",
    "muelle": "Muelle",
    "plaza": "Plaza",
}
_KINDS_EN = {
    "harbour": "Harbour",
    "harbor": "Harbor",
    "port": "Port",
    "beach": "Beach",
    "market": "Market",
    "lighthouse": "Lighthouse",
    "viewpoint": "Viewpoint",
    "bay": "Bay",
    "pier": "Pier",
    "square": "Square",
}
_DAWN = re.compile(r"amanec|alba\b|dawn|sunrise|sunup", re.I)
_DUSK = re.compile(r"atardec|ocaso|puesta de sol|sunset|dusk", re.I)
_NIGHT = re.compile(r"noche|nocturn|night", re.I)
_VOICE = re.compile(r"\bvoz\b|voice|narrad|narrat|locut", re.I)
_REAL_SOUND = re.compile(r"sonido real|real sound|ambient", re.I)

# (part names, shot lines per part, size and movement cycles) per locale and kind of day.
_PARTS: Final[dict[str, dict[str, list[str]]]] = {
    "es": {
        "dawn": ["Antes de la luz", "La luz llega", "Ya es de día"],
        "dusk": ["La tarde se detiene", "La luz baja", "Cae la noche"],
        "night": ["Se apaga el día", "La noche trabaja", "Antes del alba"],
        "plain": ["Apertura", "Desarrollo", "Cierre"],
    },
    "en": {
        "dawn": ["Before the light", "The light arrives", "Daylight"],
        "dusk": ["The afternoon slows", "The light drops", "Night falls"],
        "night": ["The day goes out", "The night at work", "Before dawn"],
        "plain": ["Opening", "Middle", "Closing"],
    },
}
_LINES: Final[dict[str, list[list[str]]]] = {
    "es": [
        ["Panorámica del lugar", "Detalle de lo que ya se mueve", "Primeras personas en plano"],
        ["El gesto principal en primer plano", "Manos y herramientas", "El sitio entero en acción"],
        ["Lo que queda al final", "Mirada hacia fuera", "Plano de despedida"],
    ],
    "en": [
        ["Wide view of the place", "Detail of what already moves", "First people in frame"],
        ["The main gesture in close-up", "Hands and tools", "The whole place at work"],
        ["What is left at the end", "A look outward", "Closing shot"],
    ],
}
_SIZES: Final = {
    "es": ["plano general", "plano medio", "primer plano", "plano detalle"],
    "en": ["wide", "medium", "close-up", "detail"],
}
_MOVES: Final = {
    "es": ["fijo", "paneo lento", "fijo", "travelling lento"],
    "en": ["static", "slow pan", "static", "slow track"],
}
_LIGHT: Final = {
    "dawn": {"es": "hora azul y dorada del amanecer", "en": "blue and golden hour at dawn"},
    "dusk": {"es": "hora dorada y azul del atardecer", "en": "golden and blue hour at dusk"},
    "night": {"es": "luz de noche, la del sitio", "en": "night light, whatever the place has"},
}
_CONTRAST: Final = {
    "dawn": {"es": ("oscuridad", "luz"), "en": ("darkness", "light")},
    "dusk": {"es": ("luz", "oscuridad"), "en": ("light", "darkness")},
    "night": {"es": ("silencio", "ruido"), "en": ("silence", "noise")},
}


def _day(sentence: str) -> str:
    for key, rx in (("dawn", _DAWN), ("dusk", _DUSK), ("night", _NIGHT)):
        if rx.search(sentence):
            return key
    return "plain"


def _total_s(sentence: str) -> int:
    m = _DURATION.search(sentence)
    seconds = int(m[1]) * 60 if m else DEFAULT_TOTAL_S
    return min(max(seconds, 30), MAX_TOTAL_S)


def _after_place_word(before: str, words: int) -> bool:
    """The nearest word before a capitalised run, past its articles, says it is a place."""
    tokens = [t for t in re.findall(r"[\wáéíóúñü]+", before.casefold()) if t not in _ARTICLES]
    if not tokens:
        return False
    return tokens[-1] in _AT or (tokens[-1] in _ABOUT and words >= 2)


def _places(sentence: str, locale: str) -> list[str]:
    """Names the sentence itself gives (capitalised runs, never the first word of a sentence),
    then kinds of place it mentions («el puerto»). Never anything it does not say."""
    names: list[str] = []
    for m in _PLACE_RUN.finditer(sentence):
        name = m[1]
        before = sentence[: m.start()].rstrip()
        initial = not before or before[-1] in ".!?¡¿\n"
        if initial:
            # sentence-initial words are capitalised anyway: only a run that survives without its
            # leading articles and format words, and still has two words, is a name
            words = name.split()
            while words and words[0].casefold() in _LEADING:
                words.pop(0)
            if len(words) < 2:
                continue
            name = " ".join(words)
        words = name.split()
        if words[0].casefold() in _NOT_PLACES or name.casefold() in _NOT_PLACES:
            continue
        if all(w.casefold() in _TIMES for w in words):
            continue
        if not initial and not _after_place_word(sentence[: m.start()], len(words)):
            continue
        if name not in names:
            names.append(name)
    kinds = _KINDS_ES if locale == "es" else _KINDS_EN
    for word in re.findall(r"[a-záéíóúñü]+", sentence.casefold()):
        kind = kinds.get(word)
        if kind and not any(kind.casefold() in n.casefold() for n in names):
            names.append(kind)
    return names[:MAX_PLACES]


def _split(total: int, n: int) -> list[int]:
    """Seconds per part: a quarter, a half and a quarter for three parts."""
    weights = [1, 2, 1] if n == 3 else [1] * n
    cuts = [round(total * w / sum(weights)) for w in weights]
    cuts[-1] = total - sum(cuts[:-1])
    return cuts


def plan_from_sentence(sentence: str, locale: str) -> list[ChangeIn]:
    """The deterministic structure of the fake Writer. Empty when the sentence says too little."""
    loc = messages.norm_locale(locale)
    text = " ".join(sentence.split())
    if len(text.split()) < MIN_WORDS:
        return []
    total = _total_s(text)
    day = _day(text)
    places = _places(text, loc)
    voice = bool(_VOICE.search(text))
    changes: list[ChangeIn] = []

    contrasts: list[str] = []
    if day != "plain":
        a, b = _CONTRAST[day][loc]
        contrasts.append(messages.text("structure.vision_contrast", loc, a=a.capitalize(), b=b))
    if voice and _REAL_SOUND.search(text):
        a, b = ("voz", "sonido real") if loc == "es" else ("voice", "real sound")
        contrasts.append(messages.text("structure.vision_contrast", loc, a=a.capitalize(), b=b))
    changes.append(
        ChangeIn(
            op="update_project",
            data={
                "angle": text[:300],
                "contrasts": contrasts,
                "target_duration_s": total,
            },
            why=messages.text("structure.why_vision", loc),
        )
    )

    names = _PARTS[loc][day]
    seconds = _split(total, len(names))
    starts = [sum(seconds[:i]) for i in range(len(names))]
    for i, name in enumerate(names):
        changes.append(
            ChangeIn(
                op="create_part",
                data={"order": i + 1, "name": name, "start_s": starts[i]},
                why=messages.text("structure.why_part", loc, total=total),
            )
        )

    flag = messages.text("structure.to_check", loc)
    for place in places:
        changes.append(
            ChangeIn(
                op="create_location",
                data={"name": place, "notes": flag},
                why=messages.text("structure.why_location", loc),
            )
        )

    per_part = max(2, min(4, round(total / 60)))  # about a shot per minute: 3 at 3 min
    sizes, moves = _SIZES[loc], _MOVES[loc]
    n_shot = 0
    block = 0
    for i in range(len(names)):
        lines = _LINES[loc][i]
        span = Decimal(seconds[i]) / per_part
        for j in range(per_part):
            data: dict[str, Any] = {
                "part": i + 1,
                "order": j + 1,
                "what": lines[j % len(lines)],
                "shot_size": sizes[n_shot % len(sizes)],
                "movement": moves[n_shot % len(moves)],
                "start_s": round(float(Decimal(starts[i]) + span * j), 3),
                "end_s": round(float(Decimal(starts[i]) + span * (j + 1)), 3),
            }
            if day != "plain":
                data["light"] = _LIGHT[day][loc]
            if len(places) == 1:
                data["locations"] = [places[0]]
            why = messages.text("structure.why_shot", loc)
            if voice and j == 0:
                block += 1
                data.update(spoken=True, voice_block=f"V{block}")
                why += " " + messages.text("structure.why_voice", loc)
            changes.append(ChangeIn(op="upsert_shot", data=data, why=why))
            n_shot += 1
    return changes


def summary(changes: list[ChangeIn], locale: str) -> str:
    return messages.text(
        "structure.summary",
        locale,
        parts=sum(c.op == "create_part" for c in changes),
        shots=sum(c.op == "upsert_shot" for c in changes),
        locations=sum(c.op == "create_location" for c in changes),
    )
