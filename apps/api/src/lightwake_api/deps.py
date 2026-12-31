# SPDX-License-Identifier: AGPL-3.0-or-later
"""Request dependencies: who acts, and a database session bound to their workspace (RLS)."""

from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_api.auth import actor_for, session_user
from lightwake_domain import audit_events
from lightwake_domain.auth import Actor
from lightwake_domain.db import bind_workspace


async def current_actor(request: Request) -> Actor:
    state = request.app.state
    actor = await actor_for(
        request,
        state.owner_factory,
        state.settings.dev_auth_bypass,
        owner_email=state.settings.owner_email,
    )
    audit_events.note_actor(actor)  # a refusal later in this request is attributed to them
    return actor


CurrentActor = Annotated[Actor, Depends(current_actor)]


async def lenient_actor(request: Request) -> Actor:
    """Like `current_actor`, but a session pinned to a SUSPENDED workspace still resolves (ADR-054).
    Only for `/v1/me`, the workspace list and the switch: what the web needs to show the person
    where they are and move them to another workspace. Everything else gets 403 `workspace_suspended`."""
    state = request.app.state
    actor = await actor_for(
        request,
        state.owner_factory,
        state.settings.dev_auth_bypass,
        owner_email=state.settings.owner_email,
        allow_suspended_workspace=True,
    )
    audit_events.note_actor(actor)
    return actor


LenientActor = Annotated[Actor, Depends(lenient_actor)]


async def current_session_user(request: Request) -> tuple[str, str]:
    state = request.app.state
    return await session_user(request, state.owner_factory, state.settings.dev_auth_bypass)


SessionUser = Annotated[tuple[str, str], Depends(current_session_user)]


async def scoped_session(request: Request, actor: CurrentActor) -> AsyncGenerator[AsyncSession]:
    """One transaction per request, as the app role, with app.workspace_id set.

    Every session here is depended on with `scope="function"`: the transaction commits BEFORE the
    response goes out. FastAPI's default (`"request"`) runs the exit code after the response, so a
    client could read its own write too early, and a failed commit would have answered 200."""
    async with request.app.state.app_factory() as session, session.begin():
        await bind_workspace(session, actor.workspace_id)
        yield session


Db = Annotated[AsyncSession, Depends(scoped_session, scope="function")]


async def lenient_scoped_session(
    request: Request, actor: LenientActor
) -> AsyncGenerator[AsyncSession]:
    async with request.app.state.app_factory() as session, session.begin():
        await bind_workspace(session, actor.workspace_id)
        yield session


LenientDb = Annotated[AsyncSession, Depends(lenient_scoped_session, scope="function")]
