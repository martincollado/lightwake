# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who calls `/v1/captures` (ADR-044): a web session, or the clipper and the mobile app.

The clipper and the mobile app hold an OAuth access token issued by the MCP's authorization server
for the `lightwake:capture` scope and the capture audience. Only the captures router uses this
module: the rest of the API (`auth.actor_for`) knows nothing about these tokens, so a stolen capture
token reaches nothing else, and the personal `rdj_` token and the MCP's own tokens stay out of here.
"""

from collections.abc import AsyncGenerator
from dataclasses import replace
import time
from typing import Annotated
import uuid

from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lightwake_api.auth import actor_for, token_from
from lightwake_domain import oauth_tokens
from lightwake_domain.auth import Actor
from lightwake_domain.db import bind_workspace, owner_scope
from lightwake_domain.services import mcp_oauth

_TTL = 15.0  # seconds a grant lookup is trusted (the cross-replica revocation window)
_cache: dict[tuple[uuid.UUID, tuple[str, ...]], tuple[Actor, float]] = {}


def looks_like_jwt(token: str) -> bool:
    return token.count(".") == 2


async def _token_actor(request: Request, token: str) -> Actor:
    settings = request.app.state.settings
    secret = settings.mcp_jwt_secret.get_secret_value() if settings.mcp_jwt_secret else ""
    if not (settings.mcp_public_url and secret):
        raise HTTPException(status_code=401, detail="capture tokens are not enabled")
    public = settings.mcp_public_url.rstrip("/")
    try:
        claims = oauth_tokens.verify(
            secret.encode(),
            token,
            issuer=public,
            audience=oauth_tokens.capture_audience(public),
        )
    except oauth_tokens.InvalidTokenError as exc:
        raise HTTPException(status_code=401, detail="invalid or expired token") from exc
    if mcp_oauth.CAPTURE not in claims.scopes:
        raise HTTPException(status_code=403, detail="this token lacks the capture scope")
    key = (claims.grant_id, tuple(claims.scopes))
    hit = _cache.get(key)
    if hit and hit[1] > time.monotonic():
        return hit[0]
    factory: async_sessionmaker[AsyncSession] = request.app.state.owner_factory
    async with owner_scope(factory) as session:
        found = await mcp_oauth.actor_for_grant(session, claims.grant_id, claims.scopes)
    # the grant must be live, the person a member, and (with today's role) still allowed to capture
    if found is None or found[0].user_id != claims.sub or mcp_oauth.CAPTURE not in found[1]:
        raise HTTPException(status_code=401, detail="grant revoked or no longer allowed")
    actor = replace(found[0], via="capture")
    if len(_cache) > 500:
        _cache.clear()
    _cache[key] = (actor, time.monotonic() + _TTL)
    return actor


def drop_cached() -> None:
    _cache.clear()


async def capture_actor(request: Request) -> Actor:
    token = token_from(request)
    if token and looks_like_jwt(token):
        return await _token_actor(request, token)
    state = request.app.state
    return await actor_for(
        request,
        state.owner_factory,
        state.settings.dev_auth_bypass,
        owner_email=state.settings.owner_email,
    )


CaptureActor = Annotated[Actor, Depends(capture_actor)]


async def capture_session(request: Request, actor: CaptureActor) -> AsyncGenerator[AsyncSession]:
    """One transaction per request, as the app role, inside the workspace (RLS)."""
    async with request.app.state.app_factory() as session, session.begin():
        await bind_workspace(session, actor.workspace_id)
        yield session


CaptureDb = Annotated[AsyncSession, Depends(capture_session)]
