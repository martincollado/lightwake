# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-046 extension points: the Community set, the loader, and the 5 editor seats."""

import sys
import types

import pytest
from sqlalchemy.ext.asyncio import AsyncSession
from structlog.testing import capture_logs

from lightwake_domain import extensions
from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError, SeatLimitError, WorkspaceLimitError
from lightwake_domain.extensions import protocols
from lightwake_domain.services import workspaces
from lightwake_domain.services.common import audit
from lightwake_domain.services.workspaces import instance_workspace


@pytest.fixture(autouse=True)
def _fresh_registry(monkeypatch):
    monkeypatch.delenv(extensions.ENV_VAR, raising=False)
    extensions.reset_extensions()
    yield
    extensions.reset_extensions()


def test_community_defaults():
    ext = extensions.get_extensions()
    assert ext.edition.name == "community"
    assert ext.edition.max_workspaces == 1
    assert ext.edition.editor_seats == 5
    assert ext.edition.features == frozenset()
    assert {protocols.OIDC, protocols.GOOGLE, protocols.GITHUB, protocols.MAGIC_LINK} == (
        ext.auth_providers.methods()
    )
    assert protocols.SAML not in ext.auth_providers.methods()
    for point, proto in (
        (ext.edition, protocols.Edition),
        (ext.entitlements, protocols.Entitlements),
        (ext.auth_providers, protocols.AuthProviders),
        (ext.audit, protocols.AuditSink),
        (ext.provisioning, protocols.WorkspaceProvisioning),
        (ext.metering, protocols.UsageMetering),
    ):
        assert isinstance(point, proto)


async def test_community_entitlements(owner):
    ent = extensions.get_extensions().entitlements
    assert await ent.editor_seat_limit(owner.workspace_id) == 5
    assert await ent.allows(owner.workspace_id, "saml") is False
    # the newer questions: Community limits no project, no storage and allows every capability
    assert await ent.active_project_limit(owner.workspace_id) == protocols.UNLIMITED
    assert await ent.storage_limit_bytes(owner.workspace_id) == protocols.UNLIMITED
    for capability in (protocols.MCP, protocols.ANIMATIC, "anything-else"):
        assert await ent.capability(owner.workspace_id, capability) == protocols.PERMITTED


async def test_community_metering_charges_nothing(owner):
    from decimal import Decimal

    from lightwake_domain.integrations import Origin

    metering = extensions.get_extensions().metering
    usage = protocols.AIUsage(
        owner.workspace_id, "generation:x", Decimal("1"), "USD", Origin.INSTANCE, "gemini", "image"
    )
    assert await metering.charge(usage) == protocols.Charge(True, 0, None, False)
    assert await metering.refund(owner.workspace_id, "generation:x") is None


def test_env_var_plugin_replaces_a_point(monkeypatch):
    mod = types.ModuleType("fake_lightwake_plugin")

    class Sink:
        def emit(self, record):
            pass

    sink = Sink()
    mod.register = lambda ext: setattr(ext, "audit", sink)
    monkeypatch.setitem(sys.modules, "fake_lightwake_plugin", mod)
    monkeypatch.setenv(extensions.ENV_VAR, " fake_lightwake_plugin ,")
    ext = extensions.get_extensions()
    assert ext.audit is sink
    # entry-point plugins that happen to be installed (lightwake_ee) load first, env modules last
    assert ext.loaded[-1] == "module:fake_lightwake_plugin"
    assert ext.edition.name == "community"  # untouched points stay Community


def test_a_broken_plugin_stops_startup(monkeypatch):
    monkeypatch.setenv(extensions.ENV_VAR, "no_such_lightwake_module")
    with pytest.raises(ModuleNotFoundError):
        extensions.get_extensions()


async def test_audit_goes_to_structlog_and_a_failing_sink_is_harmless(engines, owner):
    owner_engine, _ = engines
    async with AsyncSession(owner_engine) as s, s.begin():
        with capture_logs() as logs:
            audit(s, owner, "thing.done", "target", n=1)
        rec = next(r for r in logs if r["event"] == "audit")
        assert rec["action"] == "thing.done" and rec["detail"] == {"n": "1"}
        assert rec["actor"] == "web:u-owner" and rec["target"] == "target"

        class Boom:
            def emit(self, record):
                raise RuntimeError("down")

        extensions.get_extensions().audit = Boom()
        audit(s, owner, "thing.done")  # must not raise


async def test_one_workspace_only(engines, owner):
    owner_actor = owner
    owner_engine, _ = engines
    async with AsyncSession(owner_engine) as s, s.begin():
        first = await instance_workspace(s)
        assert (await instance_workspace(s)).id == first.id
        with pytest.raises(WorkspaceLimitError):
            await extensions.get_extensions().provisioning.create_workspace(
                s, owner_actor, "second"
            )


async def _fill_seats(member_of, owner: Actor) -> None:
    # the owner who acts plus four editors: five seats
    await member_of(owner, Role.OWNER, owner.user_id)
    for i in range(4):
        await member_of(owner, Role.EDITOR, f"ed{i}")


async def test_sixth_editor_cannot_be_invited_or_promoted(scope, owner, member_of):
    await _fill_seats(member_of, owner)
    viewer = await member_of(owner, Role.VIEWER, "view")
    await member_of(owner, Role.CLIENT, "client")
    async with scope(owner) as s:
        with pytest.raises(SeatLimitError) as err:
            await workspaces.invite(s, owner, "new@example.org", Role.EDITOR)
        assert err.value.code == "seat_limit"
        assert err.value.context == {"limit": 5, "used": 5}
        with pytest.raises(SeatLimitError):
            await workspaces.invite(s, owner, "new@example.org", Role.OWNER)
        members = {m.user_id: m for m in await workspaces.list_members(s, owner)}
        with pytest.raises(SeatLimitError):
            await workspaces.set_role(s, owner, members["view"].id, Role.EDITOR)
        # viewers and clients are free, however many there are
        await workspaces.invite(s, owner, "v2@example.org", Role.VIEWER)
        await workspaces.invite(s, owner, "c2@example.org", Role.CLIENT)
        # moving between seat roles, or down to viewer, never needs a free seat
        await workspaces.set_role(s, owner, members["ed0"].id, Role.OWNER)
        await workspaces.set_role(s, owner, members["ed1"].id, Role.VIEWER)
        # ...and that freed a seat
        await workspaces.set_role(s, owner, members["view"].id, Role.EDITOR)
    assert viewer.role == Role.VIEWER


async def test_open_editor_invitations_hold_a_seat(scope, owner, member_of):
    await member_of(owner, Role.OWNER, "boss")
    async with scope(owner) as s:
        for i in range(4):
            await workspaces.invite(s, owner, f"e{i}@example.org", Role.EDITOR)
        with pytest.raises(SeatLimitError):
            await workspaces.invite(s, owner, "e5@example.org", Role.EDITOR)


async def test_joining_as_editor_needs_a_free_seat(engines, scope, owner, member_of):
    from lightwake_domain.persistence.models import AuthUser

    await _fill_seats(member_of, owner)
    owner_engine, _ = engines
    async with scope(owner) as s:
        await workspaces.set_role(
            s,
            owner,
            next(m.id for m in await workspaces.list_members(s, owner) if m.user_id == "ed3"),
            Role.VIEWER,
        )
        _, t1 = await workspaces.invite(s, owner, "late1@example.org", Role.EDITOR)
    async with AsyncSession(owner_engine) as s, s.begin():
        for uid in ("late1", "late2"):
            s.add(AuthUser(id=uid, email=f"{uid}@example.org", name=uid, emailVerified=True))
    async with AsyncSession(owner_engine) as s, s.begin():
        got = await workspaces.resolve_member(
            s, user_id="late1", email="late1@example.org", invitation_token=t1
        )
        assert got.role == Role.EDITOR  # took the freed seat
    async with scope(owner) as s:  # the seats are full again
        with pytest.raises(SeatLimitError):
            await workspaces.invite(s, owner, "late2@example.org", Role.EDITOR)
    # someone invited before the seats ran out is refused at the door, not let in over the limit
    async with scope(owner) as s:
        await workspaces.set_role(
            s,
            owner,
            next(m.id for m in await workspaces.list_members(s, owner) if m.user_id == "late1"),
            Role.VIEWER,
        )
        _, t2 = await workspaces.invite(s, owner, "late2@example.org", Role.EDITOR)
        await workspaces.set_role(
            s,
            owner,
            next(m.id for m in await workspaces.list_members(s, owner) if m.user_id == "late1"),
            Role.EDITOR,
        )
    async with AsyncSession(owner_engine) as s, s.begin():
        with pytest.raises(ForbiddenError) as err:
            await workspaces.resolve_member(
                s, user_id="late2", email="late2@example.org", invitation_token=t2
            )
        assert err.value.context == {"limit": 5, "used": 5}


async def test_inviting_an_existing_member_to_a_project_takes_no_seat(scope, owner, member_of):
    await _fill_seats(member_of, owner)
    async with scope(owner) as s:
        # ed0 is already an editor: the invitation only lands them somewhere, no seat involved
        await workspaces.invite(s, owner, "ed0@example.org", Role.EDITOR)
        await workspaces.invite(s, owner, "ED0@example.org", Role.EDITOR)
        with pytest.raises(SeatLimitError):  # a stranger still cannot be invited as editor
            await workspaces.invite(s, owner, "stranger@example.org", Role.EDITOR)
