# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-038 §1: a project is seen only by its members (direct or through a team) and the workspace
owner; the effective role is min(workspace role, project role); a project that is not visible does
not exist (NotFoundError, never Forbidden)."""

from dataclasses import replace
from decimal import Decimal
import uuid

import pytest
from sqlalchemy import select

from lightwake_domain.ai.generators import FakeGenerator
from lightwake_domain.auth import Actor
from lightwake_domain.enums import AssetKind, Role
from lightwake_domain.errors import ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import Member, ProjectMember
from lightwake_domain.schemas import ProjectIn
from lightwake_domain.services import access, generations, jobs, media, teams, workspaces
from lightwake_domain.services import projects as svc
from lightwake_domain.services.common import get_project
from lightwake_domain.storage import LocalStorage


async def _member_id(s, actor: Actor) -> uuid.UUID:
    return (
        await s.execute(
            select(Member.id).where(
                Member.workspace_id == actor.workspace_id, Member.user_id == actor.user_id
            )
        )
    ).scalar_one()


async def _two_projects(scope, owner):
    async with scope(owner) as s:
        a = await svc.create_project(s, owner, ProjectIn(title="Alpha"))
        b = await svc.create_project(s, owner, ProjectIn(title="Beta"))
        return a.slug, b.slug


async def test_a_member_sees_only_their_projects_and_the_owner_all(scope, owner, member_of):
    alpha, beta = await _two_projects(scope, owner)
    ana = await member_of(owner, Role.EDITOR, "ana", projects=[alpha])
    async with scope(ana) as s:
        assert [p.slug for p in await svc.list_projects(s, ana)] == [alpha]
        assert (await get_project(s, ana, alpha)).slug == alpha
        with pytest.raises(NotFoundError):  # not Forbidden: the project does not exist for her
            await get_project(s, ana, beta)
    async with scope(owner) as s:
        assert {p.slug for p in await svc.list_projects(s, owner)} == {alpha, beta}


async def test_a_member_with_no_row_sees_nothing_and_a_stranger_workspace_neither(
    scope, owner, stranger, member_of
):
    alpha, _ = await _two_projects(scope, owner)
    nobody = Actor(workspace_id=owner.workspace_id, user_id="ghost", role=Role.EDITOR)
    async with scope(nobody) as s:
        assert await svc.list_projects(s, nobody) == []
        with pytest.raises(NotFoundError):
            await get_project(s, nobody, alpha)
    async with scope(stranger) as s:
        with pytest.raises(NotFoundError):
            await get_project(s, stranger, alpha)


async def test_effective_role_is_the_lower_of_workspace_and_project_role(scope, owner, member_of):
    alpha, _ = await _two_projects(scope, owner)
    # an editor of the workspace who is only a viewer of the project reads but cannot write
    reader = await member_of(
        owner, Role.EDITOR, "reader", projects=[alpha], project_role=Role.VIEWER
    )
    # a viewer of the workspace who is an editor of the project is still only a viewer
    capped = await member_of(
        owner, Role.VIEWER, "capped", projects=[alpha], project_role=Role.EDITOR
    )
    for who in (reader, capped):
        async with scope(who) as s:
            assert (await get_project(s, who, alpha)).slug == alpha
            with pytest.raises(ForbiddenError):
                await get_project(s, who, alpha, need=Role.EDITOR)
            with pytest.raises(ForbiddenError):  # a write service uses the effective role
                await svc.update_project(s, who, alpha, svc.ProjectPatch(title="x"))
            with pytest.raises(ForbiddenError):
                await svc.upsert_parts(s, who, alpha, [])
    async with scope(owner) as s:
        assert (
            await access.project_role(s, owner, (await get_project(s, owner, alpha)).id)
            == Role.OWNER
        )


async def test_a_project_client_has_no_in_app_access(scope, owner, member_of):
    alpha, _ = await _two_projects(scope, owner)
    client = await member_of(owner, Role.EDITOR, "cli", projects=[alpha], project_role=Role.CLIENT)
    async with scope(client) as s:
        assert await svc.list_projects(s, client) == []  # effective role client: below viewer
        with pytest.raises(ForbiddenError):  # they are on it, so it exists, but not for the app
            await get_project(s, client, alpha)


async def test_access_through_a_team_and_the_best_of_several_entries(scope, owner, member_of):
    alpha, beta = await _two_projects(scope, owner)
    bea = await member_of(owner, Role.EDITOR, "bea", projects=[])
    async with scope(owner) as s:
        team = await teams.create_team(s, owner, "Crew")
        await teams.add_team_member(s, owner, uuid.UUID(team["id"]), await _member_id(s, bea))
        await teams.add_project_member(s, owner, alpha, "viewer", team_id=uuid.UUID(team["id"]))
    async with scope(bea) as s:
        assert [p.slug for p in await svc.list_projects(s, bea)] == [alpha]
        with pytest.raises(ForbiddenError):
            await get_project(s, bea, alpha, need=Role.EDITOR)  # the team is only a viewer
        with pytest.raises(NotFoundError):
            await get_project(s, bea, beta)
    async with scope(owner) as s:  # a direct entry as editor wins over the team's viewer
        await teams.add_project_member(
            s, owner, alpha, "editor", member_id=await _member_id(s, bea)
        )
    async with scope(bea) as s:
        assert (await get_project(s, bea, alpha, need=Role.EDITOR)).slug == alpha
    async with scope(owner) as s:  # deleting the team takes away what came only through it
        await teams.delete_team(s, owner, uuid.UUID(team["id"]))
        entries = (await teams.list_project_members(s, owner, alpha))["entries"]
        assert [e["kind"] for e in entries] == ["member"]


async def test_taking_a_member_off_a_project_is_immediate(scope, owner, member_of):
    alpha, _ = await _two_projects(scope, owner)
    ana = await member_of(owner, Role.EDITOR, "ana", projects=[alpha])
    async with scope(owner) as s:
        listing = await teams.list_project_members(s, owner, alpha)
        entry = next(e for e in listing["entries"] if e["email"] == "ana@example.org")
        await teams.remove_project_member(s, owner, alpha, uuid.UUID(entry["id"]))
    async with scope(ana) as s:
        with pytest.raises(NotFoundError):
            await get_project(s, ana, alpha)


async def test_removing_a_member_from_the_workspace_removes_their_rows(scope, owner, member_of):
    alpha, _ = await _two_projects(scope, owner)
    ana = await member_of(owner, Role.EDITOR, "ana", projects=[alpha])
    async with scope(owner) as s:
        await workspaces.remove_member(s, owner, await _member_id(s, ana))
        assert (await s.execute(select(ProjectMember))).first() is None
        boss = await _member_id(s, await member_of(owner, Role.OWNER, "boss", projects=[]))
        with pytest.raises(ForbiddenError):  # an owner is demoted first, never removed
            await workspaces.remove_member(s, owner, boss)


async def test_a_lowered_owner_still_sees_every_project(scope, owner):
    """An MCP token without the admin scope acts as an editor or viewer, but it is still the owner."""
    alpha, beta = await _two_projects(scope, owner)
    lowered = replace(owner, role=Role.VIEWER)
    assert lowered.owner is True
    async with scope(lowered) as s:
        assert {p.slug for p in await svc.list_projects(s, lowered)} == {alpha, beta}
        assert (await get_project(s, lowered, beta)).slug == beta
        with pytest.raises(ForbiddenError):  # but the lowered role still limits what they do
            await get_project(s, lowered, beta, need=Role.EDITOR)


async def test_whoever_creates_a_project_is_its_editor(scope, owner, member_of):
    ana = await member_of(owner, Role.EDITOR, "ana", projects=[])
    async with scope(ana) as s:
        mine = await svc.create_project(s, ana, ProjectIn(title="Hers"))
        assert [p.slug for p in await svc.list_projects(s, ana)] == [mine.slug]
        await svc.update_project(s, ana, mine.slug, svc.ProjectPatch(title="Hers!"))
    async with scope(owner) as s:  # the owner sees it too, and who has it
        people = (await teams.list_project_members(s, owner, mine.slug))["people"]
        assert [(p["email"], p["role"]) for p in people] == [("ana@example.org", "editor")]


async def test_project_member_management_rules(scope, owner, member_of):
    alpha, beta = await _two_projects(scope, owner)
    ana = await member_of(owner, Role.EDITOR, "ana", projects=[])
    other_owner = await member_of(owner, Role.OWNER, "boss2", projects=[])
    async with scope(owner) as s:
        mid = await _member_id(s, ana)
        with pytest.raises(ValidationError):  # a person or a team, not both, not neither
            await teams.add_project_member(s, owner, alpha, "editor")
        with pytest.raises(ValidationError):
            await teams.add_project_member(
                s, owner, alpha, "editor", member_id=mid, team_id=uuid.uuid4()
            )
        with pytest.raises(ValidationError):  # the owner is not a project role
            await teams.add_project_member(s, owner, alpha, "owner", member_id=mid)
        with pytest.raises(ValidationError):  # and needs no row
            await teams.add_project_member(
                s, owner, alpha, "editor", member_id=await _member_id(s, other_owner)
            )
        first = await teams.add_project_member(s, owner, alpha, "viewer", member_id=mid)
        again = await teams.add_project_member(s, owner, alpha, "editor", member_id=mid)
        assert first["id"] == again["id"] and again["role"] == "editor"  # idempotent, role changes
        changed = await teams.set_project_member_role(
            s, owner, alpha, uuid.UUID(first["id"]), "viewer"
        )
        assert changed["role"] == "viewer"
        with pytest.raises(NotFoundError):  # an entry of another project is not found
            await teams.remove_project_member(s, owner, beta, uuid.UUID(first["id"]))
    async with scope(ana) as s:  # only the owner manages
        with pytest.raises(ForbiddenError):
            await teams.add_project_member(s, ana, alpha, "editor", member_id=mid)
        with pytest.raises(ForbiddenError):
            await teams.create_team(s, ana, "x")


async def test_people_list_shows_effective_roles(scope, owner, member_of):
    alpha, _ = await _two_projects(scope, owner)
    await member_of(owner, Role.OWNER, "boss", projects=[])
    await member_of(owner, Role.VIEWER, "vic", projects=[alpha], project_role=Role.EDITOR)
    await member_of(owner, Role.EDITOR, "edi", projects=[alpha], project_role=Role.VIEWER)
    async with scope(owner) as s:
        people = (await teams.list_project_members(s, owner, alpha))["people"]
        roles = {p["email"]: p["role"] for p in people}
        assert roles == {
            "boss@example.org": "owner",
            "vic@example.org": "viewer",  # workspace viewer capped
            "edi@example.org": "viewer",  # project viewer caps the workspace editor
        }


async def test_teams_are_unique_per_workspace_and_listed_by_membership(scope, owner, member_of):
    ana = await member_of(owner, Role.EDITOR, "ana", projects=[])
    async with scope(owner) as s:
        crew = await teams.create_team(s, owner, "  Crew   one ")
        assert crew["name"] == "Crew one"
        await teams.create_team(s, owner, "Other")
        with pytest.raises(Exception, match="already exists"):
            await teams.create_team(s, owner, "Crew one")
        renamed = await teams.rename_team(s, owner, uuid.UUID(crew["id"]), "Crew uno")
        assert renamed["name"] == "Crew uno"
        await teams.add_team_member(s, owner, uuid.UUID(crew["id"]), await _member_id(s, ana))
        assert {t["name"] for t in await teams.list_teams(s, owner)} == {"Crew uno", "Other"}
    async with scope(ana) as s:  # a member sees only the teams they are in
        assert [t["name"] for t in await teams.list_teams(s, ana)] == ["Crew uno"]


async def test_an_invitation_lands_the_person_on_a_team_and_a_project(
    scope, owner, engines, member_of
):
    await member_of(owner, Role.OWNER, "boss", projects=[])  # the first member would be the owner
    from sqlalchemy.ext.asyncio import async_sessionmaker

    from lightwake_domain.db import owner_scope

    alpha, beta = await _two_projects(scope, owner)
    async with scope(owner) as s:
        team = await teams.create_team(s, owner, "Crew")
        pid = (await get_project(s, owner, alpha)).id
        inv, token = await workspaces.invite(
            s,
            owner,
            "new@example.org",
            Role.EDITOR,
            team_id=uuid.UUID(team["id"]),
            project_id=pid,
            project_role="viewer",
        )
        assert inv.project_role == "viewer"
        with pytest.raises(ValidationError):  # a project role needs a project
            await workspaces.invite(s, owner, "x@example.org", Role.VIEWER, project_role="viewer")
        with pytest.raises(NotFoundError):
            await workspaces.invite(s, owner, "x@example.org", Role.VIEWER, team_id=uuid.uuid4())
    from lightwake_domain.persistence.models import AuthUser

    factory = async_sessionmaker(engines[0], expire_on_commit=False)
    async with owner_scope(factory) as s:
        s.add(AuthUser(id="u-new", email="new@example.org", name="New", emailVerified=True))
        await s.flush()
        actor = await workspaces.resolve_member(
            s, user_id="u-new", email="new@example.org", invitation_token=token
        )
    async with scope(actor) as s:
        assert [p.slug for p in await svc.list_projects(s, actor)] == [alpha]
        with pytest.raises(ForbiddenError):  # the role the owner chose: a viewer on the project
            await get_project(s, actor, alpha, need=Role.EDITOR)
        assert [t["name"] for t in await teams.list_teams(s, actor)] == ["Crew"]
    async with scope(owner) as s:
        assert await workspaces.list_invitations(s, owner) == []  # it was used


async def test_an_existing_member_accepts_an_invitation_to_a_project(scope, owner, member_of):
    alpha, beta = await _two_projects(scope, owner)
    ana = await member_of(owner, Role.EDITOR, "ana", projects=[])
    async with scope(owner) as s:
        pid = (await get_project(s, owner, beta)).id
        _, token = await workspaces.invite(
            s, owner, "ana@example.org", Role.EDITOR, project_id=pid, project_role="editor"
        )
        _, wrong = await workspaces.invite(
            s, owner, "someone@example.org", Role.EDITOR, project_id=pid
        )
    async with scope(ana) as s:
        with pytest.raises(NotFoundError):  # an invitation for another address is not hers
            await workspaces.accept_invitation(s, ana, wrong)
        assert (await workspaces.accept_invitation(s, ana, token))["project_id"] == str(pid)
    async with scope(ana) as s:
        assert [p.slug for p in await svc.list_projects(s, ana)] == [beta]
        with pytest.raises(NotFoundError):  # used once
            await workspaces.accept_invitation(s, ana, token)


# ── Rows found by their own id ──────────────────────────────────────────────


async def test_generations_assets_and_jobs_of_a_hidden_project_do_not_exist(
    scope, owner, member_of, tmp_path
):
    alpha, beta = await _two_projects(scope, owner)
    ana = await member_of(owner, Role.EDITOR, "ana", projects=[alpha])
    storage = LocalStorage(tmp_path)
    async with scope(owner) as s:
        gen = await generations.budget(
            s, owner, "image", {"shot": "1.1"}, {"prompt": "x"}, FakeGenerator(), project_ref=beta
        )
        asset = await media.store_asset(
            s,
            owner,
            storage,
            b"%PDF-1.7",
            kind=AssetKind.FILE,
            mime="application/pdf",
            project=await get_project(s, owner, beta),
        )
        project_b = await get_project(s, owner, beta)
        gen_id, asset_id = gen.id, asset.id
    async with scope(ana) as s:
        for call in (
            generations.get_generation(s, ana, gen_id),
            generations.approve(s, ana, gen_id, managed=()),
            generations.discard(s, ana, gen_id),
            generations.get_batch(s, ana, uuid.uuid4(), beta),
            media.authorize_asset_read(s, ana, asset),
            media.add_reference(s, ana, asset_id),
            jobs.enqueue(s, ana, "derive_asset", {"asset_id": str(asset_id)}),
            jobs.enqueue(s, ana, "refresh_weather", {"project": beta}),
            jobs.enqueue(s, ana, "download_generation", {"generation_id": str(gen_id)}),
        ):
            with pytest.raises(NotFoundError):
                await call
        assert await generations.list_generations(s, ana) == []
        assert await media.list_references(s, ana) == []
        assert project_b.id  # the project object itself is the owner's; ana never got it
    async with scope(owner) as s:
        assert [g.id for g in await generations.list_generations(s, owner)] == [gen_id]


async def test_the_money_summary_only_counts_visible_projects(scope, owner, member_of):
    from lightwake_domain.services import spend

    alpha, beta = await _two_projects(scope, owner)
    ana = await member_of(owner, Role.EDITOR, "ana", projects=[alpha])
    async with scope(owner) as s:
        await generations.budget(
            s, owner, "image", {}, {"prompt": "x"}, FakeGenerator(), project_ref=beta
        )
        g_a = await generations.budget(
            s, owner, "image", {}, {"prompt": "y"}, FakeGenerator(), project_ref=alpha
        )
        await generations.approve(s, owner, g_a.id, managed=())
        assert len(await spend.list_month(s, owner)) == 2
    async with scope(ana) as s:
        rows = await spend.list_month(s, ana)
        assert [r.project_slug for r in rows] == [alpha]
        summary = await spend.summary(s, ana)
        assert summary["committed"] == float(Decimal("0.05"))


async def test_restoring_an_old_snapshot_does_not_rewrite_who_has_access(
    scope, owner, member_of, example_v0
):
    from lightwake_domain import exchange
    from lightwake_domain.services import snapshots

    async with scope(owner) as s:
        slug = (await exchange.import_v0(s, owner, example_v0)).slug
    ana = await member_of(owner, Role.EDITOR, "ana", projects=[])
    bob = await member_of(owner, Role.EDITOR, "bob", projects=[slug])
    async with scope(owner) as s:  # the snapshot is taken while bob is on the project, ana is not
        snap = await snapshots.take(s, owner, slug, "before")
        await teams.add_project_member(s, owner, slug, "editor", member_id=await _member_id(s, ana))
        listing = await teams.list_project_members(s, owner, slug)
        bob_entry = next(e for e in listing["entries"] if e["email"] == "bob@example.org")
        await teams.remove_project_member(s, owner, slug, uuid.UUID(bob_entry["id"]))
    async with scope(owner) as s:
        await snapshots.restore(s, owner, slug, snap.id)
    async with scope(ana) as s:  # access is not part of a snapshot: ana keeps it
        assert (await get_project(s, ana, slug)).slug == slug
    async with scope(bob) as s:  # and bob does not get it back
        with pytest.raises(NotFoundError):
            await get_project(s, bob, slug)


async def test_the_system_actor_the_worker_runs_as_sees_and_writes_every_project(
    scope, owner, member_of
):
    """Nobody puts the worker on a project: it is the workspace owner for visibility."""
    from lightwake_domain.auth import system_actor

    alpha, _ = await _two_projects(scope, owner)
    ana = await member_of(owner, Role.EDITOR, "ana", projects=[])
    async with scope(ana) as s:
        theirs = (await svc.create_project(s, ana, ProjectIn(title="Gamma"))).slug  # only ana
    system = system_actor(owner.workspace_id)
    async with scope(system) as s:
        assert {p.slug for p in await svc.list_projects(s, system)} >= {alpha, theirs}
        for slug in (alpha, theirs):
            assert (await get_project(s, system, slug, Role.EDITOR)).slug == slug


async def test_a_store_review_account_cannot_invite_anybody(scope, owner, engines, member_of):
    """ADR-051: the store-review account (reserved test domain) is an owner on Free, so the seat
    limit does not stop a viewer invitation; the account itself is refused, by any role."""
    from sqlalchemy import update
    from sqlalchemy.ext.asyncio import AsyncSession

    from lightwake_domain.persistence.models import Member

    reviewer = await member_of(owner, Role.OWNER, "reviewer")
    async with AsyncSession(engines[0]) as s, s.begin():
        await s.execute(
            update(Member)
            .where(Member.user_id == "reviewer")
            .values(email="revision@demo.lightwake.test")
        )
    async with scope(reviewer) as s:
        for role in (Role.VIEWER, Role.EDITOR):
            with pytest.raises(ForbiddenError, match="cannot invite"):
                await workspaces.invite(s, reviewer, "someone@example.org", role)
    async with scope(owner) as s:  # anybody else still invites
        inv, _ = await workspaces.invite(s, owner, "someone@example.org", Role.VIEWER)
        assert inv.email == "someone@example.org"
