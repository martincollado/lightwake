# SPDX-License-Identifier: AGPL-3.0-or-later
"""Engines and units of work shared by api, mcp and worker.

Two connections, as in Aerset:
- the APP role (`DATABASE_URL`, NOBYPASSRLS): every request, always inside `workspace_scope`;
- the OWNER role (`OWNER_DATABASE_URL`): migrations and the sign-in path, which must find the
  member before any workspace is known.
"""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import (
    AsyncEngine,
    AsyncSession,
    async_sessionmaker,
    create_async_engine,
)


def make_engine(url: str, *, pool_size: int = 5) -> AsyncEngine:
    return create_async_engine(url, pool_size=pool_size, pool_pre_ping=True)


def make_sessionmaker(engine: AsyncEngine) -> async_sessionmaker[AsyncSession]:
    return async_sessionmaker(engine, expire_on_commit=False)


async def bind_workspace(session: AsyncSession, workspace_id: uuid.UUID) -> None:
    """Sets app.workspace_id for the current transaction (RLS context, fails closed if unset)."""
    await session.execute(
        text("SELECT set_config('app.workspace_id', :ws, true)"), {"ws": str(workspace_id)}
    )


@asynccontextmanager
async def workspace_scope(
    factory: async_sessionmaker[AsyncSession], workspace_id: uuid.UUID
) -> AsyncGenerator[AsyncSession]:
    """One unit of work bound to a workspace: commits on success, rolls back on error."""
    async with factory() as session, session.begin():
        await bind_workspace(session, workspace_id)
        yield session


@asynccontextmanager
async def owner_scope(factory: async_sessionmaker[AsyncSession]) -> AsyncGenerator[AsyncSession]:
    """Owner-role unit of work. Only for sign-in resolution and maintenance."""
    async with factory() as session, session.begin():
        yield session
