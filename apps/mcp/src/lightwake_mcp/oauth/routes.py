# SPDX-License-Identifier: AGPL-3.0-or-later
"""HTTP surface of the authorization server (RFC 6749, 7591, 7009, 8414, 9207, 9728, OAuth 2.1).

    GET  /.well-known/oauth-protected-resource[/mcp]   resource metadata
    GET  /.well-known/oauth-authorization-server       server metadata
    POST /oauth/register                               dynamic client registration
    GET  /oauth/authorize                              consent screen (needs the web session)
    POST /oauth/authorize                              the user's decision
    POST /oauth/token                                  authorization_code and refresh_token
    POST /oauth/revoke                                 revokes the grant behind a token

Public clients only (`token_endpoint_auth_method: none`), PKCE S256 only. Business rules live in
`lightwake_domain.services.mcp_oauth`; this module is parsing, redirects and pages.
"""

from datetime import UTC, datetime
import hashlib
import hmac
from importlib import resources
import json
from typing import Any
from urllib.parse import parse_qs, urlencode, urlsplit
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from starlette.requests import Request
from starlette.responses import JSONResponse, RedirectResponse, Response
from starlette.routing import Route

from lightwake_domain.errors import ForbiddenError
from lightwake_domain.persistence.models import AuthSession, AuthUser, Member, Workspace
from lightwake_domain.persistence.oauth_models import McpOAuthGrant
from lightwake_domain.ratelimit import SlidingWindow, client_ip
from lightwake_domain.services import mcp_oauth
from lightwake_domain.services.mcp_oauth import OAuthError
from lightwake_mcp.oauth.config import OAuthConfig
from lightwake_mcp.oauth.messages import pick_locale
from lightwake_mcp.oauth.pages import (
    ASSET_PREFIX,
    Redirect,
    consent_page,
    error_page,
    redirect_kind,
)
from lightwake_mcp.oauth.resolver import OAuthResolver
from lightwake_mcp.oauth.tokens import InvalidTokenError, sign_access_token, verify_access_token

SESSION_COOKIES = ("__Secure-better-auth.session_token", "better-auth.session_token")
# The web app's language cookie: the one shared by the landing and the studio when they sit on one
# domain, else the one of this host.
LOCALE_COOKIES = ("rd_lang_all", "rd_lang")
THEME_COOKIE = "rd_theme"  # the web app's light/dark choice
# The consent page's own files (fonts under the SIL OFL 1.1, the sign-in photo): a fixed list,
# never a path from the request.
_ASSETS = {
    "space-grotesk-latin-600-normal.woff2": "font/woff2",
    "dm-sans-latin-400-normal.woff2": "font/woff2",
    "dm-sans-latin-500-normal.woff2": "font/woff2",
    "jetbrains-mono-latin-400-normal.woff2": "font/woff2",
    "aerial-1280.webp": "image/webp",
}
_MAX_BODY = 16_384
_NO_STORE = {"Cache-Control": "no-store", "Pragma": "no-cache"}
# Per client address, per process (lightwake_domain.ratelimit). Generous: claude.ai calls
# /oauth/register and /oauth/token from its own servers, so one address there is many people.
# No global bucket: a flood from many addresses must not lock the real connector out.
RATE_LIMITS: dict[str, tuple[int, float]] = {
    "register": (20, 3600.0),
    "authorize": (60, 60.0),
    "token": (120, 60.0),
    "revoke": (60, 60.0),
}
_AUTHZ_FIELDS = (
    "client_id",
    "redirect_uri",
    "response_type",
    "code_challenge",
    "code_challenge_method",
    "scope",
    "state",
)


def _locale_cookie(request: Request) -> str | None:
    """The language the browser chose in the web app, if it did."""
    for name in LOCALE_COOKIES:
        value = request.cookies.get(name)
        if value:
            return value
    return None


def _theme_cookie(request: Request) -> str | None:
    value = request.cookies.get(THEME_COOKIE)
    return value if value in ("light", "dark") else None


def _json(data: dict[str, Any], status: int = 200) -> JSONResponse:
    return JSONResponse(data, status_code=status, headers=_NO_STORE)


def _error(error: str, description: str = "", status: int = 400) -> JSONResponse:
    body = {"error": error}
    if description:
        body["error_description"] = description
    return _json(body, status)


async def _form(request: Request) -> dict[str, str]:
    """Urlencoded body as a flat dict (first value wins); empty if too large or not text."""
    body = await request.body()
    if len(body) > _MAX_BODY:
        return {}
    try:
        parsed = parse_qs(body.decode(), keep_blank_values=True)
    except UnicodeDecodeError:
        return {}
    return {k: v[0] for k, v in parsed.items() if v}


def build_routes(
    config: OAuthConfig,
    owner_factory: async_sessionmaker[AsyncSession],
    resolver: OAuthResolver,
) -> list[Route]:
    csrf_key = hashlib.sha256(b"lightwake-mcp-consent-csrf|" + config.secret).digest()
    limiter = SlidingWindow(RATE_LIMITS)

    def limited(bucket: str, handler):
        async def endpoint(request: Request) -> Response:
            peer = request.client.host if request.client else None
            key = client_ip(request.headers.get("x-forwarded-for"), peer, config.trusted_proxies)
            retry = limiter.hit(bucket, key)
            if retry is not None:
                body = {
                    "error": "temporarily_unavailable",
                    "error_description": "too many requests",
                }
                return JSONResponse(
                    body, status_code=429, headers={**_NO_STORE, "Retry-After": str(retry)}
                )
            return await handler(request)

        return endpoint

    def unit():
        return mcp_oauth.oauth_unit(owner_factory)

    def csrf_for(session_token: str, fields: dict[str, str], workspace: str = "") -> str:
        # the workspace the grant will join is part of what the person consented to
        msg = "\n".join(f"{k}={fields.get(k, '')}" for k in _AUTHZ_FIELDS)
        msg += f"\nworkspace={workspace}\n{session_token}"
        return hmac.new(csrf_key, msg.encode(), hashlib.sha256).hexdigest()

    # ── Metadata ────────────────────────────────────────────────────────────

    async def protected_resource(request: Request) -> Response:
        return JSONResponse(
            {
                "resource": config.resource,
                "authorization_servers": [config.issuer],
                "scopes_supported": list(mcp_oauth.SCOPES),
                "bearer_methods_supported": ["header"],
                "resource_name": "Lightwake MCP",
            }
        )

    async def server_metadata(request: Request) -> Response:
        base = config.public_url
        return JSONResponse(
            {
                "issuer": config.issuer,
                "authorization_endpoint": f"{base}/oauth/authorize",
                "token_endpoint": f"{base}/oauth/token",
                "registration_endpoint": f"{base}/oauth/register",
                "revocation_endpoint": f"{base}/oauth/revoke",
                "scopes_supported": list(mcp_oauth.ALL_SCOPES),
                "response_types_supported": ["code"],
                "grant_types_supported": ["authorization_code", "refresh_token"],
                "code_challenge_methods_supported": ["S256"],
                "token_endpoint_auth_methods_supported": ["none"],
                "revocation_endpoint_auth_methods_supported": ["none"],
                "authorization_response_iss_parameter_supported": True,
            }
        )

    # ── Registration (RFC 7591) ─────────────────────────────────────────────

    async def register(request: Request) -> Response:
        raw = await request.body()
        try:
            if len(raw) > 8192:
                raise ValueError
            meta = json.loads(raw)
            if not isinstance(meta, dict):
                raise ValueError
        except ValueError:
            return _error("invalid_client_metadata", "send a small JSON object")
        # RFC 7591 section 3.2.1: the server may register something other than what was asked,
        # and says what it registered. Every client here is public (PKCE, no secret) with the
        # two grants below, whatever the metadata requested.
        name = meta.get("client_name")
        try:
            async with unit() as db:
                client = await mcp_oauth.register_client(
                    db,
                    name if isinstance(name, str) else None,
                    meta.get("redirect_uris"),
                    config.native_schemes,
                )
        except OAuthError as exc:
            return _error(exc.error, exc.description, exc.status)
        return _json(
            {
                "client_id": str(client.id),
                "client_name": client.client_name,
                "redirect_uris": client.redirect_uris,
                "grant_types": ["authorization_code", "refresh_token"],
                "response_types": ["code"],
                "token_endpoint_auth_method": "none",
                "client_id_issued_at": int(client.created_at.timestamp()),
            },
            201,
        )

    # ── Authorization ───────────────────────────────────────────────────────

    async def session_user(
        db: AsyncSession, request: Request
    ) -> tuple[AuthUser, str, uuid.UUID | None] | None:
        raw = next((request.cookies[c] for c in SESSION_COOKIES if c in request.cookies), None)
        token = raw.split(".", 1)[0] if raw else ""
        if not token:
            return None
        row = (
            await db.execute(
                select(AuthSession, AuthUser)
                .join(AuthUser, AuthUser.id == AuthSession.userId)
                .where(AuthSession.token == token)
            )
        ).one_or_none()
        if row is None or row[0].expiresAt <= datetime.now(UTC):
            return None
        return row[1], token, row[0].active_workspace_id

    def redirect_back(uri: str, params: dict[str, str]) -> Response:
        sep = "&" if urlsplit(uri).query else "?"
        params = {**params, "iss": config.issuer}
        headers = {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
        return RedirectResponse(f"{uri}{sep}{urlencode(params)}", status_code=302, headers=headers)

    async def authorize(request: Request) -> Response:
        post = request.method == "POST"
        params = await _form(request) if post else dict(request.query_params)
        base_locale = pick_locale(_locale_cookie(request), request.headers.get("accept-language"))
        theme = _theme_cookie(request)
        async with unit() as db:
            client = await mcp_oauth.get_client(db, params.get("client_id", ""))
            if client is None:
                return error_page(base_locale, "invalid_client", theme=theme)
            redirect_uri = params.get("redirect_uri", "")
            # Until the redirect URI is proven to be the registered one, errors are shown here
            # and never sent to it.
            if not mcp_oauth.redirect_uri_allowed(client, redirect_uri):
                return error_page(base_locale, "invalid_redirect", theme=theme)
            state = params.get("state")

            def fail(error: str, description: str = "") -> Response:
                out = {"error": error}
                if description:
                    out["error_description"] = description
                if state:
                    out["state"] = state
                return redirect_back(redirect_uri, out)

            if params.get("response_type") != "code":
                return fail("unsupported_response_type")
            challenge = params.get("code_challenge", "")
            if params.get("code_challenge_method") != "S256" or not mcp_oauth.valid_challenge(
                challenge
            ):
                return fail("invalid_request", "PKCE with code_challenge_method=S256 is required")
            try:
                requested = mcp_oauth.parse_scope(params.get("scope"))
            except OAuthError as exc:
                return fail(exc.error, exc.description)

            if (
                requested
                and mcp_oauth.MOBILE in requested
                and not mcp_oauth.mobile_redirect_ok(redirect_uri)
            ):
                return fail("invalid_scope", f"{mcp_oauth.MOBILE} is only for the Lightwake app")

            query = urlencode({k: params[k] for k in _AUTHZ_FIELDS if k in params})
            found = await session_user(db, request)
            if found is None:
                back = urlencode({"next": f"/oauth/authorize?{query}"})
                return RedirectResponse(
                    f"{config.public_url}{config.signin_path}?{back}",
                    status_code=302,
                    headers={"Cache-Control": "no-store"},
                )
            user, session_token, active_workspace = found
            try:
                actor = await mcp_oauth.member_for_user(db, user.id, active_workspace)
            except ForbiddenError:
                return error_page(base_locale, "not_member", 403, theme=theme)
            prefs = (
                await db.execute(
                    select(Member.language, Member.theme).where(
                        Member.workspace_id == actor.workspace_id, Member.user_id == user.id
                    )
                )
            ).one_or_none()
            language, saved_theme = prefs if prefs is not None else (None, None)
            locale = pick_locale(language, _locale_cookie(request), base_locale)
            if theme is None and saved_theme in ("light", "dark"):  # as the web app does
                theme = saved_theme
            scopes = mcp_oauth.cap_scopes(requested, actor.role)
            if not scopes:
                return fail("access_denied", "your role does not allow the requested scope")

            fields = {k: params.get(k, "") for k in _AUTHZ_FIELDS}
            workspace = str(actor.workspace_id)
            workspace_name = (
                await db.execute(select(Workspace.name).where(Workspace.id == actor.workspace_id))
            ).scalar_one_or_none() or ""
            # The web app's sign-in, told to offer another account even over a live session; it
            # sends the person back here, to a fresh consent screen. A link: it changes nothing.
            switch = urlencode({"next": f"/oauth/authorize?{query}", "cambiar": "1"})

            def show() -> Response:
                return consent_page(
                    locale,
                    action="/oauth/authorize",
                    client_name=client.client_name,
                    redirect=Redirect(
                        redirect_uri, redirect_kind(redirect_uri, config.known_redirect_origins)
                    ),
                    email=user.email,
                    workspace_name=workspace_name,
                    role=str(actor.role),
                    switch_url=f"{config.public_url}{config.signin_path}?{switch}",
                    scopes=scopes,
                    fields={**{k: v for k, v in fields.items() if v}, "workspace_id": workspace},
                    csrf=csrf_for(session_token, fields, workspace),
                    theme=theme,
                )

            if not post:
                return show()
            shown = params.get("workspace_id", "")  # what the person was looking at
            if not hmac.compare_digest(
                csrf_for(session_token, fields, shown), params.get("csrf", "")
            ):
                return error_page(locale, "csrf", theme=theme)
            if shown != workspace:  # the session moved to another workspace since the screen
                return show()  # was drawn: nothing is granted, the screen is drawn again
            if params.get("decision") != "allow":
                return fail("access_denied", "the user denied the request")
            code = await mcp_oauth.issue_code(
                db,
                client=client,
                actor=actor,
                scopes=scopes,
                redirect_uri=redirect_uri,
                code_challenge=challenge,
            )
            return redirect_back(
                redirect_uri, {"code": code, **({"state": state} if state else {})}
            )

    # ── Token ───────────────────────────────────────────────────────────────

    async def token(request: Request) -> Response:
        form = await _form(request)
        grant_type = form.get("grant_type")
        try:
            async with unit() as db:
                if grant_type == "authorization_code":
                    issued = await mcp_oauth.exchange_code(
                        db,
                        client_id=form.get("client_id", ""),
                        code=form.get("code", ""),
                        redirect_uri=form.get("redirect_uri", ""),
                        code_verifier=form.get("code_verifier", ""),
                    )
                elif grant_type == "refresh_token":
                    issued = await mcp_oauth.refresh_grant(
                        db,
                        client_id=form.get("client_id", ""),
                        refresh_token=form.get("refresh_token", ""),
                        scope=form.get("scope"),
                    )
                else:
                    return _error("unsupported_grant_type")
        except OAuthError as exc:
            if exc.error == "invalid_grant":
                resolver.evict_all()  # a replay may have just revoked a grant
            return _error(exc.error, exc.description, exc.status)
        access = sign_access_token(
            config,
            user_id=issued.actor.user_id,
            scopes=issued.scopes,
            grant_id=issued.grant_id,
            client_id=form["client_id"],
            profile=issued.profile,
        )
        return _json(
            {
                "access_token": access,
                "token_type": "Bearer",
                "expires_in": config.access_ttl,
                "refresh_token": issued.refresh_token,
                "scope": " ".join(issued.scopes),
            }
        )

    # ── Revocation (RFC 7009) ───────────────────────────────────────────────

    async def revoke(request: Request) -> Response:
        form = await _form(request)
        value = form.get("token", "")
        async with unit() as db:
            grant = await mcp_oauth.grant_for_refresh_token(db, value) if value else None
            if grant is None and value.count(".") == 2:
                try:
                    claims = verify_access_token(
                        config, value, check_expiry=False, any_audience=True
                    )
                except InvalidTokenError:
                    claims = None
                if claims is not None:
                    grant = await db.get(McpOAuthGrant, claims.grant_id)
            wanted = form.get("client_id")
            if grant is not None and (wanted is None or wanted == str(grant.client_id)):
                await mcp_oauth.revoke_grant(db, grant.id)
                resolver.evict(grant.id)
        return _json({})  # always 200: the caller learns nothing about which tokens exist

    async def asset(request: Request) -> Response:
        name = request.path_params["name"]
        kind = _ASSETS.get(name)
        if kind is None:
            return Response(status_code=404, headers=_NO_STORE)
        body = resources.files("lightwake_mcp.oauth").joinpath("static", name).read_bytes()
        return Response(
            body,
            media_type=kind,
            headers={
                "Cache-Control": "public, max-age=604800",
                "X-Content-Type-Options": "nosniff",
                "Cross-Origin-Resource-Policy": "same-origin",
            },
        )

    return [
        Route(f"{ASSET_PREFIX}{{name}}", asset, methods=["GET"]),
        Route("/.well-known/oauth-protected-resource", protected_resource, methods=["GET"]),
        Route("/.well-known/oauth-protected-resource/mcp", protected_resource, methods=["GET"]),
        Route("/.well-known/oauth-authorization-server", server_metadata, methods=["GET"]),
        Route("/oauth/register", limited("register", register), methods=["POST"]),
        Route("/oauth/authorize", limited("authorize", authorize), methods=["GET", "POST"]),
        Route("/oauth/token", limited("token", token), methods=["POST"]),
        Route("/oauth/revoke", limited("revoke", revoke), methods=["POST"]),
    ]
