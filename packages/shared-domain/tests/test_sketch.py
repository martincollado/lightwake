# SPDX-License-Identifier: AGPL-3.0-or-later
"""The hand-drawn sketch node: its content schema and limits, saving through the canvas service
(validated, audited, tells the project's viewers), the round trip through `view_canvas` (the MCP
reads the same) and its JSON Canvas fallback."""

import pytest
from sqlalchemy import select

from lightwake_domain import exchange
from lightwake_domain.enums import NodeKind, Role
from lightwake_domain.errors import ForbiddenError, ValidationError
from lightwake_domain.persistence.models import AuditEntry
from lightwake_domain.schemas import NodeIn
from lightwake_domain.services import canvas as canvas_svc
from lightwake_domain.services import open_exports
from lightwake_domain.sketch import (
    MAX_POINTS_PER_STROKE,
    MAX_STROKES,
    MAX_TOTAL_POINTS,
    validate_sketch_content,
)
from lightwake_domain.testing import grant_project


def _stroke(n: int = 3, color: str = "fg") -> dict:
    return {"c": color, "w": 4, "p": [v for i in range(n) for v in (i % 1000, 20 + i % 50, 50)]}


def _sketch(strokes: list[dict] | None = None, **extra) -> dict:
    return {"v": 1, "h": 750, "strokes": strokes if strokes is not None else [_stroke()], **extra}


def test_valid_content_is_kept_and_the_title_is_cleaned():
    out = validate_sketch_content(_sketch(title="  Pier\nplan "))
    assert out["title"] == "Pier plan"
    assert out["strokes"][0]["c"] == "fg"
    assert validate_sketch_content({"v": 1})["strokes"] == []  # an empty page is fine


@pytest.mark.parametrize(
    "content",
    [
        None,
        "text",
        {"strokes": []},  # no version
        {"v": 2},  # a version this code does not know
        _sketch(extra_field=1),  # unknown keys are refused
        _sketch([{"c": "#ff0000", "w": 4, "p": [1, 1, 1]}]),  # a colour is a token name
        _sketch([{"c": "fg", "w": 0, "p": [1, 1, 1]}]),
        _sketch([{"c": "fg", "w": 4, "p": [1, 1]}]),  # not a triple
        _sketch([{"c": "fg", "w": 4, "p": [1, 1, 1, 2]}]),
        _sketch([{"c": "fg", "w": 4, "p": [2000, 1, 1]}]),  # outside the space
        _sketch([{"c": "fg", "w": 4, "p": [1, 1, 101]}]),  # pressure above 100
        _sketch([{"c": "fg", "w": 4, "p": [1.5, 1, 1]}]),  # integers only
        _sketch([{"c": "fg", "w": 4, "p": [1, 1, 1], "x": 1}]),
        {"v": 1, "h": 10},
        _sketch(paper="#ffffff"),  # paper is a token name too
        _sketch(paper="sepia"),
        _sketch(texts=[{"x": 10, "y": 10, "s": 16, "c": "#fff", "t": "hi"}]),
        _sketch(texts=[{"x": 10, "y": 10, "s": 7, "t": "hi"}]),  # too small
        _sketch(texts=[{"x": 10, "y": 10, "s": 49, "t": "hi"}]),  # too big
        _sketch(texts=[{"x": 1001, "y": 10, "s": 16, "t": "hi"}]),  # outside the space
        _sketch(texts=[{"x": 10, "y": 10, "s": 16, "t": "   "}]),  # blank
        _sketch(texts=[{"x": 10, "y": 10, "s": 16, "t": "x" * 121}]),
        _sketch(texts=[{"x": 10, "y": 10, "s": 16, "t": "hi", "z": 1}]),
        _sketch(texts=[{"x": 1, "y": 1, "s": 16, "t": "a"}] * 61),
    ],
)
def test_malformed_content_is_refused(content):
    with pytest.raises(ValidationError):
        validate_sketch_content(content)


def test_texts_paper_and_the_new_inks_are_kept_and_old_sketches_still_load():
    out = validate_sketch_content(
        _sketch(
            [_stroke(3, "ok"), _stroke(3, "violet"), _stroke(3, "warn")],  # warn: legacy amber
            paper="ivory",
            texts=[{"x": 10, "y": 20, "s": 16, "c": "destructive", "t": "enter the boat\n6:40"}],
        )
    )
    assert out["paper"] == "ivory"
    assert out["texts"] == [
        {"x": 10, "y": 20, "s": 16, "c": "destructive", "t": "enter the boat 6:40"}
    ]
    old = validate_sketch_content(_sketch())  # written before texts and paper existed
    assert "paper" not in old and "texts" not in old  # defaults are not stored


def test_size_limits():
    validate_sketch_content(_sketch([_stroke(MAX_POINTS_PER_STROKE)]))
    with pytest.raises(ValidationError):
        validate_sketch_content(_sketch([_stroke(MAX_POINTS_PER_STROKE + 1)]))
    with pytest.raises(ValidationError):
        validate_sketch_content(_sketch([_stroke(2)] * (MAX_STROKES + 1)))
    per = MAX_POINTS_PER_STROKE
    with pytest.raises(ValidationError, match="points"):
        validate_sketch_content(_sketch([_stroke(per)] * (MAX_TOTAL_POINTS // per + 1)))


async def test_place_validates_and_the_view_round_trips(scope, owner, example_v0):
    content = _sketch([_stroke(4, "destructive"), _stroke(2, "info")], title="Pier")
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        with pytest.raises(ValidationError):
            await canvas_svc.place_nodes(
                s,
                owner,
                project.slug,
                [NodeIn(kind=NodeKind.SKETCH, content={"v": 1, "strokes": [{"c": "x"}]})],
            )
        [bare, drawn] = await canvas_svc.place_nodes(
            s,
            owner,
            project.slug,
            [NodeIn(kind=NodeKind.SKETCH), NodeIn(kind=NodeKind.SKETCH, content=content)],
        )
        assert bare.content is None
        assert (bare.width, bare.height) == (360, 298)  # a roomy page, not a 160x56 chip
        view = await canvas_svc.view_canvas(s, owner, project.slug)
    stored = next(n for n in view["nodes"] if n["id"] == str(drawn.id))
    assert stored["content"] == validate_sketch_content(content)


async def test_set_sketch_saves_audits_and_refuses_other_kinds(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        [sketch, note] = await canvas_svc.place_nodes(
            s,
            owner,
            project.slug,
            [NodeIn(kind=NodeKind.SKETCH), NodeIn(kind=NodeKind.NOTE, content={"text": "n"})],
        )
        node = await canvas_svc.set_sketch(s, owner, sketch.id, _sketch(title="v2"))
        assert node.content["title"] == "v2"
        again = await canvas_svc.set_sketch(s, owner, sketch.id, {"v": 1})  # last write wins
        assert again.content["strokes"] == []
        with pytest.raises(ValidationError):
            await canvas_svc.set_sketch(s, owner, note.id, _sketch())
        with pytest.raises(ValidationError):
            await canvas_svc.set_sketch(
                s, owner, sketch.id, _sketch([_stroke(2)] * (MAX_STROKES + 1))
            )
        actions = (
            (await s.execute(select(AuditEntry.action).where(AuditEntry.action.like("canvas.%"))))
            .scalars()
            .all()
        )
    assert actions.count("canvas.sketch_updated") == 2


async def test_a_viewer_cannot_draw(scope, owner, example_v0, member_of):
    viewer = await member_of(owner, Role.VIEWER, "v", projects=[])
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        [sketch] = await canvas_svc.place_nodes(
            s, owner, project.slug, [NodeIn(kind=NodeKind.SKETCH)]
        )
        await grant_project(s, owner, project.slug, viewer)
    async with scope(viewer) as s:
        with pytest.raises(ForbiddenError):
            await canvas_svc.set_sketch(s, viewer, sketch.id, _sketch())


async def test_json_canvas_says_what_the_sketch_is(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        await canvas_svc.place_nodes(
            s,
            owner,
            project.slug,
            [NodeIn(kind=NodeKind.SKETCH, content=_sketch(title="Pier plan"))],
        )
        doc = await open_exports.export_json_canvas(s, owner, project.slug)
    [node] = [n for n in doc["nodes"] if "Pier plan" in n.get("text", "")]
    assert node["type"] == "text"
    assert node["text"].endswith("(1)")
