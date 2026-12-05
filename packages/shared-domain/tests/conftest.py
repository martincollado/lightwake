# SPDX-License-Identifier: AGPL-3.0-or-later
"""Real PostgreSQL for domain tests, used exactly as production uses it.

- The schema and the row-level security are created with the OWNER role (as the migration does).
- Every test talks through the APP role (`lightwake_app`, NOBYPASSRLS) inside a workspace scope,
  so isolation is exercised by PostgreSQL, not assumed.
- Without a database the whole family skips, as in Aerset.
"""

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
import json
from pathlib import Path
import uuid

from pydantic_ai import models as _pydantic_ai_models
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from lightwake_domain.auth import Actor
from lightwake_domain.db import bind_workspace
from lightwake_domain.enums import Role
from lightwake_domain.persistence import models
from lightwake_domain.persistence.base import Base
from lightwake_domain.testing import DB_DOWN, DB_HOST, database_urls, db_unavailable, reset_schema

# A test never reaches a real model: only TestModel/FunctionModel run (ADR-040).
_pydantic_ai_models.ALLOW_MODEL_REQUESTS = False

OWNER_URL, APP_URL = database_urls("shared_domain")
ROOT = Path(__file__).resolve().parents[3]

Scope = Callable[[Actor], AbstractAsyncContextManager[AsyncSession]]


@pytest.fixture(scope="session")
async def engines():
    try:
        await reset_schema(OWNER_URL)
    except DB_DOWN:
        db_unavailable(f"no PostgreSQL on {DB_HOST} (docker compose up -d postgres)")
    owner = create_async_engine(OWNER_URL)
    app = create_async_engine(APP_URL)
    yield owner, app
    await app.dispose()
    await owner.dispose()


@pytest.fixture(autouse=True)
async def _clean(engines):
    yield
    owner, _ = engines
    async with owner.begin() as conn:
        names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
        await conn.execute(text(f"TRUNCATE {names} CASCADE"))


@pytest.fixture
def scope(engines) -> Scope:
    """`async with scope(actor) as s:` — app role, bound to the actor's workspace, committed."""
    _, app = engines

    @asynccontextmanager
    async def _scope(actor: Actor) -> AsyncIterator[AsyncSession]:
        async with AsyncSession(app, expire_on_commit=False) as s, s.begin():
            await bind_workspace(s, actor.workspace_id)
            yield s

    return _scope


async def _workspace(engines, name: str) -> uuid.UUID:
    owner, _ = engines
    async with AsyncSession(owner) as s, s.begin():
        ws = models.Workspace(name=name)
        s.add(ws)
        await s.flush()
        return ws.id


async def _user(engines, user_id: str) -> str:
    """The `user` row the actor's id points at (provider_keys.terms_accepted_by is a FK to it)."""
    owner, _ = engines
    async with AsyncSession(owner) as s, s.begin():
        if await s.get(models.AuthUser, user_id) is None:
            s.add(
                models.AuthUser(
                    id=user_id, email=f"{user_id}@example.org", name=user_id, emailVerified=True
                )
            )
    return user_id


@pytest.fixture
async def owner(engines) -> Actor:
    ws = await _workspace(engines, "A")
    return Actor(workspace_id=ws, user_id=await _user(engines, "u-owner"), role=Role.OWNER)


@pytest.fixture
async def stranger(engines) -> Actor:
    ws = await _workspace(engines, "B")
    return Actor(workspace_id=ws, user_id=await _user(engines, "u-b"), role=Role.OWNER)


@pytest.fixture
def example_v0() -> dict:
    return json.loads((ROOT / "fixtures/example/planos.json").read_text(encoding="utf-8"))


@pytest.fixture
def member_of(engines):
    """`await member_of(owner, Role.VIEWER, "v", projects=...)`: a real member (see `add_member`)."""
    from lightwake_domain.testing import add_member

    async def make(owner: Actor, role: Role, user: str, **kw) -> Actor:
        return await add_member(engines[0], owner.workspace_id, user, role, **kw)

    return make


@pytest.fixture(autouse=True)
def _forget_failed_weather_calls():
    """The weather backoff after a failed call is per process: no test inherits another's."""
    from lightwake_domain.services import weather as _weather_svc

    _weather_svc._FAILED_UNTIL.clear()
    yield
    _weather_svc._FAILED_UNTIL.clear()
