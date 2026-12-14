# SPDX-License-Identifier: AGPL-3.0-or-later
"""From a request to an Actor.

1. The Better Auth session token arrives as `Authorization: Bearer <token>` or in the
   `better-auth.session_token` cookie (value `<token>.<signature>`; the token is the part
   before the dot, as Better Auth stores it).
2. With the OWNER role, the session is looked up and the member resolved (first user becomes
   owner, then invitations or allowed domains — ADR-005). This is the one place the owner role
   serves a request, because no workspace is known yet.
3. Everything after runs as the APP role inside the workspace scope (RLS).

`DEV_AUTH_BYPASS` (local only) signs in a fixed development user.
"""

from datetime import UTC, datetime
import re
import time

from fastapi import HTTPException, Request, Response
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.requests import HTTPConnection

from lightwake_api import app_tokens
from lightwake_domain.auth import Actor
from lightwake_domain.db import owner_scope
from lightwake_domain.errors import ForbiddenError, SuspendedError
from lightwake_domain.persistence.models import AuthSession, AuthUser
from lightwake_domain.services import mcp_tokens, space_keys, suspension, workspaces
from lightwake_domain.services.workspaces import resolve_member

COOKIE = "better-auth.session_token"
SECURE_COOKIE = "__Secure-better-auth.session_token"
DEV_USER = ("dev-user", "dev@localhost", "Dev")

_cache: dict[str, tuple[Actor, float]] = {}
# A revoked session keeps working for at most this long (the cache is per process).
_TTL = 15.0


def token_from(request: HTTPConnection) -> str | None:
    header = request.headers.get("authorization", "")
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    raw = request.cookies.get(SECURE_COOKIE) or request.cookies.get(COOKIE)
    if raw:
        return raw.split(".", 1)[0]
    return None


_ASSET_PATH = re.compile(r"/v1/assets/[0-9a-fA-F-]{36}")


def runner_scope(method: str, path: str) -> bool:
    """What a personal `rdj_` token may reach on this API: the runner's own endpoints and the
    read-only download of an asset (the package manifest points at `/v1/assets/<id>`). Everything
    else needs a web session, so a token pasted into a Mac cannot drive the rest of the API."""
    if path.startswith("/v1/runner/"):
        return True
    return method == "GET" and _ASSET_PATH.fullmatch(path) is not None


async def _actor_for_user_token(
    owner_factory: async_sessionmaker[AsyncSession], token: str
) -> Actor:
    """Never cached: a revoked token must fail on the very next call."""
    async with owner_scope(owner_factory) as session:
        actor = await mcp_tokens.verify(session, token)
    if actor is None:
        raise HTTPException(status_code=401, detail="invalid or revoked token")
    return actor


def refuse_space_key(token: str) -> None:
    """A space key (F5b) reaches `/v1/external` and nothing else: every route that resolves a person
    through here answers 403 to it, so a new route is closed to keys by default."""
    if space_keys.looks_like_key(token):
        raise HTTPException(status_code=403, detail="this key only works for /v1/external")


def refuse_mobile_token(request: HTTPConnection, token: str) -> None:
    """The native app's token reaches `/v1/mobile` and the captures and nothing else (ADR-049):
    every route that resolves a person through here answers 403 to it, so a new route is closed to
    the app by default. A capture token is not a session either and keeps answering 401 below."""
    if app_tokens.looks_like_jwt(token) and app_tokens.is_mobile_token(request, token):
        raise HTTPException(status_code=403, detail="this token only works for the Lightwake app")


async def _ensure_dev_user(session: AsyncSession) -> None:
    uid, email, name = DEV_USER
    if await session.get(AuthUser, uid) is None:
        session.add(AuthUser(id=uid, email=email, name=name, emailVerified=True))
        await session.flush()


def drop_cached_token(token: str | None) -> None:
    """Forgets one session's cached actor (it changed workspace): the very next request re-resolves."""
    if token:
        _cache.pop(token, None)


def drop_cached_actors() -> None:
    """Forgets every cached actor (role, owner flag, membership): called when anyone's access
    changes (the live hub's `access.revoked` event, in every API process), so a reconnect or the
    next request re-reads the person from the database instead of waiting out the cache."""
    _cache.clear()


def expire_session_cookies(request: Request, response: Response) -> None:
    """Tells the browser to drop the sign-in cookies: Better Auth's session and its cached copy
    (`session_data`, which it may split in numbered chunks), under both of their names."""
    base = (COOKIE, SECURE_COOKIE, f"{COOKIE.split('.')[0]}.session_data")
    names = {*base, f"__Secure-{base[2]}"}
    names |= {n for n in request.cookies if n.startswith((*names,))}
    for name in sorted(names):
        response.delete_cookie(
            name, path="/", httponly=True, samesite="lax", secure=name.startswith("__Secure-")
        )


async def session_user(
    request: HTTPConnection, owner_factory: async_sessionmaker[AsyncSession], dev_bypass: bool
) -> tuple[str, str]:
    """(user id, session token) of a WEB session, and nothing else: no workspace is resolved, so
    nobody joins anything on the way, and no personal token or API key gets in. Never cached.
    For what concerns the person rather than a workspace (deleting the account)."""
    token = token_from(request)
    if dev_bypass and token in (None, "dev-bypass-token"):
        async with owner_scope(owner_factory) as session:
            await _ensure_dev_user(session)
        return DEV_USER[0], "dev-bypass-token"
    if not token:
        raise HTTPException(status_code=401, detail="not authenticated")
    refuse_space_key(token)
    if mcp_tokens.looks_like_token(token):
        raise HTTPException(status_code=403, detail="this token only works for the runner")
    refuse_mobile_token(request, token)
    async with owner_scope(owner_factory) as session:
        row = (
            await session.execute(select(AuthSession).where(AuthSession.token == token))
        ).scalar_one_or_none()
        if row is None or row.expiresAt <= datetime.now(UTC):
            raise HTTPException(status_code=401, detail="invalid or expired session")
        await suspension.ensure_active(session, user_id=row.userId)  # 403 account_suspended
        return row.userId, token


async def session_still_valid(
    token: str, owner_factory: async_sessionmaker[AsyncSession], expected: Actor
) -> bool:
    """Is the session `token` still the same person in the same workspace? Always reads the
    database (the 15 s actor cache is neither read nor written), for a long-lived socket that must
    notice a sign-out, an expiry or a revocation from another device. A session that was moved to
    another workspace no longer matches the socket's actor. An unpinned session (no choice yet)
    still matches. Never raises for a wrong session: the answer is False."""
    async with owner_scope(owner_factory) as session:
        row = (
            await session.execute(select(AuthSession).where(AuthSession.token == token))
        ).scalar_one_or_none()
        try:  # a suspended person or workspace drops the socket too (ADR-054)
            await suspension.ensure_active(
                session, user_id=expected.user_id, workspace_id=expected.workspace_id
            )
        except SuspendedError:
            return False
    if row is None or row.expiresAt <= datetime.now(UTC) or row.userId != expected.user_id:
        return False
    return row.active_workspace_id in (None, expected.workspace_id)


async def actor_for(
    request: HTTPConnection,
    owner_factory: async_sessionmaker[AsyncSession],
    dev_bypass: bool,
    owner_email: str | None = None,
    allow_suspended_workspace: bool = False,
) -> Actor:
    """`allow_suspended_workspace` (ADR-054) is for the calls that list and switch workspaces: a
    session pinned to a suspended one still resolves, bypassing the actor cache so the actor it
    returns is never served to an ordinary route."""
    token = token_from(request)
    if dev_bypass and token in (None, "dev-bypass-token"):
        token = "dev-bypass-token"
    if not token:
        raise HTTPException(status_code=401, detail="not authenticated")

    refuse_space_key(token)
    if mcp_tokens.looks_like_token(token):
        # a WebSocket is never the runner's: only an HTTP request can be inside its scope
        if not isinstance(request, Request) or not runner_scope(request.method, request.url.path):
            raise HTTPException(status_code=403, detail="this token only works for the runner")
        return await _actor_for_user_token(owner_factory, token)
    refuse_mobile_token(request, token)

    cached = None if allow_suspended_workspace else _cache.get(token)
    if cached and cached[1] > time.monotonic():
        return cached[0]

    async with owner_factory() as session, session.begin():
        verified = True
        chosen = None  # the workspace the session chose (ADR-002 phase B), a hint
        if dev_bypass and token == "dev-bypass-token":
            await _ensure_dev_user(session)
            uid, email, name = DEV_USER
        else:
            row = (
                await session.execute(
                    select(AuthSession, AuthUser)
                    .join(AuthUser, AuthUser.id == AuthSession.userId)
                    .where(AuthSession.token == token)
                )
            ).one_or_none()
            if row is None or row[0].expiresAt <= datetime.now(UTC):
                raise HTTPException(status_code=401, detail="invalid or expired session")
            uid, email, name = row[1].id, row[1].email, row[1].name
            verified = bool(row[1].emailVerified)
            chosen = row[0].active_workspace_id
        try:
            actor = await resolve_member(
                session,
                user_id=uid,
                email=email,
                name=name,
                invitation_token=request.headers.get("x-invitation"),
                owner_email=owner_email,
                email_verified=verified,
                workspace_id=chosen,
                allow_suspended_workspace=allow_suspended_workspace,
            )
        except SuspendedError:
            raise  # ADR-054: 403 with its own code (`account_suspended`, `workspace_suspended`)
        except ForbiddenError as exc:
            raise HTTPException(status_code=403, detail="not a member of this instance") from exc
        if not (dev_bypass and token == "dev-bypass-token") and chosen != actor.workspace_id:
            # the session had no valid choice: it keeps what it resolved to (ADR-002 phase B)
            await workspaces.pin_session(session, token, actor.user_id, actor.workspace_id)

    if allow_suspended_workspace:
        return actor
    if len(_cache) > 500:
        _cache.clear()
    _cache[token] = (actor, time.monotonic() + _TTL)
    return actor
