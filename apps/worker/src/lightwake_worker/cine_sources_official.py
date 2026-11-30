# SPDX-License-Identifier: AGPL-3.0-or-later
"""Official-source loaders for the cinematography corpus (ADR-030): EUR-Lex, BOE and agency web pages.

Every loader turns its document into the plain text the chunker expects: headings written as
`== Title ==` (level 1) / `=== Sub ===` (level 2), paragraphs separated by blank lines. The parsing
functions are pure (string in, string out) and the HTTP fetch lives in `cine_corpus`, so they are
unit-tested with small invented fixtures. Stdlib only (`html.parser`, `xml.etree`).
"""

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import date
from html.parser import HTMLParser
import re
import xml.etree.ElementTree as ET

MIN_CHARS = (
    300  # a page whose extracted main text is shorter is refused (nav-only, empty, error page)
)

# --------------------------------------------------------------------------------------------
# Minimal DOM on top of html.parser (the sources are XHTML or tag-soup HTML)
# --------------------------------------------------------------------------------------------

_VOID = {
    "br",
    "hr",
    "img",
    "col",
    "meta",
    "link",
    "input",
    "wbr",
    "source",
    "area",
    "base",
    "param",
}
_RAW = {"script", "style"}


@dataclass(eq=False)
class Node:
    tag: str
    attrs: dict[str, str] = field(default_factory=dict)
    children: list[Node | str] = field(default_factory=list)
    parent: Node | None = None

    @property
    def classes(self) -> set[str]:
        return set(self.attrs.get("class", "").split())

    def elements(self) -> Iterator[Node]:
        for c in self.children:
            if isinstance(c, Node):
                yield c

    def descendants(self) -> Iterator[Node]:
        for c in self.elements():
            yield c
            yield from c.descendants()


class _TreeBuilder(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.root = Node("#root")
        self._stack = [self.root]

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, {k: v or "" for k, v in attrs}, parent=self._stack[-1])
        self._stack[-1].children.append(node)
        if tag not in _VOID:
            self._stack.append(node)

    def handle_startendtag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        node = Node(tag, {k: v or "" for k, v in attrs}, parent=self._stack[-1])
        self._stack[-1].children.append(node)

    def handle_endtag(self, tag: str) -> None:
        for i in range(len(self._stack) - 1, 0, -1):
            if self._stack[i].tag == tag:
                del self._stack[i:]
                return

    def handle_data(self, data: str) -> None:
        self._stack[-1].children.append(data)


def parse_html(markup: str) -> Node:
    builder = _TreeBuilder()
    builder.feed(markup)
    builder.close()
    return builder.root


_SPACE = re.compile(r"\s+")
_MARKER = re.compile(r"[►▼]\s*[A-Z]\d{0,3}|◄")  # EUR-Lex amendment markers: ►M1, ▼B, ◄


def squash(text: str) -> str:
    return _SPACE.sub(" ", text.replace("\xa0", " ")).strip()


def text_of(node: Node, skip: set[str] | None = None) -> str:
    """Visible text of a node, whitespace-collapsed; `skip` is a set of class names to drop."""
    parts: list[str] = []

    def walk(n: Node) -> None:
        for c in n.children:
            if isinstance(c, str):
                parts.append(c)
                continue
            if c.tag in _RAW or c.tag in {"script", "style", "noscript"}:
                continue
            if skip and c.classes & skip:
                continue
            if c.tag == "br":
                parts.append(" ")
                continue
            walk(c)

    walk(node)
    return squash(_MARKER.sub("", "".join(parts)))


def _first(root: Node, pred) -> Node | None:  # type: ignore[no-untyped-def]
    for n in root.descendants():
        if pred(n):
            return n
    return None


def _join(blocks: list[str]) -> str:
    return "\n\n".join(b for b in blocks if b.strip()) + "\n"


# --------------------------------------------------------------------------------------------
# EUR-Lex (CELLAR XHTML)
# --------------------------------------------------------------------------------------------

EURLEX_ACCEPT = "application/xhtml+xml"
EURLEX_LANG = "spa"
_EL_SKIP_CLASSES = {"modref", "arrow", "footnote", "disclaimer", "reference", "hd-modifiers"}
_EL_SKIP_PREFIX = ("toc-", "hd-toc", "title-doc", "title-fam-member", "separator", "title-oj")
_EL_GROUP = re.compile(r"^title-(?:gr-seq-level|division)-(\d)$")


def eurlex_url(celex: str) -> str:
    return f"https://publications.europa.eu/resource/celex/{celex}"


def eurlex_permalink(celex: str) -> str:
    return f"https://eur-lex.europa.eu/legal-content/ES/TXT/?uri=CELEX:{celex}"


def eurlex_published(celex: str) -> date | None:
    """`02019R0947-20250501` -> 2025-05-01 (the consolidation date), None without a suffix."""
    m = re.search(r"-(\d{8})$", celex)
    if not m:
        return None
    s = m.group(1)
    return date(int(s[:4]), int(s[4:6]), int(s[6:]))


def _el_skipped(n: Node) -> bool:
    cs = n.classes
    if cs & _EL_SKIP_CLASSES:
        return True
    if any(c.startswith(_EL_SKIP_PREFIX) for c in cs):
        return True
    if n.tag in {"head", "script", "style"}:
        return True
    # footnote call-outs: <a href="#E0001" id="src.E0001"><span class="superscript">1</span></a>
    return n.tag == "a" and n.attrs.get("id", "").startswith("src.")


def eurlex_to_text(xhtml: str) -> str:
    root = parse_html(xhtml)
    body = _first(root, lambda n: n.tag == "body") or root
    out: list[str] = []
    state = {"annex": False}
    _el_walk(body, out, state)
    return _join(out)


def _el_clean(n: Node) -> str:
    """Text of a block with call-outs and markers removed."""
    parts: list[str] = []

    def walk(x: Node) -> None:
        for c in x.children:
            if isinstance(c, str):
                parts.append(c)
            elif not _el_skipped(c) and c.tag not in {"script", "style"}:
                if c.tag == "br":
                    parts.append(" ")
                else:
                    walk(c)

    walk(n)
    return squash(_MARKER.sub("", "".join(parts)))


_LABEL = re.compile(
    r"^\(?(?:\d+|[a-z]|[ivx]+)[).]?\)?$"
)  # "1)", "(2)", "a)", "iv)" in a two-column row
_EL_INLINE = {"span", "a", "sup", "sub", "em", "i", "b", "strong", "u", "small", "abbr"}
_EL_BLOCK = {"p", "div", "table", "ul", "ol", "li", "blockquote", "hr"}


def _el_has_block(n: Node) -> bool:
    return any(d.tag in _EL_BLOCK for d in n.descendants())


def _el_walk(node: Node, out: list[str], state: dict[str, bool]) -> None:
    items = [c for c in node.children if isinstance(c, Node) or c.strip()]
    i = 0
    group_level = 0  # consecutive group titles merge into one heading
    group_parts: list[str] = []
    buf: list[str] = []  # loose text and inline elements sitting directly in a container

    def flush_text() -> None:
        t = squash(_MARKER.sub("", "".join(buf)))
        buf.clear()
        if t:
            out.append(t)

    def flush_group() -> None:
        nonlocal group_level
        if group_parts:
            mark = "===" if state["annex"] else "=="
            out.append(f"{mark} {' — '.join(group_parts)} {mark}")
            group_parts.clear()
        group_level = 0

    def take_if(cls: str) -> Node | None:
        nonlocal i
        nxt = items[i] if i < len(items) else None
        if isinstance(nxt, Node) and cls in nxt.classes:
            i += 1
            return nxt
        return None

    while i < len(items):
        k = items[i]
        i += 1
        if isinstance(k, str):
            buf.append(k)
            continue
        if _el_skipped(k):
            continue
        if k.tag in _EL_INLINE and not _el_has_block(k):
            buf.append(_el_clean(k))
            continue
        flush_text()
        cs = k.classes
        gm = next((m for c in cs if (m := _EL_GROUP.match(c))), None)
        if gm:
            text = _el_clean(k)
            if text:
                level = int(gm.group(1))
                if group_parts and state["annex"] and group_level != level:
                    flush_group()
                group_level = level
                group_parts.append(text)
            continue
        flush_group()
        if "title-article-norm" in cs:
            nxt = take_if("eli-title")
            title = _el_clean(nxt) if nxt else ""
            head = _el_clean(k)
            out.append(f"== {head} — {title} ==" if title else f"== {head} ==")
        elif "title-annex-1" in cs:
            state["annex"] = True
            nxt = take_if("title-annex-2")
            title = _el_clean(nxt) if nxt else ""
            head = _el_clean(k)
            out.append(f"== {head} — {title} ==" if title else f"== {head} ==")
        elif "title-annex-2" in cs or "eli-title" in cs:
            text = _el_clean(k)
            if text:
                out.append(f"=== {text} ===")
        elif "grid-list" in cs:
            _el_list_item(k, out, state)
        elif k.tag == "table":
            _el_table(k, out, state)
        elif k.tag == "p":
            text = _el_clean(k)
            if text:
                out.append(text)
        elif k.tag in {"hr", "br"}:
            continue
        else:
            _el_walk(k, out, state)
    flush_text()
    flush_group()


def _el_list_item(item: Node, out: list[str], state: dict[str, bool]) -> None:
    label_node = _first(item, lambda n: "grid-list-column-1" in n.classes)
    body_node = _first(item, lambda n: "grid-list-column-2" in n.classes)
    label = _el_clean(label_node) if label_node else ""
    sub: list[str] = []
    if body_node is not None:
        _el_walk(body_node, sub, state)
    if not sub:
        if label:
            out.append(label)
        return
    sub[0] = f"{label} {sub[0]}".strip() if not sub[0].startswith("=") else sub[0]
    out.extend(sub)


def _el_table(table: Node, out: list[str], state: dict[str, bool]) -> None:
    for tr in (n for n in table.descendants() if n.tag == "tr"):
        cells = [c for c in tr.elements() if c.tag in {"td", "th"}]
        if any(_first(c, lambda n: n.tag == "table" or "grid-list" in n.classes) for c in cells):
            for c in cells:
                _el_walk(c, out, state)
            continue
        texts = [t for t in (_el_clean(c) for c in cells) if t]
        if not texts:
            continue
        two_col_label = len(texts) == 2 and bool(_LABEL.match(texts[0]))
        out.append(" ".join(texts) if two_col_label else " | ".join(texts))


# --------------------------------------------------------------------------------------------
# BOE (open-data API, consolidated legislation)
# --------------------------------------------------------------------------------------------

BOE_API = "https://www.boe.es/datosabiertos/api/legislacion-consolidada/id/{id}/{part}"
_BOE_SKIP_TYPES = {"firma", "nota_inicial", "nota_final"}
_BOE_HEAD_CLASSES = (
    "articulo",
    "libro",
    "titulo",
    "capitulo",
    "seccion",
    "subseccion",
    "anexo_num",
    "anexo_tit",
    "parte",
    "disposicion",
)
_BOE_SKIP_CLASSES = {"nota_pie", "imagen", "frame"}
_BOE_VALIDITY = re.compile(r"nulidad|anulad|derogad|deroga ", re.IGNORECASE)


def boe_permalink(boe_id: str) -> str:
    return f"https://www.boe.es/buscar/act.php?id={boe_id}"


def _xml_text(el: ET.Element) -> str:
    return squash("".join(el.itertext()))


def boe_metadata(xml: str) -> tuple[str, date | None]:
    """(title, update date) from the `/metadatos` response."""
    root = ET.fromstring(xml)
    title_el = root.find(".//titulo")
    title = _xml_text(title_el) if title_el is not None else ""
    stamp = root.findtext(".//fecha_actualizacion") or ""
    pub = None
    if re.match(r"\d{8}", stamp):
        pub = date(int(stamp[:4]), int(stamp[4:6]), int(stamp[6:8]))
    return title, pub


def boe_to_text(xml: str) -> str:
    root = ET.fromstring(xml)
    out: list[str] = []
    for bloque in root.iter("bloque"):
        tipo = bloque.get("tipo", "")
        versions = bloque.findall("version")
        if tipo in _BOE_SKIP_TYPES or not versions:
            continue
        version = versions[-1]  # the last one is the current text
        ps = [p for p in version.iter("p") if "".join(p.itertext()).strip()]
        head_parts: list[str] = []
        body: list[ET.Element] = []
        for p in ps:
            cls = p.get("class", "")
            if cls in _BOE_SKIP_CLASSES:
                # Footnotes go, except BOE's validity notes («Se declara la nulidad por Sentencia
                # del TS…», «derogado por…») under an article reduced to «(Anulado)»: kept, so the
                # corpus says the provision is void instead of silently dropping it.
                if cls == "nota_pie" and _BOE_VALIDITY.search("".join(p.itertext())):
                    body.append(p)
                continue
            is_head = cls.startswith(_BOE_HEAD_CLASSES) and not cls.startswith("parrafo")
            if is_head and (tipo != "precepto" or not head_parts):
                head_parts.append(_xml_text(p))
            else:
                body.append(p)
        if not head_parts:
            title = bloque.get("titulo", "")
            head_parts = ["Preámbulo"] if title.startswith("[preambulo") else [title]
        out.append(f"== {' — '.join(h.rstrip('.') for h in head_parts if h)} ==")
        out.extend(_boe_blocks(version, {id(p) for p in body}))
    return _join(out)


def _boe_blocks(version: ET.Element, wanted: set[int]) -> list[str]:
    """Paragraphs in document order (tables flattened row by row, captions first)."""
    blocks: list[str] = []

    def walk(el: ET.Element) -> None:
        for c in el:
            if c.tag == "table":
                blocks.extend(_boe_table(c))
            elif c.tag == "p":
                if id(c) in wanted:
                    t = _xml_text(c)
                    if t:
                        blocks.append(t)
            elif c.tag not in {"colgroup"}:
                walk(c)

    walk(version)
    return blocks


def _boe_table(table: ET.Element) -> list[str]:
    rows: list[str] = []
    cap = table.find("caption")
    if cap is not None and _xml_text(cap):
        rows.append(_xml_text(cap))
    for tr in table.iter("tr"):
        cells = [t for t in (_xml_text(c) for c in tr if c.tag in {"td", "th"}) if t]
        if cells:
            rows.append(" | ".join(cells))
    return rows


# --------------------------------------------------------------------------------------------
# Official web pages (Drupal sites: AESA, EASA)
# --------------------------------------------------------------------------------------------

_WEB_DROP_TAGS = {
    "nav",
    "header",
    "footer",
    "aside",
    "script",
    "style",
    "noscript",
    "form",
    "svg",
    "iframe",
    "button",
    "select",
    "dialog",
    "template",
}
_WEB_DROP_HINTS = (
    "breadcrumb",
    "cookie",
    "sidebar",
    "social",
    "share",
    "pager",
    "skip-link",
    "visually-hidden",
    "sr-only",
    "menu-toggle",
    "block-menu",
    "toolbar",
    "print-",
    "back-to-top",
    "ultima-modificacion",  # AESA "Última modificación" line (parsed into `published`)
    "badge",
    "magellan-menu",  # EASA in-page jump menu
    "magellan-container",
    "personalisation",
    "related-content",
    "easa-downloads",
)
_WEB_INLINE = {
    "a",
    "span",
    "strong",
    "em",
    "b",
    "i",
    "u",
    "small",
    "sup",
    "sub",
    "mark",
    "abbr",
    "code",
    "time",
    "label",
    "br",
    "font",
    "cite",
    "q",
}
_ES_MONTHS = {
    m: i + 1
    for i, m in enumerate(
        [
            "enero",
            "febrero",
            "marzo",
            "abril",
            "mayo",
            "junio",
            "julio",
            "agosto",
            "septiembre",
            "octubre",
            "noviembre",
            "diciembre",
        ]
    )
}
# AESA: "Última modificación: Viernes, 23 Enero 2026"
_WEB_UPDATED = re.compile(r"[ÚU]ltima modificaci[óo]n:\s*(?:\w+,\s*)?(\d{1,2})\s+(\w+)\s+(\d{4})")


_WEB_BLOCK = {
    "p",
    "div",
    "ul",
    "ol",
    "li",
    "table",
    "section",
    "article",
    "blockquote",
    "pre",
    "dl",
} | {f"h{i}" for i in range(1, 7)}


@dataclass(frozen=True)
class WebPage:
    h1: str
    text: str
    published: date | None


def _web_dropped(n: Node) -> bool:
    if n.tag in _WEB_DROP_TAGS:
        return True
    if n.attrs.get("hidden") is not None or n.attrs.get("aria-hidden") == "true":
        return True
    ident = (n.attrs.get("class", "") + " " + n.attrs.get("id", "")).lower()
    return any(h in ident for h in _WEB_DROP_HINTS)


def _web_main(root: Node) -> Node:
    pick = (
        lambda n: n.tag == "main",
        lambda n: n.attrs.get("role") == "main",
        lambda n: n.attrs.get("id") == "main-content" and bool(list(n.elements())),
        lambda n: any("region-content" in c for c in n.classes),
    )
    for pred in pick:
        n = _first(root, pred)
        if n is not None:
            return n
    return _first(root, lambda n: n.tag == "body") or root


def web_to_page(markup: str) -> WebPage:
    root = parse_html(markup)
    h1n = _first(root, lambda n: n.tag == "h1")
    h1 = text_of(h1n) if h1n is not None else ""
    main = _web_main(root)
    out: list[str] = []
    _web_walk(main, out)
    text = _join(_resolve_headings(_drop_empty_headings(out)))
    published = None
    m = _WEB_UPDATED.search(text_of(main))
    if m and (month := _ES_MONTHS.get(m.group(2).lower())):
        try:
            published = date(int(m.group(3)), month, int(m.group(1)))
        except ValueError:
            published = None
    return WebPage(h1=h1, text=text, published=published)


_HEAD_MARK = "\x00"


def _resolve_headings(blocks: list[str]) -> list[str]:
    """Placeholders `\\x00N\\x00text` (an hN) -> `== t ==` for the page's top level, `=== t ===` below."""
    levels = [int(b[1]) for b in blocks if b.startswith(_HEAD_MARK)]
    top = min(levels, default=2)
    out: list[str] = []
    for b in blocks:
        if b.startswith(_HEAD_MARK):
            mark = "==" if int(b[1]) == top else "==="
            out.append(f"{mark} {b[3:]} {mark}")
        else:
            out.append(b)
    return out


def _drop_empty_headings(blocks: list[str]) -> list[str]:
    """Remove a heading placeholder with no body before the next heading of the same or higher level."""

    def level(b: str) -> int:  # hN -> N, 0 for a paragraph
        return int(b[1]) if b.startswith(_HEAD_MARK) else 0

    kept: list[str] = []
    for i, b in enumerate(blocks):
        lv = level(b)
        if lv:
            nxt = blocks[i + 1] if i + 1 < len(blocks) else None
            if nxt is None or (level(nxt) and level(nxt) <= lv):
                continue
        kept.append(b)
    return kept


def _web_walk(node: Node, out: list[str]) -> None:
    buf: list[str] = []

    def flush() -> None:
        t = squash("".join(buf))
        buf.clear()
        if t:
            out.append(t)

    for c in node.children:
        if isinstance(c, str):
            buf.append(c)
            continue
        if _web_dropped(c):
            continue
        if c.tag in _WEB_INLINE and not any(d.tag in _WEB_BLOCK for d in c.descendants()):
            buf.append(" " if c.tag == "br" else text_of(_strip(c)))
            continue
        flush()
        if c.tag == "h1":
            continue
        if c.tag in {"h2", "h3", "h4", "h5", "h6"}:
            t = text_of(_strip(c))
            if t:
                out.append(f"{_HEAD_MARK}{c.tag[1]}{_HEAD_MARK}{t}")
        elif c.tag == "table":
            _web_table(c, out)
        elif c.tag == "li":
            _web_li(c, out)
        elif c.tag == "p":
            t = text_of(_strip(c))
            if t:
                out.append(t)
        else:
            _web_walk(c, out)
    flush()


def _strip(n: Node) -> Node:
    """A copy of `n` without dropped descendants (so text_of ignores hidden/cookie bits)."""

    def clone(x: Node, parent: Node | None) -> Node:
        y = Node(x.tag, dict(x.attrs), parent=parent)
        for c in x.children:
            if isinstance(c, str):
                y.children.append(c)
            elif not _web_dropped(c):
                y.children.append(clone(c, y))
        return y

    return clone(n, None)


def _web_li(li: Node, out: list[str]) -> None:
    inline = Node("li", dict(li.attrs))
    nested: list[Node] = []
    for c in li.children:
        if isinstance(c, Node) and c.tag in {"ul", "ol"}:
            nested.append(c)
        elif isinstance(c, Node) and _web_dropped(c):
            continue
        else:
            inline.children.append(c)
    t = text_of(_strip(inline))
    if t:
        out.append(f"- {t}")
    for n in nested:
        _web_walk(n, out)


def _web_table(table: Node, out: list[str]) -> None:
    for tr in (n for n in table.descendants() if n.tag == "tr"):
        cells = [c for c in tr.elements() if c.tag in {"td", "th"}]
        texts = [t for t in (text_of(_strip(c)) for c in cells) if t]
        if texts:
            out.append(" | ".join(texts))


def require_min_text(key: str, text: str) -> str:
    if len(text.strip()) < MIN_CHARS:
        raise LookupError(
            f"{key}: main text is only {len(text.strip())} characters (under {MIN_CHARS})"
        )
    return text


# ── EASA Easy Access Rules, machine-readable XML (AMC and GM) ────────────────
#
# The export is a Word flat-OPC package: `/customXml/item*.xml` carries an `er:toc` with one
# `er:topic` per rule (sdt-id, source-title, TypeOfContent), and `/word/document.xml` wraps each
# topic's paragraphs in a `w:sdt` whose `w:alias` is "topic" and whose `w:id` is that sdt-id. Only
# AMC and GM are kept: the implementing and delegated rules themselves come in Spanish from EUR-Lex.

_W = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"
_PKG = "{http://schemas.microsoft.com/office/2006/xmlPackage}"
_ER = "{http://www.easa.europa.eu/erules-export}"
EAR_MAX_XML_BYTES = 200 * 1024 * 1024  # the UAS export is ~24 MB; anything far bigger is refused
EAR_KEEP = ("AMC", "GM")


@dataclass(frozen=True)
class EarTopic:
    title: str
    kind: str  # "AMC to IR (...)", "GM to IR (...)", "IR (...)", ...


def _w_text(p: ET.Element) -> str:
    parts: list[str] = []
    for el in p.iter():
        if el.tag == f"{_W}t" and el.text:
            parts.append(el.text)
        elif el.tag in (f"{_W}tab", f"{_W}br"):
            parts.append(" ")
    return squash("".join(parts))


def ear_topics(root: ET.Element) -> dict[str, EarTopic]:
    return {
        t.get("sdt-id", ""): EarTopic(squash(t.get("source-title", "")), t.get("TypeOfContent", ""))
        for t in root.iter(f"{_ER}topic")
    }


def _sdt_id(sdt: ET.Element) -> tuple[str | None, str | None]:
    pr = sdt.find(f"{_W}sdtPr")
    if pr is None:
        return None, None
    alias, ident = pr.find(f"{_W}alias"), pr.find(f"{_W}id")
    return (
        alias.get(f"{_W}val") if alias is not None else None,
        ident.get(f"{_W}val") if ident is not None else None,
    )


def _ear_blocks(content: ET.Element, out: list[str]) -> None:
    """Paragraphs and flattened tables of one topic, not descending into nested topics."""
    for el in content:
        if el.tag == f"{_W}p":
            t = _w_text(el)
            if t:
                out.append(t)
        elif el.tag == f"{_W}tbl":
            for tr in el.iter(f"{_W}tr"):
                cells = [_w_text(tc) for tc in tr.iter(f"{_W}tc")]
                row = " | ".join(c for c in cells if c)
                if row:
                    out.append(row)
        elif el.tag == f"{_W}sdt":
            alias, _ = _sdt_id(el)
            inner = el.find(f"{_W}sdtContent")
            if alias != "topic" and inner is not None:  # e.g. the "Regulatory source" field
                _ear_blocks(inner, out)


def ear_to_text(xml: bytes, keep: tuple[str, ...] = EAR_KEEP) -> str:
    """`== AMC1 UAS.OPEN.020 … ==` + its text for every kept topic, in document order."""
    root = ET.fromstring(xml)
    topics = ear_topics(root)
    body = None
    for part in root.iter(f"{_PKG}part"):
        if part.get(f"{_PKG}name") == "/word/document.xml":
            body = part.find(f".//{_W}body")
    if body is None:
        raise LookupError("no /word/document.xml body in the Easy Access Rules export")
    out: list[str] = []
    for sdt in body.iter(f"{_W}sdt"):
        alias, ident = _sdt_id(sdt)
        topic = topics.get(ident or "")
        if alias != "topic" or topic is None or not topic.kind.startswith(keep):
            continue
        content = sdt.find(f"{_W}sdtContent")
        if content is None:
            continue
        blocks: list[str] = []
        _ear_blocks(content, blocks)
        if blocks and squash(blocks[0]) == topic.title:
            blocks = blocks[1:]  # the topic's own heading paragraph
        if blocks:
            out.append(f"== {topic.title} ==")
            out.extend(blocks)
    return _join(out)


def ear_published(xml_head: bytes) -> date | None:
    m = re.search(rb'pub-time="(\d{4}-\d{2}-\d{2})', xml_head[:5000])
    return date.fromisoformat(m.group(1).decode()) if m else None
