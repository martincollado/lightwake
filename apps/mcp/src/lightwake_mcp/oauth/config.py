# SPDX-License-Identifier: AGPL-3.0-or-later
"""OAuth configuration derived from the instance settings."""

from dataclasses import dataclass, field
import ipaddress
from urllib.parse import urlsplit

from lightwake_domain.ratelimit import parse_networks
from lightwake_mcp.settings import Settings

MIN_SECRET_BYTES = 32


def normalize_origin(value: str) -> str | None:
    """`scheme://host[:port]`, lower case, from an origin or URL; None if it has no host or
    carries credentials."""
    parts = urlsplit(value.strip())
    if not parts.scheme or not parts.hostname or parts.username or parts.password:
        return None
    try:
        port = parts.port
    except ValueError:
        return None
    return f"{parts.scheme.lower()}://{parts.hostname.lower()}" + (f":{port}" if port else "")


def known_origins(raw: str) -> frozenset[str]:
    found = {normalize_origin(x) for x in raw.split(",") if x.strip()}
    return frozenset(o for o in found if o)


@dataclass(frozen=True)
class OAuthConfig:
    public_url: str  # origin, no trailing slash
    secret: bytes
    access_ttl: int = 900
    signin_path: str = "/entrar"
    # Private-use URI schemes a native app may use as redirect (RFC 8252 section 7.1), e.g.
    # `lightwake`. Empty = only https and loopback (OAUTH_NATIVE_SCHEMES, ADR-044).
    native_schemes: tuple[str, ...] = ()
    # Proxies in front of the MCP (TRUSTED_PROXIES): the client address for rate limits is the
    # first X-Forwarded-For hop from the right that is not one of these.
    trusted_proxies: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...] = field(
        default_factory=lambda: parse_networks(None)
    )
    # Exact origins whose callbacks the consent screen shows as known, besides loopback and the
    # app's own address. Display only.
    known_redirect_origins: frozenset[str] = frozenset()

    @property
    def issuer(self) -> str:
        return self.public_url

    @property
    def resource(self) -> str:
        return f"{self.public_url}/mcp"

    @property
    def capture_resource(self) -> str:
        """Audience of the capture tokens: the API's `/v1/captures`, never the MCP (ADR-044)."""
        return f"{self.public_url}/captures"

    @property
    def mobile_resource(self) -> str:
        """Audience of the native app's tokens: `/v1/mobile` and the captures it keeps using
        (ADR-049). Neither the MCP nor the rest of the API accepts it."""
        return f"{self.public_url}/mobile"

    @property
    def resource_metadata_url(self) -> str:
        return f"{self.public_url}/.well-known/oauth-protected-resource/mcp"

    @classmethod
    def from_settings(cls, settings: Settings) -> OAuthConfig | None:
        """None (OAuth off) unless both the public URL and the signing secret are configured."""
        raw = settings.mcp_jwt_secret.get_secret_value() if settings.mcp_jwt_secret else ""
        if not settings.mcp_public_url or not raw:  # an empty env var counts as unset
            return None
        secret = raw.encode()
        if len(secret) < MIN_SECRET_BYTES:
            raise ValueError("MCP_JWT_SECRET must be at least 32 bytes (openssl rand -base64 32)")
        if not settings.mcp_public_url.startswith(("https://", "http://localhost", "http://127.")):
            raise ValueError("MCP_PUBLIC_URL must be https (http only on localhost)")
        return cls(
            public_url=settings.mcp_public_url.rstrip("/"),
            secret=secret,
            access_ttl=settings.mcp_access_token_ttl,
            signin_path=settings.web_signin_path,
            native_schemes=tuple(
                x.strip().lower() for x in settings.oauth_native_schemes.split(",") if x.strip()
            ),
            trusted_proxies=parse_networks(settings.trusted_proxies),
            known_redirect_origins=known_origins(settings.oauth_known_redirect_origins),
        )
