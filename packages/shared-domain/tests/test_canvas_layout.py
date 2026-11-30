# SPDX-License-Identifier: AGPL-3.0-or-later
"""The layout engine's guarantee: after ANY mode, no two boxes intersect (except a shot inside its
own part frame) and every frame holds its shots with padding. Checked on a realistic seeded
project through the service, and on random sizes through the pure engine."""

import itertools
import random

import pytest
from sqlalchemy import select

from lightwake_domain.canvas_layout import (
    CHIP,
    PART_PAD,
    SHOT_H,
    Box,
    Edge,
    Item,
    LayoutMode,
    estimate_size,
    find_overlaps,
    free_spot,
    inside,
    overlap,
    plan_layout,
)
from lightwake_domain.enums import EdgeKind
from lightwake_domain.persistence.models import CanvasNode
from lightwake_domain.schemas import (
    EdgeIn,
    LocationIn,
    NodeIn,
    PartIn,
    PermitIn,
    ProjectIn,
    ShotIn,
    VoiceBlockIn,
)
from lightwake_domain.services import canvas
from lightwake_domain.services import projects as svc

MODES = [LayoutMode.PARTS, LayoutMode.TIME, LayoutMode.SITES, LayoutMode.GRID]
LONG = "Gaviotas siguiendo a la barca de vuelta, contraluz total, casi siluetas " * 3


async def seed(s, owner) -> str:
    """4 parts, 30 shots of mixed text length, 6 notes, 5 references, 3 places, 2 permits."""
    p = await svc.create_project(s, owner, ProjectIn(title="Layout"))
    ref = p.slug
    await svc.upsert_parts(s, owner, ref, [PartIn(order=i, name=f"Part {i}") for i in range(1, 5)])
    places = ["Muelle", "Lonja", "Faro"]
    await svc.upsert_locations(s, owner, ref, [LocationIn(name=n) for n in places])
    await svc.upsert_permits(
        s, owner, ref, [PermitIn(entity="Imagen"), PermitIn(entity="Drones", kind="drone")]
    )
    await svc.upsert_voice_blocks(s, owner, ref, [VoiceBlockIn(code="V1", text=LONG)])
    counts, n, shots = [8, 9, 7, 6], 0, []
    for part, cnt in enumerate(counts, 1):
        for j in range(1, cnt + 1):
            n += 1
            shots.append(
                ShotIn(
                    code=f"{part}.{j}",
                    what=LONG[: 20 + (n * 37) % 190],
                    locations=[places[n % 3]],
                    permits=["Imagen"] if n == 3 else ["Drones"] if n == 5 else None,
                    voice_block="V1" if n == 2 else None,
                    start_s=n * 4,
                )
            )
    await svc.upsert_shots(s, owner, ref, shots)
    rnd = random.Random(3)
    refs = [("location", x) for x in places] + [("permit", "Imagen"), ("permit", "Drones")]
    refs.append(("voice_block", "V1"))
    await canvas.place_nodes(s, owner, ref, [NodeIn(kind=k, ref=r, x=0, y=0) for k, r in refs])
    await canvas.layout_canvas(s, owner, ref, LayoutMode.PARTS)  # the old state: shots placed
    shot_nodes = [n for n in (await s.execute(select(CanvasNode))).scalars() if n.kind == "shot"]
    await canvas.place_nodes(
        s,
        owner,
        ref,
        [
            NodeIn(
                kind="note",
                x=rnd.uniform(0, 900),
                y=rnd.uniform(0, 900),
                content={"text": LONG[: 15 + i * 40]},
            )
            for i in range(6)
        ]
        + [
            NodeIn(
                kind="image",
                x=sn.x + 250,
                y=sn.y,
                width=240,
                height=190,
                content={"caption": "ref"},
            )
            for sn in shot_nodes[:5]
        ],
    )
    nodes = list((await s.execute(select(CanvasNode))).scalars())
    notes = [n for n in nodes if n.kind == "note"]
    images = [n for n in nodes if n.kind == "image"]
    edges = [
        EdgeIn(source=i.id, target=sn.id, kind=EdgeKind.REFERENCE)
        for i, sn in zip(images, shot_nodes[:5], strict=True)
    ]
    edges += [
        EdgeIn(source=notes[0].id, target=shot_nodes[0].id),
        EdgeIn(source=notes[1].id, target=shot_nodes[0].id, kind=EdgeKind.INSPIRES),
        EdgeIn(source=shot_nodes[0].id, target=shot_nodes[1].id, kind=EdgeKind.SEQUENCE),
        EdgeIn(source=shot_nodes[2].id, target=shot_nodes[1].id, kind=EdgeKind.SEQUENCE),
    ]
    await canvas.add_edges(s, owner, ref, edges)
    return ref


async def boxes_of(s):
    nodes = list((await s.execute(select(CanvasNode))).scalars())
    boxes = {str(n.id): Box(float(n.x), float(n.y), float(n.width), float(n.height)) for n in nodes}
    return nodes, boxes


def frames_of(nodes, boxes, shot_part):
    """frame id -> ids of the shots of that part, for the modes that group by part."""
    out = {}
    for n in nodes:
        if n.kind == "part":
            out[str(n.id)] = [
                str(m.id) for m in nodes if m.kind == "shot" and shot_part[m.id] == n.part_id
            ]
    return out


@pytest.mark.parametrize("mode", MODES)
async def test_every_mode_leaves_no_overlaps(scope, owner, mode):
    async with scope(owner) as s:
        ref = await seed(s, owner)
        assert await canvas.layout_canvas(s, owner, ref, mode) == 30
        nodes, boxes = await boxes_of(s)
        from lightwake_domain.persistence.models import Shot

        part_of = {sh.id: sh.part_id for sh in (await s.execute(select(Shot))).scalars()}
        shot_part = {n.id: part_of[n.shot_id] for n in nodes if n.kind == "shot"}
        grouped = mode in (LayoutMode.PARTS, LayoutMode.TIME)
        frames = frames_of(nodes, boxes, shot_part) if grouped else {}
        assert find_overlaps(boxes, frames) == []
        if grouped:
            assert len(frames) == 4
            for fid, kids in frames.items():
                fb = boxes[fid]
                for k in kids:
                    kb = boxes[k]
                    assert kb.x >= fb.x + PART_PAD - 0.01 and kb.right <= fb.right - PART_PAD + 0.01
                    assert kb.y > fb.y and kb.bottom <= fb.bottom - PART_PAD + 0.01
        # idempotent: a second run moves nothing
        again = {k: v for k, v in boxes.items()}
        await canvas.layout_canvas(s, owner, ref, mode)
        assert (await boxes_of(s))[1] == again


async def test_modes_can_be_chained_and_stay_clean(scope, owner):
    async with scope(owner) as s:
        ref = await seed(s, owner)
        for mode in [*MODES, LayoutMode.PARTS, LayoutMode.GRID, LayoutMode.TIME]:
            await canvas.layout_canvas(s, owner, ref, mode)
            nodes, boxes = await boxes_of(s)
            from lightwake_domain.persistence.models import Shot

            part_of = {sh.id: sh.part_id for sh in (await s.execute(select(Shot))).scalars()}
            shot_part = {n.id: part_of[n.shot_id] for n in nodes if n.kind == "shot"}
            grouped = mode in (LayoutMode.PARTS, LayoutMode.TIME)
            assert find_overlaps(boxes, frames_of(nodes, boxes, shot_part) if grouped else {}) == []


async def test_references_sit_beside_their_shot_and_unlinked_go_below(scope, owner):
    async with scope(owner) as s:
        ref = await seed(s, owner)
        await canvas.layout_canvas(s, owner, ref, LayoutMode.PARTS)
        nodes, boxes = await boxes_of(s)
        view = await canvas.view_canvas(s, owner, ref)
        ref_edges = [e for e in view["edges"] if e["kind"] == "reference"]
        assert len(ref_edges) == 5
        board_bottom = max(
            b.bottom for n in nodes if n.kind in ("shot", "part") for b in [boxes[str(n.id)]]
        )
        for e in ref_edges:
            img, shot = boxes[e["source"]], boxes[e["target"]]
            assert img.x > shot.right  # beside, to the right
            assert 0 <= img.y - shot.y < 1000  # on its row (stacked under its siblings)
        for n in nodes:
            if n.kind == "note":
                linked = any(str(n.id) in (e["source"], e["target"]) for e in view["edges"])
                if not linked:
                    assert boxes[str(n.id)].y >= board_bottom


async def test_selection_layout_only_moves_the_selected(scope, owner):
    async with scope(owner) as s:
        ref = await seed(s, owner)
        await canvas.layout_canvas(s, owner, ref, LayoutMode.PARTS)
        nodes, before = await boxes_of(s)
        picked = [n for n in nodes if n.kind == "note"][:4]
        await canvas.layout_canvas(s, owner, ref, LayoutMode.SELECTION, ids=[n.id for n in picked])
        _, after = await boxes_of(s)
        ids = {str(n.id) for n in picked}
        assert all(after[i] == before[i] for i in before if i not in ids)
        for i in ids:
            assert not any(overlap(after[i], after[o]) for o in after if o != i and o not in ids)


async def test_place_nodes_lands_in_free_space(scope, owner):
    async with scope(owner) as s:
        ref = await seed(s, owner)
        await canvas.layout_canvas(s, owner, ref, LayoutMode.PARTS)
        _, before = await boxes_of(s)
        placed = await canvas.place_nodes(
            s,
            owner,
            ref,
            [NodeIn(kind="note", content={"text": "a"}) for _ in range(5)]
            + [NodeIn(kind="note", x=before and 60, y=300, content={"text": "on a card"})],
        )
        _, after = await boxes_of(s)
        new = {str(n.id) for n in placed}
        solid = {
            str(n.id) for n in (await s.execute(select(CanvasNode))).scalars() if n.kind != "part"
        }
        for i in new:
            assert after[i].w > 0 and after[i].h > 0
            assert not any(overlap(after[i], after[o]) for o in solid if o != i)


# ── The pure engine, on random sizes ────────────────────────────────────────


def random_board(rnd: random.Random):
    items, edges, n = [], [], 0
    for part in range(1, rnd.randint(1, 5)):
        items.append(Item(id=f"p{part}", kind="part", w=300, h=300, part=part))
        for order in range(1, rnd.randint(0, 9)):
            n += 1
            items.append(
                Item(
                    id=f"s{n}",
                    kind="shot",
                    w=220,
                    h=SHOT_H,
                    part=part,
                    order=order,
                    start_s=rnd.choice([None, float(n)]),
                    place=f"l{rnd.randint(0, 3)}" if rnd.random() < 0.8 else None,
                )
            )
    shots = [i for i in items if i.kind == "shot"]
    for k in range(rnd.randint(0, 40)):
        kind = rnd.choice(
            [
                "note",
                "image",
                "permit",
                "document",
                "voice_block",
                "location",
                "file",
                "link",
                "heading",
                "view",
                "group",
                "sketch",
            ]
        )
        w, h = estimate_size(
            kind,
            text="x" * rnd.randint(0, 500),
            title="t" * rnd.randint(0, 90),
            excerpt="e" * rnd.randint(0, 300),
            stored=(rnd.choice([None, 100, 700]), rnd.choice([None, 80, 900])),
        )
        item = Item(id=f"f{k}", kind=kind, w=w, h=h, x=rnd.uniform(0, 2000), y=rnd.uniform(0, 2000))
        if shots and rnd.random() < 0.4:
            item.anchor = rnd.choice(shots).id
        items.append(item)
        if shots and rnd.random() < 0.5:
            edges.append(Edge(item.id, rnd.choice(shots).id, rnd.choice(["free", "reference"])))
        if k and rnd.random() < 0.2:
            edges.append(Edge(item.id, f"f{rnd.randint(0, k - 1)}", "free"))
    for a, b in itertools.pairwise(shots):
        if rnd.random() < 0.3:
            edges.append(Edge(b.id, a.id, "sequence"))  # may even form cycles
    return items, edges


@pytest.mark.parametrize("mode", MODES)
def test_random_boards_never_overlap(mode):
    rnd = random.Random(11)
    for _ in range(150):
        items, edges = random_board(rnd)
        plan = plan_layout(items, edges, mode)
        assert set(plan.boxes) == {i.id for i in items}
        assert find_overlaps(plan.boxes, plan.frames) == []
        for fid, kids in plan.frames.items():
            for k in kids:
                fb, kb = plan.boxes[fid], plan.boxes[k]
                assert kb.x >= fb.x + PART_PAD - 0.01 and kb.bottom <= fb.bottom - PART_PAD + 0.01
        if mode not in (LayoutMode.PARTS, LayoutMode.TIME):
            for i in items:
                if i.kind == "part":
                    assert (plan.boxes[i.id].w, plan.boxes[i.id].h) == CHIP


def test_ghosts_stay_put_and_the_board_goes_below_them():
    items, edges = random_board(random.Random(5))
    ghost = Item(id="g", kind="shot", w=220, h=SHOT_H, x=40, y=40, fixed=True)
    plan = plan_layout([*items, ghost], edges, LayoutMode.PARTS)
    assert "g" not in plan.boxes
    assert all(not overlap(b, ghost.box) for b in plan.boxes.values())


@pytest.mark.parametrize("seed", range(20))
def test_selection_block_never_hits_the_rest(seed):
    rnd = random.Random(seed)
    items, edges = random_board(rnd)
    plan_layout(items, edges, LayoutMode.PARTS)  # sizes only; positions come from the board
    base = plan_layout(items, edges, LayoutMode.PARTS)
    for i in items:
        i.x, i.y = base.boxes[i.id].x, base.boxes[i.id].y
        i.w, i.h = base.boxes[i.id].w, base.boxes[i.id].h
    pick = {i.id for i in rnd.sample(items, min(len(items), 8)) if i.kind not in ("part", "group")}
    plan = plan_layout(items, edges, LayoutMode.SELECTION, pick)
    frames = [i.box for i in items if i.kind == "part"]
    moved = {
        i.id
        for i in items
        if i.id in pick and not (i.kind == "shot" and any(inside(i.box, f) for f in frames))
    }
    rest = [i.box for i in items if i.id not in moved]
    assert set(plan.boxes) == moved
    assert all(not overlap(b, r) for b in plan.boxes.values() for r in rest)
    assert find_overlaps(plan.boxes, {}) == []


def test_free_spot_is_free_and_terminates():
    rnd = random.Random(1)
    for _ in range(100):
        obs = [
            Box(
                rnd.uniform(0, 1500),
                rnd.uniform(0, 1500),
                rnd.uniform(50, 400),
                rnd.uniform(50, 400),
            )
            for _ in range(rnd.randint(0, 30))
        ]
        w, h = rnd.uniform(50, 300), rnd.uniform(50, 300)
        x, y = free_spot(w, h, obs, near=(rnd.uniform(0, 1500), rnd.uniform(0, 1500)))
        assert not any(overlap(Box(x, y, w, h), o) for o in obs)


def test_estimated_heights_grow_with_text_and_clamp():
    short = estimate_size("note", text="hola")[1]
    long = estimate_size("note", text="x" * 400)[1]
    assert long > short
    assert estimate_size("note", text="x" * 4000)[1] == estimate_size("note", text="x" * 9999)[1]
    assert inside(Box(1, 1, 2, 2), Box(0, 0, 5, 5))


async def test_the_primary_place_comes_first_whatever_the_alternatives_are_called(scope, owner):
    async with scope(owner) as s:
        ref = await seed(s, owner)
        await svc.upsert_shots(
            s, owner, ref, [ShotIn(code="1.1", what="x", locations=["Muelle", "Faro", "Lonja"])]
        )
        from lightwake_domain.persistence.models import Location, Shot

        shot = (await s.execute(select(Shot).where(Shot.order == 1, Shot.what == "x"))).scalar_one()
        muelle = (await s.execute(select(Location).where(Location.name == "Muelle"))).scalar_one()
        links = await canvas._shot_links(s, [shot.id])
        assert links[shot.id][0] == ("location", muelle.id)


async def test_a_node_stored_without_a_size_is_still_an_obstacle(scope, owner):
    async with scope(owner) as s:
        ref = await seed(s, owner)
        old = (
            await s.execute(select(CanvasNode).where(CanvasNode.kind == "shot").limit(1))
        ).scalar_one()
        old.width = old.height = None  # as the previous layout left the shots
        await s.flush()
        [note] = await canvas.place_nodes(
            s,
            owner,
            ref,
            [NodeIn(kind="note", x=float(old.x) + 10, y=float(old.y) + 10, content={"text": "n"})],
        )
        box = Box(float(note.x), float(note.y), float(note.width), float(note.height))
        shot_box = Box(float(old.x), float(old.y), 220, SHOT_H)
        assert not overlap(box, shot_box)


def test_a_selected_shot_inside_its_part_frame_stays_in_it():
    frame = Item(id="p", kind="part", w=300, h=600, x=40, y=40, part=1)
    shot = Item(id="s", kind="shot", w=220, h=SHOT_H, x=60, y=100, part=1, order=1)
    note = Item(id="n", kind="note", w=220, h=100, x=600, y=40)
    plan = plan_layout([frame, shot, note], [], LayoutMode.SELECTION, {"s", "n"})
    assert set(plan.boxes) == {"n"}
