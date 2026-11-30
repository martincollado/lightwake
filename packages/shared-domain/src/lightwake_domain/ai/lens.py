# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person's thumbs on an assistant answer, sent to Lens as feedback on the answer's trace.

Lens is served by the LiteLLM backend (admin) service, not by the model gateway: its route is
`PUT {backend}/lens/feedback` with the virtual key, which must be allowed that route
(`allowed_routes` of the key, `deploy/litellm/README.md`). Body, measured against Lens 0.5.0:
`{"trace_id", "score" (0..10), "comment"?, "user"?}`; `user` is stored as the feedback's `Author`
(here the person id, never an email). An unknown trace is a 404 until the trace's spans have been
exported (they are batched for ~2 s), so a 404 is retried.

Nothing here may disturb the request that asked for it: the caller runs it in the background and
only stores the outcome.
"""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import Final

import structlog

from lightwake_domain.ai.transport import HttpRequest, ProviderError, Transport

log = structlog.get_logger(__name__)

#: seconds to wait before each attempt: the first soon, then while the trace is still being exported
BACKOFF_S: Final[tuple[float, ...]] = (0.5, 3.0, 8.0)
SCORE_MAX: Final = 10


@dataclass(frozen=True)
class LensFeedback:
    """`url` is the LiteLLM backend's base (for example `http://litellm:4001`)."""

    url: str
    api_key: str = field(repr=False)

    def endpoint(self) -> str:
        return f"{self.url.rstrip('/')}/lens/feedback"


def lens_score(thumb: int) -> int:
    """1 (up) is 10 and 0 (down) is 0, on Lens's 0..10 scale."""
    return SCORE_MAX if thumb == 1 else 0


async def send_feedback(
    transport: Transport,
    config: LensFeedback,
    *,
    trace_id: str,
    thumb: int,
    comment: str | None,
    person_id: str,
    backoff: tuple[float, ...] | None = None,
) -> bool:
    """True when Lens took it. Never raises: a failure is a log line (class and status, no text)."""
    body: dict[str, object] = {"trace_id": trace_id, "score": lens_score(thumb), "user": person_id}
    if comment:
        body["comment"] = comment
    request = HttpRequest(
        method="PUT",
        url=config.endpoint(),
        headers={"Authorization": f"Bearer {config.api_key}", "content-type": "application/json"},
        json_body=body,
        timeout_s=10.0,
    )
    status: int | str = "none"
    for wait in BACKOFF_S if backoff is None else backoff:
        await asyncio.sleep(wait)
        try:
            response = await transport(request)
        except ProviderError as exc:
            status = type(exc).__name__
            continue
        except Exception as exc:  # never in the way of anything
            status = type(exc).__name__
            continue
        if response.ok:
            return True
        status = response.status
        if response.status not in (404, 429) and response.status < 500:
            break  # 400/401/403: waiting will not change it
    log.warning("lens_feedback_failed", status=status, trace_id=trace_id)
    return False
