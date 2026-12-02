# SPDX-License-Identifier: AGPL-3.0-or-later
"""Several workspaces on one instance (ADR-002 phase B, issue #43): provisioning through the
extension point, which workspace a person acts in, and what stays bound to one."""

from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError, NotFoundError, WorkspaceLimitError
from lightwake_domain.extensions import reset_extensions
from lightwake_domain.persistence.models import (
    AuthSession,
    AuthUser,
    Invitation,
    Member,
    Project,
    Workspace,
)
from lightwake_domain.services import mcp_oauth, workspaces
from lightwake_domain.testing import _Unlimited, lift_workspace_limit


@pytest.fixture(autouse=True)
def _registry():
    reset_extensions()
    yield
    reset_extensions()


@pytest.fixture
def multi():
    lift_workspace_limit()


async def _user(engines, uid: str) -> None:
    async with AsyncSession(engines[0]) as s, s.begin():
        s.add(AuthUser(id=uid, email=f"{uid}@example.org", name=uid, emailVerified=True))


async def _owner_of_first(engines, uid: str = "ana") -> Actor:
    """A person who claims an empty instance: owner of the default workspace."""
    await _user(engines, uid)
    async with AsyncSession(engines[0]) as s, s.begin():
        return await workspaces.resolve_member(s, user_id=uid, email=f"{uid}@example.org")


async def test_community_holds_one_workspace_and_the_second_is_refused(engines):
    ana = await _owner_of_first(engines)
    async with AsyncSession(engines[0]) as s, s.begin():
        with pytest.raises(WorkspaceLimitError) as caught:
            await workspaces.create_workspace(s, ana, "Second")
    assert caught.value.context["limit"] == 1
    async with AsyncSession(engines[0]) as s:
        assert (await s.execute(select(Workspace))).scalars().all().__len__() == 1


async def test_a_multi_workspace_edition_creates_more_and_the_creator_owns_them(engines, multi):
    ana = await _owner_of_first(engines)
    async with AsyncSession(engines[0]) as s, s.begin():
        ws, member = await workspaces.create_workspace(s, ana, "  Second   space ")
        name, role = ws.name, member.role
    assert name == "Second space" and role == Role.OWNER
    async with AsyncSession(engines[0]) as s:
        mine = await workspaces.list_for_user(s, "ana", ana.workspace_id)
    assert [(w.name, w.role, w.active) for w in mine] == [
        ("Workspace", Role.OWNER, True),
        ("Second space", Role.OWNER, False),
    ]


async def test_the_list_counts_each_workspaces_visible_projects_and_not_archived_ones(
    engines, multi, member_of
):
    ana = await _owner_of_first(engines)
    async with AsyncSession(engines[0]) as s, s.begin():
        second, _ = await workspaces.create_workspace(s, ana, "Second")
        second_id = second.id
        for ws_id, title, status in (
            (ana.workspace_id, "One", "idea"),
            (ana.workspace_id, "Two", "shooting"),
            (ana.workspace_id, "Gone", "archived"),
            (second_id, "Elsewhere", "idea"),
        ):
            s.add(Project(workspace_id=ws_id, title=title, slug=title.lower(), status=status))
    async with AsyncSession(engines[0]) as s:
        mine = await workspaces.list_for_user(s, "ana", ana.workspace_id)
    assert [(w.name, w.project_count) for w in mine] == [("Workspace", 2), ("Second", 1)]
    # a viewer on one project of the first workspace counts what they are on, not the total
    viewer = await member_of(ana, Role.VIEWER, "vi", projects=["one"])
    async with AsyncSession(engines[0]) as s:
        theirs = await workspaces.list_for_user(s, "vi", viewer.workspace_id)
    assert [(w.name, w.role, w.project_count) for w in theirs] == [("Workspace", Role.VIEWER, 1)]


async def test_can_create_workspace_follows_role_and_the_instance_cap(engines, multi, member_of):
    ana = await _owner_of_first(engines)
    editor = await member_of(ana, Role.EDITOR, "ed")
    async with AsyncSession(engines[0]) as s:
        assert await workspaces.can_create_workspace(s, ana) is True
        assert await workspaces.can_create_workspace(s, editor) is False  # not an owner
    reset_extensions()  # Community again: one workspace, and it exists
    async with AsyncSession(engines[0]) as s:
        assert await workspaces.can_create_workspace(s, ana) is False


async def test_can_create_workspace_asks_a_provisioning_that_decides_per_person(
    engines, member_of, monkeypatch
):
    """A per-person rule (Cloud's plan) has no instance `limit`: the provisioning answers through
    its optional `can_create_workspace`, so the web never offers what the `POST` would refuse."""
    from lightwake_domain.extensions import get_extensions
    from lightwake_domain.extensions.community import SingleWorkspaceProvisioning

    ana = await _owner_of_first(engines)
    editor = await member_of(ana, Role.EDITOR, "ed")
    asked: list[Actor] = []

    class PerPerson(SingleWorkspaceProvisioning):
        answer = False

        async def can_create_workspace(self, session, actor):
            asked.append(actor)
            return self.answer

    monkeypatch.delenv("MAX_WORKSPACES", raising=False)
    prov = PerPerson(_Unlimited())
    assert prov.limit is None  # without the hook the base would assume yes
    get_extensions().provisioning = prov
    async with AsyncSession(engines[0]) as s:
        assert await workspaces.can_create_workspace(s, ana) is False
        PerPerson.answer = True
        assert await workspaces.can_create_workspace(s, ana) is True
        assert await workspaces.can_create_workspace(s, editor) is False  # role first, not asked
    assert [a.user_id for a in asked] == ["ana", "ana"]

    # an instance cap still holds when the per-person rule says yes (one workspace exists)
    get_extensions().provisioning = PerPerson(_Unlimited(), max_workspaces=1)
    async with AsyncSession(engines[0]) as s:
        assert await workspaces.can_create_workspace(s, ana) is False
    assert len(asked) == 2  # refused by the cap before asking


async def test_only_an_owner_creates_workspaces(engines, multi, member_of):
    ana = await _owner_of_first(engines)
    editor = await member_of(ana, Role.EDITOR, "ed")
    async with AsyncSession(engines[0]) as s, s.begin():
        with pytest.raises(ForbiddenError):
            await workspaces.create_workspace(s, editor, "Nope")


async def test_a_new_workspace_is_never_claimable_by_the_next_sign_in(engines, multi):
    ana = await _owner_of_first(engines)
    async with AsyncSession(engines[0]) as s, s.begin():
        ws, _ = await workspaces.create_workspace(s, ana, "Second")
        ws_id = ws.id
    await _user(engines, "eve")
    async with AsyncSession(engines[0]) as s, s.begin():
        # a stranger lands nowhere: the default workspace has members and no invitation exists
        with pytest.raises(ForbiddenError):
            await workspaces.resolve_member(s, user_id="eve", email="eve@example.org")
    async with AsyncSession(engines[0]) as s:
        owners = (
            (await s.execute(select(Member).where(Member.workspace_id == ws_id))).scalars().all()
        )
    assert [m.user_id for m in owners] == ["ana"]


async def _two(engines):
    ana = await _owner_of_first(engines)
    async with AsyncSession(engines[0]) as s, s.begin():
        ws, _ = await workspaces.create_workspace(s, ana, "Second")
        second = SimpleNamespace(id=ws.id)  # the row expires on commit: keep only the id
    return ana, second


async def test_resolution_prefers_the_chosen_then_the_last_used_then_the_first(engines, multi):
    ana, second = await _two(engines)
    async with AsyncSession(engines[0]) as s, s.begin():  # nothing chosen: the first they joined
        actor = await workspaces.resolve_member(s, user_id="ana", email="ana@example.org")
    assert actor.workspace_id == ana.workspace_id
    async with AsyncSession(engines[0]) as s, s.begin():  # a session chose the second
        actor = await workspaces.resolve_member(
            s, user_id="ana", email="ana@example.org", workspace_id=second.id
        )
    assert actor.workspace_id == second.id
    async with AsyncSession(engines[0]) as s, s.begin():
        await workspaces.set_active(s, "ana", second.id)  # last used, no session
    async with AsyncSession(engines[0]) as s, s.begin():
        actor = await workspaces.resolve_member(s, user_id="ana", email="ana@example.org")
    assert actor.workspace_id == second.id


async def test_the_choice_is_a_hint_never_authority(engines, multi):
    ana, second = await _two(engines)
    await _user(engines, "bob")
    async with AsyncSession(engines[0]) as s, s.begin():
        await workspaces.invite(s, ana, "bob@example.org", Role.VIEWER)
        # bob is in nothing yet; a forged choice of the second workspace does not put him there
        s.add(
            Member(
                workspace_id=ana.workspace_id, user_id="bob", email="b@example.com", role="viewer"
            )
        )
    async with AsyncSession(engines[0]) as s, s.begin():
        actor = await workspaces.resolve_member(
            s, user_id="bob", email="bob@example.org", workspace_id=second.id
        )
    assert actor.workspace_id == ana.workspace_id
    async with AsyncSession(engines[0]) as s, s.begin():
        with pytest.raises(ForbiddenError):
            await workspaces.set_active(s, "bob", second.id)
        with pytest.raises(ForbiddenError):
            await workspaces.member_in(s, "bob", second.id)


async def test_set_active_remembers_it_on_the_session(engines, multi):
    ana, second = await _two(engines)
    async with AsyncSession(engines[0]) as s, s.begin():
        s.add(
            AuthSession(
                id="s1",
                expiresAt=datetime.now(UTC) + timedelta(days=1),
                token="tok",
                userId="ana",
            )
        )
        s.add(
            AuthSession(
                id="s2",
                expiresAt=datetime.now(UTC) + timedelta(days=1),
                token="tok2",
                userId="ana",
            )
        )
    async with AsyncSession(engines[0]) as s, s.begin():
        await workspaces.set_active(s, "ana", second.id, "tok")
    async with AsyncSession(engines[0]) as s:
        rows = dict(
            (await s.execute(select(AuthSession.id, AuthSession.active_workspace_id))).all()
        )
    assert rows == {"s1": second.id, "s2": None}  # per session


async def test_an_invitation_joins_the_workspace_that_sent_it(engines, multi):
    ana, second = await _two(engines)
    await _user(engines, "bob")
    second_owner = Actor(workspace_id=second.id, user_id="ana", role=Role.OWNER)
    async with AsyncSession(engines[0]) as s, s.begin():
        _, token = await workspaces.invite(s, second_owner, "bob@example.org", Role.VIEWER)
    async with AsyncSession(engines[0]) as s, s.begin():
        assert await workspaces.may_create_user(s, "bob@example.org", None)
        actor = await workspaces.resolve_member(
            s, user_id="bob", email="bob@example.org", invitation_token=token
        )
    assert actor.workspace_id == second.id and actor.role == Role.VIEWER
    async with AsyncSession(engines[0]) as s:
        assert await s.scalar(select(Invitation.accepted_at)) is not None


async def test_an_existing_member_accepts_an_invitation_to_another_workspace(engines, multi):
    ana, second = await _two(engines)
    await _user(engines, "bob")
    async with AsyncSession(engines[0]) as s, s.begin():
        s.add(
            Member(
                workspace_id=ana.workspace_id,
                user_id="bob",
                email="bob@example.org",
                role="viewer",
            )
        )
    second_owner = Actor(workspace_id=second.id, user_id="ana", role=Role.OWNER)
    async with AsyncSession(engines[0]) as s, s.begin():
        _, token = await workspaces.invite(s, second_owner, "bob@example.org", Role.EDITOR)
    bob = Actor(workspace_id=ana.workspace_id, user_id="bob", role=Role.VIEWER)
    async with AsyncSession(engines[0]) as s, s.begin():
        # an ordinary request carrying the token does not move an existing member...
        actor = await workspaces.resolve_member(
            s, user_id="bob", email="bob@example.org", invitation_token=token
        )
        assert actor.workspace_id == ana.workspace_id
        # ...accepting does: they join the workspace that invited them, with that role
        out = await workspaces.accept_invitation(s, bob, token)
    assert out["workspace_id"] == str(second.id)
    async with AsyncSession(engines[0]) as s, s.begin():
        actor = await workspaces.resolve_member(s, user_id="bob", email="bob@example.org")
    assert actor.workspace_id == second.id and actor.role == Role.EDITOR  # and lands there next
    async with AsyncSession(engines[0]) as s:
        assert {w.name for w in await workspaces.list_for_user(s, "bob")} == {"Workspace", "Second"}


async def test_accepting_someone_elses_invitation_finds_nothing(engines, multi):
    ana, second = await _two(engines)
    await _user(engines, "bob")
    await _user(engines, "eve")
    async with AsyncSession(engines[0]) as s, s.begin():
        s.add(
            Member(
                workspace_id=ana.workspace_id, user_id="eve", email="e@example.com", role="viewer"
            )
        )
        _, token = await workspaces.invite(
            s,
            Actor(workspace_id=second.id, user_id="ana", role=Role.OWNER),
            "bob@example.org",
            Role.VIEWER,
        )
    eve = Actor(workspace_id=ana.workspace_id, user_id="eve", role=Role.VIEWER)
    async with AsyncSession(engines[0]) as s, s.begin():
        with pytest.raises(NotFoundError):  # addressed to bob@, not to eve
            await workspaces.accept_invitation(s, eve, token)


async def test_list_for_user_never_shows_someone_elses_workspaces(engines, multi):
    ana, _ = await _two(engines)
    await _user(engines, "bob")
    async with AsyncSession(engines[0]) as s:
        assert await workspaces.list_for_user(s, "bob") == []


async def test_a_grant_stays_in_the_workspace_it_was_consented_in(engines, multi):
    ana, second = await _two(engines)
    async with AsyncSession(engines[0]) as s, s.begin():
        actor = await mcp_oauth.member_for_user(s, "ana", second.id, bound=True)
        assert actor.workspace_id == second.id
        # the person is not in a third place: a bound lookup never falls back to another one
        await _user_in_session(s)
        with pytest.raises(ForbiddenError):
            await mcp_oauth.member_for_user(s, "zed", second.id, bound=True)
        with pytest.raises(ForbiddenError):
            await mcp_oauth.member_for_user(s, "ana", None, bound=True)
        # at consent the session's workspace is honoured, and a bad hint falls back
        chosen = await mcp_oauth.member_for_user(s, "ana", second.id)
        assert chosen.workspace_id == second.id


async def _user_in_session(s: AsyncSession) -> None:
    s.add(AuthUser(id="zed", email="zed@example.org", name="z", emailVerified=True))
    await s.flush()
    await s.execute(text("SELECT 1"))


# ── Who asks to create a workspace (ADR-046 contract) ───────────────────────


class _Recorder:
    """A provisioning that records who asked, as an external edition would read it."""

    def __init__(self) -> None:
        self.seen: list[Actor | None] = []

    async def create_workspace(self, session, actor, name):
        self.seen.append(actor)
        ws = Workspace(name=name)
        session.add(ws)
        await session.flush()
        return ws


async def test_the_service_tells_provisioning_who_asks_with_the_role_of_the_row(engines):
    from lightwake_domain.extensions import get_extensions

    ana = await _owner_of_first(engines)
    recorder = _Recorder()
    get_extensions().provisioning = recorder
    async with AsyncSession(engines[0]) as s, s.begin():
        await workspaces.create_workspace(s, ana, "Second")
    asked = recorder.seen[0]
    assert asked is not None and (asked.user_id, asked.role) == ("ana", Role.OWNER)
    # the instance bootstrap is the only call without a person
    async with AsyncSession(engines[0]) as s, s.begin():
        await s.execute(text("TRUNCATE members, workspaces CASCADE"))
        await workspaces.instance_workspace(s)
    assert recorder.seen[1] is None


async def test_community_provisioning_refuses_anyone_but_an_owner():
    from lightwake_domain.extensions.community import SingleWorkspaceProvisioning

    prov = SingleWorkspaceProvisioning(_Unlimited())
    for role in (Role.EDITOR, Role.VIEWER, Role.CLIENT):
        with pytest.raises(ForbiddenError):
            await prov.create_workspace(None, Actor(uuid.uuid4(), "x", role), "Nope")  # type: ignore[arg-type]


async def test_the_operator_cap_only_lowers_the_edition_limit(engines, monkeypatch):
    from lightwake_domain.extensions.community import (
        CommunityEdition,
        SingleWorkspaceProvisioning,
    )

    for raw, edition, expected in (
        (None, CommunityEdition(), 1),  # default: today's behaviour
        ("", _Unlimited(), None),
        ("2", _Unlimited(), 2),
        ("5", CommunityEdition(), 1),  # cannot lift the edition's own limit
    ):
        monkeypatch.delenv("MAX_WORKSPACES", raising=False)
        if raw is not None:
            monkeypatch.setenv("MAX_WORKSPACES", raw)
        assert SingleWorkspaceProvisioning(edition).limit == expected
    for bad in ("0", "-1", "two"):
        monkeypatch.setenv("MAX_WORKSPACES", bad)
        with pytest.raises(ValueError, match="MAX_WORKSPACES"):
            SingleWorkspaceProvisioning(_Unlimited())


async def test_the_operator_cap_stops_the_instance_at_n_workspaces(engines, monkeypatch):
    from lightwake_domain.extensions import get_extensions
    from lightwake_domain.extensions.community import SingleWorkspaceProvisioning

    monkeypatch.setenv("MAX_WORKSPACES", "2")
    ana = await _owner_of_first(engines)
    get_extensions().provisioning = SingleWorkspaceProvisioning(_Unlimited())
    async with AsyncSession(engines[0]) as s, s.begin():
        await workspaces.create_workspace(s, ana, "Second")
    async with AsyncSession(engines[0]) as s, s.begin():
        with pytest.raises(WorkspaceLimitError) as caught:
            await workspaces.create_workspace(s, ana, "Third")
    assert caught.value.context["limit"] == 2


# ── An empty workspace is never claimed through an invitation ──────────────


async def _delete_account(engines, user_id: str) -> None:
    """The account goes away as Better Auth does it (app role); memberships cascade."""
    async with AsyncSession(engines[1]) as s, s.begin():
        await s.execute(text('DELETE FROM "user" WHERE id = :u'), {"u": user_id})


async def _members_of(engines, ws_id) -> list[str]:
    async with AsyncSession(engines[0]) as s:
        rows = await s.execute(select(Member.user_id).where(Member.workspace_id == ws_id))
        return list(rows.scalars())


async def test_an_invitation_never_opens_a_workspace_left_without_members(engines, multi):
    ana = await _owner_of_first(engines)
    async with AsyncSession(engines[0]) as s, s.begin():
        ws, _ = await workspaces.create_workspace(s, ana, "Second")
        second = Actor(workspace_id=ws.id, user_id="ana", role=Role.OWNER)
    async with AsyncSession(engines[0]) as s, s.begin():
        _, token = await workspaces.invite(s, second, "bob@example.org", Role.VIEWER)
    # Ana is the only owner and member of both spaces; her account goes
    await _delete_account(engines, "ana")
    assert await _members_of(engines, second.workspace_id) == []
    await _user(engines, "bob")
    for owner_email in (None, "bob@example.org"):  # pinned or not, the holder does not win it
        async with AsyncSession(engines[0]) as s, s.begin():
            with pytest.raises(ForbiddenError):
                await workspaces.resolve_member(
                    s,
                    user_id="bob",
                    email="bob@example.org",
                    invitation_token=token,
                    owner_email=owner_email,
                )
    assert await _members_of(engines, second.workspace_id) == []
    async with AsyncSession(engines[0]) as s:
        inv = (await s.execute(select(Invitation))).scalar_one()
    assert inv.accepted_at is None  # not consumed


async def test_accepting_an_invitation_to_an_emptied_workspace_does_not_make_an_owner(
    engines, multi
):
    ana = await _owner_of_first(engines)
    async with AsyncSession(engines[0]) as s, s.begin():
        ws, _ = await workspaces.create_workspace(s, ana, "Second")
        second = Actor(workspace_id=ws.id, user_id="ana", role=Role.OWNER)
    # Bob belongs to the default space (as ana's viewer) and is invited to the second one
    from lightwake_domain.testing import add_member

    bob = await add_member(engines[0], ana.workspace_id, "bob", Role.VIEWER)
    async with AsyncSession(engines[0]) as s, s.begin():
        _, token = await workspaces.invite(s, second, "bob@example.org", Role.VIEWER)
        # the second space is left with nobody in it
        await s.execute(
            text("DELETE FROM members WHERE workspace_id = :w"), {"w": str(second.workspace_id)}
        )
    async with AsyncSession(engines[0]) as s, s.begin():
        with pytest.raises(ForbiddenError):
            await workspaces.accept_invitation(s, bob, token)
    assert await _members_of(engines, second.workspace_id) == []


async def test_an_emptied_default_workspace_is_claimed_only_under_the_owner_email_rule(engines):
    ana = await _owner_of_first(engines)
    async with AsyncSession(engines[0]) as s, s.begin():
        _, token = await workspaces.invite(s, ana, "bob@example.org", Role.EDITOR)
    await _delete_account(engines, "ana")  # the instance is empty again, an invitation is left
    await _user(engines, "bob")
    # pinned to somebody else: the holder of the invitation (or anyone else) stays out
    for tok in (token, None):
        async with AsyncSession(engines[0]) as s, s.begin():
            with pytest.raises(ForbiddenError):
                await workspaces.resolve_member(
                    s,
                    user_id="bob",
                    email="bob@example.org",
                    invitation_token=tok,
                    owner_email="carol@example.org",
                )
    # the configured owner claims it, and the stale invitation does not survive the claim
    await _user(engines, "carol")
    async with AsyncSession(engines[0]) as s, s.begin():
        got = await workspaces.resolve_member(
            s, user_id="carol", email="carol@example.org", owner_email="carol@example.org"
        )
    assert got.role == Role.OWNER
    async with AsyncSession(engines[0]) as s:
        assert (await s.execute(select(Invitation))).scalars().all() == []
        # and Bob's token is now worthless: nothing to join with
    async with AsyncSession(engines[0]) as s, s.begin():
        with pytest.raises(ForbiddenError):
            await workspaces.resolve_member(
                s,
                user_id="bob",
                email="bob@example.org",
                invitation_token=token,
                owner_email="carol@example.org",
            )


async def test_with_no_owner_email_the_first_to_sign_in_claims_an_emptied_default_workspace(
    engines,
):
    """Not a regression: the phase-A rule, protected by `OWNER_EMAIL`, not by this change."""
    ana = await _owner_of_first(engines)
    async with AsyncSession(engines[0]) as s, s.begin():
        await workspaces.invite(s, ana, "bob@example.org", Role.VIEWER)
    await _delete_account(engines, "ana")
    await _user(engines, "dave")
    async with AsyncSession(engines[0]) as s, s.begin():
        got = await workspaces.resolve_member(s, user_id="dave", email="dave@example.org")
    assert got.role == Role.OWNER


async def test_community_provisioning_refuses_an_anonymous_call_once_a_workspace_exists(engines):
    from lightwake_domain.extensions.community import SingleWorkspaceProvisioning

    prov = SingleWorkspaceProvisioning(_Unlimited())
    async with AsyncSession(engines[0]) as s, s.begin():
        await prov.create_workspace(s, None, "First")  # the bootstrap
        with pytest.raises(ForbiddenError):
            await prov.create_workspace(s, None, "Second")
