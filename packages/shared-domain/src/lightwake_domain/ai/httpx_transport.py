# SPDX-License-Identifier: AGPL-3.0-or-later
"""The real `Transport`: maps the domain's `HttpRequest` to httpx.

The domain does not depend on httpx; the services that reach the network (API, MCP) do, and import
this module. `httpx` is imported when a request is made, so importing the domain stays free of it.
"""

from lightwake_domain.ai.transport import HttpRequest, HttpResponse, ProviderError


class HttpxTransport:
    """Never logs or raises with headers (keys)."""

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        import httpx

        try:
            async with httpx.AsyncClient(timeout=request.timeout_s) as client:
                r = await client.request(
                    request.method,
                    request.url,
                    headers=request.headers,
                    json=request.json_body,
                )
        except httpx.HTTPError as exc:
            raise ProviderError("provider unreachable", error=type(exc).__name__) from exc
        return HttpResponse(status=r.status_code, body=r.content, headers=dict(r.headers))
