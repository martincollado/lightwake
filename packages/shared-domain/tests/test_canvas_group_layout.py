# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Ordenar por tipo» and «Ordenar por etiquetas» (Pen E104): one framed column per group, nothing
overlaps, a node goes to the column of its first tag, «untagged» comes last, the frames hold only a
key and are reused, and a layout in another mode drops them."""

import random

import pytest
from sqlalchemy import select

from lightwake_domain.canvas_layout import (
    PART_PAD,
    UNTAGGED,
    Item,
    LayoutMode,
    Within,
    find_overlaps,
    group_order,
    inside,
    plan_layout,
)
from lightwake_domain.errors import NotFoundError
from lightwake_domain.persistence.models import CanvasNode, Shot
from lightwake_domain.schemas import NodeIn, NodeTagsIn, ProjectIn, normalize_tags
from lightwake_domain.services import canvas
from lightwake_domain.services import projects as svc

from .test_canvas_layout import random_board, seed


def _tagged_board(rnd: random.Random) -> list[Item]:
    items, _ = random_board(rnd)
    keys = ["tag:exteriores", "tag:amanecer", "tag:niebla", UNTAGGED]
    for i in items:
        if i.kind not in ("part", "group"):
            i.group = rnd.choice(keys)
    frames = {i.group for i in items if i.group}
    items += [Item(id=f"frame-{k}", kind="group", w=10, h=10, group=k) for k in sorted(frames)]
    return items


@pytest.mark.parametrize("within", list(Within))
def test_group_columns_never_overlap_and_each_frame_holds_its_group(within):
    rnd = random.Random(7)
    for _ in range(80):
        items = _tagged_board(rnd)
        plan = plan_layout(items, [], LayoutMode.TAGS, within=within)
        assert set(plan.boxes) == {i.id for i in items}
        assert find_overlaps(plan.boxes, plan.frames) == []
        by_id = {i.id: i for i in items}
        for fid, kids in plan.frames.items():
            frame = by_id[fid]
            assert sorted(kids) == sorted(
                i.id for i in items if i.kind not in ("part", "group") and i.group == frame.group
            )
            for k in kids:
                kb, fb = plan.boxes[k], plan.boxes[fid]
                assert inside(kb, fb) and kb.x >= fb.x + PART_PAD - 0.01


def test_tags_are_ordered_by_size_then_name_and_untagged_goes_last():
    one = [Item(id="x", kind="note", w=1, h=1)]
    members = {
        UNTAGGED: one * 9,
        "tag:niebla": one * 2,
        "tag:amanecer": one * 2,
        "tag:exteriores": one * 3,
    }
    assert group_order(LayoutMode.TAGS, members) == [
        "tag:exteriores",
        "tag:amanecer",
        "tag:niebla",
        UNTAGGED,
    ]
    kinds = {f"kind:{k}": one for k in ("note", "sketch", "image", "shot", "location")}
    assert group_order(LayoutMode.KINDS, kinds)[:3] == ["kind:shot", "kind:image", "kind:location"]


def test_within_orders_the_column():
    shots = [
        Item(id="b", kind="shot", w=220, h=200, part=1, order=2, start_s=1, x=0, y=900),
        Item(id="a", kind="shot", w=220, h=200, part=1, order=1, start_s=9, x=0, y=500),
        Item(id="c", kind="shot", w=220, h=200, part=2, order=1, start_s=5, x=0, y=100),
    ]
    for s in shots:
        s.group = "tag:luz"

    def column(within: Within) -> list[str]:
        plan = plan_layout([*shots], [], LayoutMode.TAGS, within=within)
        return sorted(plan.boxes, key=lambda k: plan.boxes[k].y)

    assert column(Within.CODE) == ["a", "b", "c"]
    assert column(Within.TIME) == ["b", "c", "a"]
    assert column(Within.AS_IS) == ["c", "a", "b"]


def test_tags_are_normalised():
    assert normalize_tags([" Luz  de DÍA ", "luz de día", "", "Niebla"]) == ["luz de día", "niebla"]
    with pytest.raises(ValueError):
        normalize_tags(["x" * 41])
    with pytest.raises(ValueError):
        normalize_tags([f"t{i}" for i in range(21)])


async def _frames(s) -> dict[str, CanvasNode]:
    nodes = (await s.execute(select(CanvasNode))).scalars()
    return {f: n for n in nodes if (f := canvas.frame_key(n))}


async def test_tagging_and_arranging_by_tags_through_the_service(scope, owner):
    async with scope(owner) as s:
        ref = await seed(s, owner)
        nodes = list((await s.execute(select(CanvasNode))).scalars())
        shots = [n for n in nodes if n.kind == "shot"][:4]
        notes = [n for n in nodes if n.kind == "note"][:2]
        await canvas.tag_nodes(s, owner, ref, [shots[0].id, shots[1].id], add=["Exteriores"])
        await canvas.tag_nodes(s, owner, ref, [shots[1].id], add=["niebla"])
        await canvas.tag_nodes(s, owner, ref, [n.id for n in notes], add=["niebla", "amanecer"])
        # the ones a node had keep their place; idempotent
        assert await canvas.tag_nodes(s, owner, ref, [shots[1].id], add=["exteriores"]) == 0
        assert shots[1].tags == ["exteriores", "niebla"]
        shot_count = len((await s.execute(select(Shot))).scalars().all())
        before = {n.id for n in (await s.execute(select(CanvasNode))).scalars()}

        assert await canvas.layout_canvas(s, owner, ref, LayoutMode.TAGS) == shot_count
        frames = await _frames(s)
        assert set(frames) == {"tag:exteriores", "tag:niebla", UNTAGGED}
        after = {n.id for n in (await s.execute(select(CanvasNode))).scalars()}
        assert after - before == {f.id for f in frames.values()}  # only its own frames are new
        for f in frames.values():
            assert f.content == {"group": canvas.frame_key(f)}  # a key, never a label or a count

        def box(n):
            return (float(n.x), float(n.y), float(n.width), float(n.height))

        ext, fog = frames["tag:exteriores"], frames["tag:niebla"]
        for n, frame in ((shots[0], ext), (shots[1], ext), (notes[0], fog), (notes[1], fog)):
            x, y, w, h = box(n)
            fx, fy, fw, fh = box(frame)
            assert fx < x and x + w < fx + fw and fy < y and y + h < fy + fh

        # a second run reuses the frames; another mode drops them
        ids = {k: f.id for k, f in frames.items()}
        await canvas.layout_canvas(s, owner, ref, LayoutMode.TAGS, within=Within.AS_IS)
        assert {k: f.id for k, f in (await _frames(s)).items()} == ids
        await canvas.layout_canvas(s, owner, ref, LayoutMode.KINDS)
        kinds = await _frames(s)
        assert {"kind:shot", "kind:note", "kind:image"} <= set(kinds)
        assert not set(ids.values()) & {f.id for f in kinds.values()}
        await canvas.layout_canvas(s, owner, ref, LayoutMode.PARTS)
        assert await _frames(s) == {}


async def test_grouping_creates_no_missing_shot_nodes(scope, owner):
    async with scope(owner) as s:
        p = await svc.create_project(s, owner, ProjectIn(title="Sin planos en el lienzo"))
        await canvas.place_nodes(s, owner, p.slug, [NodeIn(kind="note", content={"text": "a"})])
        from lightwake_domain.schemas import PartIn, ShotIn

        await svc.upsert_parts(s, owner, p.slug, [PartIn(order=1, name="Uno")])
        await svc.upsert_shots(s, owner, p.slug, [ShotIn(code="1.1", what="x")])
        await canvas.layout_canvas(s, owner, p.slug, LayoutMode.TAGS)
        kinds = [n.kind for n in (await s.execute(select(CanvasNode))).scalars()]
        assert sorted(kinds) == ["group", "note"]  # the off-board shot stays off the board


async def test_set_tags_is_exact_and_refuses_nodes_of_another_project(scope, owner):
    async with scope(owner) as s:
        a = await svc.create_project(s, owner, ProjectIn(title="A"))
        b = await svc.create_project(s, owner, ProjectIn(title="B"))
        (na,) = await canvas.place_nodes(
            s, owner, a.slug, [NodeIn(kind="note", tags=["Uno"], content={"text": "a"})]
        )
        (nb,) = await canvas.place_nodes(s, owner, b.slug, [NodeIn(kind="note")])
        assert na.tags == ["uno"]  # placed with its tags (undo puts a node back with them)
        assert await canvas.set_node_tags(s, owner, a.slug, [NodeTagsIn(id=na.id, tags=[])]) == 1
        assert na.tags == []
        with pytest.raises(NotFoundError):
            await canvas.set_node_tags(s, owner, a.slug, [NodeTagsIn(id=nb.id, tags=["x"])])
        view = await canvas.view_canvas(s, owner, a.slug)
        assert view["nodes"][0]["tags"] == []
