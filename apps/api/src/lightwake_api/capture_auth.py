# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who calls the two app routers: `/v1/captures` (the clipper and the native app) and `/v1/mobile`
(the native app only). A web session may also call captures (ADR-044).

The clipper holds an OAuth access token for the `lightwake:capture` scope and the capture audience;
the native app one for `lightwake:mobile` and the mobile audience (ADR-049, which includes
capture). Only these two routers use this module: the rest of the API (`auth.actor_for`) knows
nothing about these tokens (a mobile token is refused there with 403, a capture one is just not a
session), so a stolen app token reaches nothing else, and the personal `rdj_` token and the MCP's
own tokens stay out of here.
"""

from collections.abc import AsyncGenerator
from dataclasses import replace
import time
from typing import Annotated
import uuid

from fastapi import Depends, HTTPException, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lightwake_api import app_tokens, ratelimit
from lightwake_api.auth import actor_for, token_from
from lightwake_domain.auth import Actor, min_role
from lightwake_domain.db import bind_workspace, owner_scope
from lightwake_domain.enums import Role
from lightwake_domain.services import mcp_oauth

_TTL = 15.0  # seconds a grant lookup is trusted (the cross-replica revocation window)
_cache: dict[tuple[str, uuid.UUID, tuple[str, ...]], tuple[Actor, float]] = {}


looks_like_jwt = app_tokens.looks_like_jwt


def _allowed_route(request: Request) -> bool:
    route = request.scope.get("route")
    return (request.method, getattr(route, "path", "")) in app_tokens.MOBILE_ROUTES


async def _token_actor(request: Request, token: str, *, mobile_only: bool = False) -> Actor:
    found = app_tokens.verify(request, token)
    if found is None:
        key = app_tokens.settings_key(request)
        if key is None:
            raise HTTPException(status_code=401, detail="app tokens are not enabled")
        raise HTTPException(status_code=401, detail="invalid or expired token")
    kind, claims = found
    needed = mcp_oauth.MOBILE if kind == "mobile" else mcp_oauth.CAPTURE
    if mobile_only and kind != "mobile":
        raise HTTPException(status_code=403, detail="this token is not for the Lightwake app")
    if needed not in claims.scopes:
        raise HTTPException(status_code=403, detail=f"this token lacks the {needed} scope")
    if kind == "mobile" and not _allowed_route(request):  # fail closed: the allowlist decides
        raise HTTPException(status_code=403, detail="this route is not open to the app")
    key = (kind, claims.grant_id, tuple(claims.scopes))
    hit = _cache.get(key)
    if hit and hit[1] > time.monotonic():
        return hit[0]
    factory: async_sessionmaker[AsyncSession] = request.app.state.owner_factory
    async with owner_scope(factory) as session:
        found_actor = await mcp_oauth.actor_for_grant(session, claims.grant_id, claims.scopes)
    # the grant must be live, the person a member, and (with today's role) still allowed
    if found_actor is None or found_actor[0].user_id != claims.sub or needed not in found_actor[1]:
        raise HTTPException(status_code=401, detail="grant revoked or no longer allowed")
    if kind == "mobile":
        # least privilege: the app never acts above an editor (the owner keeps seeing every
        # project, which is `Actor.owner`, and nothing it reaches needs more)
        actor = replace(
            found_actor[0], via="mobile", role=min_role(found_actor[0].role, Role.EDITOR)
        )
    else:
        actor = replace(found_actor[0], via="capture")
    if len(_cache) > 500:
        _cache.clear()
    _cache[key] = (actor, time.monotonic() + _TTL)
    return actor


def drop_cached() -> None:
    _cache.clear()


async def capture_actor(request: Request) -> Actor:
    """`/v1/captures`: an app token (capture or mobile) or a web session."""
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


async def mobile_actor(request: Request) -> Actor:
    """`/v1/mobile`: ONLY a mobile token (not a session, not a capture token): these routes exist
    for the app. Rate limited per person, by the kind of call."""
    token = token_from(request)
    if not token or not looks_like_jwt(token):
        raise HTTPException(status_code=401, detail="not authenticated")
    actor = await _token_actor(request, token, mobile_only=True)
    route = request.scope.get("route")
    path = getattr(route, "path", "")
    if request.method == "POST" and path.endswith("/photos"):
        bucket = "mobile_photo"
    elif request.method == "GET" and "/images/" in path:
        bucket = "mobile_image"
    elif request.method == "GET":
        bucket = "mobile_read"
    else:
        bucket = "mobile_write"
    ratelimit.hit(bucket, f"{actor.workspace_id}:{actor.user_id}")
    return actor


MobileActor = Annotated[Actor, Depends(mobile_actor)]


async def capture_session(request: Request, actor: CaptureActor) -> AsyncGenerator[AsyncSession]:
    """One transaction per request, as the app role, inside the workspace (RLS)."""
    async with request.app.state.app_factory() as session, session.begin():
        await bind_workspace(session, actor.workspace_id)
        yield session


CaptureDb = Annotated[AsyncSession, Depends(capture_session, scope="function")]


async def mobile_session(request: Request, actor: MobileActor) -> AsyncGenerator[AsyncSession]:
    """One transaction per request, as the app role, inside the workspace (RLS)."""
    async with request.app.state.app_factory() as session, session.begin():
        await bind_workspace(session, actor.workspace_id)
        yield session


MobileDb = Annotated[AsyncSession, Depends(mobile_session, scope="function")]
