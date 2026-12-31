# SPDX-License-Identifier: AGPL-3.0-or-later
"""Archive, recover and delete a project: what goes, what stays and who can."""

from datetime import UTC, datetime
from decimal import Decimal
import uuid

import pytest
from sqlalchemy import func, select

from lightwake_domain.enums import Role
from lightwake_domain.errors import (
    EntitlementDeniedError,
    ForbiddenError,
    NotFoundError,
    ProjectGeneratingError,
    ValidationError,
)
from lightwake_domain.persistence.models import (
    Asset,
    AssetDerivative,
    Generation,
    Job,
    Project,
    Reference,
)
from lightwake_domain.schemas import ProjectIn, ProjectPatch, ShotIn
from lightwake_domain.services import entitlements, generations, project_deletion, projects, spend


async def _project(s, owner, title="Costa"):
    return await projects.create_project(s, owner, ProjectIn(title=title))


def _gen(owner, project, status="completed", cost="1.5", **kw) -> Generation:
    return Generation(
        workspace_id=owner.workspace_id,
        project_id=project.id if project else None,
        provider="test",
        kind="image",
        target={"shot": "1.1", "note": "secret plan"},
        params={"prompt": "a secret prompt"},
        estimated_cost=Decimal("1"),
        actual_cost=Decimal(cost) if cost else None,
        cost_unit="USD",
        status=status,
        approved_at=datetime.now(UTC) if status not in ("budgeted", "discarded") else None,
        **kw,
    )


def _asset(owner, project, sha: str, origin="uploaded") -> Asset:
    return Asset(
        workspace_id=owner.workspace_id,
        project_id=project.id if project else None,
        kind="frame",
        key=f"{owner.workspace_id}/{sha * 2}/{sha * 64}.png",
        sha256=sha * 64,
        mime="image/png",
        bytes=1,
        origin=origin,
    )


async def _all(s, model):
    return list((await s.execute(select(model).order_by(model.id))).scalars())


async def test_archiving_and_recovering_puts_back_the_status(scope, owner, member_of):
    async with scope(owner) as s:
        p = await _project(s, owner)
        await projects.update_project(s, owner, p.slug, ProjectPatch(status="shooting"))
        pid = p.id
    editor = await member_of(owner, Role.EDITOR, "ed", projects={pid: Role.EDITOR})
    viewer = await member_of(owner, Role.VIEWER, "vi", projects={pid: Role.VIEWER})
    async with scope(viewer) as s:
        for refused in (project_deletion.archive_project, project_deletion.recover_project):
            with pytest.raises(ForbiddenError):
                await refused(s, viewer, str(pid))
    async with scope(editor) as s:
        p = await project_deletion.archive_project(s, editor, str(pid))
        await project_deletion.archive_project(s, editor, str(pid))  # twice changes nothing
        assert (p.status, p.archived_from) == ("archived", "shooting") and p.archived_at
        p = await project_deletion.recover_project(s, editor, str(pid))
        assert (p.status, p.archived_from, p.archived_at) == ("shooting", None, None)


async def test_a_project_archived_before_we_kept_its_status_goes_to_preparation(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        p.status = "archived"
        await s.flush()
        assert (await project_deletion.recover_project(s, owner, p.slug)).status == "preparation"


async def test_recovering_over_the_plan_is_refused_and_changes_nothing(scope, owner, monkeypatch):
    async with scope(owner) as s:
        p = await _project(s, owner)
        await project_deletion.archive_project(s, owner, p.slug)

        async def full(*_a, **_k):
            raise EntitlementDeniedError("full", code="project_limit")

        monkeypatch.setattr(entitlements, "require_project_slot", full)
        with pytest.raises(EntitlementDeniedError):
            await project_deletion.recover_project(s, owner, p.slug)
        assert (p.status, p.archived_from) == ("archived", "idea")


async def test_an_unknown_status_is_refused(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        for bad in ("nonsense", None):
            with pytest.raises(ValidationError):
                await projects.update_project(s, owner, p.slug, ProjectPatch(status=bad))


async def test_deleting_needs_the_owner_and_the_title(scope, owner, member_of, stranger):
    async with scope(owner) as s:
        pid = (await _project(s, owner)).id
    editor = await member_of(owner, Role.EDITOR, "ed", projects={pid: Role.EDITOR})
    async with scope(editor) as s:
        for call in (
            project_deletion.deletion_preview(s, editor, str(pid)),
            project_deletion.delete_project(s, editor, str(pid), "Costa"),
        ):
            with pytest.raises(ForbiddenError):
                await call
    async with scope(stranger) as s:
        with pytest.raises(NotFoundError):
            await project_deletion.delete_project(s, stranger, str(pid), "Costa")
    async with scope(owner) as s:
        with pytest.raises(ValidationError):
            await project_deletion.delete_project(s, owner, str(pid), "Cost")
        await project_deletion.delete_project(s, owner, str(pid), " Costa ")
    async with scope(owner) as s:
        assert await _all(s, Project) == []


async def test_the_preview_counts_what_goes(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        other = await _project(s, owner, "Otro")
        await projects.upsert_shots(
            s, owner, p.slug, [ShotIn(code="1.1", what="a"), ShotIn(code="1.2", what="b")]
        )
        s.add_all(
            [
                _asset(owner, p, "a"),
                _asset(owner, p, "b", origin="derived"),
                _asset(owner, other, "c"),
                _gen(owner, p, "running"),
            ]
        )
        await s.flush()
        got = await project_deletion.deletion_preview(s, owner, p.slug)
    assert got == {
        "title": "Costa",
        "shots": 2,
        "frames": 0,
        "voice_blocks": 0,
        "montage_takes": 0,
        "permits": 0,
        "people": 0,
        "files": 1,
        "share_links": 0,
        "generating": 1,
    }


@pytest.mark.parametrize("status", ["approved", "running"])
async def test_a_generation_in_progress_holds_the_deletion(scope, owner, status):
    async with scope(owner) as s:
        p = await _project(s, owner)
        s.add(_gen(owner, p, status, cost=None))
        await s.flush()
        with pytest.raises(ProjectGeneratingError):
            await project_deletion.delete_project(s, owner, p.slug, "Costa")
    async with scope(owner) as s:
        assert len(await _all(s, Project)) == 1


async def test_what_it_spent_still_counts_and_is_the_owners(scope, owner, member_of):
    async with scope(owner) as s:
        p = await _project(s, owner)
        s.add_all(
            [
                _gen(owner, p),
                _gen(owner, p, "failed", cost="0.5"),
                _gen(owner, p, "failed", cost=None),
                _gen(owner, p, "budgeted", cost=None),
                _gen(owner, p, "discarded", cost=None),
                _gen(owner, None),  # a gear sheet: the workspace's
            ]
        )
        await s.flush()
        before = await generations.monthly_spend(s, owner)
        await project_deletion.delete_project(s, owner, p.slug, "Costa")
    editor = await member_of(owner, Role.EDITOR, "ed")
    async with scope(owner) as s:
        assert await generations.monthly_spend(s, owner) == before == Decimal("3.5")
        rows = [spend.row_dict(r) for r in await spend.list_month(s, owner)]
        gone = [r for r in rows if r["project_deleted"]]
        assert len(rows) == 3 and len(gone) == 2
        assert {r["project_title"] for r in gone} == {"Costa"}
        kept = [g for g in await _all(s, Generation) if g.deleted_project_title]
        assert all(g.params == {} and g.target == {"shot": "1.1"} for g in kept)
        gone_id = kept[0].id
    async with scope(editor) as s:
        [only] = await spend.list_month(s, editor)
        assert only.generation.deleted_project_title is None
        assert len(await generations.list_generations(s, editor)) == 1
        with pytest.raises(NotFoundError):
            await generations.get_generation(s, editor, gone_id)


async def test_files_used_elsewhere_stay_and_the_rest_are_queued(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        lib, small, own = (
            _asset(owner, p, "a"),
            _asset(owner, p, "b", origin="derived"),
            _asset(owner, p, "c"),
        )
        s.add_all([lib, small, own])
        await s.flush()
        s.add_all(
            [
                Reference(workspace_id=owner.workspace_id, asset_id=lib.id, title="r"),
                AssetDerivative(
                    workspace_id=owner.workspace_id,
                    original_asset_id=lib.id,
                    profile="w320",
                    profile_version=1,
                    asset_id=small.id,
                ),
            ]
        )
        await s.flush()
        await project_deletion.delete_project(s, owner, p.slug, "Costa")
        kept_ids, own_key = {lib.id, small.id}, own.key
    async with scope(owner) as s:
        left = await _all(s, Asset)
        assert {a.id for a in left} == kept_ids and all(a.project_id is None for a in left)
        assert (await s.execute(select(func.count(Reference.id)))).scalar_one() == 1
        [job] = [j for j in await _all(s, Job) if j.kind == project_deletion.PURGE_JOB]
        assert job.payload == {"keys": [own_key]}
        assert job.run_after > datetime.now(UTC)
        assert await project_deletion.unused_key(s, own_key)
        assert not await project_deletion.unused_key(s, left[0].key)


def test_every_link_to_a_file_was_thought_about():
    """A new column that points at a file must either keep the file when another project or the
    workspace uses it (`_shared`) or be listed here because it only ever goes with its project."""
    links = {
        f"{table.name}.{column.name}"
        for table in Asset.metadata.sorted_tables
        for column in table.columns
        for fk in column.foreign_keys
        if fk.target_fullname == "assets.id"
    }
    with_the_project = {
        "asset_derivatives.original_asset_id",  # follows its original
        "asset_derivatives.asset_id",
        "exports.asset_id",  # every export renders its own file
    }
    sql = str(project_deletion._shared(uuid.uuid4()))
    unclassified = {
        link
        for link in links - with_the_project
        if link not in sql and f'"{link.split(".")[0]}".{link.split(".")[1]}' not in sql
    }
    assert not unclassified, f"add to _shared or to with_the_project: {sorted(unclassified)}"


async def test_a_result_already_downloaded_goes_and_its_cost_stays(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        gen = _gen(owner, p)
        s.add(gen)
        await s.flush()
        result = _asset(owner, p, "d", origin="generated")
        result.generation_id = gen.id
        s.add(result)
        await s.flush()
        await project_deletion.delete_project(s, owner, p.slug, "Costa")
    async with scope(owner) as s:
        assert await _all(s, Asset) == []
        [row] = [spend.row_dict(r) for r in await spend.list_month(s, owner)]
        assert row["asset"] is None and row["project_deleted"]


async def test_deleting_one_that_is_gone_is_not_found(scope, owner):
    async with scope(owner) as s:
        with pytest.raises(NotFoundError):
            await project_deletion.delete_project(s, owner, str(uuid.uuid4()), "x")
