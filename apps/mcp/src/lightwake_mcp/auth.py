# SPDX-License-Identifier: AGPL-3.0-or-later
"""From a Bearer token to an Actor.

- `MCP_API_KEY` (compared in constant time) acts as the owner of the instance workspace.
- Anything else is treated as a Better Auth session token: the session and user are read with
  the OWNER role (no workspace is known yet) and the member is resolved as in the API.
- An OAuth access token (a JWT, see `lightwake_mcp.oauth`) acts as the real user who consented, with
  the scopes granted, capped by the role the user has today.
- Everything after this runs as the APP role inside the workspace scope (RLS).
"""

from dataclasses import dataclass
from datetime import UTC, datetime
import hmac
import time

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.requests import Request
from starlette.responses import JSONResponse
from starlette.types import ASGIApp, Receive, Scope, Send

from lightwake_domain import audit_events
from lightwake_domain.auth import Actor, AgentRef
from lightwake_domain.db import owner_scope
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError, SuspendedError
from lightwake_domain.persistence.models import AuthSession, AuthUser
from lightwake_domain.services import suspension
from lightwake_domain.services.mcp_oauth import SCOPES, allowed_scopes
from lightwake_domain.services.workspaces import instance_workspace, pin_session, resolve_member
from lightwake_mcp import user_tokens
from lightwake_mcp.oauth.resolver import OAuthResolver
from lightwake_mcp.oauth.tokens import InvalidTokenError

# A revoked session keeps working for at most this long (the cache is per process).
_TTL = 15.0


class UnauthorizedError(Exception):
    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


@dataclass(frozen=True)
class Principal:
    """Who is calling and what the connection may do (tool scopes, see `lightwake_mcp.scopes`)."""

    actor: Actor
    scopes: tuple[str, ...]


def bearer(header: str) -> str | None:
    if header.lower().startswith("bearer "):
        return header[7:].strip() or None
    return None


class Authenticator:
    def __init__(
        self,
        owner_factory: async_sessionmaker[AsyncSession],
        api_key: str | None,
        workspace_name: str = "Workspace",
        owner_email: str | None = None,
        oauth: OAuthResolver | None = None,
    ) -> None:
        self.oauth = oauth
        self.owner_factory = owner_factory
        self.api_key = api_key
        self.workspace_name = workspace_name
        self.owner_email = owner_email
        self._cache: dict[str, tuple[Actor, float]] = {}

    async def principal_for(self, token: str | None, invitation: str | None = None) -> Principal:
        """The API key is the owner with every scope; an OAuth JWT carries its own scopes; a
        Better Auth session token gets the scopes of its role."""
        if not token:
            raise UnauthorizedError(401, "missing bearer token")
        if self.api_key and hmac.compare_digest(token.encode(), self.api_key.encode()):
            return Principal(await self.actor_for(token), SCOPES)
        if self.oauth is not None and token.count(".") == 2:
            try:
                actor, scopes = await self.oauth.resolve(token)
            except InvalidTokenError as exc:
                raise UnauthorizedError(401, "invalid or expired token") from exc
            return Principal(actor, tuple(scopes))
        actor = await self.actor_for(token, invitation)
        return Principal(actor, tuple(allowed_scopes(actor.role)))

    async def actor_for(self, token: str | None, invitation: str | None = None) -> Actor:
        if not token:
            raise UnauthorizedError(401, "missing bearer token")
        if self.api_key and hmac.compare_digest(token.encode(), self.api_key.encode()):
            async with owner_scope(self.owner_factory) as session:
                ws = await instance_workspace(session, self.workspace_name)
                await suspension.ensure_active(session, workspace_id=ws.id)
                return Actor(
                    workspace_id=ws.id,
                    user_id="mcp-api-key",
                    role=Role.OWNER,
                    via="mcp",
                    agent=AgentRef(kind="mcp", client="API", token_id="api-key"),
                )

        if user_tokens.is_user_token(token):  # per-user token: checked every time, never cached
            actor = await user_tokens.actor_for_user_token(self.owner_factory, token)
            if actor is None:
                raise UnauthorizedError(401, "invalid or revoked token")
            return actor

        cached = self._cache.get(token)
        if cached and cached[1] > time.monotonic():
            return cached[0]
        async with owner_scope(self.owner_factory) as session:
            row = (
                await session.execute(
                    select(AuthSession, AuthUser)
                    .join(AuthUser, AuthUser.id == AuthSession.userId)
                    .where(AuthSession.token == token)
                )
            ).one_or_none()
            if row is None or row[0].expiresAt <= datetime.now(UTC):
                raise UnauthorizedError(401, "invalid or expired token")
            user = row[1]
            try:
                member = await resolve_member(
                    session,
                    user_id=user.id,
                    email=user.email,
                    name=user.name,
                    invitation_token=invitation,
                    owner_email=self.owner_email,
                    email_verified=bool(user.emailVerified),
                    workspace_id=row[0].active_workspace_id,
                )
            except SuspendedError:
                raise  # ADR-054: answered by the middleware with its own code
            except ForbiddenError as exc:
                raise UnauthorizedError(403, "not a member of this instance") from exc
            if row[0].active_workspace_id != member.workspace_id:  # keep what it resolved to
                await pin_session(session, token, member.user_id, member.workspace_id)
        actor = Actor(
            workspace_id=member.workspace_id,
            user_id=member.user_id,
            role=member.role,
            via="mcp",
            agent=AgentRef(kind="mcp", client="API", token_id=f"session-{member.user_id}"),
        )
        if len(self._cache) > 500:
            self._cache.clear()
        self._cache[token] = (actor, time.monotonic() + _TTL)
        return actor


class AuthMiddleware:
    """Rejects unauthenticated HTTP requests and leaves the actor in `request.state.actor`."""

    def __init__(
        self,
        app: ASGIApp,
        authenticator: Authenticator,
        resource_metadata_url: str | None = None,
    ) -> None:
        self.app = app
        self.authenticator = authenticator
        self.resource_metadata_url = resource_metadata_url

    def _challenge(self, token: str | None) -> str:
        """RFC 9728: tells an OAuth client where to find the authorization server."""
        parts = []
        if self.resource_metadata_url:
            parts.append(f'resource_metadata="{self.resource_metadata_url}"')
        if token:
            parts.append('error="invalid_token"')
        return "Bearer " + ", ".join(parts) if parts else "Bearer"

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        request = Request(scope)
        token = bearer(request.headers.get("authorization", ""))
        try:
            principal = await self.authenticator.principal_for(
                token, request.headers.get("x-invitation")
            )
        except SuspendedError as exc:  # ADR-054: a suspended person or workspace, with its code
            response = JSONResponse({"error": exc.code, "detail": str(exc)}, status_code=403)
            await response(scope, receive, send)
            return
        except UnauthorizedError as exc:
            response = JSONResponse(
                {"error": exc.detail},
                status_code=exc.status,
                headers={"WWW-Authenticate": self._challenge(token)} if exc.status == 401 else None,
            )
            await response(scope, receive, send)
            return
        state = scope.setdefault("state", {})
        state["actor"] = principal.actor
        audit_events.note_actor(principal.actor)
        state["scopes"] = list(principal.scopes)
        await self.app(scope, receive, send)
