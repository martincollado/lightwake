# SPDX-License-Identifier: AGPL-3.0-or-later
"""Preparation (ticked checklist lines, `requested_on`): snapshots old and new, the exchange
document, who may write, and the guide. Real PostgreSQL, app role."""

from copy import deepcopy
from datetime import date
import uuid

import pytest
from sqlalchemy import select

from lightwake_domain import exchange, guide, project_templates
from lightwake_domain.enums import ChecklistKind, PermitStatus, Role
from lightwake_domain.errors import ForbiddenError, NotFoundError
from lightwake_domain.persistence.models import ChecklistItem, Permit, Project, Snapshot
from lightwake_domain.schemas import (
    PartIn,
    PermitBulkItem,
    PermitCreate,
    PermitPatch,
    PersonIn,
    ProjectIn,
    ShotIn,
)
from lightwake_domain.services import dossier, preparation, snapshots
from lightwake_domain.services import projects as svc

ON = date(2027, 3, 2)
ASKED = date(2027, 1, 5)


async def _seed(s, owner, title: str = "Preparation") -> str:
    slug = (await svc.create_project(s, owner, ProjectIn(title=title))).slug
    await svc.upsert_parts(s, owner, slug, [PartIn(order=1, name="One")])
    await svc.upsert_shots(s, owner, slug, [ShotIn(code="1.1", what="a")])
    await preparation.create_permit(
        s,
        owner,
        slug,
        PermitCreate(
            entity="Harbour office",
            status=PermitStatus.REQUESTED,
            requested_on=ASKED,
            on_date=ON,
            shots=["1.1"],
        ),
    )
    await svc.add_checklist_items(s, owner, slug, ChecklistKind.BEFORE_LEAVING, ["Cards", "Tape"])
    await svc.add_checklist_items(s, owner, slug, ChecklistKind.SOUNDS, ["Wind"])
    await preparation.tick_checklist(s, owner, slug, ChecklistKind.BEFORE_LEAVING, ["Cards"])
    await preparation.tick_checklist(s, owner, slug, ChecklistKind.SOUNDS, ["Wind"])
    return slug


async def _state(s) -> tuple[list, list]:
    lines = await s.execute(select(ChecklistItem.text, ChecklistItem.done).order_by("text"))
    permits = await s.execute(select(Permit.entity, Permit.requested_on, Permit.on_date))
    return [tuple(r) for r in lines], [tuple(r) for r in permits]


TICKED = [("Cards", True), ("Tape", False), ("Wind", True)]
UNTICKED = [("Cards", False), ("Tape", False), ("Wind", False)]


def _before_0071(data: dict, *, rows: bool) -> dict:
    """A snapshot document as it was saved before these columns existed."""
    old = deepcopy(data)
    for line in old["checklists"]:
        del line["done"]
    for permit in old["permits"]:
        del permit["requested_on"], permit["on_date"]  # the export never had either
    if not rows:
        del old["rows"], old["snapshot_format"]
        return old
    for line in old["rows"]["checklist_items"]:
        del line["done"]
    for permit in old["rows"]["permits"]:
        del permit["requested_on"]
    return old


@pytest.mark.parametrize("rows", [True, False], ids=["rows", "documents"])
async def test_a_snapshot_taken_before_0071_restores(scope, owner, rows):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        snap = await snapshots.take(s, owner, slug, "now")
        old = Snapshot(
            workspace_id=owner.workspace_id,
            project_id=snap.project_id,
            label="old",
            data=_before_0071(snap.data, rows=rows),
        )
        s.add(old)
        await s.flush()
        old_id = old.id
    async with scope(owner) as s:
        await snapshots.restore(s, owner, slug, old_id)
    async with scope(owner) as s:
        lines, permits = await _state(s)
        assert lines == UNTICKED  # nothing was ticked then
        # requested, and no date invented for it; format 2 kept `on_date` in its rows
        assert permits == [("Harbour office", None, ON if rows else None)]


@pytest.mark.parametrize("rows", [True, False], ids=["rows", "documents"])
async def test_ticks_and_dates_survive_a_snapshot(scope, owner, rows):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        snap = await snapshots.take(s, owner, slug, "now")
        if not rows:  # the by-natural-keys path, with a document that has the new fields
            data = {k: v for k, v in snap.data.items() if k not in ("rows", "snapshot_format")}
            snap.data = data
        await s.flush()
        await preparation.tick_checklist(
            s, owner, slug, ChecklistKind.BEFORE_LEAVING, ["Cards"], done=False
        )
        snap_id = snap.id
    async with scope(owner) as s:
        await snapshots.restore(s, owner, slug, snap_id)
    async with scope(owner) as s:
        assert await _state(s) == (TICKED, [("Harbour office", ASKED, ON)])


async def test_the_exchange_document_carries_them_and_import_accepts_it(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        doc = await exchange.export_project(s, owner, slug)
    [permit] = doc["permits"]
    assert (permit["requested_on"], permit["on_date"]) == ("2027-01-05", "2027-03-02")
    async with scope(owner) as s:
        copy = await exchange.import_project(s, owner, doc)
        again = await exchange.export_project(s, owner, copy.slug)
    assert again["checklists"] == doc["checklists"]
    assert [(p["requested_on"], p["on_date"]) for p in again["permits"]] == [
        ("2027-01-05", "2027-03-02")
    ]

    old = deepcopy(doc)  # written by an instance from before
    for line in old["checklists"]:
        del line["done"]
    del old["permits"][0]["requested_on"], old["permits"][0]["on_date"]
    async with scope(owner) as s:
        copy = await exchange.import_project(s, owner, old)
        again = await exchange.export_project(s, owner, copy.slug)
    assert [c["done"] for c in again["checklists"]] == [False, False, False]
    assert again["permits"][0]["requested_on"] is None  # not stamped with today


async def test_a_new_project_from_a_template_has_nothing_ticked():
    options = project_templates.TemplateOptions()
    doc = project_templates.build_document("videoclip", "New", options, "en")
    assert doc["checklists"] and not any("done" in line for line in doc["checklists"])


async def test_who_may_write_and_whose_rows(scope, owner, stranger, member_of):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        other = await _seed(s, owner, "Another")
        permit, far = [
            (
                await s.execute(
                    select(Permit)
                    .join(Project, Project.id == Permit.project_id)
                    .where(Project.slug == x)
                )
            ).scalar_one()
            for x in (slug, other)
        ]
        line = (await preparation.list_checklists(s, owner, slug))[0]
    # a workspace editor who is only a viewer of this project
    viewer = await member_of(owner, Role.EDITOR, "v", projects=[slug], project_role=Role.VIEWER)
    async with scope(viewer) as s:
        with pytest.raises(ForbiddenError):
            await preparation.tick_checklist(s, viewer, slug, ChecklistKind.SOUNDS, ["Wind"])
        with pytest.raises(ForbiddenError):
            await preparation.update_permit(s, viewer, slug, permit.id, PermitPatch(notes="n"))
    async with scope(owner) as s:
        with pytest.raises(NotFoundError):  # the other project's permit
            await preparation.update_permit(s, owner, slug, far.id, PermitPatch(notes="n"))
        with pytest.raises(NotFoundError):
            await preparation.update_permits(s, owner, other, [PermitBulkItem(id=permit.id)])
    async with scope(stranger) as s:
        with pytest.raises(NotFoundError):  # another workspace: the project does not exist
            await preparation.update_permit(s, stranger, slug, permit.id, PermitPatch(notes="n"))
        mine = (await svc.create_project(s, stranger, ProjectIn(title="Mine"))).slug
        with pytest.raises(NotFoundError):
            await preparation.update_permit(s, stranger, mine, permit.id, PermitPatch(notes="n"))
        theirs = uuid.UUID(line["id"])
        assert await preparation.delete_checklist_item(s, stranger, mine, theirs) is False
    async with scope(owner) as s:
        assert line["id"] in [x["id"] for x in await preparation.list_checklists(s, owner, slug)]


async def test_person_contact_stays_out_of_the_dossier(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        await svc.add_people(
            s, owner, slug, [PersonIn(name="Invented", contact="ZQX-PERSON-CONTACT")]
        )
        permit = (await s.execute(select(Permit))).scalar_one()
        await preparation.update_permit(
            s, owner, slug, permit.id, PermitPatch(contact="ZQX-PERMIT-CONTACT")
        )
        document = await dossier.collect(s, owner, slug)
    assert "Invented" in str(document) and "ZQX" not in str(document)


async def test_the_guide_comes_out_ticked(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        doc = await exchange.export_project(s, owner, slug)
    lists = {"before_leaving": ["Cards", "Tape"], "sounds": ["Wind", "Sea"]}
    data = guide.build_guide_data(
        doc,
        checklists=lists,
        checklist_done={"before_leaving": ["Cards"], "sounds": ["Wind"]},
        guide_id="g1",
    )
    assert (data["before_done"], data["sounds_done"], data["guide_id"]) == (
        ["m:Cards"],
        ["Wind"],
        "g1",
    )
    html = guide.render_guide(data)
    assert 'data-k="Wind" checked> Wind' in html and 'data-k="Sea"> Sea' in html
    assert "D.guide_id" in html and "m:Cards" in html
