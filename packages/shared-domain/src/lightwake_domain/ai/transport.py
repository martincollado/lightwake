# SPDX-License-Identifier: AGPL-3.0-or-later
"""The HTTP seam of every provider adapter.

The domain has no HTTP client dependency (httpx lives in the worker and the local runner). An
adapter only builds an `HttpRequest` and hands it to an injected `Transport`; the caller wires a
real one (httpx) and tests wire a fake. Nothing in this package opens a socket by itself.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
import json
from typing import Any

from lightwake_domain.errors import DomainError


class ProviderError(DomainError):
    """The provider answered with an error or something unreadable. Never carries the key."""

    code = "provider_error"


class GuardrailBlockedError(ProviderError):
    """The gateway's guardrail refused the request (ADR-040): no model ran, so normally nothing was spent."""

    code = "guardrail_blocked"


class GuardrailFailedError(ProviderError):
    """The guardrail itself failed (the gateway could not run it), which is not a refusal of the
    text: the request was not checked and not sent, and the person can try again."""

    code = "guardrail_error"


@dataclass(frozen=True)
class HttpRequest:
    method: str
    url: str
    headers: dict[str, str] = field(default_factory=dict)
    json_body: dict[str, Any] | None = None
    timeout_s: float = 60.0

    def redacted(self) -> dict[str, Any]:
        """For logs and tests: the request without credentials."""
        hidden = {"x-api-key", "x-goog-api-key", "xi-api-key", "authorization"}
        return {
            "method": self.method,
            "url": self.url,
            "headers": {k: ("***" if k.lower() in hidden else v) for k, v in self.headers.items()},
            "json_body": self.json_body,
        }


@dataclass(frozen=True)
class HttpResponse:
    status: int
    body: bytes = b""
    headers: dict[str, str] = field(default_factory=dict)

    def json(self) -> Any:
        try:
            return json.loads(self.body)
        except ValueError as exc:
            raise ProviderError("provider returned invalid JSON", status=self.status) from exc

    @property
    def ok(self) -> bool:
        return 200 <= self.status < 300

    @classmethod
    def of_json(cls, data: Any, status: int = 200) -> HttpResponse:
        return cls(status=status, body=json.dumps(data).encode(), headers={})


Transport = Callable[[HttpRequest], Awaitable[HttpResponse]]


async def no_network(request: HttpRequest) -> HttpResponse:
    """The default transport: refuses. Real transports are always injected explicitly."""
    raise ProviderError("no HTTP transport configured", url=request.url)
