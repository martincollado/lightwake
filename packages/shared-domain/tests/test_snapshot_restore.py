# SPDX-License-Identifier: AGPL-3.0-or-later
"""Snapshots that really undo a delete (ADR-015, ADR-036): format 2 restores rows with their
original ids, old snapshots still restore, automatic ones are pruned. Real PostgreSQL, app role.

Every assertion after a restore runs in a FRESH scope, so the identity map cannot answer for the
database."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta
from decimal import Decimal

import pytest
from sqlalchemy import delete, func, select

from lightwake_domain import exchange
from lightwake_domain.enums import NodeKind, Role
from lightwake_domain.errors import ForbiddenError
from lightwake_domain.persistence.models import (
    Asset,
    CanvasNode,
    ClientShare,
    ClientShareFeedback,
    Document,
    Frame,
    Part,
    Person,
    Shot,
    ShotPerson,
    ShotTake,
    Snapshot,
    SoundCue,
    StockUse,
)
from lightwake_domain.schemas import (
    DocumentIn,
    NodeIn,
    PartIn,
    PersonIn,
    ProjectIn,
    ShotIn,
    SoundCueIn,
)
from lightwake_domain.services import canvas as canvas_svc
from lightwake_domain.services import deletes, snapshots
from lightwake_domain.services import projects as svc


async def _seed(s, owner):
    """Shots 1.1 (untouched control) and 1.2 (deleted below), with everything that hangs off."""
    ws = owner.workspace_id
    p = await svc.create_project(s, owner, ProjectIn(title="Deshacer"))
    slug = p.slug
    await svc.upsert_parts(s, owner, slug, [PartIn(order=1, name="Uno")])
    await svc.upsert_shots(
        s,
        owner,
        slug,
        [ShotIn(code="1.1", what="control"), ShotIn(code="1.2", what="victim"),
         ShotIn(code="1.3", what="after")],
    )  # fmt: skip
    [person] = await svc.add_people(s, owner, slug, [PersonIn(name="Ana")])
    shots = {sh.what: sh for sh in (await s.execute(select(Shot).order_by(Shot.order))).scalars()}
    assets = [Asset(workspace_id=ws, kind="image", key=f"k/{i}.png") for i in range(4)]
    s.add_all(assets)
    share = ClientShare(
        workspace_id=ws,
        project_id=p.id,
        prefix="pfx",
        salt="s",
        token_hash="h",
        created_by="u",
        expires_at=datetime.now(UTC) + timedelta(days=3),
    )
    s.add(share)
    await s.flush()
    victim, control = shots["victim"].id, shots["control"].id
    s.add_all(
        [
            Frame(workspace_id=ws, shot_id=victim, version=1, asset_id=assets[0].id, active=False,
                  shot_prompt="first", note="old"),
            Frame(workspace_id=ws, shot_id=victim, version=2, asset_id=assets[1].id, active=True,
                  shot_prompt="second"),
            Frame(workspace_id=ws, shot_id=control, version=1, asset_id=assets[2].id, active=True),
            StockUse(workspace_id=ws, shot_id=victim, asset_id=assets[3].id,
                     start_s=Decimal(1), end_s=Decimal(3), source_start_s=Decimal("0.5")),
            ClientShareFeedback(workspace_id=ws, share_id=share.id, shot_id=victim,
                                favorite=True, comment="me gusta"),
            ClientShareFeedback(workspace_id=ws, share_id=share.id, shot_id=control,
                                favorite=False, comment="control"),
            ShotPerson(workspace_id=ws, shot_id=victim, person_id=person.id),
            ShotTake(workspace_id=ws, project_id=p.id, shot_id=victim, source_ref="/c/a.mov",
                     in_s=Decimal(0), out_s=Decimal(4), rating=4, montage_pos=0),
            ShotTake(workspace_id=ws, project_id=p.id, shot_id=control, source_ref="/c/b.mov",
                     in_s=Decimal(0), out_s=Decimal(2), rating=2),
        ]
    )  # fmt: skip
    await svc.add_cues(
        s, owner, slug, [SoundCueIn(kind="ambience", name="Gaviotas", start_s=0, end_s=5)]
    )
    (await s.execute(select(SoundCue))).scalars().one().anchor_shot_id = victim
    await canvas_svc.place_nodes(
        s,
        owner,
        slug,
        [
            NodeIn(kind=NodeKind.SHOT, ref="1.2"),
            NodeIn(kind=NodeKind.SHOT, ref="1.1"),
            NodeIn(kind=NodeKind.NOTE, content={"text": "libre"}),
        ],
    )
    await s.flush()
    return slug, {a.key: a.id for a in assets}


async def _state(s):
    """Everything the restore must give back, by id."""
    shot = {sh.what: sh.id for sh in (await s.execute(select(Shot))).scalars()}
    frames = sorted(
        (str(f.id), str(f.shot_id), f.version, str(f.asset_id), f.active, f.shot_prompt, f.note)
        for f in (await s.execute(select(Frame))).scalars()
    )
    return {
        "shot": shot,
        "frames": frames,
        "stock": sorted(
            (str(u.id), str(u.shot_id), str(u.asset_id), u.start_s, u.end_s, u.source_start_s)
            for u in (await s.execute(select(StockUse))).scalars()
        ),
        "feedback": sorted(
            (str(f.id), str(f.shot_id), f.favorite, f.comment)
            for f in (await s.execute(select(ClientShareFeedback))).scalars()
        ),
        "takes": sorted(
            (str(t.id), str(t.shot_id), t.rating, t.montage_pos)
            for t in (await s.execute(select(ShotTake))).scalars()
        ),
        "cue": [
            (str(c.id), str(c.anchor_shot_id))
            for c in (await s.execute(select(SoundCue))).scalars()
        ],
        "persons": [
            (str(r.shot_id), str(r.person_id))
            for r in (await s.execute(select(ShotPerson))).scalars()
        ],
        "people": [str(p.id) for p in (await s.execute(select(Person))).scalars()],
        "nodes": sorted(
            (str(n.id), n.kind, str(n.shot_id), n.x, n.y)
            for n in (await s.execute(select(CanvasNode))).scalars()
        ),
    }


async def test_restoring_the_snapshot_of_a_shot_delete_brings_everything_back(scope, owner):
    async with scope(owner) as s:
        slug, _ = await _seed(s, owner)
    async with scope(owner) as s:
        before = await _state(s)
        assert len(before["frames"]) == 3 and len(before["nodes"]) == 3
    editor = replace(owner, role=Role.EDITOR)
    async with scope(editor) as s:
        res = await deletes.delete_shots(s, editor, slug, ["1.2"])
        assert res.snapshot_label.startswith("auto: before deleting shots 1.2")
        sid = res.snapshot_id
    async with scope(owner) as s:
        gone = await _state(s)
        assert len(gone["frames"]) == 1 and len(gone["nodes"]) == 2  # control frame, control+note
        assert [t[1] for t in gone["takes"]].count("None") == 1
    async with scope(editor) as s:
        with pytest.raises(ForbiddenError):  # deleting is editor-or-owner; restoring is owner-only
            await snapshots.restore(s, editor, slug, sid)
    async with scope(owner) as s:
        result = await snapshots.restore(s, owner, slug, sid)
        assert result.report.to_dict() == {
            "skipped": {},
            "missing_assets": [],
            "reactivated_frames": 0,
        }
    async with scope(owner) as s:
        after = await _state(s)
        assert after == before  # same ids, same active version, same links, same node positions
        actives = [f for f in after["frames"] if f[1] == str(after["shot"]["victim"])]
        assert [(f[2], f[4]) for f in sorted(actives, key=lambda f: f[2])] == [
            (1, False),
            (2, True),
        ]
        # the untouched shot kept its own rows through the restore (it was never recreated)
        assert after["shot"]["control"] == before["shot"]["control"]


async def test_old_format_snapshot_still_restores_with_new_ids(scope, owner):
    """A frozen format-1 document: no `snapshot_format`, no `rows`, no ids."""
    v1 = {
        "format": "lightwake/1",
        "project": {"title": "Viejo", "subtitle": None, "frame_style": "", "angle": None,
                    "contrasts": [], "note": None, "shoot_from": None, "shoot_to": None},
        "parts": [{"order": 1, "name": "Uno", "subtitle": None, "start_s": None}],
        "shots": [
            {"code": "1.1", "what": "uno", "reality": {"status": "safe", "note": None,
                                                         "checked_on": None},
             "locations": ["Muelle"], "permits": [], "gear": [], "frame": None,
             "voice_block": None},
        ],
        "voice_blocks": [],
        "locations": [{"name": "Muelle"}],
        "permits": [],
        "documents": [{"kind": "note", "title": "Vieja", "body_md": "x", "source": None,
                       "order": 0}],
        "sound_cues": [],
        "checklists": [],
    }  # fmt: skip
    async with scope(owner) as s:
        p = await svc.create_project(s, owner, ProjectIn(title="Actual"))
        slug = p.slug
        await svc.upsert_parts(s, owner, slug, [PartIn(order=3, name="Tres")])
        await svc.upsert_shots(s, owner, slug, [ShotIn(code="3.1", what="nuevo")])
        snap = Snapshot(workspace_id=owner.workspace_id, project_id=p.id, label="viejo", data=v1)
        s.add(snap)
        await s.flush()
        await snapshots.restore(s, owner, slug, snap.id)
    async with scope(owner) as s:
        assert (await s.execute(select(Part.order))).scalars().all() == [1]
        assert (await s.execute(select(Shot.what))).scalars().all() == ["uno"]
        assert (await s.execute(select(Document.title))).scalars().all() == ["Vieja"]


async def test_a_frame_version_whose_asset_is_gone_is_skipped_and_reported(scope, owner):
    async with scope(owner) as s:
        slug, assets = await _seed(s, owner)
    async with scope(owner) as s:
        res = await deletes.delete_shots(s, owner, slug, ["1.2"])
        sid = res.snapshot_id
    async with scope(owner) as s:  # the file's row of the ACTIVE version is deleted meanwhile
        await s.execute(delete(Asset).where(Asset.id == assets["k/1.png"]))
    async with scope(owner) as s:
        result = await snapshots.restore(s, owner, slug, sid)
        report = result.report.to_dict()
        assert report["skipped"] == {"frames": 1}
        assert report["missing_assets"] == [str(assets["k/1.png"])]
        assert report["reactivated_frames"] == 1
    async with scope(owner) as s:
        victim = (await s.execute(select(Shot).where(Shot.what == "victim"))).scalar_one()
        frames = (await s.execute(select(Frame).where(Frame.shot_id == victim.id))).scalars().all()
        # version 1 came back; with version 2 gone it is the active one again
        assert [(f.version, f.active) for f in frames] == [(1, True)]


async def test_automatic_snapshots_keep_the_newest_twenty_and_manual_ones_stay(scope, owner):
    async with scope(owner) as s:
        p = await svc.create_project(s, owner, ProjectIn(title="Poda"))
        slug = p.slug
        await svc.upsert_documents(
            s, owner, slug, [DocumentIn(kind="note", title=f"Doc {i:02}") for i in range(23)]
        )
        for label in ("antes de reordenar", "otra mía"):
            await snapshots.take(s, owner, slug, label)
        docs = {d.title: d.id for d in (await s.execute(select(Document))).scalars()}
        exported = {
            d["title"]: d["id"]
            for d in (await exchange.export_project(s, owner, slug))["documents"]
        }
        assert exported == {t: str(i) for t, i in docs.items()}  # documents are addressable by id
    for i in range(23):  # one delete per scope: one snapshot per transaction
        async with scope(owner) as s:
            await deletes.delete_documents(s, owner, slug, [str(docs[f"Doc {i:02}"])])
    async with scope(owner) as s:
        labels = (
            (await s.execute(select(Snapshot.label).order_by(Snapshot.created_at))).scalars().all()
        )
        autos = [t for t in labels if t.startswith("auto:")]
        assert len(autos) == 20 and sum(not t.startswith("auto:") for t in labels) == 2
        assert autos[0].endswith("Doc 03") and autos[-1].endswith("Doc 22")  # the oldest 3 went
        assert {"antes de reordenar", "otra mía"} <= set(labels)


async def test_pruning_inside_one_transaction_never_drops_the_newest(scope, owner):
    async with scope(owner) as s:
        p = await svc.create_project(s, owner, ProjectIn(title="Mismo"))
        slug = p.slug
        await svc.upsert_documents(
            s, owner, slug, [DocumentIn(kind="note", title=f"D{i}") for i in range(4)]
        )
        for title in ("D0", "D1", "D2", "D3"):
            await deletes.delete_documents(s, owner, slug, [title], keep_auto=2)
        labels = (
            (await s.execute(select(Snapshot.label).order_by(Snapshot.created_at))).scalars().all()
        )
        assert [t.rsplit(" ", 1)[1] for t in labels] == ["D2", "D3"]
        assert await s.scalar(select(func.count()).select_from(Snapshot)) == 2


async def test_undoing_a_person_and_a_part_delete_restores_ids_and_links(scope, owner):
    async with scope(owner) as s:
        slug, _ = await _seed(s, owner)
    async with scope(owner) as s:
        before = await _state(s)
        part = (await s.execute(select(Part.id))).scalar_one()
        people = await deletes.delete_people(s, owner, slug, ["Ana"])
        assert (await s.execute(select(func.count()).select_from(ShotPerson))).scalar_one() == 0
        await snapshots.restore(s, owner, slug, people.snapshot_id)
    async with scope(owner) as s:
        assert (await _state(s))["persons"] == before["persons"]
        assert (await _state(s))["people"] == before["people"]
        res = await deletes.delete_parts(s, owner, slug, ["1"], with_shots=True)
    async with scope(owner) as s:
        assert (await s.execute(select(func.count()).select_from(Frame))).scalar_one() == 0
        await snapshots.restore(s, owner, slug, res.snapshot_id)
    async with scope(owner) as s:
        assert await _state(s) == before
        assert (await s.execute(select(Part.id))).scalar_one() == part
