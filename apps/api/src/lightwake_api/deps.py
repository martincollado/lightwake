# SPDX-License-Identifier: AGPL-3.0-or-later
"""Request dependencies: who acts, and a database session bound to their workspace (RLS)."""

from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_api.auth import actor_for, session_user
from lightwake_domain.auth import Actor
from lightwake_domain.db import bind_workspace


async def current_actor(request: Request) -> Actor:
    state = request.app.state
    return await actor_for(
        request,
        state.owner_factory,
        state.settings.dev_auth_bypass,
        owner_email=state.settings.owner_email,
    )


CurrentActor = Annotated[Actor, Depends(current_actor)]


async def current_session_user(request: Request) -> tuple[str, str]:
    state = request.app.state
    return await session_user(request, state.owner_factory, state.settings.dev_auth_bypass)


SessionUser = Annotated[tuple[str, str], Depends(current_session_user)]


async def scoped_session(request: Request, actor: CurrentActor) -> AsyncGenerator[AsyncSession]:
    """One transaction per request, as the app role, with app.workspace_id set."""
    async with request.app.state.app_factory() as session, session.begin():
        await bind_workspace(session, actor.workspace_id)
        yield session


Db = Annotated[AsyncSession, Depends(scoped_session)]
