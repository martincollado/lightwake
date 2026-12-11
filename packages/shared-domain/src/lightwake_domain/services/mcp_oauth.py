# SPDX-License-Identifier: AGPL-3.0-or-later
"""The OAuth 2.1 authorization server's rules for the MCP connector (ADR-006).

HTTP, HTML and JWT signing live in `apps/mcp`; everything that decides who may get what lives
here, so it is one service layer. Every function takes an OWNER-role session: the token endpoint
has no workspace yet (see `persistence/oauth_models.py`).

Security choices, in short:
- public clients only, PKCE S256 only, exact redirect URI match (port may vary on loopback);
- codes and refresh tokens are random, stored hashed, single use (consumed with one UPDATE);
- a replayed code or a replayed refresh token revokes the whole grant;
- scopes are capped by the user's CURRENT role at consent, at every refresh and on every request,
  so demoting a member shrinks their connector without anyone revoking anything.
"""

import base64
from collections.abc import AsyncGenerator, Iterable
from contextlib import asynccontextmanager
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import re
import secrets
from urllib.parse import urlsplit
import uuid

from sqlalchemy import delete, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lightwake_domain import oauth_tokens
from lightwake_domain.auth import Actor, AgentRef
from lightwake_domain.enums import Role
from lightwake_domain.errors import DomainError, ForbiddenError, SuspendedError
from lightwake_domain.persistence.models import AuthUser, Workspace
from lightwake_domain.persistence.oauth_models import (
    McpOAuthClient,
    McpOAuthCode,
    McpOAuthGrant,
    McpOAuthRefreshToken,
)
from lightwake_domain.services.workspaces import member_in, resolve_member

READ = "lightwake:read"
WRITE = "lightwake:write"
ADMIN = "lightwake:admin"
SCOPES = (READ, WRITE, ADMIN)  # each one implies the ones before it
# The clipper and the mobile share sheet (ADR-044). Not part of the ladder: it implies nothing, is
# implied by nothing, is never granted by default and cannot be combined with the others, so a
# capture grant is capture-only and its token is for the API's captures, not for the MCP.
CAPTURE = "lightwake:capture"
# The native app «Lightwake» (ADR-049, amends ADR-044). Same shape as CAPTURE (outside the ladder,
# never by default, not combinable with the ladder) but it INCLUDES capture, and it reaches the
# app's own routes under `/v1/mobile` with the person's own permissions. Its token has its own
# audience, so neither the MCP nor the rest of the API accepts it.
MOBILE = "lightwake:mobile"
ALL_SCOPES = (*SCOPES, CAPTURE, MOBILE)
#: Scopes whose grants belong to a client app, not to the MCP connector (listed in the
#: capture-permissions screen, signed for their own audience, carrying the profile claims).
APP_SCOPES = (CAPTURE, MOBILE)
#: The only return address `lightwake:mobile` is issued to: the app's own custom scheme. Registration
#: is open, so without this any client (a web page on a loopback port, say) could ask a person for
#: the app's wide permission under the app's name. Capture and the connector scopes are unchanged.
MOBILE_REDIRECT_URI = "lightwake://oauth/callback"
_LEVEL = {READ: 1, WRITE: 2, ADMIN: 3}
_ROLE_LEVEL = {Role.OWNER: 3, Role.EDITOR: 2, Role.VIEWER: 1, Role.CLIENT: 0}

CODE_TTL = timedelta(seconds=60)
REFRESH_TTL = timedelta(days=30)
MAX_CLIENTS = 1000
# A client younger than this is never evicted to make room: long enough to finish a consent.
EVICT_MIN_AGE = timedelta(minutes=10)
MAX_REDIRECT_URIS = 10
_VERIFIER = re.compile(r"^[A-Za-z0-9\-._~]{43,128}$")
_CHALLENGE = re.compile(r"^[A-Za-z0-9\-_]{43}$")  # base64url of a SHA-256 digest


class OAuthError(DomainError):
    """An RFC 6749 error. `error` is the wire code, `description` the human text."""

    code = "oauth_error"

    def __init__(self, error: str, description: str = "", status: int = 400) -> None:
        super().__init__(description or error)
        self.error = error
        self.description = description
        self.status = status


@asynccontextmanager
async def oauth_unit(factory: async_sessionmaker[AsyncSession]) -> AsyncGenerator[AsyncSession]:
    """Owner-role unit of work that COMMITS when an `OAuthError` is raised.

    Revoking a grant after a replayed code must survive the error that reports it.
    """
    async with factory() as session:
        try:
            yield session
        except OAuthError:
            await session.commit()
            raise
        else:
            await session.commit()


# ── Scopes ──────────────────────────────────────────────────────────────────


def allowed_scopes(role: Role | str) -> list[str]:
    level = _ROLE_LEVEL[Role(role)]
    return [s for s in SCOPES if _LEVEL[s] <= level]


def capture_allowed(role: Role | str) -> bool:
    """Editors and the owner may capture; viewers and clients read only."""
    return _ROLE_LEVEL[Role(role)] >= 2


def mobile_redirect_ok(redirect_uri: str) -> bool:
    """`lightwake:mobile` goes only to the app's exact custom-scheme address (no https, no
    loopback, no other path or query)."""
    return redirect_uri == MOBILE_REDIRECT_URI


def mobile_allowed(role: Role | str) -> bool:
    """Anyone who can read the workspace may connect the app (a viewer reads, an editor writes:
    each route asks the services, as on the web). A client cannot read, so cannot connect it."""
    return _ROLE_LEVEL[Role(role)] >= 1


def parse_scope(raw: str | None) -> list[str] | None:
    """The known scopes asked for; None when none were (RFC 6749 section 3.3: the server may
    ignore unknown values, and clients do send ones of their own, like `offline_access`).

    `lightwake:capture` and `lightwake:mobile` stand apart from the ladder and from the MCP's
    scopes. The app may ask for both at once (mobile includes capture): that is one mobile grant."""
    known = [s for s in ALL_SCOPES if s in (raw or "").split()]
    if MOBILE in known:
        if any(s not in (MOBILE, CAPTURE) for s in known):
            raise OAuthError(
                "invalid_scope", f"{MOBILE} cannot be combined with the connector's scopes"
            )
        return [MOBILE]
    if CAPTURE in known and len(known) > 1:
        raise OAuthError("invalid_scope", f"{CAPTURE} cannot be combined with other scopes")
    return known or None


def cap_scopes(requested: Iterable[str] | None, role: Role | str) -> list[str]:
    """What the role allows out of what was asked (everything it allows if nothing was)."""
    allowed = allowed_scopes(role)
    if requested is None:
        return allowed  # never an app scope: they are only given when asked for by name
    asked = set(requested)
    if MOBILE in asked:
        return [MOBILE] if mobile_allowed(role) else []
    if CAPTURE in asked:
        return [CAPTURE] if capture_allowed(role) else []
    return [s for s in allowed if s in asked]


def has_scope(granted: Iterable[str], needed: str) -> bool:
    granted = list(granted)
    if needed in APP_SCOPES:
        return needed in granted or (needed == CAPTURE and MOBILE in granted)
    return max((_LEVEL.get(s, 0) for s in granted), default=0) >= _LEVEL[needed]


# ── Clients (RFC 7591) ──────────────────────────────────────────────────────


def _validate_redirect_uri(uri: object, native_schemes: Iterable[str] = ()) -> str:
    if not isinstance(uri, str) or len(uri) > 2000:
        raise OAuthError("invalid_redirect_uri", "redirect URIs must be strings")
    parts = urlsplit(uri)
    if parts.scheme in set(native_schemes):  # private-use scheme of a native app (RFC 8252 7.1)
        if parts.fragment or parts.username or parts.password:
            raise OAuthError("invalid_redirect_uri", "no fragment or credentials allowed")
        return uri
    loopback = parts.scheme == "http" and (parts.hostname or "") in {
        "localhost",
        "127.0.0.1",
        "::1",
    }
    if not (parts.scheme == "https" or loopback) or not parts.netloc:
        raise OAuthError("invalid_redirect_uri", "use https, or http on a loopback address")
    if parts.fragment or parts.username or parts.password:
        raise OAuthError("invalid_redirect_uri", "no fragment or credentials allowed")
    return uri


def validate_redirect_uris(uris: object, native_schemes: Iterable[str] = ()) -> list[str]:
    if not isinstance(uris, list) or not uris or len(uris) > MAX_REDIRECT_URIS:
        raise OAuthError("invalid_redirect_uri", "give 1 to 10 redirect URIs")
    schemes = tuple(native_schemes)
    return [_validate_redirect_uri(u, schemes) for u in uris]


async def register_client(
    session: AsyncSession,
    name: str | None,
    redirect_uris: object,
    native_schemes: Iterable[str] = (),
) -> McpOAuthClient:
    uris = validate_redirect_uris(redirect_uris, native_schemes)
    clean = " ".join(str(name or "").split())[:100] or "MCP client"
    now = datetime.now(UTC)
    # Registration is open (claude.ai registers before anyone signs in), so keep it from filling
    # the table: drop clients that never got used. The MCP also rate limits it per address.
    await session.execute(
        delete(McpOAuthClient).where(
            McpOAuthClient.created_at < now - timedelta(days=7),
            ~select(McpOAuthGrant.id).where(McpOAuthGrant.client_id == McpOAuthClient.id).exists(),
        )
    )
    total = (await session.execute(select(func.count()).select_from(McpOAuthClient))).scalar_one()
    if total >= MAX_CLIENTS:
        # A full table must not lock the real connector out for a week: make room by dropping the
        # oldest clients that never got a grant (past a few minutes, so an ongoing consent is safe).
        never_used = (
            ~select(McpOAuthGrant.id).where(McpOAuthGrant.client_id == McpOAuthClient.id).exists()
        )
        oldest = (
            select(McpOAuthClient.id)
            .where(McpOAuthClient.created_at < now - EVICT_MIN_AGE, never_used)
            .order_by(McpOAuthClient.created_at)
            .limit(total - MAX_CLIENTS + 1)
        )
        evicted = await session.execute(delete(McpOAuthClient).where(McpOAuthClient.id.in_(oldest)))
        room = evicted.rowcount or 0  # ty: ignore[missing-attribute]
        if room < total - MAX_CLIENTS + 1:
            raise OAuthError("temporarily_unavailable", "too many registered clients", status=429)
    client = McpOAuthClient(client_name=clean, redirect_uris=uris)
    session.add(client)
    await session.flush()
    return client


async def get_client(session: AsyncSession, client_id: str) -> McpOAuthClient | None:
    try:
        cid = uuid.UUID(client_id)
    except ValueError, AttributeError, TypeError:
        return None
    return await session.get(McpOAuthClient, cid)


def redirect_uri_allowed(client: McpOAuthClient, uri: str) -> bool:
    """Exact match; a loopback client may use another port (RFC 8252 section 7.3)."""
    if uri in client.redirect_uris:
        return True
    asked = urlsplit(uri)
    if asked.scheme != "http" or (asked.hostname or "") not in {"localhost", "127.0.0.1", "::1"}:
        return False
    for registered in client.redirect_uris:
        reg = urlsplit(registered)
        if (
            reg.scheme == "http"
            and reg.hostname == asked.hostname
            and reg.path == asked.path
            and reg.query == asked.query
        ):
            return True
    return False


# ── Identity ────────────────────────────────────────────────────────────────


async def member_for_user(
    session: AsyncSession,
    user_id: str,
    workspace_id: uuid.UUID | None = None,
    *,
    bound: bool = False,
) -> Actor:
    """The user as an Actor acting through the MCP; `ForbiddenError` if no longer a member.

    A grant is bound to the workspace it was consented in (`bound=True`): the person must still be
    a member of exactly that one, never of another. At consent (`bound=False`) `workspace_id` is
    only the web session's chosen workspace, a hint."""
    user = await session.get(AuthUser, user_id)
    if user is None:
        raise ForbiddenError("unknown user")
    if bound:
        if workspace_id is None:
            raise ForbiddenError("a grant belongs to one workspace")
        actor = await member_in(session, user.id, workspace_id)
    else:
        actor = await resolve_member(
            session,
            user_id=user.id,
            email=user.email,
            name=user.name,
            workspace_id=workspace_id,
            email_verified=bool(user.emailVerified),
        )
    return Actor(workspace_id=actor.workspace_id, user_id=actor.user_id, role=actor.role, via="mcp")


async def capture_profile(
    session: AsyncSession, actor: Actor, scopes: list[str]
) -> oauth_tokens.Profile | None:
    """Name, email, photo and space of the person, for an app token's claims (the app draws its
    avatar and account card from them). None unless the grant is capture-only or mobile-only
    (ADR-044/049)."""
    if scopes not in ([CAPTURE], [MOBILE]):
        return None
    user = await session.get(AuthUser, actor.user_id)
    space = await session.get(Workspace, actor.workspace_id)
    if user is None or space is None:
        return None
    return oauth_tokens.Profile(
        name=user.name or None,
        email=user.email or None,
        space_id=space.id,
        space_name=space.name,
        picture=user.image,
    )


# ── Authorization code ──────────────────────────────────────────────────────


def _hash(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()


def valid_challenge(challenge: str) -> bool:
    return bool(_CHALLENGE.match(challenge))


async def issue_code(
    session: AsyncSession,
    *,
    client: McpOAuthClient,
    actor: Actor,
    scopes: list[str],
    redirect_uri: str,
    code_challenge: str,
    now: datetime | None = None,
) -> str:
    now = now or datetime.now(UTC)
    code = secrets.token_urlsafe(32)
    session.add(
        McpOAuthCode(
            workspace_id=actor.workspace_id,
            code_hash=_hash(code),
            client_id=client.id,
            user_id=actor.user_id,
            scope=" ".join(scopes),
            redirect_uri=redirect_uri,
            code_challenge=code_challenge,
            expires_at=now + CODE_TTL,
        )
    )
    await session.flush()
    return code


@dataclass(frozen=True)
class Issued:
    """What a successful exchange or refresh hands the HTTP layer to sign and return."""

    grant_id: uuid.UUID
    actor: Actor
    scopes: list[str]
    refresh_token: str
    profile: oauth_tokens.Profile | None = None  # only for a capture-only or mobile grant


async def _new_refresh(session: AsyncSession, grant: McpOAuthGrant, now: datetime) -> str:
    token = secrets.token_urlsafe(32)
    session.add(
        McpOAuthRefreshToken(
            workspace_id=grant.workspace_id,
            grant_id=grant.id,
            token_hash=_hash(token),
            expires_at=now + REFRESH_TTL,
        )
    )
    await session.flush()
    return token


async def revoke_grant(session: AsyncSession, grant_id: uuid.UUID) -> None:
    await session.execute(
        update(McpOAuthGrant)
        .where(McpOAuthGrant.id == grant_id, McpOAuthGrant.revoked_at.is_(None))
        .values(revoked_at=datetime.now(UTC))
    )


async def exchange_code(
    session: AsyncSession,
    *,
    client_id: str,
    code: str,
    redirect_uri: str,
    code_verifier: str,
    now: datetime | None = None,
) -> Issued:
    now = now or datetime.now(UTC)
    bad = OAuthError("invalid_grant", "invalid, expired or already used authorization code")
    client = await get_client(session, client_id)
    row = (
        await session.execute(
            select(McpOAuthCode).where(McpOAuthCode.code_hash == _hash(code)).with_for_update()
        )
    ).scalar_one_or_none()
    if client is None or row is None or row.client_id != client.id:
        raise bad
    if row.used_at is not None:  # replay: whatever came out of this code is compromised
        if row.grant_id is not None:
            await revoke_grant(session, row.grant_id)
        raise bad
    consumed = (
        await session.execute(
            update(McpOAuthCode)
            .where(McpOAuthCode.id == row.id, McpOAuthCode.used_at.is_(None))
            .values(used_at=now)
            .returning(McpOAuthCode.id)
        )
    ).scalar_one_or_none()
    if consumed is None:
        raise bad
    if row.expires_at <= now or not hmac.compare_digest(row.redirect_uri, redirect_uri):
        raise bad
    if not _VERIFIER.match(code_verifier):
        raise OAuthError("invalid_grant", "malformed code_verifier")
    expected = (
        base64.urlsafe_b64encode(hashlib.sha256(code_verifier.encode()).digest())
        .rstrip(b"=")
        .decode()
    )
    if not hmac.compare_digest(expected, row.code_challenge):
        raise OAuthError("invalid_grant", "PKCE verification failed")
    try:
        actor = await member_for_user(session, row.user_id, row.workspace_id, bound=True)
    except ForbiddenError as exc:
        raise bad from exc
    scopes = cap_scopes(row.scope.split(), actor.role)
    if not scopes or actor.workspace_id != row.workspace_id:
        raise bad
    grant = McpOAuthGrant(
        workspace_id=actor.workspace_id,
        client_id=client.id,
        user_id=actor.user_id,
        scope=" ".join(scopes),
    )
    session.add(grant)
    await session.flush()
    row.grant_id = grant.id
    refresh = await _new_refresh(session, grant, now)
    await session.execute(
        delete(McpOAuthCode).where(
            McpOAuthCode.expires_at < now - timedelta(hours=1), McpOAuthCode.used_at.is_(None)
        )
    )
    profile = await capture_profile(session, actor, scopes)
    return Issued(grant.id, actor, scopes, refresh, profile)


async def refresh_grant(
    session: AsyncSession,
    *,
    client_id: str,
    refresh_token: str,
    scope: str | None = None,
    now: datetime | None = None,
) -> Issued:
    """Rotates a refresh token. The scope may only narrow, and is capped by the current role."""
    now = now or datetime.now(UTC)
    bad = OAuthError("invalid_grant", "invalid, expired or revoked refresh token")
    row = (
        await session.execute(
            select(McpOAuthRefreshToken)
            .where(McpOAuthRefreshToken.token_hash == _hash(refresh_token))
            .with_for_update()
        )
    ).scalar_one_or_none()
    if row is None:
        raise bad
    grant = await session.get(McpOAuthGrant, row.grant_id)
    if grant is None or str(grant.client_id) != client_id or grant.revoked_at is not None:
        raise bad
    if row.used_at is not None:  # reuse: the token leaked or a client replayed it
        await revoke_grant(session, grant.id)
        raise bad
    if row.expires_at <= now:
        raise bad
    asked = parse_scope(scope)
    granted = grant.scope.split()
    if asked is not None and not set(asked) <= set(granted):
        raise OAuthError("invalid_scope", "scope exceeds the original grant")
    try:
        actor = await member_for_user(session, grant.user_id, grant.workspace_id, bound=True)
    except ForbiddenError as exc:
        raise bad from exc
    scopes = cap_scopes(asked if asked is not None else granted, actor.role)
    if not scopes or actor.workspace_id != grant.workspace_id:
        raise bad
    consumed = (
        await session.execute(
            update(McpOAuthRefreshToken)
            .where(McpOAuthRefreshToken.id == row.id, McpOAuthRefreshToken.used_at.is_(None))
            .values(used_at=now)
            .returning(McpOAuthRefreshToken.id)
        )
    ).scalar_one_or_none()
    if consumed is None:
        await revoke_grant(session, grant.id)
        raise bad
    await session.execute(delete(McpOAuthRefreshToken).where(McpOAuthRefreshToken.expires_at < now))
    refresh = await _new_refresh(session, grant, now)
    return Issued(grant.id, actor, scopes, refresh, await capture_profile(session, actor, scopes))


async def grant_for_refresh_token(
    session: AsyncSession, refresh_token: str
) -> McpOAuthGrant | None:
    row = (
        await session.execute(
            select(McpOAuthRefreshToken).where(
                McpOAuthRefreshToken.token_hash == _hash(refresh_token)
            )
        )
    ).scalar_one_or_none()
    return None if row is None else await session.get(McpOAuthGrant, row.grant_id)


async def actor_for_grant(
    session: AsyncSession, grant_id: uuid.UUID, token_scopes: list[str]
) -> tuple[Actor, list[str]] | None:
    """The actor behind a live grant, with the token's scopes capped by today's role."""
    grant = await session.get(McpOAuthGrant, grant_id)
    if grant is None or grant.revoked_at is not None:
        return None
    try:
        actor = await member_for_user(session, grant.user_id, grant.workspace_id, bound=True)
    except SuspendedError:
        raise  # a suspension is told as such (403 with its code), never as a revoked grant
    except ForbiddenError:
        return None
    if actor.workspace_id != grant.workspace_id:
        return None
    scopes = cap_scopes(token_scopes, actor.role)
    if not scopes:
        return None
    client = await session.get(McpOAuthClient, grant.client_id)  # who the person consented to
    agent = AgentRef(
        kind="mcp", client=client.client_name if client else "", grant_id=str(grant.id)
    )
    return replace(actor, agent=agent), scopes
