# SPDX-License-Identifier: AGPL-3.0-or-later
"""Services behind the MCP gap tools: tides (no source), note promotion, asset registration."""

from datetime import date

import pytest
from sqlalchemy import select

from lightwake_domain import exchange
from lightwake_domain.enums import AssetKind, NodeKind
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.models import CanvasNode, Job
from lightwake_domain.schemas import ChangeIn, NodeIn, ProposalIn
from lightwake_domain.services import assets, canvas, notes, proposals, tides
from lightwake_domain.storage import LocalStorage


async def _project(s, owner, example_v0):
    return await exchange.import_v0(s, owner, example_v0)


async def test_tides_without_a_source_is_check_it(scope, owner, example_v0):
    async with scope(owner) as s:
        p = await _project(s, owner, example_v0)
        doc = await exchange.export_project(s, owner, p.slug)
        name = doc["locations"][0]["name"]
        out = await tides.tides(s, owner, p.slug, name, date(2026, 11, 25), date(2026, 11, 25))
        assert out["status"] == "unconfigured" and out["check_it"] is True
        assert name in out["message"] and "extremes" not in out
        with pytest.raises(NotFoundError):
            await tides.tides(s, owner, p.slug, "nope", date(2026, 11, 25), date(2026, 11, 25))
        with pytest.raises(ValidationError):
            await tides.tides(s, owner, p.slug, name, date(2026, 12, 25), date(2026, 11, 25))
        with pytest.raises(ValidationError):
            await tides.tides(s, owner, p.slug, name, date(2026, 1, 1), date(2026, 6, 1))


async def test_promote_note_makes_a_shot_and_repoints_the_node(scope, owner, example_v0):
    async with scope(owner) as s:
        p = await _project(s, owner, example_v0)
        (node,) = await canvas.place_nodes(
            s, owner, p.slug, [NodeIn(kind=NodeKind.NOTE, content={"text": "Gulls at the pier"})]
        )
        shot = await notes.promote_note(s, owner, p.slug, node.id, "1")
        assert shot.what == "Gulls at the pier"
        again = await notes.promote_note(s, owner, p.slug, node.id, "1")
        assert again.id == shot.id
        row = (await s.execute(select(CanvasNode).where(CanvasNode.id == node.id))).scalar_one()
        assert row.kind == NodeKind.SHOT and row.shot_id == shot.id and row.content is None


async def test_register_asset_url_dedupes_the_job(scope, owner, example_v0, tmp_path):
    store = LocalStorage(tmp_path)
    async with scope(owner) as s:
        p = await _project(s, owner, example_v0)
        url = "https://cdn.example.test/a.mp4"
        _, j1 = await assets.register_asset(s, owner, store, p.slug, AssetKind.STOCK, url=url)
        _, j2 = await assets.register_asset(s, owner, store, p.slug, AssetKind.STOCK, url=url)
        assert j1 is not None and j2 is not None and j1.id == j2.id
        assert len((await s.execute(select(Job).where(Job.kind == "download_asset"))).all()) == 1
        with pytest.raises(ValidationError):
            await assets.register_asset(s, owner, store, p.slug, AssetKind.STOCK)


async def test_register_asset_url_reports_a_failed_download_until_retried(
    scope, owner, example_v0, tmp_path
):
    store = LocalStorage(tmp_path)
    async with scope(owner) as s:
        p = await _project(s, owner, example_v0)
        url = "https://not-listed.example.test/b.mp4"
        _, job = await assets.register_asset(s, owner, store, p.slug, AssetKind.STOCK, url=url)
        assert job is not None
        job.status, job.error = "failed", "host not allowed"
        await s.flush()
        _, again = await assets.register_asset(s, owner, store, p.slug, AssetKind.STOCK, url=url)
        assert again is not None and again.id == job.id and again.status == "failed"
        _, retried = await assets.register_asset(
            s, owner, store, p.slug, AssetKind.STOCK, url=url, retry=True
        )
        assert retried is not None and retried.id != job.id and retried.status == "pending"


async def test_promote_note_refuses_a_proposal_ghost(scope, owner, example_v0):
    async with scope(owner) as s:
        p = await _project(s, owner, example_v0)
        proposal = await proposals.propose(
            s, owner, p.slug,
            ProposalIn(request="r", changes=[ChangeIn(op="add_note", data={"text": "idea"})]),
        )  # fmt: skip
        ghost = (
            (await s.execute(select(CanvasNode).where(CanvasNode.proposal_id == proposal.id)))
            .scalars()
            .first()
        )
        assert ghost is not None
        with pytest.raises(ValidationError):
            await notes.promote_note(s, owner, p.slug, ghost.id, "1")
