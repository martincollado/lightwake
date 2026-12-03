# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which workspace a call to the LiteLLM gateway is for, and what the gateway said it cost.

An instance has one gateway virtual key (`LITELLM_API_KEY`). An edition may give each workspace its
own key instead (Cloud does, so the gateway caps and measures every workspace apart): the
`UsageMetering` companion `gateway_key(workspace_id)`, read by
`services.entitlements.gateway_call`. The key travels in a context variable, not through every
factory: the call sites that know the workspace (a generation run, an assistant turn) enter
`use_gateway(call)`, and the two places that talk to the gateway (`VertexConfig.bind` for the native
routes, the OpenAI client of `agents.litellm_choice`) read it from there. Without a scope they keep
the instance key, which is what Community always uses.

The same object tallies the cost the gateway reports for every response
(`x-litellm-response-cost`, its own price list x tokens; 0 for a cache hit), so the caller can
settle with the gateway's figure instead of our price tables. A streamed response has no such
header (the cost is known only after the last byte): it is counted as unpriced, and the caller
falls back to its own estimate.
"""

from collections.abc import Generator, Mapping
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass, field
from decimal import Decimal, InvalidOperation
import uuid

COST_HEADER = "x-litellm-response-cost"
CALL_ID_HEADER = "x-litellm-call-id"
#: LiteLLM refuses a body field named `workspace_id` (it treats it as a client-side credential),
#: so our workspace id travels in metadata under this name.
WORKSPACE_FIELD = "lw_workspace"


def _header(headers: Mapping[str, str], name: str) -> str | None:
    for k, v in headers.items():
        if k.lower() == name:
            return v
    return None


def gateway_cost(headers: Mapping[str, str]) -> Decimal | None:
    """The cost the gateway reported for one response, or None when it reported none."""
    raw = _header(headers, COST_HEADER)
    if raw is None:
        return None
    try:
        cost = Decimal(raw.strip())
    except InvalidOperation:
        return None
    return cost if cost.is_finite() and cost >= 0 else None


def gateway_call_id(headers: Mapping[str, str]) -> str | None:
    """The gateway's id of the call (its spend log's request id), or None."""
    return _header(headers, CALL_ID_HEADER) or None


@dataclass
class GatewayCall:
    """One unit of work against the gateway on behalf of a workspace (a generation, a turn).
    Mutable on purpose: the responses of a turn add up while it runs, also from a child task."""

    workspace_id: uuid.UUID
    #: the workspace's own virtual key, or None for the instance key
    key: str | None = field(default=None, repr=False)
    #: the opaque user id (`end_user` in the gateway's spend logs); never an email
    user: str | None = None
    responses: int = 0
    priced: int = 0
    cost: Decimal = Decimal(0)
    call_ids: list[str] = field(default_factory=list)

    def record(self, headers: Mapping[str, str]) -> Decimal | None:
        """Counts one gateway response and adds its cost; returns the cost (None if unpriced)."""
        self.responses += 1
        if (call_id := gateway_call_id(headers)) is not None:
            self.call_ids.append(call_id)
        # a streamed body is still being written when the headers go out: whatever cost header it
        # carries is not the cost of what follows, so it never counts as priced
        streamed = (_header(headers, "content-type") or "").startswith("text/event-stream")
        cost = None if streamed else gateway_cost(headers)
        if cost is not None:
            self.priced += 1
            self.cost += cost
        return cost

    @property
    def fully_priced(self) -> bool:
        """Every response of the call carried a cost: the gateway's total is the real one."""
        return self.responses > 0 and self.priced == self.responses

    def total(self) -> Decimal | None:
        """The gateway's total when every response was priced, else None (use the estimate)."""
        return self.cost if self.fully_priced else None

    def metadata(self) -> dict[str, str]:
        """What identifies the call in the gateway's spend logs (never `workspace_id`)."""
        return {WORKSPACE_FIELD: str(self.workspace_id)}


_current: ContextVar[GatewayCall | None] = ContextVar("lightwake_gateway_call", default=None)


def current_call() -> GatewayCall | None:
    return _current.get()


@contextmanager
def use_gateway(call: GatewayCall | None) -> Generator[GatewayCall | None]:
    """Routes every gateway call made inside the block (and in tasks it starts) through `call`."""
    token = _current.set(call)
    try:
        yield call
    finally:
        _current.reset(token)
