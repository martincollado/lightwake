# SPDX-License-Identifier: AGPL-3.0-or-later
"""The content of a hand-drawn sketch node (README §11, phase 7).

A sketch is data, not an image: strokes in a virtual space `SPACE_WIDTH` wide and `h` high, so the
drawing scales with the node box. Every point is three integers `x, y, pressure` in one flat list
(`p`), which keeps a stroke small in JSONB. Colours are DESIGN.md token names, never hexadecimal,
so the sketch follows the themes of the web and the guide. The canvas stays layout only
(ADR-008): a sketch holds no domain data.

`validate_sketch_content` is the one gate: the API, the MCP and the proposals all go through the
services, and the services call it. Size limits protect the row and the refetch path; the web
client decimates and stops at the same limits, so a drawing is never lost to a refusal.
"""

import re
from typing import Annotated, Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator
from pydantic import ValidationError as PydanticValidationError

from lightwake_domain.errors import ValidationError

SKETCH_VERSION = 1
SPACE_WIDTH = 1000
MIN_HEIGHT = 100
MAX_HEIGHT = 4000
MAX_STROKES = 400
MAX_POINTS_PER_STROKE = 1500
MAX_TOTAL_POINTS = 20000
MAX_TITLE = 80
MAX_PEN_WIDTH = 40
PRESSURE_MAX = 100
MAX_TEXTS = 60
MAX_TEXT_CHARS = 120
MIN_TEXT_SIZE = 8
MAX_TEXT_SIZE = 48

# Ink colours: the sketch tokens of DESIGN.md (fg = black, destructive = red, info = blue, ok = green,
# violet). `warn` (amber) is no longer offered but old strokes keep it, so it stays valid.
InkColor = Literal["fg", "destructive", "info", "ok", "violet", "warn"]
# Paper tokens (DESIGN.md): the default is `paper`.
PaperName = Literal["paper", "ivory", "blue", "grey"]
# The set of colours the tokens paint with (DESIGN.md, "Estilos del boceto"): classic (the first
# palette), notebook (deeper inks on lighter paper) and slate (dark paper, light inks). Absent means
# "follow the theme" (notebook in light, slate in dark) and is not stored.
SketchStyle = Literal["classic", "notebook", "slate"]
# What drew a stroke (DESIGN.md, "Herramientas del boceto"). Absent is the pen, as every stroke drawn
# before this field existed: pencil (thin, a little transparent), marker (even width), highlighter
# (wide, translucent, under the rest) and shape (a line, arrow, box or ellipse: an even polyline, the
# only kind that may close on itself). The points are the same x, y, pressure triples for all of them,
# so a reader that does not know the field still draws the stroke, just as a pen.
StrokeTool = Literal["pencil", "marker", "highlighter", "shape"]

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class Stroke(BaseModel):
    model_config = ConfigDict(extra="forbid")

    c: InkColor = "fg"
    w: int = Field(default=4, ge=1, le=MAX_PEN_WIDTH)  # pen width in space units
    p: list[int] = Field(min_length=3, max_length=3 * MAX_POINTS_PER_STROKE)
    t: StrokeTool | None = None  # the pen when absent (never stored)

    @field_validator("p")
    @classmethod
    def _points(cls, p: list[int]) -> list[int]:
        if len(p) % 3:
            raise ValueError("points are x, y, pressure triples")
        for i in range(0, len(p), 3):
            if not (0 <= p[i] <= SPACE_WIDTH) or not (0 <= p[i + 1] <= MAX_HEIGHT):
                raise ValueError("a point lies outside the sketch space")
            if not (0 <= p[i + 2] <= PRESSURE_MAX):
                raise ValueError("pressure is 0..100")
        return p


class Text(BaseModel):
    """One line of text: its top-left corner in the sketch space, the size the person sees (the
    editor's A-/A+ number) and the ink token."""

    model_config = ConfigDict(extra="forbid")

    x: int = Field(ge=0, le=SPACE_WIDTH)
    y: int = Field(ge=0, le=MAX_HEIGHT)
    s: int = Field(default=16, ge=MIN_TEXT_SIZE, le=MAX_TEXT_SIZE)
    c: InkColor = "fg"
    t: Annotated[str, Field(min_length=1, max_length=MAX_TEXT_CHARS)]

    @field_validator("t")
    @classmethod
    def _text(cls, t: str) -> str:
        t = _CONTROL.sub(" ", t)
        if not t.strip():
            raise ValueError("a text is not empty")
        return t


class SketchContent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    v: Literal[1]
    h: int = Field(default=750, ge=MIN_HEIGHT, le=MAX_HEIGHT)
    title: Annotated[str, Field(max_length=MAX_TITLE)] = ""
    strokes: list[Stroke] = Field(default_factory=list, max_length=MAX_STROKES)
    # Added later under the same version: an old sketch has neither, and old readers ignore them.
    paper: PaperName = "paper"
    texts: list[Text] = Field(default_factory=list, max_length=MAX_TEXTS)
    style: SketchStyle | None = None

    @field_validator("title")
    @classmethod
    def _title(cls, title: str) -> str:
        return _CONTROL.sub(" ", title).strip()


def validate_sketch_content(content: Any) -> dict[str, Any]:
    """The cleaned content of a sketch node, or a `ValidationError` naming what is wrong."""
    if not isinstance(content, dict):
        raise ValidationError("a sketch needs an object as content", kind="sketch")
    try:
        model = SketchContent.model_validate(content)
    except PydanticValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(x) for x in first["loc"])
        raise ValidationError(
            f"invalid sketch content: {where}: {first['msg']}", kind="sketch"
        ) from exc
    total = sum(len(s.p) // 3 for s in model.strokes)
    if total > MAX_TOTAL_POINTS:
        raise ValidationError(
            f"a sketch holds at most {MAX_TOTAL_POINTS} points (got {total})", kind="sketch"
        )
    out = model.model_dump(mode="json")
    out["strokes"] = [_stroke_out(s) for s in model.strokes]
    # The defaults are not stored: a sketch without texts and on the default paper is stored exactly
    # as it was before those fields existed.
    if out["paper"] == "paper":
        del out["paper"]
    if not out["texts"]:
        del out["texts"]
    if out["style"] is None:
        del out["style"]
    return out


class SketchChange(BaseModel):
    """What one editor changed since the drawing it last got from the server.

    Strokes never change once drawn and a text is replaced whole, so an item is known by its value:
    `add_*` are items to have, `remove_*` items to drop (every equal copy). Title, paper and height
    and style are sent only when changed, and the last one sent wins. Applied to what is stored NOW, two
    people drawing at once both keep their strokes; an eraser only takes what its person saw.
    """

    model_config = ConfigDict(extra="forbid")

    add_strokes: list[Stroke] = Field(default_factory=list, max_length=MAX_STROKES)
    remove_strokes: list[Stroke] = Field(default_factory=list, max_length=MAX_STROKES)
    add_texts: list[Text] = Field(default_factory=list, max_length=MAX_TEXTS)
    remove_texts: list[Text] = Field(default_factory=list, max_length=MAX_TEXTS)
    title: Annotated[str, Field(max_length=MAX_TITLE)] | None = None
    paper: PaperName | None = None
    style: SketchStyle | None = None
    h: int | None = Field(default=None, ge=MIN_HEIGHT, le=MAX_HEIGHT)


def parse_sketch_change(change: Any) -> SketchChange:
    """The change an editor sent, or a `ValidationError` naming what is wrong."""
    if not isinstance(change, dict):
        raise ValidationError("a sketch change needs an object", kind="sketch")
    try:
        return SketchChange.model_validate(change)
    except PydanticValidationError as exc:
        first = exc.errors()[0]
        where = ".".join(str(x) for x in first["loc"])
        raise ValidationError(
            f"invalid sketch change: {where}: {first['msg']}", kind="sketch"
        ) from exc


def _stroke_out(stroke: Stroke) -> dict[str, Any]:
    """A stroke as stored: the pen (no `t`) is stored as it always was, so an item is known by the
    same value whether or not its writer knew of `t`."""
    out = stroke.model_dump(mode="json")
    if out["t"] is None:
        del out["t"]
    return out


def keep_stroke_tools(stored: Any, content: Any) -> Any:
    """`content` (a whole drawing about to replace `stored`) with the tool put back on every stroke
    that comes without one but is stored with one, same colour, width and points. An app that does
    not know `t` drops it on load and saves the drawing whole; this keeps a marker a marker."""
    if not isinstance(stored, dict) or not isinstance(content, dict):
        return content
    tools: dict[tuple[Any, ...], Any] = {}
    for s in stored.get("strokes") or []:
        if isinstance(s, dict) and s.get("t") is not None and isinstance(s.get("p"), list):
            tools[(s.get("c", "fg"), s.get("w", 4), tuple(s["p"]))] = s["t"]
    incoming = content.get("strokes")
    if not tools or not isinstance(incoming, list):
        return content
    strokes = []
    for s in incoming:
        if isinstance(s, dict) and "t" not in s and isinstance(s.get("p"), list):
            t = tools.get((s.get("c", "fg"), s.get("w", 4), tuple(s["p"])))
            if t is not None:
                s = {**s, "t": t}
        strokes.append(s)
    return {**content, "strokes": strokes}


def _key(item: dict[str, Any]) -> tuple[Any, ...]:
    return tuple((k, tuple(v) if isinstance(v, list) else v) for k, v in sorted(item.items()))


def _merge_items(
    stored: list[dict[str, Any]], add: list[dict[str, Any]], remove: list[dict[str, Any]]
) -> list[dict[str, Any]]:
    gone = {_key(i) for i in remove}
    kept = [i for i in stored if _key(i) not in gone]
    have = {_key(i) for i in kept}
    for item in add:
        k = _key(item)
        if k not in have:  # a retried save adds nothing twice
            kept.append(item)
            have.add(k)
    return kept


def merge_sketch(stored: Any, change: SketchChange) -> dict[str, Any]:
    """`change` applied to the stored content (anything unreadable counts as an empty page). The
    result goes through `validate_sketch_content`, so the limits hold for the merged drawing too."""
    try:
        base = validate_sketch_content(stored) if stored is not None else None
    except ValidationError:
        base = None
    current = SketchContent.model_validate(base or {"v": SKETCH_VERSION}).model_dump(mode="json")
    dump = lambda items: [i.model_dump(mode="json") for i in items]  # noqa: E731
    strokes = lambda items: [_stroke_out(i) for i in items]  # noqa: E731
    current["strokes"] = _merge_items(
        strokes(SketchContent.model_validate(current).strokes),
        strokes(change.add_strokes),
        strokes(change.remove_strokes),
    )
    current["texts"] = _merge_items(
        current["texts"], dump(change.add_texts), dump(change.remove_texts)
    )
    if change.title is not None:
        current["title"] = change.title
    if change.paper is not None:
        current["paper"] = change.paper
    if change.style is not None:
        current["style"] = change.style
    if change.h is not None:
        current["h"] = change.h
    return validate_sketch_content(current)


def sketch_summary(content: Any) -> tuple[str, int]:
    """Title and stroke count of stored content, tolerant of anything (for exports and labels)."""
    if not isinstance(content, dict):
        return "", 0
    title = content.get("title")
    strokes = content.get("strokes")
    return (
        title if isinstance(title, str) else "",
        len(strokes) if isinstance(strokes, list) else 0,
    )
