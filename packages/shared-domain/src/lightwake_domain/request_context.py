# SPDX-License-Identifier: AGPL-3.0-or-later
"""Request context for the audit trail and the logs, as a pure ASGI middleware (no
`BaseHTTPMiddleware`: the API has websockets and streams). One for the API and the MCP.

Per HTTP request it: accepts a valid incoming `X-Request-ID` (else makes one) and echoes it back;
reads the trace id from `traceparent` when it is valid; works out the client address with the same
trusted-proxy walk as the rate limiter; keeps the user agent; puts all of that in
`audit_events.RequestInfo` (a contextvar) and binds `request_id` into the structlog context. After
the response starts it writes the sampled `http.5xx`, `access.denied` and `ratelimit.rejected`
events, detached and best effort."""

import re
from typing import Any
import uuid

import structlog

from lightwake_domain import audit_events
from lightwake_domain.ratelimit import SHARED_KEY, client_ip, parse_networks

_REQUEST_ID = re.compile(r"[A-Za-z0-9._\-]{8,64}")
_TRACEPARENT = re.compile(r"00-([0-9a-f]{32})-[0-9a-f]{16}-[0-9a-f]{2}")
_BY_STATUS = {403: "access.denied", 429: "ratelimit.rejected"}


def valid_request_id(value: str | None) -> str | None:
    return value if value and _REQUEST_ID.fullmatch(value) else None


def trace_id_from(traceparent: str | None) -> str | None:
    found = _TRACEPARENT.fullmatch(traceparent or "")
    return found.group(1) if found and set(found.group(1)) != {"0"} else None


def route_template(scope: dict[str, Any]) -> str:
    route = scope.get("route")
    return str(getattr(route, "path", None) or getattr(route, "path_format", None) or "unmatched")


class RequestContextMiddleware:
    def __init__(self, app: Any, *, trusted_proxies: str | None = None) -> None:
        self.app = app
        self.trusted = parse_networks(trusted_proxies)

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        headers = {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}
        peer = (scope.get("client") or (None, None))[0]
        address = client_ip(headers.get("x-forwarded-for"), peer, self.trusted)
        info = audit_events.RequestInfo(
            request_id=valid_request_id(headers.get("x-request-id")) or uuid.uuid4().hex,
            trace_id=trace_id_from(headers.get("traceparent")),
            ip=None if address == SHARED_KEY else address,
            user_agent=headers.get("user-agent"),
        )
        token = audit_events.set_request(info)
        structlog.contextvars.bind_contextvars(request_id=info.request_id)
        status = 0

        async def wrapped_send(message: dict[str, Any]) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                message.setdefault("headers", [])
                message["headers"] = [
                    *message["headers"],
                    (b"x-request-id", str(info.request_id).encode()),
                ]
            await send(message)

        crashed: BaseException | None = None
        try:
            await self.app(scope, receive, wrapped_send)
        except Exception as exc:
            crashed = exc
            raise
        finally:
            try:
                await self._audit(scope, info, status, crashed)
            finally:
                structlog.contextvars.unbind_contextvars("request_id")
                audit_events.reset_request(token)

    async def _audit(
        self,
        scope: dict[str, Any],
        info: audit_events.RequestInfo,
        status: int,
        crashed: BaseException | None,
    ) -> None:
        route = route_template(scope)
        method = scope.get("method", "")
        if crashed is not None or status >= 500:
            kind = (
                type(crashed).__name__
                if crashed is not None
                else (info.event_detail.get("error") or "HTTPError")
            )
            await audit_events.record_sampled(
                "http.5xx",
                f"{kind}|{route}",
                category="error",
                outcome="failure",
                target_type="route",
                target_id=route,
                metadata={"method": method, "status": status or 500, "exception": kind},
            )
            return
        action = info.event or _BY_STATUS.get(status)
        if action is None:
            return
        actor = info.actor_id or info.ip or "-"
        await audit_events.record_sampled(
            action,
            f"{actor}|{route}",
            category="security",
            outcome="denied",
            target_type="route",
            target_id=route,
            metadata={"method": method, "status": status, **info.event_detail},
        )
