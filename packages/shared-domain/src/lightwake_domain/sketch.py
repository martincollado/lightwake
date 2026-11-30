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

# Ink colours: DESIGN.md token names (fg = black ink, destructive = red, info = blue, warn = amber).
InkColor = Literal["fg", "destructive", "info", "warn"]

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


class SketchContent(BaseModel):
    model_config = ConfigDict(extra="forbid")

    v: Literal[1]
    h: int = Field(default=750, ge=MIN_HEIGHT, le=MAX_HEIGHT)
    title: Annotated[str, Field(max_length=MAX_TITLE)] = ""
    strokes: list[Stroke] = Field(default_factory=list, max_length=MAX_STROKES)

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
    return model.model_dump(mode="json")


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
