# SPDX-License-Identifier: AGPL-3.0-or-later
"""ASGI entrypoint: `granian lightwake_mcp.main:app` (stateless HTTP, never `mcp.run()`)."""

from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
import os
import sys

from starlette.applications import Starlette
from starlette.middleware import Middleware
from starlette.routing import Mount
from starlette.types import ASGIApp

from lightwake_domain import audit_events, logsetup
from lightwake_domain.ai.httpx_transport import HttpxTransport
from lightwake_domain.ai.transport import Transport
from lightwake_domain.db import make_engine, make_sessionmaker
from lightwake_domain.request_context import RequestContextMiddleware
from lightwake_domain.storage import storage_from_env
from lightwake_mcp.auth import Authenticator, AuthMiddleware
from lightwake_mcp.oauth.config import OAuthConfig
from lightwake_mcp.oauth.resolver import OAuthResolver
from lightwake_mcp.oauth.routes import build_routes
from lightwake_mcp.server import build_server
from lightwake_mcp.settings import Settings, get_settings


def create_app(settings: Settings | None = None, transport: Transport | None = None) -> ASGIApp:
    """`transport` is the HTTP seam of the reference search (tests inject a fake one)."""
    settings = settings or get_settings()
    logsetup.configure(json=False)  # credentials never reach a log line (lightwake_domain.logsafe)
    # The MCP app has no logging stack of its own: one start-up line on stderr (ADR-034).
    print(
        f"lightwake-mcp start version={os.environ.get('LIGHTWAKE_VERSION', 'dev')}",
        file=sys.stderr,
        flush=True,
    )
    owner_factory = make_sessionmaker(make_engine(settings.owner_database_url, pool_size=2))
    app_factory = make_sessionmaker(make_engine(settings.database_url))
    audit_events.configure(env=settings.audit_env, factory=app_factory)
    oauth = OAuthConfig.from_settings(settings)
    resolver = OAuthResolver(oauth, owner_factory) if oauth else None
    authenticator = Authenticator(
        owner_factory,
        settings.mcp_api_key,
        settings.workspace_name,
        settings.owner_email,
        oauth=resolver,
    )
    storage = storage_from_env(settings.storage_backend, settings.storage_local_path, settings.gcs)
    mcp = build_server(
        app_factory,
        storage,
        network_enabled=settings.ai_network_enabled,
        managed_providers=settings.managed_providers,
        research_model=settings.research_model,
        vertex=settings.vertex,
        auto_snapshots_keep=settings.auto_snapshots_keep,
        transport=transport or HttpxTransport(),
        references_network_enabled=settings.references_network_enabled,
        references_user_agent=settings.references_user_agent,
        secrets_key=settings.keyring,
        gear_photo_network_enabled=settings.gear_photo_network_enabled,
    )
    mcp_app = mcp.http_app(
        path="/mcp",
        stateless_http=True,
        json_response=True,
        middleware=[
            Middleware(RequestContextMiddleware, trusted_proxies=settings.trusted_proxies),
            Middleware(
                AuthMiddleware,
                authenticator=authenticator,
                resource_metadata_url=oauth.resource_metadata_url if oauth else None,
            ),
        ],
    )
    if oauth is None or resolver is None:
        return mcp_app  # API key and session tokens only

    # The authorization server answers unauthenticated requests, so it sits OUTSIDE the auth
    # middleware that wraps `/mcp`.
    @asynccontextmanager
    async def lifespan(_app: Starlette) -> AsyncGenerator[None]:
        async with mcp_app.router.lifespan_context(mcp_app):
            yield

    return Starlette(
        routes=[*build_routes(oauth, owner_factory, resolver), Mount("/", app=mcp_app)],
        lifespan=lifespan,
    )


app = create_app()


def main() -> None:
    from granian import Granian
    from granian.constants import Interfaces

    settings = get_settings()
    Granian(
        "lightwake_mcp.main:app",
        address=settings.mcp_host,
        port=settings.mcp_port,
        interface=Interfaces.ASGI,
    ).serve()


if __name__ == "__main__":
    main()
