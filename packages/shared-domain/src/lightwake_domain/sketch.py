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

_CONTROL = re.compile(r"[\x00-\x1f\x7f]")


class Stroke(BaseModel):
    model_config = ConfigDict(extra="forbid")

    c: InkColor = "fg"
    w: int = Field(default=4, ge=1, le=MAX_PEN_WIDTH)  # pen width in space units
    p: list[int] = Field(min_length=3, max_length=3 * MAX_POINTS_PER_STROKE)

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
    # The defaults are not stored: a sketch without texts and on the default paper is stored exactly
    # as it was before those fields existed.
    if out["paper"] == "paper":
        del out["paper"]
    if not out["texts"]:
        del out["texts"]
    return out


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
