# SPDX-License-Identifier: AGPL-3.0-or-later
from sqlalchemy import func, select

from lightwake_domain import exchange
from lightwake_domain.enums import EdgeKind, NodeKind, ProposalStatus
from lightwake_domain.persistence.models import CanvasNode, Shot, Snapshot
from lightwake_domain.schemas import ChangeIn, EdgeIn, NodeIn, ProposalIn
from lightwake_domain.services import canvas, proposals, snapshots


async def _project(s, owner, example_v0):
    return await exchange.import_v0(s, owner, example_v0)


async def test_removing_a_node_keeps_the_shot(scope, owner, example_v0):
    async with scope(owner) as s:
        p = await _project(s, owner, example_v0)
        [node] = await canvas.place_nodes(s, owner, p.slug, [NodeIn(kind=NodeKind.SHOT, ref="1.2")])
        await canvas.remove_node(s, owner, node.id)
        assert (await s.execute(select(func.count()).select_from(Shot))).scalar_one() == 5


async def test_canvas_view_carries_domain_data_and_edges(scope, owner, example_v0):
    async with scope(owner) as s:
        p = await _project(s, owner, example_v0)
        a, b = await canvas.place_nodes(
            s,
            owner,
            p.slug,
            [NodeIn(kind=NodeKind.VOICE_BLOCK, ref="V1"), NodeIn(kind=NodeKind.SHOT, ref="1.2")],
        )
        await canvas.add_edges(
            s, owner, p.slug, [EdgeIn(source=a.id, target=b.id, kind=EdgeKind.INSPIRES)]
        )
        view = await canvas.view_canvas(s, owner, p.slug)
    shot = next(n for n in view["nodes"] if n["kind"] == "shot")
    assert shot["data"]["code"] == "1.2"
    assert shot["data"]["reality"] == "permit"
    assert view["edges"][0]["kind"] == "inspires"


async def test_layout_by_parts_places_every_shot_once(scope, owner, example_v0):
    async with scope(owner) as s:
        p = await _project(s, owner, example_v0)
        assert await canvas.layout_by_parts(s, owner, p.slug) == 5
        assert await canvas.layout_by_parts(s, owner, p.slug) == 5
        nodes = list((await s.execute(select(CanvasNode))).scalars())
        # 5 shots + 2 part frames, created once even when laid out twice
        assert sorted(n.kind for n in nodes).count("shot") == 5
        assert sorted(n.kind for n in nodes).count("part") == 2
        frames = sorted((n for n in nodes if n.kind == "part"), key=lambda n: n.x)
        for f in frames:
            inside = [n for n in nodes if n.kind == "shot" and f.x <= n.x < f.x + f.width]
            assert inside and all(f.y < n.y < f.y + f.height for n in inside)
        view = await canvas.view_canvas(s, owner, p.slug)
        seq = [e for e in view["edges"] if e["kind"] == "sequence"]
        # parts are threaded once; sequence inside a column is implied by the layout
        assert len(seq) == 1


def _proposal():
    return ProposalIn(
        request="Plan B para la lonja",
        summary="Una alternativa por si la subasta es electrónica",
        criteria=["real_sound_first"],
        changes=[
            ChangeIn(
                op="upsert_shot",
                data={
                    "code": "2.3",
                    "what": "Manos y el reloj de la subasta",
                    "reality": {"status": "to_check"},
                },
                why="plan B",
            ),
            ChangeIn(op="add_checklist_item", data={"list": "sounds", "text": "Pitido del reloj"}),
            ChangeIn(op="upsert_shot", data={"code": "2.4", "what": "Viñeta nueva"}, paid=True),
        ],
    )


async def test_proposing_writes_no_domain_row(scope, owner, example_v0):
    async with scope(owner) as s:
        p = await _project(s, owner, example_v0)
        prop = await proposals.propose(s, owner, p.slug, _proposal())
        assert (await s.execute(select(func.count()).select_from(Shot))).scalar_one() == 5
        ghosts = (
            (await s.execute(select(CanvasNode).where(CanvasNode.proposal_id == prop.id)))
            .scalars()
            .all()
        )
        assert len(ghosts) == 2  # two upsert_shot changes draw ghost nodes


async def test_accept_applies_through_services_snapshots_and_skips_paid(scope, owner, example_v0):
    async with scope(owner) as s:
        p = await _project(s, owner, example_v0)
        prop = await proposals.propose(s, owner, p.slug, _proposal())
        done = await proposals.accept(s, owner, p.slug, prop.id)
        assert done.status == ProposalStatus.PARTIAL  # the paid change is never auto-applied
        assert done.snapshot_id is not None
        doc = await exchange.export_project(s, owner, p.slug)
        assert "2.3" in [x["code"] for x in doc["shots"]]
        assert "2.4" not in [x["code"] for x in doc["shots"]]
        real = (
            (await s.execute(select(CanvasNode).where(CanvasNode.shot_id.isnot(None))))
            .scalars()
            .all()
        )
        assert len(real) == 1 and real[0].proposal_id is None


async def test_discard_removes_ghosts(scope, owner, example_v0):
    async with scope(owner) as s:
        p = await _project(s, owner, example_v0)
        prop = await proposals.propose(s, owner, p.slug, _proposal())
        await proposals.discard(s, owner, p.slug, prop.id)
        assert (await s.execute(select(func.count()).select_from(CanvasNode))).scalar_one() == 0


async def test_restore_snapshot_brings_back_the_content(scope, owner, example_v0):
    async with scope(owner) as s:
        p = await _project(s, owner, example_v0)
        snap = await snapshots.take(s, owner, p.slug, "inicio")
        prop = await proposals.propose(s, owner, p.slug, _proposal())
        await proposals.accept(s, owner, p.slug, prop.id)
        await snapshots.restore(s, owner, p.slug, snap.id)
        doc = await exchange.export_project(s, owner, p.slug)
        assert exchange.to_v0(doc) == example_v0
        assert (await s.execute(select(func.count()).select_from(Snapshot))).scalar_one() == 3
