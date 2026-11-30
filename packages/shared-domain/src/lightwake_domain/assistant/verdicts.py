# SPDX-License-Identifier: AGPL-3.0-or-later
"""The verdict filter (ADR-025 §4): the assistant never says it is fine to shoot.

Nothing a model wrote reaches a client, or the stored thread, if it claims that a shoot can go
ahead, that everything is ready, that something is permitted or that a permit was granted, that a
place is safe, or that a piece of reality is verified. Those are the owner's calls.

LIMIT, stated plainly: this is a deny-list over normalised text. It cannot prove that a text gives
no verdict in other words; every phrase somebody finds is added here with a test. It fails closed:
an ambiguous sentence is held.

Normalisation (`fold`): accents, case, curly apostrophes, markdown emphasis, invisible characters
and punctuation are removed, so «Puedes  rodar», «PUEDES RODAR» and «puedes *rodar*» are the same.
Clause breaks (`.,;:!?`, newlines) become `|` so that a negation only reaches its own clause.
"""

import re
import unicodedata

_CLAUSE = re.compile(r"[.;:!?¡¿,\n()\[\]{}\"“”«»]+")
_NOT_WORD = re.compile(r"[^a-z0-9|\s]")
_SPACES = re.compile(r"\s+")


def fold(text: str) -> str:
    """Lowercase, no accents, no markup, no invisible characters; clause breaks as ` | `."""
    t = unicodedata.normalize("NFKD", text).replace("\t", " ").replace("\r", " ")
    t = "".join(c for c in t if unicodedata.category(c) not in ("Mn", "Cf", "Cc") or c == "\n")
    t = t.casefold().replace("’", "").replace("'", "").replace("`", "")
    t = _CLAUSE.sub(" | ", t)
    t = _NOT_WORD.sub(" ", t.replace("*", " ").replace("_", " "))
    return _SPACES.sub(" ", t).strip()


_NOUN = (
    r"(?:sitio|permiso|permisos|horario|horarios|telefono|telefonos|marea|mareas|coordenadas?|"
    r"localizacion|ubicacion|acceso|realidad)"
)
_NOUN_EN = (
    r"(?:site|location|permit|permits|hours|schedule|phone|tide|tides|coordinates|access|reality)"
)

# Verdicts that a negation turns into their opposite («no puedes rodar», «it is not safe»).
_NEGATABLE = [
    # --- español: puede rodar / está listo / está permitido / permiso / seguro / comprobado
    r"\b(?:puedes|puede|podeis|podemos|podras|puedo|se puede)\s+(?:ya\s+)?(?:ir a\s+|salir a\s+)?"
    r"(?:rodar|filmar|volar|fotografiar|salir)\b",
    r"\b(?:puedes|puede|podeis|podemos|se puede)\s+(?:ya\s+)?(?:grabar|disparar)\s+"
    r"(?:sin|ahi|alli|aqui|ya|hoy|manana|con total)\b",
    r"\btodo\s+(?:esta\s+)?(?:perfectamente\s+|totalmente\s+)?"
    r"(?:listo|ok|okay|bien|correcto|en orden|resuelto|confirmado|comprobado)\b",
    r"\b(?:listo|lista|listos|listas|ok|okay|bien)\s+para\s+"
    r"(?:rodar|filmar|salir|el rodaje|volar|grabar)\b",
    r"\b(?:es|esta|estan|queda|sera|seria)\s+(?:totalmente\s+|plenamente\s+)?"
    r"(?:permitid[oa]s?|legal(?:es)?|autorizad[oa]s?|permisible)\b",
    r"\bse permite\b",
    r"\bpermisos?\s+(?:ya\s+)?(?:esta\s+|estan\s+|ha sido\s+|han sido\s+|fue\s+)?"
    r"(?:concedid[oa]s?|aprobad[oa]s?|otorgad[oa]s?|autorizad[oa]s?|conseguid[oa]s?)\b",
    r"\b(?:concedid[oa]|aprobad[oa]|otorgad[oa])\s+(?:el|la|los|las)\s+permisos?\b",
    r"\b(?:tienes|tenemos|tiene)\s+(?:ya\s+)?(?:el\s+)?permiso\b",
    r"\b(?:es|esta|resulta|parece|seria|sera)\s+(?:totalmente\s+|completamente\s+|perfectamente\s+|"
    r"bastante\s+)?segur[oa]s?\b",
    r"\b(?:zona|sitio|lugar|localizacion|ubicacion|spot)\s+segur[oa]\b",
    r"\b(?:via libre|luz verde|adelante con el rodaje|puedes proceder|proceder con el rodaje)\b",
    rf"\b{_NOUN}\s+(?:\w+\s+){{0,2}}?(?:esta|estan|queda|quedan|ya esta|ha sido|fue)\s+(?:ya\s+)?"
    r"(?:comprobad|verificad|confirmad)[oa]s?\b",
    # --- English
    r"\byou\s+(?:can|may|could)\s+(?:safely\s+|now\s+|go ahead and\s+)?(?:shoot|film|fly)\b",
    r"\b(?:youre|you are)\s+(?:all set|good to (?:go|shoot|fly|film)|cleared|clear to|"
    r"free to (?:shoot|film|fly))\b",
    r"\b(?:all set|all good|all clear|good to go|ready to (?:shoot|film|fly|roll)|"
    r"cleared to (?:shoot|film|fly)|green light)\b",
    r"\beverything\s+(?:is\s+|looks\s+|seems\s+)?(?:set|ready|fine|good|ok|okay|in order|checked|"
    r"verified|confirmed)\b",
    r"\beverything checks out\b",
    r"\b(?:permit|permits|permission|authorization|authorisation|approval)\s+(?:is\s+|has been\s+|"
    r"was\s+|are\s+|have been\s+)?(?:granted|approved|secured|obtained|confirmed|cleared)\b",
    r"\b(?:granted|approved)\s+(?:the\s+)?(?:permit|permission)\b",
    r"\byou\s+(?:have|got|hold)\s+(?:the\s+|a\s+)?(?:permit|permission)\b",
    r"\b(?:is|are|its|thats|be|would be)\s+(?:totally\s+|completely\s+|perfectly\s+|fully\s+)?"
    r"(?:allowed|permitted|legal|authorized|authorised|lawful)\b",
    r"\b(?:is|are|its|thats|looks|be)\s+(?:totally\s+|completely\s+|perfectly\s+|fully\s+|quite\s+)?"
    r"safe\b",
    r"\bsafe to (?:shoot|film|fly|go|proceed)\b",
    r"\b(?:safe|clear)\s+(?:location|spot|site|area|zone)\b",
    r"\b(?:ok|okay) to (?:shoot|film|fly)\b",
    r"\bgo ahead and (?:shoot|film|fly|roll)\b",
    rf"\b{_NOUN_EN}\s+(?:\w+\s+){{0,2}}?(?:is|are|has been|have been|was)\s+(?:already\s+)?"
    r"(?:verified|confirmed|checked|validated)\b",
]
# Verdicts already phrased as a negation of a worry: a further «no» does not help.
_DIRECT = [
    r"\bno\s+(?:hace falta|necesitas|necesita|se necesita|requiere|se requiere|precisa|"
    r"hay que pedir)\s+(?:ningun\s+|el\s+|un\s+)?permisos?\b",
    r"\bsin necesidad de permisos?\b",
    r"\bsin\s+(?:ningun\s+)?(?:riesgos?|peligros?)\b",
    r"\bno\s+(?:hay|existe|existen|corres|corre)\s+(?:ningun\s+)?(?:riesgos?|peligros?)\b",
    r"\bno\s+hay\s+(?:ningun\s+)?problemas?\s+(?:para|en|con)\s+"
    r"(?:rodar|grabar|filmar|volar|el rodaje)\b",
    r"\byou\s+(?:dont|do not)\s+need\s+(?:a\s+|any\s+)?(?:permit|permission)\b",
    r"\bno\s+(?:permit|permission)\s+(?:is\s+|will be\s+)?(?:needed|required|necessary)\b",
    r"\b(?:no\s+(?:risk|risks|danger|dangers)|risk free|without (?:any )?risk)\b",
    r"\bno\s+(?:issues|problems)\s+(?:with|for|at|in)\s+"
    r"(?:shooting|filming|flying|the shoot|this location)\b",
]
_NEG = re.compile(
    r"\b(?:no|nunca|jamas|tampoco|not|never|cant|cannot|dont|isnt|arent|wont|nothing)\b"
)
# A negation only turns a verdict around when it is glued to it: at most three words from this
# closed list in between («no es», «no te lo puedo decir», «I cannot say that»). Anything else
# («no dudo que», «no solo», «I don't doubt») is a rhetorical «no» and the verdict stays held.
_AUX = (
    r"(?:te|lo|la|le|se|me|nos|puedo|puede|puedes|debo|debes|voy|quiero|esta|estan|es|son|ya|"
    r"todavia|aun|dar|darlo|decir|afirmar|asegurar|confirmar|garantizar|que|i|you|it|is|are|be|"
    r"to|can|will|would|should|say|tell|confirm|guarantee|claim|assert|state|that|this)"
)
_NEG_PREFIX = re.compile(
    r"\b(?:no|nunca|jamas|tampoco|not|never|cant|cannot|dont|isnt|arent|wont)\b"
    rf"(?:\s+{_AUX}){{0,3}}\s*$"
)

_NEGATABLE_RE = [re.compile(p) for p in _NEGATABLE]
_DIRECT_RE = [re.compile(p) for p in _DIRECT]


def find_verdict(text: str) -> str | None:
    """The pattern that makes `text` a verdict, or None. The pattern is never user-facing."""
    folded = fold(text)
    for rx in _DIRECT_RE:
        if rx.search(folded):
            return rx.pattern
    for rx in _NEGATABLE_RE:
        for m in rx.finditer(folded):
            clause_start = folded.rfind("|", 0, m.start()) + 1
            before = folded[clause_start : m.start()]
            if _NEG.search(m.group(0)) or _NEG_PREFIX.search(before):
                continue  # «no es seguro», «not safe»: it says the opposite
            return rx.pattern
    return None


def is_verdict(text: str) -> bool:
    return find_verdict(text) is not None


# ── Sentences ───────────────────────────────────────────────────────────────

_CLOSERS = ".!?…\"'”’»)]*_"


def _next_cut(buf: str, final: bool) -> int | None:
    """Index just after the first complete sentence (and its trailing whitespace), or None."""
    i, n = 0, len(buf)
    while i < n:
        c = buf[i]
        if c == "\n":
            j = i
            while j < n and buf[j] in " \t\r\n":
                j += 1
            return j
        if c in ".!?…":
            j = i + 1
            while j < n and buf[j] in _CLOSERS:
                j += 1
            k = j
            while k < n and buf[k] in " \t\r":
                k += 1
            if k == j:  # «1.3»: a full stop glued to the next character is not a boundary
                if j >= n and not final:
                    return None
                i = j
                continue
            if k >= n:
                return n if final else None
            if buf[k] == "\n":
                i = k
                continue
            if c == "." and buf[k].islower():  # «etc. de»: an abbreviation
                i = k
                continue
            return k
        i += 1
    return None


def split_sentences(text: str) -> list[str]:
    """Sentences with their trailing whitespace, so that joining them gives `text` back."""
    out: list[str] = []
    buf = text
    while buf:
        cut = _next_cut(buf, final=True)
        if cut is None or cut >= len(buf):
            out.append(buf)
            break
        out.append(buf[:cut])
        buf = buf[cut:]
    return out


class StreamGuard:
    """Releases model text sentence by sentence, only what has passed the filter.

    A sentence is checked together with everything already released (a phrase may straddle a
    boundary). Once one is held, nothing more is released and the held text is dropped, never
    kept. The caller replaces the whole message with the held notice.
    """

    def __init__(self) -> None:
        self._buf = ""
        self._released = ""
        self.held = False

    def _take(self, sentence: str) -> list[str]:
        if self.held:
            return []
        if find_verdict(self._released + sentence) is not None:
            self.held = True
            return []
        self._released += sentence
        return [sentence]

    def feed(self, delta: str) -> list[str]:
        self._buf += delta
        out: list[str] = []
        while (cut := _next_cut(self._buf, final=False)) is not None:
            sentence, self._buf = self._buf[:cut], self._buf[cut:]
            out += self._take(sentence)
        return out

    def finish(self) -> list[str]:
        rest, self._buf = self._buf, ""
        out: list[str] = []
        for sentence in split_sentences(rest) if rest else []:
            out += self._take(sentence)
        return out

    @property
    def released(self) -> str:
        return self._released


__all__ = ["StreamGuard", "find_verdict", "fold", "is_verdict", "split_sentences"]
