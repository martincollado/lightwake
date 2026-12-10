# SPDX-License-Identifier: AGPL-3.0-or-later
"""MCP tools grouped by area. Each module registers its tools on the one FastMCP instance.

Same rules as `server.py`: a tool opens a workspace scope as the app role (RLS), calls ONE domain
service and serialises the result. No business logic here. Every tool declares its scope by what
the service it calls demands (`lightwake_mcp.scopes`).
"""

from collections.abc import Callable
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any

from fastmcp import FastMCP
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.ai.endpoints import VertexConfig
from lightwake_domain.ai.transport import Transport, no_network
from lightwake_domain.auth import Actor
from lightwake_domain.references import http
from lightwake_domain.services.provider_keys import SecretsKey
from lightwake_domain.storage import Storage

Scoped = Callable[[], AbstractAsyncContextManager[tuple[AsyncSession, Actor]]]


@dataclass(frozen=True)
class Ctx:
    """What `build_server` hands to every tool module."""

    mcp: FastMCP
    scoped: Scoped
    dump: Callable[..., Any]
    dump_all: Callable[..., Any]
    storage: Storage | None = None
    network_enabled: bool = False
    vertex: VertexConfig | None = None
    auto_snapshots_keep: int = 20  # automatic snapshots kept per project (ADR-036)
    # The reference search (ADR-026): the HTTP seam, its switch, its User-Agent and the key that
    # decrypts the workspace's Pexels and Unsplash keys. Off or without a transport: `offline`.
    transport: Transport = no_network
    references_network_enabled: bool = False
    references_user_agent: str = http.USER_AGENT
    secrets_key: SecretsKey = ""
    gear_photo_network_enabled: bool = False  # the worker may fetch a pasted photo link


def register_all(ctx: Ctx) -> None:
    from lightwake_mcp.tools import (
        access,
        ai_budget,
        brief,
        chain,
        collab,
        corrections,
        deletes,
        delivery,
        exports_open,
        gear_setup,
        montage,
        ops,
        references,
        scouting,
        studio_edits,
        templates,
    )

    for module in (
        access,
        montage,
        delivery,
        exports_open,
        gear_setup,
        references,
        chain,
        collab,
        studio_edits,
        scouting,
        corrections,
        deletes,
        ai_budget,
        brief,
        templates,
        ops,
    ):
        module.register(ctx)
