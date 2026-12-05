# SPDX-License-Identifier: AGPL-3.0-or-later
"""Real PostgreSQL (lightwake_test_worker), schema and RLS applied as the migration does.

The worker claims with the OWNER role and runs jobs with the APP role (NOBYPASSRLS).
"""

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
import json
from pathlib import Path
import uuid

import httpx
from pydantic_ai import models as _pydantic_ai_models
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from lightwake_domain.auth import Actor
from lightwake_domain.db import bind_workspace
from lightwake_domain.enums import Role
from lightwake_domain.persistence import models
from lightwake_domain.persistence.base import Base
from lightwake_domain.storage import LocalStorage
from lightwake_domain.testing import DB_DOWN, DB_HOST, database_urls, db_unavailable, reset_schema

# A test never reaches a real model: only TestModel/FunctionModel run (ADR-040).
_pydantic_ai_models.ALLOW_MODEL_REQUESTS = False

OWNER_URL, APP_URL = database_urls("worker")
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
def owner_factory(engines) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engines[0], expire_on_commit=False)


@pytest.fixture
def app_factory(engines) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engines[1], expire_on_commit=False)


@pytest.fixture
def scope(engines) -> Scope:
    _, app = engines

    @asynccontextmanager
    async def _scope(actor: Actor) -> AsyncIterator[AsyncSession]:
        async with AsyncSession(app, expire_on_commit=False) as s, s.begin():
            await bind_workspace(s, actor.workspace_id)
            yield s

    return _scope


@pytest.fixture
def storage(tmp_path) -> LocalStorage:
    return LocalStorage(tmp_path / "storage")


@pytest.fixture
def make_http():
    """An httpx client over a MockTransport: tests never touch the network."""

    def _make(handler: Callable[[httpx.Request], httpx.Response]) -> httpx.AsyncClient:
        return httpx.AsyncClient(transport=httpx.MockTransport(handler))

    return _make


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


@pytest.fixture(autouse=True)
def _forget_failed_weather_calls():
    """The weather backoff after a failed call is per process: no test inherits another's."""
    from lightwake_domain.services import weather as _weather_svc

    _weather_svc._FAILED_UNTIL.clear()
    yield
    _weather_svc._FAILED_UNTIL.clear()
