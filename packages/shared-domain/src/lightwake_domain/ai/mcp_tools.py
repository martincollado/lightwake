# SPDX-License-Identifier: AGPL-3.0-or-later
"""MCP tools served by LiteLLM's MCP gateway, offered to the assistant (ADR-040 addendum).

LiteLLM publishes the MCP servers the owner registers at `{LITELLM_BASE_URL}/mcp/` (Streamable HTTP,
the virtual key as a Bearer token) and prefixes each tool with its server (`server-tool`). What
the assistant may use is an explicit allowlist per path (`LITELLM_MCP_TOOLS`, `{"director":
["server/tool"]}`); the default is empty and then NOTHING is connected, not even a handshake.

ADR-025 keeps its rules for these tools:

- **Read-only.** A tool that runs by itself must not write, and an MCP tool runs the moment the
  model calls it, so only tools that declare `readOnlyHint: true` are ever offered, even when the
  allowlist names them (`server/*` allows a server's read-only tools, never its writers). Anything
  that changes data has to be a proposal, which is a Lightwake tool, not an MCP one.
- **Untrusted.** A result is data from outside: it comes back fenced with the turn's key, like the
  results of the read tools.
- **Never in the way.** The catalogue is fetched with a short timeout (cached a minute); when the
  gateway is unreachable, refuses the key, or has no servers granted (it answers 403 then) the turn
  runs without MCP tools. Only the chat paths get them: a one-shot run never does.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import dataclass
import hashlib
import json
import time
from typing import Any, Final

import structlog

from lightwake_domain.ai.endpoints import LiteLLMGateway

log = structlog.get_logger(__name__)

CATALOG_TTL_S: Final = 60.0
CATALOG_TIMEOUT_S: Final = 5.0

ClientFactory = Callable[[], Any]  # () -> fastmcp.Client


@dataclass(frozen=True)
class McpTool:
    name: str
    read_only: bool


def _read_only(annotations: Any) -> bool:
    """`readOnlyHint` is True (the SDK's v2 name is `read_only_hint`); anything else is not."""
    hint = getattr(annotations, "read_only_hint", None)
    if hint is None:
        hint = getattr(annotations, "readOnlyHint", None)
    return hint is True


def mcp_url(gateway: LiteLLMGateway) -> str:
    return gateway.features.mcp_url or f"{gateway.base_url.rstrip('/')}/mcp/"


def http_client_factory(gateway: LiteLLMGateway) -> ClientFactory:
    """A fresh FastMCP client over Streamable HTTP with the gateway's virtual key."""

    def make() -> Any:
        from fastmcp import Client
        from fastmcp.client.transports import StreamableHttpTransport

        return Client(
            StreamableHttpTransport(
                mcp_url(gateway), headers={"Authorization": f"Bearer {gateway.api_key}"}
            ),
            timeout=CATALOG_TIMEOUT_S,
        )

    return make


_cache: dict[str, tuple[float, tuple[McpTool, ...]]] = {}
_told: set[str] = set()


def reset_for_tests() -> None:
    _cache.clear()
    _told.clear()


async def catalog(
    gateway: LiteLLMGateway, make_client: ClientFactory | None = None
) -> tuple[McpTool, ...]:
    """Every tool the gateway lists for the key (empty on any failure, told once per cause)."""
    key = hashlib.sha256(f"{mcp_url(gateway)}|{gateway.api_key}".encode()).hexdigest()
    hit = _cache.get(key)
    if hit and time.monotonic() - hit[0] < CATALOG_TTL_S:
        return hit[1]
    factory = make_client or http_client_factory(gateway)
    try:
        async with asyncio.timeout(CATALOG_TIMEOUT_S):
            async with factory() as client:
                listed = await client.list_tools()
        tools = tuple(McpTool(t.name, _read_only(t.annotations)) for t in listed)
    except Exception as exc:  # a dead or unconfigured MCP gateway never fails a turn
        reason = type(exc).__name__
        if reason not in _told:
            _told.add(reason)
            log.warning("mcp_catalog_unavailable", reason=reason)
        tools = ()
    _cache[key] = (time.monotonic(), tools)
    return tools


def permitted(entries: tuple[str, ...], tools: tuple[McpTool, ...]) -> frozenset[str]:
    """The tool names the allowlist lets through: named by `server/tool` (LiteLLM calls it
    `server-tool`), by the exact name, or `server/*`; and only if read-only."""
    exact: set[str] = set()
    prefixes: list[str] = []
    for entry in entries:
        server, sep, tool = entry.partition("/")
        if sep and tool == "*":
            prefixes.append(f"{server}-")
        elif sep:
            exact.update({f"{server}-{tool}", f"{server}_{tool}"})
        else:
            exact.add(entry)
    return frozenset(
        t.name
        for t in tools
        if t.read_only and (t.name in exact or any(t.name.startswith(p) for p in prefixes))
    )


def _as_text(result: Any) -> str:
    if isinstance(result, str):
        return result
    return json.dumps(result, ensure_ascii=False, default=str)


async def toolset(
    gateway: LiteLLMGateway,
    path: str,
    *,
    fence: Callable[[str, Any], str],
    last_read_step: int,
    make_client: ClientFactory | None = None,
) -> Any | None:
    """The Pydantic AI toolset for `path`, or None when nothing is allowed (no connection is made
    then) or the gateway offers none of it."""
    entries = gateway.features.mcp_for(path)
    if not entries:
        return None
    allowed = permitted(entries, await catalog(gateway, make_client))
    if not allowed:
        return None
    from pydantic_ai.mcp import MCPToolset

    async def process(ctx: Any, call_tool: Any, name: str, args: dict[str, Any]) -> Any:
        if ctx.run_step > last_read_step:  # the last round must end in words
            return '{"error": "not_available_now"}'
        return fence(f"mcp:{name}", _as_text(await call_tool(name, args, metadata=None)))

    base = MCPToolset((make_client or http_client_factory(gateway))(), process_tool_call=process)
    return base.filtered(lambda _ctx, tool_def: tool_def.name in allowed)
