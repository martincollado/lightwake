# SPDX-License-Identifier: AGPL-3.0-or-later
"""Suspending people and workspaces (ADR-054): the operations, the audit trail, and that every way
of resolving a person into an Actor refuses a suspended person or workspace, while another workspace
of the same person keeps working."""

from datetime import UTC, datetime
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.enums import Privacy, Role
from lightwake_domain.errors import (
    AccountSuspendedError,
    NotFoundError,
    ValidationError,
    WorkspaceSuspendedError,
)
from lightwake_domain.extensions import reset_extensions
from lightwake_domain.persistence.models import (
    AuditEntry,
    AuthSession,
    AuthUser,
    ClientShare,
    Job,
    McpToken,
    Member,
    SpaceKey,
    Workspace,
)
from lightwake_domain.persistence.oauth_models import McpOAuthClient, McpOAuthGrant
from lightwake_domain.schemas import ProjectIn
from lightwake_domain.services import (
    jobs,
    mcp_oauth,
    mcp_tokens,
    projects,
    share,
    space_keys,
    suspension,
    workspaces,
)
from lightwake_domain.testing import lift_workspace_limit

OP = "operator:ops@example.org"


@pytest.fixture(autouse=True)
def _registry():
    reset_extensions()
    lift_workspace_limit()
    yield
    reset_extensions()


async def _person(engines, uid: str, *workspace_ids: uuid.UUID, role: Role = Role.OWNER) -> None:
    async with AsyncSession(engines[0]) as s, s.begin():
        s.add(AuthUser(id=uid, email=f"{uid}@example.org", name=uid, emailVerified=True))
        await s.flush()
        for ws in workspace_ids:
            s.add(Member(workspace_id=ws, user_id=uid, email=f"{uid}@example.org", role=role))


async def _session_row(engines, uid: str) -> None:
    async with AsyncSession(engines[0]) as s, s.begin():
        s.add(
            AuthSession(
                id=f"s-{uid}",
                token=f"t-{uid}",
                userId=uid,
                expiresAt=datetime(2099, 1, 1, tzinfo=UTC),
            )
        )


async def _owner_run(engines, fn, *args, **kw):
    async with AsyncSession(engines[0]) as s, s.begin():
        return await fn(s, *args, **kw)


async def _audits(engines, action: str) -> list[AuditEntry]:
    async with AsyncSession(engines[0]) as s:
        return list(
            (await s.execute(select(AuditEntry).where(AuditEntry.action == action))).scalars()
        )


@pytest.fixture
async def world(engines, owner, stranger):
    """`ana` belongs to two workspaces (A = `owner`'s, B = `stranger`'s); `bob` only to A."""
    await _person(engines, "ana", owner.workspace_id, stranger.workspace_id)
    await _person(engines, "bob", owner.workspace_id, role=Role.EDITOR)
    return owner, stranger


# ── The operations ──────────────────────────────────────────────────────────


async def test_suspend_user_signs_out_audits_every_workspace_and_is_idempotent(engines, world):
    a, b = world
    await _session_row(engines, "ana")
    out = await _owner_run(engines, suspension.suspend_user, "ana", reason="abuse", operator=OP)
    assert out == {"changed": True, "sessions_deleted": 1, "workspaces_audited": 2}
    async with AsyncSession(engines[0]) as s:
        user = await s.get(AuthUser, "ana")
        assert user is not None and user.suspended_at is not None
        assert user.suspended_reason == "abuse"
        assert (await s.execute(select(AuthSession))).scalars().all() == []
    rows = await _audits(engines, "user.suspend")
    assert {r.workspace_id for r in rows} == {a.workspace_id, b.workspace_id}
    assert all(r.actor == OP and r.target == "ana@example.org" for r in rows)
    # the reason stays out of the audit rows (ADR-054): workspace people and the audit sink read them
    assert all("reason" not in r.detail and "abuse" not in str(r.detail) for r in rows)
    again = await _owner_run(engines, suspension.suspend_user, "ana", reason="again", operator=OP)
    assert again["changed"] is False
    assert len(await _audits(engines, "user.suspend")) == 2  # nothing new


async def test_reactivate_user_clears_and_is_idempotent(engines, world):
    await _owner_run(engines, suspension.suspend_user, "bob", reason="abuse", operator=OP)
    out = await _owner_run(
        engines, suspension.reactivate_user, "bob", reason="sorted out", operator=OP
    )
    assert out["changed"] is True
    async with AsyncSession(engines[0]) as s:
        user = await s.get(AuthUser, "bob")
        assert user is not None and (user.suspended_at, user.suspended_reason) == (None, None)
    assert len(await _audits(engines, "user.reactivate")) == 1
    again = await _owner_run(
        engines, suspension.reactivate_user, "bob", reason="x y z", operator=OP
    )
    assert again["changed"] is False


async def test_suspend_workspace_round_trip_audits_in_that_workspace(engines, world):
    a, b = world
    out = await _owner_run(
        engines, suspension.suspend_workspace, a.workspace_id, reason="unpaid", operator=OP
    )
    assert out == {"changed": True}
    again = await _owner_run(
        engines, suspension.suspend_workspace, a.workspace_id, reason="unpaid", operator=OP
    )
    assert again == {"changed": False}
    rows = await _audits(engines, "workspace.suspend")
    assert [r.workspace_id for r in rows] == [a.workspace_id]
    assert "reason" not in rows[0].detail and "unpaid" not in str(rows[0].detail)
    out = await _owner_run(
        engines, suspension.reactivate_workspace, a.workspace_id, reason="paid", operator=OP
    )
    assert out == {"changed": True}
    async with AsyncSession(engines[0]) as s:
        ws = await s.get(Workspace, a.workspace_id)
        assert ws is not None and ws.suspended_at is None and ws.suspended_reason is None
    assert len(await _audits(engines, "workspace.reactivate")) == 1


async def test_a_reason_and_a_well_formed_operator_are_mandatory(engines, world):
    for bad in ("", "  ", "ab"):
        with pytest.raises(ValidationError):
            await _owner_run(engines, suspension.suspend_user, "ana", reason=bad, operator=OP)
    for bad_op in ("", "ops@example.org", "operator:"):  # no prefix / no id
        with pytest.raises(ValidationError):
            await _owner_run(
                engines, suspension.suspend_user, "ana", reason="abuse", operator=bad_op
            )
    with pytest.raises(NotFoundError):
        await _owner_run(engines, suspension.suspend_user, "ghost", reason="abuse", operator=OP)
    with pytest.raises(NotFoundError):
        await _owner_run(
            engines, suspension.suspend_workspace, uuid.uuid4(), reason="abuse", operator=OP
        )
    assert await _audits(engines, "user.suspend") == []


async def test_a_long_operator_label_is_cut_to_the_actor_column(engines, world):
    await _owner_run(
        engines, suspension.suspend_user, "bob", reason="abuse", operator="operator:" + "x" * 80
    )
    rows = await _audits(engines, "user.suspend")
    assert rows and all(len(r.actor) == 64 and r.actor.startswith("operator:") for r in rows)


async def test_a_long_email_is_cut_to_the_audit_target(engines, owner):
    long_email = "x" * 150 + "@example.org"
    async with AsyncSession(engines[0]) as s, s.begin():
        s.add(AuthUser(id="long", email=long_email, name="l", emailVerified=True))
        await s.flush()
        s.add(
            Member(workspace_id=owner.workspace_id, user_id="long", email=long_email, role="owner")
        )
    await _owner_run(engines, suspension.suspend_user, "long", reason="abuse", operator=OP)
    (row,) = await _audits(engines, "user.suspend")
    assert row.target == long_email[:120]


async def test_a_person_with_no_workspace_is_suspended_with_no_audit_row(engines):
    await _person(engines, "loner")
    out = await _owner_run(engines, suspension.suspend_user, "loner", reason="abuse", operator=OP)
    assert out["changed"] is True and out["workspaces_audited"] == 0


# ── Enforcement: the resolvers ──────────────────────────────────────────────


async def test_a_suspended_person_resolves_nowhere(engines, world):
    a, _ = world
    await _owner_run(engines, suspension.suspend_user, "ana", reason="abuse", operator=OP)
    with pytest.raises(AccountSuspendedError):
        await _owner_run(engines, workspaces.resolve_member, user_id="ana", email="ana@example.org")
    with pytest.raises(AccountSuspendedError):
        await _owner_run(engines, workspaces.member_in, "ana", a.workspace_id)
    # nobody else is affected
    actor = await _owner_run(
        engines, workspaces.resolve_member, user_id="bob", email="bob@example.org"
    )
    assert actor.user_id == "bob"
    await _owner_run(engines, suspension.reactivate_user, "ana", reason="sorted", operator=OP)
    assert (
        await _owner_run(engines, workspaces.resolve_member, user_id="ana", email="ana@example.org")
    ).user_id == "ana"


async def test_a_suspended_workspace_is_refused_and_never_swapped_for_another(engines, world):
    a, b = world
    await _owner_run(
        engines, suspension.suspend_workspace, a.workspace_id, reason="unpaid", operator=OP
    )
    # entering it on purpose is refused, with its code
    with pytest.raises(WorkspaceSuspendedError) as caught:
        await _owner_run(engines, workspaces.member_in, "ana", a.workspace_id)
    assert caught.value.code == "workspace_suspended"
    # NO FALLBACK: a person pinned to it is refused, not moved to their other workspace
    with pytest.raises(WorkspaceSuspendedError):
        await _owner_run(
            engines,
            workspaces.resolve_member,
            user_id="ana",
            email="ana@example.org",
            workspace_id=a.workspace_id,
        )
    # ... except for the calls that list and switch workspaces
    lenient = await _owner_run(
        engines,
        workspaces.resolve_member,
        user_id="ana",
        email="ana@example.org",
        workspace_id=a.workspace_id,
        allow_suspended_workspace=True,
    )
    assert lenient.workspace_id == a.workspace_id
    # with no pin (or a pin that is no longer theirs) they land in an ACTIVE workspace
    landed = await _owner_run(
        engines, workspaces.resolve_member, user_id="ana", email="ana@example.org"
    )
    assert landed.workspace_id == b.workspace_id
    assert (await _owner_run(engines, workspaces.member_in, "ana", b.workspace_id)).role == "owner"
    # a person with ONLY that workspace is refused outright
    with pytest.raises(WorkspaceSuspendedError):
        await _owner_run(engines, workspaces.resolve_member, user_id="bob", email="bob@example.org")
    # the switcher still lists it, marked
    listing = await _owner_run(engines, workspaces.list_for_user, "ana", b.workspace_id)
    assert {w.id: w.suspended for w in listing} == {a.workspace_id: True, b.workspace_id: False}
    await _owner_run(
        engines, suspension.reactivate_workspace, a.workspace_id, reason="paid", operator=OP
    )
    assert (await _owner_run(engines, workspaces.member_in, "ana", a.workspace_id)).role == "owner"


async def test_a_suspended_person_gets_no_login_from_admission(engines, world):
    await _owner_run(engines, suspension.suspend_user, "ana", reason="abuse", operator=OP)
    assert await _owner_run(engines, workspaces.may_create_user, "ana@example.org", None) is False
    assert await _owner_run(engines, workspaces.may_create_user, "ANA@example.org", None) is False


async def test_personal_tokens_of_a_suspended_person_or_workspace_are_refused(
    engines, scope, world
):
    a, b = world
    ana_a = Actor(workspace_id=a.workspace_id, user_id="ana", role=Role.OWNER)
    ana_b = Actor(workspace_id=b.workspace_id, user_id="ana", role=Role.OWNER)
    async with scope(ana_a) as s:
        _, in_a = await mcp_tokens.create(s, ana_a, "laptop")
    async with scope(ana_b) as s:
        _, in_b = await mcp_tokens.create(s, ana_b, "laptop")
    assert await _owner_run(engines, mcp_tokens.verify, in_a) is not None
    await _owner_run(
        engines, suspension.suspend_workspace, a.workspace_id, reason="unpaid", operator=OP
    )
    with pytest.raises(WorkspaceSuspendedError):
        await _owner_run(engines, mcp_tokens.verify, in_a)
    assert (await _owner_run(engines, mcp_tokens.verify, in_b)).workspace_id == b.workspace_id
    await _owner_run(engines, suspension.suspend_user, "ana", reason="abuse", operator=OP)
    with pytest.raises(AccountSuspendedError):
        await _owner_run(engines, mcp_tokens.verify, in_b)


async def test_space_keys_of_a_suspended_workspace_or_person_are_refused(engines, scope, world):
    a, _ = world
    ana = Actor(workspace_id=a.workspace_id, user_id="ana", role=Role.OWNER)
    async with scope(ana) as s:
        _, key = await space_keys.create(s, ana, "aerset")
    assert await _owner_run(engines, space_keys.verify, key) is not None
    await _owner_run(
        engines, suspension.suspend_workspace, a.workspace_id, reason="unpaid", operator=OP
    )
    with pytest.raises(WorkspaceSuspendedError):
        await _owner_run(engines, space_keys.verify, key)
    await _owner_run(
        engines, suspension.reactivate_workspace, a.workspace_id, reason="paid", operator=OP
    )
    await _owner_run(engines, suspension.suspend_user, "ana", reason="abuse", operator=OP)
    with pytest.raises(AccountSuspendedError):
        await _owner_run(engines, space_keys.verify, key)


async def test_share_links_of_a_suspended_workspace_answer_not_found(engines, scope, world):
    a, b = world
    ana = Actor(workspace_id=a.workspace_id, user_id="ana", role=Role.OWNER)
    async with scope(ana) as s:
        project = await projects.create_project(
            s, ana, ProjectIn(title="Film", privacy=Privacy.PUBLIC)
        )
        _, token = await share.create_share(s, ana, project.slug)
    assert (await _owner_run(engines, share.resolve, token)).workspace_id == a.workspace_id
    await _owner_run(
        engines, suspension.suspend_workspace, a.workspace_id, reason="unpaid", operator=OP
    )
    with pytest.raises(NotFoundError):  # not Gone: it must not reveal the space exists
        await _owner_run(engines, share.resolve, token)


async def test_the_worker_does_not_claim_jobs_of_a_suspended_workspace(engines, scope, world):
    a, b = world
    ana_a = Actor(workspace_id=a.workspace_id, user_id="ana", role=Role.OWNER)
    ana_b = Actor(workspace_id=b.workspace_id, user_id="ana", role=Role.OWNER)
    async with scope(ana_a) as s:
        in_a = await jobs.enqueue(s, ana_a, "x")
    async with scope(ana_b) as s:
        in_b = await jobs.enqueue(s, ana_b, "x")
    await _owner_run(
        engines, suspension.suspend_workspace, a.workspace_id, reason="unpaid", operator=OP
    )
    claimed = await _owner_run(engines, lambda s: _claim_id(s))
    assert claimed == in_b.id
    assert await _owner_run(engines, lambda s: _claim_id(s)) is None  # A's job waits
    async with AsyncSession(engines[0]) as s:
        assert (await s.get(Job, in_a.id)).status == "pending"  # type: ignore[union-attr]
    await _owner_run(
        engines, suspension.reactivate_workspace, a.workspace_id, reason="paid", operator=OP
    )
    assert await _owner_run(engines, lambda s: _claim_id(s)) == in_a.id


async def _claim_id(s):
    job = await jobs.claim_next(s)
    return job.id if job else None


# ── Cutting access ──────────────────────────────────────────────────────────


async def _oauth_grant(engines, workspace_id: uuid.UUID, user_id: str) -> None:
    async with AsyncSession(engines[0]) as s, s.begin():
        client = McpOAuthClient(client_name="Claude", redirect_uris=["https://example.org/cb"])
        s.add(client)
        await s.flush()
        s.add(
            McpOAuthGrant(
                workspace_id=workspace_id, client_id=client.id, user_id=user_id, scope="x"
            )
        )


async def test_revoke_access_for_a_user_cuts_sessions_tokens_grants_and_keys(engines, scope, world):
    a, b = world
    ana_a = Actor(workspace_id=a.workspace_id, user_id="ana", role=Role.OWNER)
    ana_b = Actor(workspace_id=b.workspace_id, user_id="ana", role=Role.OWNER)
    async with scope(ana_a) as s:
        await mcp_tokens.create(s, ana_a, "one")
        await space_keys.create(s, ana_a, "key")
    async with scope(ana_b) as s:
        await mcp_tokens.create(s, ana_b, "two")
    await _oauth_grant(engines, a.workspace_id, "ana")
    await _session_row(engines, "ana")
    out = await _owner_run(
        engines,
        suspension.revoke_access,
        user_id="ana",
        what={"sessions", "mcp_tokens", "space_keys"},
        reason="incident 7",
        operator=OP,
    )
    assert out["revoked"] == {"sessions": 1, "mcp_tokens": 2, "oauth_grants": 1, "space_keys": 1}
    async with AsyncSession(engines[0]) as s:
        assert all(t.revoked_at is not None for t in (await s.execute(select(McpToken))).scalars())
        assert all(k.revoked_at is not None for k in (await s.execute(select(SpaceKey))).scalars())
        assert (await s.execute(select(AuthSession))).scalars().all() == []
    rows = await _audits(engines, "access.revoke")
    assert {r.workspace_id for r in rows} == {a.workspace_id, b.workspace_id}
    assert all("reason" not in r.detail and "incident 7" not in str(r.detail) for r in rows)
    # second run revokes nothing more (counts are of LIVE rows)
    again = await _owner_run(
        engines,
        suspension.revoke_access,
        user_id="ana",
        what={"mcp_tokens"},
        reason="incident 7",
        operator=OP,
    )
    assert again["revoked"] == {"mcp_tokens": 0, "oauth_grants": 0}


async def test_revoke_access_for_a_workspace_touches_only_that_workspace(engines, scope, world):
    a, b = world
    ana_a = Actor(workspace_id=a.workspace_id, user_id="ana", role=Role.OWNER)
    ana_b = Actor(workspace_id=b.workspace_id, user_id="ana", role=Role.OWNER)
    async with scope(ana_a) as s:
        await mcp_tokens.create(s, ana_a, "one")
        await space_keys.create(s, ana_a, "key")
        project = await projects.create_project(
            s, ana_a, ProjectIn(title="Film", privacy=Privacy.PUBLIC)
        )
        await share.create_share(s, ana_a, project.slug)
    async with scope(ana_b) as s:
        await mcp_tokens.create(s, ana_b, "two")
    out = await _owner_run(
        engines,
        suspension.revoke_access,
        workspace_id=a.workspace_id,
        what={"mcp_tokens", "space_keys", "shares"},
        reason="incident 8",
        operator=OP,
    )
    assert out["revoked"] == {"mcp_tokens": 1, "oauth_grants": 0, "space_keys": 1, "shares": 1}
    async with AsyncSession(engines[0]) as s:
        by_ws = {
            t.workspace_id: t.revoked_at for t in (await s.execute(select(McpToken))).scalars()
        }
        assert by_ws[a.workspace_id] is not None and by_ws[b.workspace_id] is None
        assert all(
            x.revoked_at is not None for x in (await s.execute(select(ClientShare))).scalars()
        )
    assert [r.workspace_id for r in await _audits(engines, "access.revoke")] == [a.workspace_id]


async def test_revoke_access_refuses_what_does_not_apply(engines, world):
    a, _ = world
    run = lambda **kw: _owner_run(  # noqa: E731
        engines, suspension.revoke_access, reason="incident", operator=OP, **kw
    )
    with pytest.raises(ValidationError):
        await run(user_id="ana", what={"shares"})  # a user has no share links
    with pytest.raises(ValidationError):
        await run(workspace_id=a.workspace_id, what={"sessions"})  # people keep their sessions
    with pytest.raises(ValidationError):
        await run(workspace_id=a.workspace_id, user_id="ana", what={"mcp_tokens"})  # one target
    with pytest.raises(ValidationError):
        await run(user_id="ana", what=set())
    with pytest.raises(ValidationError):
        await run(user_id="ana", what={"nonsense"})


async def test_an_oauth_grant_of_a_suspended_person_or_workspace_is_refused_with_its_code(
    engines, world
):
    a, _ = world
    await _oauth_grant(engines, a.workspace_id, "ana")
    async with AsyncSession(engines[0]) as s:
        grant = (await s.execute(select(McpOAuthGrant))).scalars().one()
    ok = await _owner_run(engines, mcp_oauth.actor_for_grant, grant.id, ["lightwake:read"])
    assert ok is not None
    await _owner_run(
        engines, suspension.suspend_workspace, a.workspace_id, reason="unpaid", operator=OP
    )
    with pytest.raises(WorkspaceSuspendedError):
        await _owner_run(engines, mcp_oauth.actor_for_grant, grant.id, ["lightwake:read"])
    await _owner_run(
        engines, suspension.reactivate_workspace, a.workspace_id, reason="paid", operator=OP
    )
    await _owner_run(engines, suspension.suspend_user, "ana", reason="abuse", operator=OP)
    with pytest.raises(AccountSuspendedError):
        await _owner_run(engines, mcp_oauth.actor_for_grant, grant.id, ["lightwake:read"])
