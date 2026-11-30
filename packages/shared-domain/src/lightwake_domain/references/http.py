# SPDX-License-Identifier: AGPL-3.0-or-later
"""GET helpers over the injected Transport: JSON with honest errors, and allow-listed downloads."""

from typing import Any
from urllib.parse import urlencode, urlsplit

from lightwake_domain.ai.transport import HttpRequest, HttpResponse, ProviderError, Transport
from lightwake_domain.errors import ValidationError
from lightwake_domain.references.models import ProviderBlockedError, RateLimitedError

USER_AGENT = "lightwake/0.1 (self-hosted reference search)"
MAX_REDIRECTS = 3
MAX_DOWNLOAD = 25 * 1024 * 1024


def url(base: str, params: dict[str, Any]) -> str:
    clean = {k: v for k, v in params.items() if v not in (None, "")}
    return f"{base}?{urlencode(clean)}" if clean else base


# Text a bot-challenge page carries (Cloudflare's «Just a moment...» and «Attention Required»).
_CHALLENGE_MARKERS = (
    b"just a moment",
    b"challenge-platform",
    b"cf-chl",
    b"_cf_chl_opt",
    b"attention required! | cloudflare",
    b"enable javascript and cookies to continue",
)


def _header(r: HttpResponse, name: str) -> str:
    return next((v for k, v in r.headers.items() if k.lower() == name), "").strip().lower()


def is_blocked(r: HttpResponse) -> bool:
    """True when a 403 or 503 is an anti-bot challenge instead of the provider's own answer.

    Rule: `cf-mitigated: challenge`, or an HTML body (not JSON) that carries a challenge marker, or
    an HTML body from a `server: cloudflare` answer. A JSON 403 (a bad key) never matches.
    """
    if r.status not in (403, 503):
        return False
    if _header(r, "cf-mitigated") == "challenge":
        return True
    head = r.body[:65536].lstrip().lower()
    is_html = "html" in _header(r, "content-type") or head.startswith((b"<!doctype html", b"<html"))
    if not is_html:
        return False
    return _header(r, "server") == "cloudflare" or any(m in head for m in _CHALLENGE_MARKERS)


def _raise_for(provider: str, r: HttpResponse) -> None:
    if is_blocked(r):
        raise ProviderBlockedError(
            "provider blocks requests from this server", provider=provider, status=r.status
        )
    if r.status == 429:
        raise RateLimitedError("provider rate limit reached", provider=provider, status=429)
    if r.status in (401, 403):
        raise ProviderError(
            "provider rejected the request (key?)", provider=provider, status=r.status
        )
    if not r.ok:
        raise ProviderError("provider error", provider=provider, status=r.status)


async def get_json(
    transport: Transport,
    provider: str,
    request_url: str,
    headers: dict[str, str] | None = None,
    user_agent: str = USER_AGENT,
) -> Any:
    r = await transport(
        HttpRequest("GET", request_url, {"User-Agent": user_agent, **(headers or {})}, timeout_s=20)
    )
    _raise_for(provider, r)
    return r.json()


def sniff_mime(data: bytes) -> str | None:
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if data.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return "image/webp"
    return None


async def download(
    transport: Transport,
    provider: str,
    start_url: str,
    allowed_hosts: frozenset[str],
    user_agent: str = USER_AGENT,
) -> tuple[bytes, str]:
    """Bytes and sniffed mime. https only, listed hosts only, redirects re-checked each hop."""
    current = start_url
    for _ in range(MAX_REDIRECTS + 1):
        parts = urlsplit(current)
        if parts.scheme != "https" or (parts.hostname or "") not in allowed_hosts:
            raise ValidationError("image host not allowed", provider=provider, host=parts.hostname)
        r = await transport(HttpRequest("GET", current, {"User-Agent": user_agent}, timeout_s=60))
        if r.status in (301, 302, 303, 307, 308):
            location = next((v for k, v in r.headers.items() if k.lower() == "location"), None)
            if not location:
                raise ProviderError("redirect without location", provider=provider)
            current = location
            continue
        _raise_for(provider, r)
        if len(r.body) > MAX_DOWNLOAD:
            raise ValidationError("image too large", provider=provider)
        mime = sniff_mime(r.body)
        if mime is None:
            raise ValidationError(
                "provider did not return a PNG, JPEG or WebP image", provider=provider
            )
        return r.body, mime
    raise ProviderError("too many redirects", provider=provider)
