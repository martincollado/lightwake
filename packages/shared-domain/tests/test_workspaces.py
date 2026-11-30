# SPDX-License-Identifier: AGPL-3.0-or-later
"""First-owner rules: OWNER_EMAIL gate and serialisation of concurrent first sign-ins."""

import asyncio

import pytest
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError
from lightwake_domain.persistence.models import AuthUser, Member, Workspace
from lightwake_domain.services.workspaces import instance_workspace, resolve_member


@pytest.fixture(autouse=True)
async def _users(engines):
    owner, _ = engines
    async with AsyncSession(owner) as s, s.begin():
        for uid in ("u1", "u2"):
            s.add(AuthUser(id=uid, email=f"{uid}@example.org", name=uid, emailVerified=True))


async def test_owner_email_gates_the_first_member(engines):
    owner, _ = engines
    async with AsyncSession(owner) as s, s.begin():
        with pytest.raises(ForbiddenError):
            await resolve_member(
                s, user_id="u1", email="intruder@example.org", owner_email="me@example.com"
            )
    async with AsyncSession(owner) as s, s.begin():
        actor = await resolve_member(
            s, user_id="u2", email="Me@Example.com", owner_email="me@example.com"
        )
    assert actor.role == Role.OWNER


async def test_without_owner_email_first_member_still_owns(engines):
    owner, _ = engines
    async with AsyncSession(owner) as s, s.begin():
        actor = await resolve_member(s, user_id="u1", email="a@example.org")
    assert actor.role == Role.OWNER


async def test_concurrent_first_sign_ins_yield_one_owner(engines):
    owner, _ = engines
    started = asyncio.Event()

    async def first() -> Role:
        async with AsyncSession(owner) as s, s.begin():
            actor = await resolve_member(s, user_id="u1", email="a@example.org")
            started.set()
            await asyncio.sleep(0.4)  # the transaction stays open while the second one arrives
            return actor.role

    async def second() -> Role | None:
        await started.wait()
        async with AsyncSession(owner) as s, s.begin():
            try:
                return (await resolve_member(s, user_id="u2", email="b@example.org")).role
            except ForbiddenError:
                return None

    r1, r2 = await asyncio.gather(first(), second())
    assert r1 == Role.OWNER and r2 is None
    async with AsyncSession(owner) as s:
        assert (await s.execute(select(func.count()).select_from(Member))).scalar_one() == 1


async def test_concurrent_first_requests_create_one_workspace(engines):
    owner, _ = engines
    started = asyncio.Event()

    async def first() -> None:
        async with AsyncSession(owner) as s, s.begin():
            await instance_workspace(s)
            started.set()
            await asyncio.sleep(0.4)

    async def second() -> None:
        await started.wait()
        async with AsyncSession(owner) as s, s.begin():
            await instance_workspace(s)

    await asyncio.gather(first(), second())
    async with AsyncSession(owner) as s:
        assert (await s.execute(select(func.count()).select_from(Workspace))).scalar_one() == 1


async def test_blank_owner_email_means_not_configured(engines):
    owner, _ = engines
    async with AsyncSession(owner) as s, s.begin():
        actor = await resolve_member(s, user_id="u1", email="a@example.org", owner_email="  ")
    assert actor.role == Role.OWNER


async def test_an_address_the_provider_did_not_verify_opens_no_way_in(engines):
    """A generic OIDC provider with open sign-up reports `email_verified: false`: such an address
    can neither claim an empty instance nor ride an allowed domain or an invitation."""
    owner, _ = engines
    async with AsyncSession(owner) as s, s.begin():
        with pytest.raises(ForbiddenError):  # the pinned owner's address, registered by a stranger
            await resolve_member(
                s,
                user_id="u1",
                email="me@example.net",
                owner_email="me@example.net",
                email_verified=False,
            )
    async with AsyncSession(owner) as s, s.begin():
        assert (await s.scalar(select(func.count()).select_from(Member))) == 0
        actor = await resolve_member(
            s, user_id="u2", email="me@example.net", owner_email="me@example.net"
        )
    assert actor.role == Role.OWNER

    async with AsyncSession(owner) as s, s.begin():
        ws = await instance_workspace(s)
        ws.settings = {"allowed_domains": ["example.net"], "domain_role": "editor"}
    async with AsyncSession(owner) as s, s.begin():
        with pytest.raises(ForbiddenError):  # an allowed domain
            await resolve_member(s, user_id="u1", email="boss@example.net", email_verified=False)
    async with AsyncSession(owner) as s, s.begin():
        joined = await resolve_member(s, user_id="u1", email="boss@example.net")
    assert joined.role == Role.EDITOR
    async with AsyncSession(owner) as s, s.begin():  # a member is never affected by the flag
        again = await resolve_member(
            s, user_id="u1", email="boss@example.net", email_verified=False
        )
    assert again.role == Role.EDITOR
