# SPDX-License-Identifier: AGPL-3.0-or-later
"""The worker's HTTP seam for provider adapters: the domain `Transport` over httpx."""

import httpx

from lightwake_domain.ai.transport import HttpRequest, HttpResponse, ProviderError


class HttpxTransport:
    """Maps the domain's `HttpRequest` to httpx. Never logs or raises with headers (keys)."""

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        try:
            async with httpx.AsyncClient(timeout=request.timeout_s) as client:
                r = await client.request(
                    request.method, request.url, headers=request.headers, json=request.json_body
                )
        except httpx.HTTPError as exc:
            raise ProviderError("provider unreachable", error=type(exc).__name__) from exc
        return HttpResponse(status=r.status_code, body=r.content, headers=dict(r.headers))
