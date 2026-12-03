# SPDX-License-Identifier: AGPL-3.0-or-later
"""Short-lived access tokens: HS256 JWTs signed with the instance key (PyJWT).

Signing and checking live in `lightwake_domain.oauth_tokens` (the API verifies the capture tokens
too). A grant whose only scope is `lightwake:capture` gets a token for the capture audience, and
one whose only scope is `lightwake:mobile` a token for the mobile audience: the MCP accepts
neither (ADR-044, ADR-049)."""

from datetime import datetime
import uuid

from lightwake_domain import oauth_tokens
from lightwake_domain.oauth_tokens import Claims, InvalidTokenError, Profile
from lightwake_domain.services.mcp_oauth import CAPTURE, MOBILE
from lightwake_mcp.oauth.config import OAuthConfig

__all__ = ["Claims", "InvalidTokenError", "sign_access_token", "verify_access_token"]


def sign_access_token(
    config: OAuthConfig,
    *,
    user_id: str,
    scopes: list[str],
    grant_id: uuid.UUID,
    client_id: str,
    profile: Profile | None = None,
    now: datetime | None = None,
) -> str:
    """`profile` (name, email, space) goes only into app tokens: the MCP's own tokens stay free of
    personal data."""
    if scopes == [MOBILE]:
        audience, app = config.mobile_resource, True
    elif scopes == [CAPTURE]:
        audience, app = config.capture_resource, True
    else:
        audience, app = config.resource, False
    return oauth_tokens.sign(
        config.secret,
        issuer=config.issuer,
        audience=audience,
        ttl=config.access_ttl,
        user_id=user_id,
        scopes=scopes,
        grant_id=grant_id,
        client_id=client_id,
        profile=profile if app else None,
        now=now,
    )


def verify_access_token(
    config: OAuthConfig, token: str, *, check_expiry: bool = True, any_audience: bool = False
) -> Claims:
    """The MCP accepts only tokens for its own resource. `any_audience` is for revocation, which
    must also find the grant behind a capture or a mobile token."""
    audience = (
        [config.resource, config.capture_resource, config.mobile_resource]
        if any_audience
        else config.resource
    )
    return oauth_tokens.verify(
        config.secret,
        token,
        issuer=config.issuer,
        audience=audience,
        check_expiry=check_expiry,
    )
