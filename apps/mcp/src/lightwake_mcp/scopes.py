# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tool scopes: every tool declares the scope it needs, and one middleware enforces it.

Declare it on the tool, by what its BODY does (not by its name):

    @mcp.tool(tags=READ_ONLY)      # only reads
    @mcp.tool(tags=WRITES)         # creates, changes or deletes rows, enqueues work
    @mcp.tool(tags=ADMIN_ONLY)     # members, keys, anything the owner role alone may do

A tool without a scope tag needs `lightwake:admin`: it fails closed, and
`test_every_tool_declares_one_scope` fails until the tag is added. `lightwake:write` implies
`lightwake:read`, and `lightwake:admin` implies both. Tokens from the API key or from a web session
carry the scopes of their role, so this applies to every kind of caller.
"""

from dataclasses import replace
from typing import Any

from fastmcp.server.dependencies import get_http_request
from fastmcp.server.middleware import Middleware, MiddlewareContext

from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError
from lightwake_domain.services.mcp_oauth import ADMIN, READ, SCOPES, WRITE, has_scope

READ_ONLY = {READ}
WRITES = {WRITE}
ADMIN_ONLY = {ADMIN}


def required_scope(tags: set[str]) -> str:
    """The highest scope tagged on the tool; `lightwake:admin` when it has none."""
    tagged = [s for s in SCOPES if s in tags]
    return tagged[-1] if tagged else ADMIN


def capped_actor(actor: Actor, scopes: list[str]) -> Actor:
    """The actor the SERVICES see: a token without `lightwake:write` acts as a viewer, so even a
    read tool that turns out to write (get-or-create) cannot, whatever its tag says."""
    if has_scope(scopes, ADMIN) or not actor.can(Role.VIEWER):
        return actor
    if has_scope(scopes, WRITE):
        return replace(actor, role=Role.EDITOR) if actor.role == Role.OWNER else actor
    return replace(actor, role=Role.VIEWER)


def request_scopes() -> list[str]:
    """Scopes of the authenticated request; none when there is no authenticated request."""
    try:
        scopes = get_http_request().state.scopes
    except Exception:
        return []
    return list(scopes) if isinstance(scopes, list | tuple) else []


class ScopeGuard(Middleware):
    """Hides the tools the caller cannot use and refuses calls to them."""

    async def on_list_tools(self, context: MiddlewareContext, call_next: Any) -> Any:
        tools = await call_next(context)
        granted = request_scopes()
        return [t for t in tools if has_scope(granted, required_scope(set(t.tags)))]

    async def on_call_tool(self, context: MiddlewareContext, call_next: Any) -> Any:
        name = context.message.name
        fastmcp_ctx = context.fastmcp_context
        tool = None if fastmcp_ctx is None else await fastmcp_ctx.fastmcp.get_tool(name)
        needed = required_scope(set(tool.tags)) if tool is not None else ADMIN
        if not has_scope(request_scopes(), needed):
            raise ForbiddenError(f"this connection lacks the {needed} scope needed by {name}")
        return await call_next(context)
