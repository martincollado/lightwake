# SPDX-License-Identifier: AGPL-3.0-or-later
"""An anti-bot wall is «blocked», not a key problem. Pure HTTP-layer tests (fake transport)."""

import pytest

from lightwake_domain.ai.transport import HttpRequest, HttpResponse, ProviderError
from lightwake_domain.references import http
from lightwake_domain.references.models import ProviderBlockedError, RateLimitedError

CF_PAGE = (
    b'<!DOCTYPE html><html lang="en-US"><head><title>Just a moment...</title></head>'
    b'<body><script src="/cdn-cgi/challenge-platform/h/b/orchestrate/chl_page/v1"></script>'
    b"</body></html>"
)
CF_HEADERS = {
    "server": "cloudflare",
    "cf-ray": "8abc-FRA",
    "content-type": "text/html; charset=UTF-8",
}


def fake(response: HttpResponse):
    async def transport(request: HttpRequest) -> HttpResponse:
        return response

    return transport


async def get(response: HttpResponse):
    return await http.get_json(
        fake(response), "wikimedia", "https://commons.wikimedia.org/w/api.php"
    )


async def test_cloudflare_challenge_403_is_blocked():
    with pytest.raises(ProviderBlockedError) as exc:
        await get(HttpResponse(403, CF_PAGE, CF_HEADERS))
    assert exc.value.code == "provider_blocked"
    assert isinstance(exc.value, ProviderError)


async def test_cf_mitigated_header_alone_is_blocked():
    with pytest.raises(ProviderBlockedError):
        await get(HttpResponse(403, b"", {"CF-Mitigated": "challenge"}))


async def test_503_challenge_is_blocked():
    with pytest.raises(ProviderBlockedError):
        await get(HttpResponse(503, CF_PAGE, {"content-type": "text/html"}))


async def test_html_403_from_cloudflare_without_marker_is_blocked():
    body = b"<html><body>Access denied</body></html>"
    with pytest.raises(ProviderBlockedError):
        await get(HttpResponse(403, body, {"Server": "cloudflare", "content-type": "text/html"}))


async def test_json_403_key_error_stays_a_provider_error():
    r = HttpResponse.of_json({"error": "invalid api key"}, status=403)
    with pytest.raises(ProviderError) as exc:
        await get(r)
    assert not isinstance(exc.value, ProviderBlockedError)
    assert "key" in str(exc.value)


async def test_json_403_even_from_cloudflare_is_not_blocked():
    r = HttpResponse(
        403,
        b'{"detail": "Forbidden"}',
        {"server": "cloudflare", "content-type": "application/json"},
    )
    with pytest.raises(ProviderError) as exc:
        await get(r)
    assert not isinstance(exc.value, ProviderBlockedError)


async def test_plain_401_and_html_403_without_signs_are_not_blocked():
    with pytest.raises(ProviderError) as exc:
        await get(HttpResponse(401, b"<html>nope</html>", {"content-type": "text/html"}))
    assert not isinstance(exc.value, ProviderBlockedError)
    with pytest.raises(ProviderError) as exc:
        await get(HttpResponse(403, b"<html>Forbidden</html>", {"content-type": "text/html"}))
    assert not isinstance(exc.value, ProviderBlockedError)


async def test_429_is_still_rate_limited_and_200_passes():
    with pytest.raises(RateLimitedError):
        await get(HttpResponse.of_json({}, status=429))
    assert await get(HttpResponse.of_json({"ok": 1})) == {"ok": 1}


async def test_download_blocked_by_challenge():
    transport = fake(HttpResponse(403, CF_PAGE, CF_HEADERS))
    with pytest.raises(ProviderBlockedError):
        await http.download(
            transport, "wikimedia", "https://upload.example/x.jpg", frozenset({"upload.example"})
        )
