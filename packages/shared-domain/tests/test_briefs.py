# SPDX-License-Identifier: AGPL-3.0-or-later
"""The project brief service: who writes, the PATCH semantics, idempotence, the stale guard, the
references check, the roles and the isolation between workspaces. Real PostgreSQL, app role."""

from datetime import date, datetime
import uuid

import pytest
from sqlalchemy import select

from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import Asset, AuditEntry, ProjectBrief, Reference
from lightwake_domain.schemas import BriefIn, ProjectIn
from lightwake_domain.services import briefs, concurrency
from lightwake_domain.services import projects as projects_svc


async def _project(s, owner, title="Faro"):
    return await projects_svc.create_project(s, owner, ProjectIn(title=title))


async def _reference(s, owner) -> uuid.UUID:
    asset = Asset(workspace_id=owner.workspace_id, kind="reference", key="r.png", mime="image/png")
    s.add(asset)
    await s.flush()
    ref = Reference(workspace_id=owner.workspace_id, asset_id=asset.id, title="Mar de niebla")
    s.add(ref)
    await s.flush()
    return ref.id


async def test_a_project_without_a_brief_reads_as_an_empty_one(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        brief = await briefs.get_brief(s, owner, p.slug)
    assert brief["exists"] is False and brief["id"] is None
    assert brief["objective"] == "" and brief["key_points"] == [] and brief["written"] == []
    assert brief["total_fields"] == 11
    assert brief["constraints"] == {"max_duration_s": None, "formats": [], "mandatory": []}


async def test_upsert_writes_only_the_fields_sent_and_is_idempotent(scope, owner):
    data = BriefIn(
        client=" Turismo Costa Norte ",
        product="Invierno en el faro",
        due_date=date(2026, 12, 12),
        budget_amount=4800,
        budget_currency="eur",
        key_points=["uno", " ", "dos"],
        constraints={"max_duration_s": 60, "formats": ["16:9", "9:16"], "mandatory": ["logo"]},
        deliverables=[
            {"name": "Principal", "format": "MP4", "duration_s": 60, "orientation": "landscape"}
        ],
    )
    async with scope(owner) as s:
        p = await _project(s, owner)
        first = await briefs.upsert_brief(s, owner, p.slug, data)
        slug = p.slug
    assert first["exists"] is True
    assert first["client"] == "Turismo Costa Norte" and first["budget_currency"] == "EUR"
    assert first["budget_amount"] == 4800 and first["key_points"] == ["uno", "dos"]
    assert first["deliverables"][0]["orientation"] == "landscape"
    assert first["written"] == [
        "client",
        "product",
        "due_date",
        "budget",
        "key_points",
        "constraints",
        "deliverables",
    ]
    async with scope(owner) as s:
        again = await briefs.upsert_brief(s, owner, slug, data)
        # a PATCH of one field leaves the others alone
        patched = await briefs.upsert_brief(s, owner, slug, BriefIn(objective="Que quieran ir"))
        count = len((await s.execute(select(ProjectBrief))).scalars().all())
        audits = [
            a.action
            for a in (await s.execute(select(AuditEntry))).scalars().all()
            if a.action == "brief.updated"
        ]
    assert count == 1
    assert again["updated_at"] == first["updated_at"]  # nothing changed: nothing written
    assert patched["objective"] == "Que quieran ir" and patched["client"] == "Turismo Costa Norte"
    assert audits == ["brief.updated", "brief.updated"]  # the repeat wrote no entry


async def test_null_clears_a_nullable_field_and_self_initiated_keeps_the_client_name(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        await briefs.upsert_brief(
            s, owner, p.slug, BriefIn(client="Marca", due_date=date(2026, 12, 1))
        )
        cleared = await briefs.upsert_brief(s, owner, p.slug, BriefIn(due_date=None))
        assert cleared["due_date"] is None and cleared["client"] == "Marca"
        own = await briefs.upsert_brief(s, owner, p.slug, BriefIn(self_initiated=True))
        back = await briefs.upsert_brief(s, owner, p.slug, BriefIn(self_initiated=False))
    # switching to a self-initiated piece never deletes the name: it is only not shown
    assert own["self_initiated"] is True and own["client"] == "Marca"
    assert "client" in own["written"]  # "no client" is an answer
    assert "Cliente" not in briefs.brief_text(own, "es")
    assert back["self_initiated"] is False and back["client"] == "Marca"


async def test_a_budget_needs_a_currency_and_never_negative(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        with pytest.raises(ValidationError):
            await briefs.upsert_brief(s, owner, p.slug, BriefIn(budget_amount=100))
        with pytest.raises(ValueError):
            BriefIn(budget_amount=-1)
        ok = await briefs.upsert_brief(
            s, owner, p.slug, BriefIn(budget_amount=100, budget_currency="USD")
        )
    assert ok["budget_amount"] == 100


async def test_references_must_exist_and_a_deleted_one_disappears_on_read(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        ref_id = await _reference(s, owner)
        with pytest.raises(ValidationError):
            await briefs.upsert_brief(s, owner, p.slug, BriefIn(reference_ids=[uuid.uuid4()]))
        done = await briefs.upsert_brief(s, owner, p.slug, BriefIn(reference_ids=[ref_id]))
        assert done["reference_ids"] == [str(ref_id)]
        row = await s.get(Reference, ref_id)
        await s.delete(row)
        await s.flush()
        after = await briefs.get_brief(s, owner, p.slug)
    assert after["reference_ids"] == []


async def test_stale_write_is_refused(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        first = await briefs.upsert_brief(s, owner, p.slug, BriefIn(objective="a"))
        slug = p.slug
    stale = datetime.fromisoformat(first["updated_at"])
    async with scope(owner) as s:
        await briefs.upsert_brief(s, owner, slug, BriefIn(objective="b"))
    async with scope(owner) as s:
        with pytest.raises(concurrency.StaleError):
            await briefs.upsert_brief(
                s, owner, slug, BriefIn(objective="c", expected_updated_at=stale)
            )
        row = (await s.execute(select(ProjectBrief))).scalar_one()
        fresh = await briefs.upsert_brief(
            s, owner, slug, BriefIn(objective="c", expected_updated_at=row.updated_at)
        )
    assert fresh["objective"] == "c"


async def test_roles_editors_write_viewers_read_clients_use_share_links(scope, owner, member_of):
    async with scope(owner) as s:
        p = await _project(s, owner)
        await briefs.upsert_brief(s, owner, p.slug, BriefIn(objective="Que quieran ir"))
        slug = p.slug
    editor = await member_of(owner, Role.EDITOR, "e", projects=[slug])
    viewer = await member_of(owner, Role.VIEWER, "v", projects=[slug])
    client = await member_of(owner, Role.CLIENT, "c", projects=[slug])
    async with scope(editor) as s:
        await briefs.upsert_brief(s, editor, slug, BriefIn(audience="Parejas"))
    async with scope(viewer) as s:
        seen = await briefs.get_brief(s, viewer, slug)
        assert seen["objective"] == "Que quieran ir" and seen["audience"] == "Parejas"
        with pytest.raises(ForbiddenError):
            await briefs.upsert_brief(s, viewer, slug, BriefIn(objective="x"))
    # a client reaches the project only through its share link, like every other project read
    async with scope(client) as s:
        with pytest.raises(ForbiddenError):
            await briefs.get_brief(s, client, slug)
        with pytest.raises(ForbiddenError):
            await briefs.upsert_brief(s, client, slug, BriefIn(objective="x"))


async def test_another_workspace_neither_reads_nor_writes_it(scope, owner, stranger):
    async with scope(owner) as s:
        p = await _project(s, owner)
        await briefs.upsert_brief(s, owner, p.slug, BriefIn(objective="secreto"))
        slug = p.slug
    async with scope(stranger) as s:
        with pytest.raises(NotFoundError):
            await briefs.get_brief(s, stranger, slug)
        with pytest.raises(NotFoundError):
            await briefs.upsert_brief(s, stranger, slug, BriefIn(objective="x"))
        assert (await s.execute(select(ProjectBrief))).scalars().all() == []  # RLS: no rows


async def test_the_brief_as_text_leaves_empty_fields_out(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        brief = await briefs.upsert_brief(
            s,
            owner,
            p.slug,
            BriefIn(
                objective="Que quieran ir",
                key_points=["uno", "dos"],
                deliverables=[{"format": "MP4", "duration_s": 30, "orientation": "portrait"}],
            ),
        )
    text = briefs.brief_text(brief, "es")
    assert "Objetivo: Que quieran ir" in text and "uno; dos" in text
    assert "vertical 9:16" in text and "Cliente" not in text and "Tono" not in text
    assert briefs.brief_text(briefs._empty(uuid.uuid4()) | {"written": []}, "es") == ""
