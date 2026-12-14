# SPDX-License-Identifier: AGPL-3.0-or-later
"""Operator entry points (ADR-055): approving a generation and deleting an account on somebody's
behalf. Run as the OWNER role (RLS bypassed), as Cloud calls them; no provider is ever called."""

from datetime import UTC, datetime
from decimal import Decimal
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.ai.endpoints import GATEWAY_KINDS, instance_managed, managed_providers
from lightwake_domain.enums import Role
from lightwake_domain.errors import (
    AccountDeletionBlockedError,
    BudgetError,
    ConfirmationMismatchError,
    CostMismatchError,
    EntitlementDeniedError,
    GenerationNotBudgetedError,
    GenerationNotRunnableError,
    NotFoundError,
    ValidationError,
    WorkspaceSuspendedError,
)
from lightwake_domain.extensions import get_extensions, reset_extensions
from lightwake_domain.extensions.protocols import DeletionBlocker
from lightwake_domain.integrations import Origin
from lightwake_domain.persistence.models import (
    AuditEntry,
    AuthSession,
    AuthUser,
    Generation,
    Job,
    Member,
    Notification,
    Project,
    StoragePurge,
    Workspace,
)
from lightwake_domain.services import accounts, generations, operator_entry, suspension
from lightwake_domain.testing import lift_workspace_limit
from lightwake_domain.testing_entitlements import OldEntitlements, RecordingMetering

OP = "operator:ops@example.org"
PASS = {"ai_backend": "vertex", "gateway_voice": False}  # Gemini is served by the instance


@pytest.fixture(autouse=True)
def _registry():
    reset_extensions()
    lift_workspace_limit()
    yield
    reset_extensions()


async def _run(engines, fn, *args, **kw):
    """One owner-role transaction: it commits when `fn` returns and rolls back when it raises."""
    async with AsyncSession(engines[0]) as s, s.begin():
        return await fn(s, *args, **kw)


async def _project(engines, workspace_id: uuid.UUID, slug: str = "p") -> uuid.UUID:
    async with AsyncSession(engines[0]) as s, s.begin():
        row = Project(workspace_id=workspace_id, slug=slug, title=slug.upper())
        s.add(row)
        await s.flush()
        return row.id


async def _gen(
    engines,
    workspace_id: uuid.UUID,
    project_id: uuid.UUID | None,
    *,
    cost: str = "0",
    provider: str = "gemini",
    kind: str = "image",
    status: str = "budgeted",
    approved_at: datetime | None = None,
) -> uuid.UUID:
    async with AsyncSession(engines[0]) as s, s.begin():
        row = Generation(
            workspace_id=workspace_id,
            project_id=project_id,
            provider=provider,
            kind=kind,
            estimated_cost=Decimal(cost),
            status=status,
            approved_at=approved_at,
        )
        s.add(row)
        await s.flush()
        return row.id


async def _get(engines, gid: uuid.UUID) -> Generation:
    async with AsyncSession(engines[0]) as s:
        return (await s.execute(select(Generation).where(Generation.id == gid))).scalar_one()


async def _count(engines, model, *where) -> int:
    async with AsyncSession(engines[0]) as s:
        return len((await s.execute(select(model).where(*where))).scalars().all())


async def _approve(engines, ws, gid, cost="0", **kw):
    return await _run(
        engines,
        operator_entry.approve_generation_as_operator,
        workspace_id=ws,
        generation_id=gid,
        operator=kw.pop("operator", OP),
        expected_cost=cost,
        **{**PASS, **kw},
    )


# ── Approval ────────────────────────────────────────────────────────────────


async def test_a_zero_cost_generation_is_approved_and_its_run_queued(engines, owner):
    ws = owner.workspace_id
    gid = await _gen(engines, ws, await _project(engines, ws))
    out = await _approve(engines, ws, gid)
    assert out["status"] == "approved" and out["approved_by"] == OP
    assert out["job_queued"] is True and out["run_id"]
    gen = await _get(engines, gid)
    assert gen.status == "approved" and gen.approved_by == OP and gen.approved_at is not None
    async with AsyncSession(engines[0]) as s:
        job = (await s.execute(select(Job).where(Job.kind == "run_generation"))).scalar_one()
        audits = {a.action: a for a in (await s.execute(select(AuditEntry))).scalars()}
    assert job.workspace_id == ws and job.payload["generation_id"] == str(gid)
    assert job.payload["requested_by"] == OP
    assert audits["generation.approved"].actor == OP
    assert audits["generation.run_queued"].actor == OP
    # the only free text an operator could add is a reason, and there is no argument for it
    assert "reason" not in str(audits["generation.approved"].detail)


async def test_a_cost_the_operator_did_not_see_is_refused_and_nothing_changes(engines, owner):
    ws = owner.workspace_id
    gid = await _gen(engines, ws, await _project(engines, ws), cost="0.60")
    with pytest.raises(CostMismatchError) as caught:
        await _approve(engines, ws, gid, cost="0.50")
    assert caught.value.code == "cost_mismatch"
    assert caught.value.context == {"expected": "0.5000", "estimated": "0.6000"}
    assert (await _get(engines, gid)).status == "budgeted"
    assert await _count(engines, Job) == 0
    assert (await _approve(engines, ws, gid, cost="0.6"))["status"] == "approved"  # 0.6 == 0.6000


@pytest.mark.parametrize("bad", ["abc", "NaN", "Infinity", None])
async def test_a_malformed_cost_is_a_validation_error(engines, owner, bad):
    ws = owner.workspace_id
    gid = await _gen(engines, ws, await _project(engines, ws))
    with pytest.raises(ValidationError):
        await _approve(engines, ws, gid, cost=bad)


@pytest.mark.parametrize("status", ["approved", "discarded", "running", "completed", "failed"])
async def test_only_a_budgeted_generation_is_approved(engines, owner, status):
    ws = owner.workspace_id
    gid = await _gen(engines, ws, await _project(engines, ws), status=status)
    with pytest.raises(GenerationNotBudgetedError) as caught:
        await _approve(engines, ws, gid)
    assert caught.value.code == "generation_not_budgeted"
    assert (await _get(engines, gid)).status == status
    assert await _count(engines, Job) == 0


async def test_approving_twice_is_refused_and_queues_once(engines, owner):
    ws = owner.workspace_id
    gid = await _gen(engines, ws, await _project(engines, ws))
    await _approve(engines, ws, gid)
    with pytest.raises(GenerationNotBudgetedError):
        await _approve(engines, ws, gid)
    assert await _count(engines, Job) == 1


async def test_a_generation_of_another_workspace_does_not_exist(engines, owner, stranger):
    gid = await _gen(engines, stranger.workspace_id, await _project(engines, stranger.workspace_id))
    with pytest.raises(NotFoundError):
        await _approve(engines, owner.workspace_id, gid)
    with pytest.raises(NotFoundError):
        await _approve(engines, owner.workspace_id, uuid.uuid4())
    assert (await _get(engines, gid)).status == "budgeted"


async def test_what_the_app_does_not_run_is_refused(engines, owner):
    ws = owner.workspace_id
    sheet = await _gen(engines, ws, None, kind="image")  # a gear sheet: no project
    with pytest.raises(GenerationNotRunnableError) as caught:
        await _approve(engines, ws, sheet)
    assert caught.value.code == "generation_not_runnable"
    other = await _gen(engines, ws, await _project(engines, ws), kind="gear")
    with pytest.raises(GenerationNotRunnableError):
        await _approve(engines, ws, other)


async def test_a_suspended_workspace_is_refused(engines, owner):
    ws = owner.workspace_id
    gid = await _gen(engines, ws, await _project(engines, ws))
    await _run(engines, suspension.suspend_workspace, ws, reason="unpaid", operator=OP)
    with pytest.raises(WorkspaceSuspendedError) as caught:
        await _approve(engines, ws, gid)
    assert caught.value.code == "workspace_suspended"
    assert (await _get(engines, gid)).status == "budgeted"
    await _run(engines, suspension.reactivate_workspace, ws, reason="paid up", operator=OP)
    assert (await _approve(engines, ws, gid))["status"] == "approved"


@pytest.mark.parametrize("label", ["", "ops@example.org", "operator:", "  "])
async def test_the_operator_must_be_labelled(engines, owner, label):
    ws = owner.workspace_id
    gid = await _gen(engines, ws, await _project(engines, ws))
    with pytest.raises(ValidationError):
        await _approve(engines, ws, gid, operator=label)


async def test_the_monthly_cap_applies_and_counts_only_this_workspace(engines, owner, stranger):
    a, b = owner.workspace_id, stranger.workspace_id
    async with AsyncSession(engines[0]) as s, s.begin():
        (await s.get(Workspace, a)).settings = {"monthly_cap_usd": 1}
    now = datetime.now(UTC)
    # B already spent far more than A's cap this month: it must not count against A
    await _gen(engines, b, await _project(engines, b), cost="5", status="approved", approved_at=now)
    await _gen(
        engines, a, await _project(engines, a), cost="0.50", status="approved", approved_at=now
    )
    p = await _project(engines, a, "q")
    ok = await _gen(engines, a, p, cost="0.40")
    over = await _gen(engines, a, p, cost="0.20")
    assert (await _approve(engines, a, ok, cost="0.4"))["status"] == "approved"
    with pytest.raises(BudgetError):
        await _approve(engines, a, over, cost="0.2")
    assert (await _get(engines, over)).status == "budgeted"


async def test_the_spend_policy_of_the_workspace_does_not_stop_the_operator_acting_as_owner(
    engines, owner
):
    ws = owner.workspace_id
    await _person(engines, "x", **{str(ws): Role.EDITOR})
    await _person(engines, "u-owner", **{str(ws): Role.OWNER})
    gid = await _gen(engines, ws, await _project(engines, ws))
    async with AsyncSession(engines[0]) as s:
        assert (
            await generations.spend.effective_policy(s, await s.get(Workspace, ws)) == "owner_only"
        )
    assert (await _approve(engines, ws, gid))["status"] == "approved"


async def test_credits_are_charged_and_a_refusal_leaves_the_generation_budgeted(engines, owner):
    ws = owner.workspace_id
    gid = await _gen(engines, ws, await _project(engines, ws), cost="0.30")
    get_extensions().metering = RecordingMetering(refuse="credits_insufficient")
    with pytest.raises(EntitlementDeniedError):
        await _approve(engines, ws, gid, cost="0.3")
    assert (await _get(engines, gid)).status == "budgeted" and await _count(engines, Job) == 0
    meter = get_extensions().metering = RecordingMetering()
    await _approve(engines, ws, gid, cost="0.3")
    (usage,) = meter.charges
    assert usage.workspace_id == ws and usage.estimated_cost == Decimal("0.30")


CASES = [  # backend, voice gateway, provider, kind
    ("vertex", False, "gemini", "image"),
    ("litellm", False, "gemini", "image"),
    ("keys", False, "gemini", "image"),
    ("litellm", True, "elevenlabs", "voice"),
    ("litellm", False, "elevenlabs", "voice"),
    ("vertex", True, "elevenlabs", "voice"),
    ("keys", True, "elevenlabs", "voice"),
]


@pytest.mark.parametrize(("backend", "voice", "provider", "kind"), CASES)
async def test_managed_is_what_the_api_computes_so_the_metering_sees_the_same_origin(
    engines, scope, owner, backend, voice, provider, kind
):
    """A member's approval takes the set the API's `Settings.managed_providers` builds (spelt out
    here as the code that property used to hold); the operator's must reach the metering with the
    same origin."""
    ws = owner.workspace_id
    p = await _project(engines, ws)
    api_set = managed_providers(backend, GATEWAY_KINDS if voice else frozenset())
    assert instance_managed(backend, voice) == api_set
    meter = get_extensions().metering = RecordingMetering()
    by_member = await _gen(engines, ws, p, provider=provider, kind=kind)
    async with scope(owner) as s:
        await generations.approve(s, owner, by_member, managed=api_set)
    by_operator = await _gen(engines, ws, p, provider=provider, kind=kind)
    await _approve(engines, ws, by_operator, ai_backend=backend, gateway_voice=voice)
    member_charge, operator_charge = meter.charges
    assert operator_charge.origin == member_charge.origin
    served = backend in ("vertex", "litellm") and (
        provider == "gemini" or (backend == "litellm" and voice)
    )
    expected = Origin.INSTANCE if served else Origin.WORKSPACE
    assert operator_charge.origin is expected


@pytest.mark.parametrize("backend", ["", "Vertex", "none", None])
async def test_an_unknown_backend_is_refused_instead_of_going_uncharged(engines, owner, backend):
    ws = owner.workspace_id
    meter = get_extensions().metering = RecordingMetering()
    gid = await _gen(engines, ws, await _project(engines, ws), cost="0.30")
    with pytest.raises(ValidationError):
        await _approve(engines, ws, gid, cost="0.3", ai_backend=backend)
    assert (await _get(engines, gid)).status == "budgeted" and meter.charges == []


async def test_the_voice_flag_has_no_default_and_must_be_a_bool(engines, owner):
    ws = owner.workspace_id
    gid = await _gen(engines, ws, await _project(engines, ws))
    with pytest.raises(TypeError):
        await _run(
            engines,
            operator_entry.approve_generation_as_operator,
            workspace_id=ws,
            generation_id=gid,
            operator=OP,
            expected_cost="0",
            ai_backend="vertex",
        )
    with pytest.raises(ValidationError):
        await _approve(engines, ws, gid, gateway_voice="yes")


async def test_an_editors_pending_request_is_answered_by_the_operators_yes(
    engines, scope, owner, member_of
):
    from lightwake_domain.services import approvals

    ws = owner.workspace_id
    await _person(engines, "u-owner", **{str(ws): Role.OWNER})
    pid = await _project(engines, ws)
    editor = await member_of(owner, Role.EDITOR, "ed")  # sees the projects that exist now
    gid = await _gen(engines, ws, pid, cost="0.30")
    async with scope(editor) as s:
        await approvals.request_approval(s, editor, gid)  # owner_only: two people in the workspace
    await _approve(engines, ws, gid, cost="0.3")
    async with AsyncSession(engines[0]) as s:
        rows = list((await s.execute(select(Notification))).scalars())
    pending = [n for n in rows if (n.payload or {}).get("status") == "pending"]
    answered = [n for n in rows if (n.payload or {}).get("status") == "approved"]
    assert (
        pending == [] and len(answered) == 3
    )  # owner's bell, editor's copy, the answer to the editor
    assert "ops@example.org" not in str([n.payload for n in rows])


# ── Account deletion ────────────────────────────────────────────────────────


async def _person(engines, uid: str, **roles: Role) -> None:
    async with AsyncSession(engines[0]) as s, s.begin():
        # the `owner` fixture already made `u-owner` (a provider key's acceptance points at it)
        if await s.get(AuthUser, uid) is None:
            s.add(AuthUser(id=uid, email=f"{uid}@example.org", name=uid, emailVerified=True))
            await s.flush()
        for ws, role in roles.items():
            s.add(
                Member(
                    workspace_id=uuid.UUID(ws), user_id=uid, email=f"{uid}@example.org", role=role
                )
            )


async def _workspace(engines, name: str) -> uuid.UUID:
    async with AsyncSession(engines[0]) as s, s.begin():
        row = Workspace(name=name)
        s.add(row)
        await s.flush()
        return row.id


async def _delete(engines, uid: str, confirm: str | None = None):
    return await _run(
        engines,
        operator_entry.delete_account_as_operator,
        user_id=uid,
        operator=OP,
        confirm_email=confirm or f"{uid}@example.org",
    )


async def _user_exists(engines, uid: str) -> bool:
    async with AsyncSession(engines[0]) as s:
        return await s.get(AuthUser, uid) is not None


@pytest.fixture
async def instance(engines, owner):
    """The instance's own workspace (the first made); `owner` is its owner."""
    return owner.workspace_id


async def test_a_sole_owner_with_other_people_is_refused(engines, instance):
    other = await _workspace(engines, "Shared")
    await _person(engines, "ana", **{str(other): Role.OWNER})
    await _person(engines, "bob", **{str(other): Role.EDITOR})
    with pytest.raises(AccountDeletionBlockedError) as caught:
        await _delete(engines, "ana")
    assert caught.value.code == "account_deletion_blocked"
    assert [b["code"] for b in caught.value.blockers] == ["sole_owner"]
    assert await _user_exists(engines, "ana")


async def test_a_sole_owner_alone_deletes_their_workspace_and_queues_its_files(engines, instance):
    mine = await _workspace(engines, "Mine")
    await _person(engines, "ana", **{str(mine): Role.OWNER})
    out = await _delete(engines, "ana")
    assert out["workspaces_deleted"] == 1 and out["deleted_workspace_ids"] == [str(mine)]
    assert not await _user_exists(engines, "ana")
    async with AsyncSession(engines[0]) as s:
        assert await s.get(Workspace, mine) is None
        purges = (await s.execute(select(StoragePurge.purged_workspace_id))).scalars().all()
    assert purges == [mine]


async def test_a_member_leaves_and_the_workspace_keeps_a_row_without_their_email(engines, instance):
    await _person(engines, "ana", **{str(instance): Role.EDITOR})
    async with AsyncSession(engines[0]) as s, s.begin():  # an older row that names her
        s.add(
            AuditEntry(
                workspace_id=instance,
                actor="web:u-owner",
                action="member.invite",
                target="ana@example.org",
                detail={"email": "ana@example.org"},
            )
        )
    out = await _delete(engines, "ana", "ANA@Example.org")  # case-insensitive
    assert out["workspaces_left"] == 1 and out["workspaces_audited"] == 1
    assert not await _user_exists(engines, "ana")
    async with AsyncSession(engines[0]) as s:
        assert await s.get(Workspace, instance) is not None
        rows = list((await s.execute(select(AuditEntry))).scalars())
        row = next(r for r in rows if r.action == "account.delete_by_operator")
    assert row.actor == OP and row.target == "ana" and row.workspace_id == instance
    assert "ana@example.org" not in str([(r.target, r.detail, r.actor) for r in rows])
    assert "reason" not in str(row.detail)


async def test_the_confirmation_must_be_the_accounts_email(engines, instance):
    await _person(engines, "ana", **{str(instance): Role.EDITOR})
    with pytest.raises(ConfirmationMismatchError) as caught:
        await _delete(engines, "ana", "bob@example.org")
    assert caught.value.code == "confirmation_mismatch"
    assert await _user_exists(engines, "ana")


async def test_an_unknown_account_is_not_found(engines, instance):
    with pytest.raises(NotFoundError):
        await _delete(engines, "nobody")


async def test_the_editions_blockers_hold_the_deletion_back(engines, instance):
    class Billing(OldEntitlements):
        async def account_deletion_blockers(self, session, user_id, owned_workspace_ids):
            return [DeletionBlocker("subscription_active", w) for w in owned_workspace_ids]

    mine = await _workspace(engines, "Paid")
    await _person(engines, "ana", **{str(mine): Role.OWNER})
    get_extensions().entitlements = Billing()
    with pytest.raises(AccountDeletionBlockedError) as caught:
        await _delete(engines, "ana")
    assert [b["code"] for b in caught.value.blockers] == ["subscription_active"]
    assert await _user_exists(engines, "ana")


async def test_a_suspended_person_can_be_deleted_by_the_operator(engines, instance):
    await _person(engines, "ana", **{str(instance): Role.EDITOR})
    await _run(engines, suspension.suspend_user, "ana", reason="abuse", operator=OP)
    async with AsyncSession(engines[0]) as s, s.begin():
        s.add(
            AuthSession(id="s", token="t", userId="ana", expiresAt=datetime(2099, 1, 1, tzinfo=UTC))
        )
    await _delete(engines, "ana")
    assert not await _user_exists(engines, "ana")


async def test_what_follows_the_commit_is_done_from_the_result(engines, instance, monkeypatch):
    seen: dict = {}

    async def revoke(ids):
        seen["keys"] = list(ids)

    async def forget(user_id):
        seen["forgot"] = user_id

    monkeypatch.setattr(accounts.entitlements, "revoke_gateway_keys", revoke)
    monkeypatch.setattr(accounts.support, "forget_person", forget)
    mine = await _workspace(engines, "Mine")
    await _person(engines, "ana", **{str(mine): Role.OWNER})
    out = await _delete(engines, "ana")
    await operator_entry.forget_after_deletion_of("ana", out)
    assert seen == {"keys": [mine], "forgot": "ana"}


async def test_the_label_is_checked_before_anything_is_deleted(engines, instance):
    await _person(engines, "ana", **{str(instance): Role.EDITOR})
    with pytest.raises(ValidationError):
        await _run(
            engines,
            operator_entry.delete_account_as_operator,
            user_id="ana",
            operator="ops@example.org",
            confirm_email="ana@example.org",
        )
    assert await _user_exists(engines, "ana")


async def test_no_statement_leaves_the_operators_label_out_of_the_log(engines, instance):
    """Sanity of the helper the suspension tests rely on: the label is cut to 64 characters."""
    long = "operator:" + "x" * 80 + "@example.org"
    await _person(engines, "ana", **{str(instance): Role.EDITOR})
    await _run(
        engines,
        operator_entry.delete_account_as_operator,
        user_id="ana",
        operator=long,
        confirm_email="ana@example.org",
    )
    async with AsyncSession(engines[0]) as s:
        row = (
            await s.execute(
                select(AuditEntry).where(AuditEntry.action == "account.delete_by_operator")
            )
        ).scalar_one()
    assert row.actor == long[:64]


async def test_deleting_an_account_leaves_one_event_without_personal_data(engines, instance):
    from sqlalchemy import text

    from lightwake_domain import audit_events as ae

    ae.configure(fingerprint_key="test-server-key")
    try:
        mine = await _workspace(engines, "Mine")
        await _person(engines, "ana", **{str(mine): Role.OWNER})
        async with engines[0].begin() as c:  # what she did goes with her
            await c.execute(
                text(
                    "INSERT INTO audit_events (id, product, env, category, action, actor_type, "
                    "actor_id, ip) VALUES (gen_random_uuid(), 'lightwake', 'dev', 'security', "
                    "'auth.login', 'user', 'ana', '203.0.113.7')"
                )
            )
        await _delete(engines, "ana", "ana@example.org")
        async with engines[0].connect() as c:
            rows = (await c.execute(text("SELECT * FROM audit_events"))).mappings().all()
        (event,) = rows  # the login is gone; one deletion event is left
        assert (event["category"], event["action"], event["actor_type"]) == (
            "security",
            "account.deleted",
            "user",
        )
        assert event["actor_id"] == ae.email_fingerprint(" Ana@Example.org ")
        assert event["actor_id"].startswith("h:") and len(event["actor_id"]) == 66
        assert event["ip"] is None and event["user_agent"] is None
        assert event["metadata"] == {"workspaces_count": 1}
        assert "ana" not in str(dict(event)).replace("workspaces", "")
    finally:
        ae.configure(fingerprint_key="")
        ae._config.fingerprint_key = ""


def test_email_fingerprint_is_keyed_stable_and_needs_a_key():
    from lightwake_domain import audit_events as ae

    ae.configure(fingerprint_key="")
    with pytest.raises(ae.FingerprintKeyMissingError):
        ae.email_fingerprint("a@b.org")
    try:
        ae.configure(fingerprint_key="k1")
        first = ae.email_fingerprint("A@b.org")
        assert first == ae.email_fingerprint(" a@B.ORG ") and "a@b.org" not in first
        ae.configure(fingerprint_key="k2")
        assert ae.email_fingerprint("a@b.org") != first
    finally:
        ae._config.fingerprint_key = ""
