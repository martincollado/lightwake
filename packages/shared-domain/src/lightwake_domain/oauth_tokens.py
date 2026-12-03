# SPDX-License-Identifier: AGPL-3.0-or-later
"""Access tokens of the authorization server: short-lived HS256 JWTs (PyJWT).

The MCP signs them (`/oauth/token`) and verifies them; the API verifies the ones issued for the
capture endpoint (ADR-044) and for the native app (ADR-049). The audience tells them apart: a token
for the MCP resource is useless at the API and the other way round, so a leaked capture or app
token cannot drive the connector.
"""

from dataclasses import dataclass
from datetime import UTC, datetime
import uuid

import jwt


class InvalidTokenError(Exception):
    pass


@dataclass(frozen=True)
class Claims:
    sub: str
    scopes: list[str]
    grant_id: uuid.UUID
    client_id: str


def mcp_audience(public_url: str) -> str:
    return f"{public_url.rstrip('/')}/mcp"


def capture_audience(public_url: str) -> str:
    return f"{public_url.rstrip('/')}/captures"


def mobile_audience(public_url: str) -> str:
    """The native app's routes (`/v1/mobile` and the captures it keeps using, ADR-049)."""
    return f"{public_url.rstrip('/')}/mobile"


@dataclass(frozen=True)
class Profile:
    """Who the token is for, for the client's own screens (avatar, account card). Display data
    only: the server never trusts it, and `verify` ignores it. Capture and mobile tokens carry it (ADR-044, ADR-049)."""

    name: str | None
    email: str | None
    space_id: uuid.UUID
    space_name: str
    picture: str | None = None

    def claims(self) -> dict[str, object]:
        out: dict[str, object] = {"space": {"id": str(self.space_id), "name": self.space_name}}
        if self.name:
            out["name"] = self.name
        if self.email:
            out["email"] = self.email
        if picture := profile_picture(self.picture):
            out["picture"] = picture
        return out


MAX_PICTURE_CHARS = 512


def profile_picture(url: str | None) -> str | None:
    """The account photo (Better Auth's `user.image`, Google's for a Google sign-in) as the OIDC
    `picture` claim. Only a short https URL: a data URL or a long one would bloat every token."""
    url = (url or "").strip()
    if not url.startswith("https://") or len(url) > MAX_PICTURE_CHARS:
        return None
    return url


def sign(
    secret: bytes,
    *,
    issuer: str,
    audience: str,
    ttl: int,
    user_id: str,
    scopes: list[str],
    grant_id: uuid.UUID,
    client_id: str,
    profile: Profile | None = None,
    now: datetime | None = None,
) -> str:
    issued = int((now or datetime.now(UTC)).timestamp())
    return jwt.encode(
        {
            **(profile.claims() if profile else {}),
            "iss": issuer,
            "aud": audience,
            "sub": user_id,
            "iat": issued,
            "exp": issued + ttl,
            "jti": str(uuid.uuid4()),
            "scope": " ".join(scopes),
            "gid": str(grant_id),
            "cid": client_id,
        },
        secret,
        algorithm="HS256",
    )


def verify(
    secret: bytes,
    token: str,
    *,
    issuer: str,
    audience: str | list[str],
    check_expiry: bool = True,
) -> Claims:
    """Raises `InvalidTokenError` for anything but a well-formed, unexpired token we signed for
    one of `audience`."""
    try:
        data = jwt.decode(
            token,
            secret,
            algorithms=["HS256"],  # pinned: never trust the header's `alg`
            audience=audience,
            issuer=issuer,
            options={
                "require": ["exp", "iat", "iss", "aud", "sub", "gid", "cid"],
                "verify_exp": check_expiry,
            },
        )
        return Claims(
            sub=data["sub"],
            scopes=str(data.get("scope", "")).split(),
            grant_id=uuid.UUID(data["gid"]),
            client_id=str(data["cid"]),
        )
    except (jwt.PyJWTError, ValueError, TypeError) as exc:
        raise InvalidTokenError(str(exc)) from exc
