# SPDX-License-Identifier: AGPL-3.0-or-later
"""Section-aware chunking with overlap (ADR-030). Pure and synchronous.

Input is plain text with headings in MediaWiki (`== Title ==`) or Markdown (`## Title`) form, which
is what the MediaWiki `extracts` API (explaintext, exsectionformat=wiki) and our own notes give.
A chunk never crosses a section: its `section` is the heading path ("Técnica › Exposición") and the
section title is also prepended to the embedded text, so a short paragraph keeps its context.
Within a section, paragraphs are packed up to `max_chars`; the next chunk starts with the last
`overlap` characters of the previous one (cut at a word boundary). A paragraph longer than
`max_chars` is split at sentence ends. ~1000 characters is ~250 tokens, well under E5's 512.

Reference-only sections (references, see also, external links, bibliography, notes) are dropped:
they are lists of citations, not knowledge, and would only add noise to the search.
"""

from dataclasses import dataclass
import re

CHUNKER_VERSION = 1
MAX_CHARS = 1000
OVERLAP = 150
MIN_CHARS = 40  # shorter leftovers (a lone caption) are dropped

_WIKI_HEADING = re.compile(r"^(={2,6})\s*(.+?)\s*\1\s*$")
_MD_HEADING = re.compile(r"^(#{1,6})\s+(.+?)\s*#*\s*$")
_SENTENCE_END = re.compile(r"(?<=[.!?…])\s+")
SKIPPED_SECTIONS = {
    "referencias",
    "notas",
    "notas y referencias",
    "véase también",
    "vease tambien",
    "enlaces externos",
    "bibliografía",
    "bibliografia",
    "fuentes",
    "lecturas adicionales",
    "references",
    "notes",
    "see also",
    "external links",
    "bibliography",
    "further reading",
    "sources",
    "citations",
}


@dataclass(frozen=True)
class Chunk:
    ordinal: int
    section: str | None
    body: str

    def embedding_text(self, title: str) -> str:
        head = f"{title} › {self.section}" if self.section else title
        return f"{head}\n{self.body}"


def _heading(line: str) -> tuple[int, str] | None:
    if m := _WIKI_HEADING.match(line):
        return len(m.group(1)) - 1, m.group(2)  # "==" is level 1 under the page title
    if m := _MD_HEADING.match(line):
        return len(m.group(1)), m.group(2)
    return None


def _sections(text: str) -> list[tuple[str | None, list[str]]]:
    """[(heading path, paragraphs)] in document order; skipped sections and their children drop."""
    out: list[tuple[str | None, list[str]]] = [(None, [])]
    path: list[tuple[int, str]] = []
    skip_level: int | None = None
    para: list[str] = []

    def flush() -> None:
        if para:
            joined = " ".join(" ".join(para).split())
            if joined and skip_level is None:
                out[-1][1].append(joined)
            para.clear()

    for raw in text.splitlines():
        line = raw.strip()
        h = _heading(line)
        if h:
            flush()
            level, title = h
            if skip_level is not None and level <= skip_level:
                skip_level = None
            path = [(lv, t) for lv, t in path if lv < level] + [(level, title)]
            if skip_level is None and title.strip().lower() in SKIPPED_SECTIONS:
                skip_level = level
            out.append((" › ".join(t for _, t in path), []))
        elif not line:
            flush()
        else:
            para.append(line)
    flush()
    return [(s, ps) for s, ps in out if ps]


def _split_long(paragraph: str, max_chars: int) -> list[str]:
    if len(paragraph) <= max_chars:
        return [paragraph]
    pieces: list[str] = []
    current = ""
    for sentence in _SENTENCE_END.split(paragraph):
        while len(sentence) > max_chars:  # a "sentence" with no end: hard cut at a space
            cut = sentence.rfind(" ", 0, max_chars)
            cut = cut if cut > max_chars // 2 else max_chars
            pieces.append((current + " " + sentence[:cut]).strip() if current else sentence[:cut])
            current, sentence = "", sentence[cut:].strip()
        if current and len(current) + 1 + len(sentence) > max_chars:
            pieces.append(current)
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current:
        pieces.append(current)
    return pieces


def _tail(text: str, overlap: int) -> str:
    if overlap <= 0 or len(text) <= overlap:
        return text if overlap > 0 else ""
    tail = text[-overlap:]
    space = tail.find(" ")
    return tail[space + 1 :] if 0 <= space < len(tail) - 1 else tail


def chunk_text(
    text: str, *, max_chars: int = MAX_CHARS, overlap: int = OVERLAP, min_chars: int = MIN_CHARS
) -> list[Chunk]:
    """`min_chars` drops tiny leftovers of long documents; a personal note keeps everything (1)."""
    if overlap >= max_chars:
        raise ValueError("overlap must be smaller than max_chars")
    chunks: list[Chunk] = []
    for section, paragraphs in _sections(text):
        pieces = [p for para in paragraphs for p in _split_long(para, max_chars - overlap)]
        current = ""
        fresh = False  # does `current` hold anything beyond the overlap carried over?
        for piece in pieces:
            if current and len(current) + 2 + len(piece) > max_chars:
                if fresh:
                    chunks.append(Chunk(len(chunks), section, current))
                current = f"{_tail(current, overlap)}\n\n{piece}".strip()
            else:
                current = f"{current}\n\n{piece}".strip()
            fresh = True
        if fresh and len(current) >= min_chars:
            chunks.append(Chunk(len(chunks), section, current))
    return chunks
