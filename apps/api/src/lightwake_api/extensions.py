# SPDX-License-Identifier: AGPL-3.0-or-later
"""How a plugin (`ee/`, Cloud) adds HTTP routes to the API (ADR-046, docs/extension-points.md).

The base never imports a plugin: a plugin appends `build(ctx) -> APIRouter` callables to
`Extensions.api_routers` and the app calls each one with an `ApiContext` when it starts. The context
hands over the API's own dependencies (who is acting, a session bound to their workspace, the
engines), so plugin code does not import `lightwake_api`.
"""

from collections.abc import Callable
from dataclasses import dataclass

from fastapi import FastAPI, Request
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
import structlog

from lightwake_api.deps import current_actor, scoped_session
from lightwake_domain.extensions import get_extensions

_log = structlog.get_logger(__name__)


@dataclass(frozen=True)
class ApiContext:
    #: FastAPI dependency: the signed-in `Actor` (web session, personal token)
    current_actor: Callable[..., object]
    #: FastAPI dependency: an app-role session bound to the actor's workspace (RLS)
    db: Callable[..., object]
    #: the owner-role session factory (sign-in style lookups that happen before a workspace is known)
    owner_factory: Callable[[Request], async_sessionmaker[AsyncSession]]
    #: the app-role session factory (bind a workspace yourself with `lightwake_domain.db`)
    app_factory: Callable[[Request], async_sessionmaker[AsyncSession]]
    #: the public origin the web is served from, to build absolute links
    public_origin: Callable[[Request], str]


def _context() -> ApiContext:
    return ApiContext(
        current_actor=current_actor,
        db=scoped_session,
        owner_factory=lambda request: request.app.state.owner_factory,
        app_factory=lambda request: request.app.state.app_factory,
        public_origin=lambda request: request.app.state.settings.web_origin,
    )


def mount_extension_routers(app: FastAPI) -> None:
    """Includes the routers the registered plugins contribute. Idempotent per builder, so a lifespan
    that runs again (tests, reload) never mounts one twice."""
    mounted: set[Callable[..., object]] = app.__dict__.setdefault("_extension_builders", set())
    ctx = _context()
    for build in get_extensions().api_routers:
        if build in mounted:
            continue
        app.include_router(build(ctx))
        mounted.add(build)
        _log.info("extension_router_mounted", builder=getattr(build, "__qualname__", repr(build)))
