# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which of the app tokens (ADR-044 capture, ADR-049 mobile) a bearer is, and where each may go.

No database and no import of `auth`: `auth` calls this to refuse a mobile token on every route it
guards, and `capture_auth` uses it to verify the tokens of the two app routers. The signing key and
the public URL are the MCP's own (`MCP_JWT_SECRET`, `MCP_PUBLIC_URL`).
"""

from typing import Literal

from starlette.requests import HTTPConnection

from lightwake_domain import oauth_tokens

Kind = Literal["capture", "mobile"]

#: The ONLY routes a mobile token reaches, as (method, route template). Everything else answers 403
#: (`auth.actor_for`), and `capture_auth` refuses a mobile token on a route that is not listed here
#: even if someone wires the app dependency into it. `tests/test_mobile.py` walks the router and
#: asserts this set is exactly what depends on the app dependencies.
MOBILE_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("GET", "/v1/mobile/workspaces"),
        ("GET", "/v1/mobile/projects"),
        ("GET", "/v1/mobile/projects/{ref}/shots"),
        ("GET", "/v1/mobile/projects/{ref}/sites"),
        ("GET", "/v1/mobile/projects/{ref}/parts"),
        ("GET", "/v1/mobile/projects/{ref}/notes"),
        ("POST", "/v1/mobile/projects/{ref}/notes"),
        ("PATCH", "/v1/mobile/projects/{ref}/notes/{node_id}"),
        ("POST", "/v1/mobile/projects/{ref}/notes/{node_id}/promote"),
        ("DELETE", "/v1/mobile/projects/{ref}/notes/{node_id}"),
        ("POST", "/v1/mobile/projects/{ref}/photos"),
        ("GET", "/v1/mobile/projects/{ref}/images/{asset_id}"),
        ("GET", "/v1/mobile/projects/{ref}/sketches"),
        ("GET", "/v1/mobile/projects/{ref}/sketches/{node_id}"),
        ("POST", "/v1/mobile/projects/{ref}/sketches"),
        ("PUT", "/v1/mobile/projects/{ref}/sketches/{node_id}"),
        # the app keeps using the captures contract (the mobile scope includes capture)
        ("GET", "/v1/captures/targets"),
        ("POST", "/v1/captures"),
        ("GET", "/v1/captures/me"),
        ("DELETE", "/v1/captures/{reference_id}"),
    }
)


def looks_like_jwt(token: str) -> bool:
    return token.count(".") == 2


def settings_key(conn: HTTPConnection) -> tuple[str, bytes] | None:
    settings = conn.app.state.settings
    secret = settings.mcp_jwt_secret.get_secret_value() if settings.mcp_jwt_secret else ""
    if not (settings.mcp_public_url and secret):
        return None
    return settings.mcp_public_url.rstrip("/"), secret.encode()


def verify(conn: HTTPConnection, token: str) -> tuple[Kind, oauth_tokens.Claims] | None:
    """The kind and claims of a well-formed, unexpired app token for this instance; None for
    anything else (a session, an MCP token, garbage, another instance's token)."""
    key = settings_key(conn)
    if key is None or not looks_like_jwt(token):
        return None
    public, secret = key
    for kind, audience in (
        ("capture", oauth_tokens.capture_audience(public)),
        ("mobile", oauth_tokens.mobile_audience(public)),
    ):
        try:
            claims = oauth_tokens.verify(secret, token, issuer=public, audience=audience)
        except oauth_tokens.InvalidTokenError:
            continue
        return kind, claims  # type: ignore[return-value]
    return None


def is_mobile_token(conn: HTTPConnection, token: str) -> bool:
    found = verify(conn, token)
    return found is not None and found[0] == "mobile"
