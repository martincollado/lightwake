# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who calls `/v1/external` (F5b): another product holding a space key (`lws_...`).

Only these routes use this module. The rest of the API (`auth.actor_for`) refuses a space key with
403, the MCP does not know it, and a key never comes from a cookie: it is a bearer header and
nothing else. It is verified on every request against the database (never cached, so a revoked key
fails on its next call) and rate limited per key; keys that do not exist share one bucket, so a
guessing run throttles itself without touching real clients.
"""

from collections.abc import AsyncGenerator
from typing import Annotated

from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_api import ratelimit
from lightwake_domain.db import bind_workspace, owner_scope
from lightwake_domain.services import space_keys


def _bearer(request: Request) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return None


async def space_key_auth(request: Request) -> space_keys.KeyAuth:
    token = _bearer(request)
    auth = None
    if token and space_keys.looks_like_key(token):
        async with owner_scope(request.app.state.owner_factory) as session:
            auth = await space_keys.verify(session, token)
    if auth is None:
        ratelimit.hit("space_key_invalid", "-")
        raise HTTPException(status_code=401, detail="invalid or revoked key")
    ratelimit.hit("space_key", str(auth.key_id))
    return auth


KeyAuth = Annotated[space_keys.KeyAuth, Depends(space_key_auth)]


async def space_key_session(request: Request, auth: KeyAuth) -> AsyncGenerator[AsyncSession]:
    """One transaction per request, as the app role, inside the key's workspace (RLS)."""
    async with request.app.state.app_factory() as session, session.begin():
        await bind_workspace(session, auth.actor.workspace_id)
        yield session


KeyDb = Annotated[AsyncSession, Depends(space_key_session, scope="function")]
