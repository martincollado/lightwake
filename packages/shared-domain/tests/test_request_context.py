# SPDX-License-Identifier: AGPL-3.0-or-later
"""The request-context middleware (API and MCP share it): ids, address, user agent, structlog."""

import httpx
from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
import structlog

from lightwake_domain import audit_events as ae
from lightwake_domain.request_context import (
    RequestContextMiddleware,
    trace_id_from,
    valid_request_id,
)

seen: dict = {}


async def probe(request):
    info = ae.current_request()
    seen.update(
        request_id=info.request_id,
        trace=info.trace_id,
        ip=info.ip,
        ua=info.user_agent,
        log=structlog.contextvars.get_contextvars().get("request_id"),
    )
    return JSONResponse({})


def _client(proxies: str | None = None) -> httpx.AsyncClient:
    app = Starlette(routes=[Route("/p", probe)])
    app.add_middleware(RequestContextMiddleware, trusted_proxies=proxies)
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t")


async def test_context_is_set_bound_to_logs_echoed_and_cleaned_up():
    async with _client() as c:
        r = await c.get(
            "/p",
            headers={
                "X-Request-ID": "abc-12345678",
                "traceparent": "00-0af7651916cd43dd8448eb211c80319c-b7ad6b7169203331-01",
                "X-Forwarded-For": "203.0.113.5, 10.0.0.9",
                "User-Agent": "ua/1",
            },
        )
    assert r.headers["x-request-id"] == "abc-12345678"
    assert seen == {
        "request_id": "abc-12345678",
        "trace": "0af7651916cd43dd8448eb211c80319c",
        "ip": "203.0.113.5",
        "ua": "ua/1",
        "log": "abc-12345678",
    }
    assert ae.current_request() is None
    assert "request_id" not in structlog.contextvars.get_contextvars()


async def test_a_forged_forwarded_for_cannot_pick_the_address():
    async with _client("10.0.0.0/8, 127.0.0.0/8") as c:
        await c.get("/p", headers={"X-Forwarded-For": "6.6.6.6, 203.0.113.5"})
    assert seen["ip"] == "203.0.113.5"  # the client, not the forged leftmost hop


def test_ids_are_validated():
    assert valid_request_id("ok-id-12345") == "ok-id-12345"
    assert valid_request_id("short") is None and valid_request_id("x" * 65) is None
    assert valid_request_id("has space 123") is None and valid_request_id(None) is None
    assert trace_id_from("garbage") is None
    assert trace_id_from("00-" + "0" * 32 + "-b7ad6b7169203331-01") is None
