# SPDX-License-Identifier: AGPL-3.0-or-later
"""Authentication must fail closed outside dev mode (audit findings)."""

from fastapi import HTTPException
import pytest
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_api import auth as auth_mod
from lightwake_domain.db import make_sessionmaker
from lightwake_domain.persistence.models import AuthUser

from .conftest import OWNER, db_unavailable


class _Req:
    def __init__(self, headers: dict[str, str], cookies: dict[str, str] | None = None) -> None:
        self.headers = headers
        self.cookies = cookies or {}


@pytest.fixture
async def owner_factory(client):  # `client` creates the schema
    engine = create_async_engine(OWNER)
    try:
        async with engine.connect() as conn:
            await conn.execute(text('SELECT 1 FROM "user" LIMIT 1'))
    except Exception:
        await engine.dispose()
        db_unavailable("lightwake_test_api not ready (run the API tests' client fixture first)")
    yield make_sessionmaker(engine)
    await engine.dispose()


@pytest.mark.parametrize(
    "req",
    [
        _Req({"authorization": "Bearer dev-bypass-token"}),
        _Req({}, {"better-auth.session_token": "dev-bypass-token.sig"}),
    ],
)
async def test_dev_token_is_refused_when_bypass_is_off(owner_factory, req, monkeypatch):
    monkeypatch.setattr(auth_mod, "_cache", {})
    async with owner_factory() as s, s.begin():
        await s.execute(text('DELETE FROM "user" WHERE id = :id'), {"id": auth_mod.DEV_USER[0]})
    with pytest.raises(HTTPException) as exc:
        await auth_mod.actor_for(req, owner_factory, dev_bypass=False)
    assert exc.value.status_code == 401
    async with owner_factory() as s:
        found = await s.scalar(select(AuthUser).where(AuthUser.id == auth_mod.DEV_USER[0]))
    assert found is None, "no dev user may be created when the bypass is off"


async def test_an_unverified_address_does_not_join_through_an_allowed_domain(
    owner_factory, monkeypatch
):
    """The entry rules are decided by the address, so an address the sign-in provider did not
    verify (generic OIDC with open sign-up) must not enter by its domain."""
    from datetime import UTC, datetime, timedelta

    monkeypatch.setattr(auth_mod, "_cache", {})
    async with owner_factory() as s, s.begin():
        await s.execute(
            text(
                """INSERT INTO "user"(id,name,email,"emailVerified")
                VALUES ('u-unv','x','boss@unverified.test',false)"""
            )
        )
        await s.execute(
            text('INSERT INTO session(id,"expiresAt",token,"userId") VALUES (:i,:x,:t,:u)'),
            {
                "i": "s-unv",
                "x": datetime.now(UTC) + timedelta(days=1),
                "t": "tok-unv",
                "u": "u-unv",
            },
        )
        await s.execute(
            text(
                "UPDATE workspaces SET settings = settings || "
                '\'{"allowed_domains": ["unverified.test"]}\'::jsonb'
            )
        )
    req = _Req({"authorization": "Bearer tok-unv"})
    try:
        with pytest.raises(HTTPException) as exc:
            await auth_mod.actor_for(req, owner_factory, dev_bypass=False)
        assert exc.value.status_code == 403
        async with owner_factory() as s, s.begin():
            await s.execute(text("""UPDATE "user" SET "emailVerified" = true WHERE id = 'u-unv'"""))
        actor = await auth_mod.actor_for(req, owner_factory, dev_bypass=False)
        assert actor.user_id == "u-unv"
    finally:
        async with owner_factory() as s, s.begin():
            await s.execute(text("UPDATE workspaces SET settings = settings - 'allowed_domains'"))
            await s.execute(text("DELETE FROM members WHERE user_id = 'u-unv'"))
            await s.execute(text("DELETE FROM session WHERE id = 's-unv'"))
            await s.execute(text("""DELETE FROM "user" WHERE id = 'u-unv'"""))
