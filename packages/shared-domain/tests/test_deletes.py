# SPDX-License-Identifier: AGPL-3.0-or-later
"""Safe deletes (ADR-036): snapshot first, explicit cascade per relation, idempotent, role-checked,
and confined to the workspace. Real PostgreSQL through the app role (RLS on)."""

from dataclasses import replace
from decimal import Decimal

import pytest
from sqlalchemy import func, select

from lightwake_domain.enums import NodeKind, Role
from lightwake_domain.errors import ConflictError, ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import (
    Asset,
    CanvasNode,
    Frame,
    GearItem,
    Location,
    Part,
    Permit,
    Person,
    Shot,
    ShotGear,
    ShotLocation,
    ShotPermit,
    ShotPerson,
    ShotTake,
    Snapshot,
    SoundCue,
)
from lightwake_domain.schemas import (
    DocumentIn,
    NodeIn,
    PartIn,
    PermitIn,
    PersonIn,
    ProjectIn,
    ShotIn,
    SoundCueIn,
)
from lightwake_domain.services import canvas as canvas_svc
from lightwake_domain.services import deletes, snapshots
from lightwake_domain.services import projects as svc


async def _seed(s, owner):
    p = await svc.create_project(s, owner, ProjectIn(title="Borrados"))
    slug = p.slug
    await svc.upsert_parts(
        s, owner, slug, [PartIn(order=1, name="Uno"), PartIn(order=2, name="Dos")]
    )
    await svc.upsert_shots(
        s,
        owner,
        slug,
        [
            ShotIn(code="1.1", what="a", locations=["Muelle", "Plaza"], permits=["Puerto"]),
            ShotIn(code="1.2", what="b", locations=["Muelle"], permits=["Puerto"]),
            ShotIn(code="1.3", what="c", locations=["Plaza"]),
            ShotIn(code="1.4", what="d"),
            ShotIn(code="2.1", what="e", locations=["Muelle"]),
        ],
    )
    await svc.upsert_permits(s, owner, slug, [PermitIn(entity="Ayuntamiento")])
    await svc.upsert_documents(s, owner, slug, [DocumentIn(kind="note", title="Nota uno")])
    [person] = await svc.add_people(s, owner, slug, [PersonIn(name="Ana")])
    shots = {
        f"{o}.{sh.order}": sh
        for sh, o in (
            await s.execute(select(Shot, Part.order).join(Part, Part.id == Shot.part_id))
        ).all()
    }
    s.add(ShotPerson(workspace_id=owner.workspace_id, shot_id=shots["1.2"].id, person_id=person.id))
    asset = Asset(workspace_id=owner.workspace_id, kind="image", key="k/a.png")
    gear = GearItem(workspace_id=owner.workspace_id, category="camera", name="Cam")
    s.add_all([asset, gear])
    await s.flush()
    s.add(Frame(workspace_id=owner.workspace_id, shot_id=shots["1.2"].id, version=1,
                asset_id=asset.id, active=True))  # fmt: skip
    s.add(ShotGear(workspace_id=owner.workspace_id, shot_id=shots["1.2"].id, item_id=gear.id))
    s.add(ShotTake(workspace_id=owner.workspace_id, project_id=p.id, shot_id=shots["1.2"].id,
                   source_ref="/c/a.mov", in_s=Decimal(0), out_s=Decimal(4), rating=4,
                   montage_pos=0))  # fmt: skip
    await svc.add_cues(
        s, owner, slug, [SoundCueIn(kind="ambience", name="Gaviotas", start_s=0, end_s=5)]
    )
    cue = (await s.execute(select(SoundCue))).scalars().one()
    cue.anchor_shot_id = shots["1.2"].id
    await canvas_svc.place_nodes(
        s,
        owner,
        slug,
        [
            NodeIn(kind=NodeKind.SHOT, ref="1.2"),
            NodeIn(kind=NodeKind.PART, ref="2"),
            NodeIn(kind=NodeKind.LOCATION, ref="Muelle"),
            NodeIn(kind=NodeKind.PERMIT, ref="Puerto"),
            NodeIn(kind=NodeKind.DOCUMENT, ref="Nota uno"),
            NodeIn(kind=NodeKind.NOTE, content={"text": "libre"}),
        ],
    )
    await s.flush()
    return slug


async def _shot_codes(s):
    rows = (
        await s.execute(
            select(Part.order, Shot.order)
            .join(Shot, Shot.part_id == Part.id)
            .order_by(Part.order, Shot.order)
        )
    ).all()
    return [f"{a}.{b}" for a, b in rows]


async def _count(s, model) -> int:
    return (await s.execute(select(func.count()).select_from(model))).scalar_one()


async def test_delete_shots_cascades_renumbers_and_takes_a_snapshot(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        res = await deletes.delete_shots(s, owner, slug, ["1.2", "1.4", "9.9"])
        assert res.deleted == ["1.2", "1.4"] and res.missing == ["9.9"]
        # the survivors of part 1 are dense again: 1.1, 1.3 -> 1.1, 1.2
        assert await _shot_codes(s) == ["1.1", "1.2", "2.1"]
        # frames, gear, person links, shot canvas node went with the shot
        assert (await _count(s, Frame), await _count(s, ShotGear), await _count(s, ShotPerson)) == (
            0,
            0,
            0,
        )
        assert await _count(s, ShotPermit) == 1  # 1.1 keeps its permit
        nodes = (await s.execute(select(CanvasNode.kind))).scalars().all()
        assert "shot" not in nodes and "note" in nodes
        # the take stays, detached, with its rating and montage place; the cue lost its anchor
        take = (await s.execute(select(ShotTake))).scalars().one()
        assert (take.shot_id, take.rating, take.montage_pos) == (None, 4, 0)
        assert (await s.execute(select(SoundCue.anchor_shot_id))).scalar_one() is None
        assert res.cascade["frames"] == 1 and res.cascade["takes_detached"] == 1
        snap = await s.get(Snapshot, res.snapshot_id)
        assert snap.label == "auto: before deleting shots 1.2, 1.4"
        assert snap.created_by == owner.via


async def test_snapshot_taken_by_a_delete_restores_the_shots(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        res = await deletes.delete_shots(s, owner, slug, ["1.1", "1.2", "1.3", "1.4"])
        assert await _shot_codes(s) == ["2.1"]
        await snapshots.restore(s, owner, slug, res.snapshot_id)
        assert await _shot_codes(s) == ["1.1", "1.2", "1.3", "1.4", "2.1"]


async def test_delete_by_id_and_idempotent(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        shot = (await s.execute(select(Shot).where(Shot.what == "c"))).scalar_one()
        res = await deletes.delete_shots(s, owner, slug, [str(shot.id), "1.3"])
        assert res.deleted == ["1.3"] and res.missing == []  # id and code are the same shot
        before = await _count(s, Snapshot)
        again = await deletes.delete_shots(s, owner, slug, [str(shot.id)])
        assert again.deleted == [] and again.missing == [str(shot.id)]
        assert again.snapshot_id is None and await _count(s, Snapshot) == before
        with pytest.raises(ValidationError):
            await deletes.delete_shots(s, owner, slug, [])


async def test_part_with_shots_is_refused_unless_with_shots(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        snaps = await _count(s, Snapshot)
        with pytest.raises(ConflictError) as e:
            await deletes.delete_parts(s, owner, slug, ["1"])
        assert e.value.context["shots"] == ["1.1", "1.2", "1.3", "1.4"]
        assert await _count(s, Snapshot) == snaps and len(await _shot_codes(s)) == 5
        res = await deletes.delete_parts(s, owner, slug, ["1", "7"], with_shots=True)
        assert res.deleted == ["1"] and res.missing == ["7"]
        assert await _shot_codes(s) == ["2.1"]  # part numbers are not compacted
        assert (await s.execute(select(Part.order))).scalars().all() == [2]
        assert await _count(s, Frame) == 0 and await _count(s, Snapshot) == snaps + 1
        label = (await s.get(Snapshot, res.snapshot_id)).label
        assert label == "auto: before deleting parts 1"


async def test_empty_part_deletes_without_flag_and_drops_its_canvas_node(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        await deletes.delete_shots(s, owner, slug, ["2.1"])
        res = await deletes.delete_parts(s, owner, slug, ["2"])
        assert res.deleted == ["2"] and res.cascade["canvas_nodes"] == 1
        assert "part" not in (await s.execute(select(CanvasNode.kind))).scalars().all()


async def test_delete_location_detaches_shots_and_promotes_the_next_place(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        res = await deletes.delete_locations(s, owner, slug, ["Muelle", "nada"])
        assert res.deleted == ["Muelle"] and res.missing == ["nada"]
        assert await _count(s, Shot) == 5  # shots stay
        loc = (await s.execute(select(Location.name))).scalars().all()
        assert loc == ["Plaza"]
        link = (
            await s.execute(
                select(ShotLocation)
                .join(Shot, Shot.id == ShotLocation.shot_id)
                .where(Shot.what == "a")
            )
        ).scalar_one()
        assert (link.role, link.order) == ("primary", 0)  # Plaza became the primary of 1.1
        assert res.cascade["shots_detached"] == 3
        assert "location" not in (await s.execute(select(CanvasNode.kind))).scalars().all()


async def test_delete_permits_people_documents_detach(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        permit = (await s.execute(select(Permit).where(Permit.entity == "Puerto"))).scalar_one()
        res = await deletes.delete_permits(s, owner, slug, [str(permit.id)])
        assert res.cascade["shots_detached"] == 2 and await _count(s, ShotPermit) == 0
        assert await _count(s, Shot) == 5
        res = await deletes.delete_people(s, owner, slug, ["Ana", "Bea"])
        assert (res.deleted, res.missing) == (["Ana"], ["Bea"])
        assert await _count(s, Person) == 0 and await _count(s, ShotPerson) == 0
        res = await deletes.delete_documents(s, owner, slug, ["Nota uno"])
        assert res.cascade["canvas_nodes"] == 1
        kinds = (await s.execute(select(CanvasNode.kind))).scalars().all()
        assert "document" not in kinds and "shot" in kinds  # only what was deleted went
        assert res.snapshot_id is not None


async def test_workspace_contacts_are_refused(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        [contact] = await svc.add_people(
            s, owner, slug, [PersonIn(name="Cora", project_level=False)]
        )
        with pytest.raises(ValidationError):
            await deletes.delete_people(s, owner, slug, [str(contact.id)])
        assert await _count(s, Person) == 2


async def test_ambiguous_names_are_refused(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        await svc.add_people(s, owner, slug, [PersonIn(name="Dup"), PersonIn(name="Dup")])
        with pytest.raises(ValidationError):
            await deletes.delete_people(s, owner, slug, ["Dup"])


async def test_viewer_cannot_delete_and_editor_can(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        viewer = replace(owner, role=Role.VIEWER)
        for call in (
            deletes.delete_shots(s, viewer, slug, ["1.1"]),
            deletes.delete_parts(s, viewer, slug, ["1"], with_shots=True),
            deletes.delete_locations(s, viewer, slug, ["Muelle"]),
            deletes.delete_permits(s, viewer, slug, ["Puerto"]),
            deletes.delete_people(s, viewer, slug, ["Ana"]),
            deletes.delete_documents(s, viewer, slug, ["Nota uno"]),
        ):
            with pytest.raises(ForbiddenError):
                await call
        assert len(await _shot_codes(s)) == 5
        editor = replace(owner, role=Role.EDITOR)
        res = await deletes.delete_shots(s, editor, slug, ["1.1"])
        assert res.deleted == ["1.1"]


async def test_another_workspace_is_untouched(scope, owner, stranger):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
    async with scope(stranger) as t:
        await t.execute(select(1))
        with pytest.raises(NotFoundError):
            await deletes.delete_shots(t, stranger, slug, ["1.1"])
    async with scope(owner) as s:
        assert len(await _shot_codes(s)) == 5
