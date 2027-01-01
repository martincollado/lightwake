# SPDX-License-Identifier: AGPL-3.0-or-later
"""FastAPI application: thin layer over the domain services (ADR-003)."""

import asyncio
from collections.abc import AsyncGenerator
from contextlib import asynccontextmanager
import os

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from lightwake_api import capture_auth, http_tracing
from lightwake_api.auth import drop_cached_actors
from lightwake_api.extensions import mount_extension_routers
from lightwake_api.live.hub import Hub, HubConfig
from lightwake_api.routes import (
    access,
    admission,
    ai,
    assistant,
    audio,
    brief,
    canvas,
    capture_grants,
    captures,
    cine,
    collab,
    day_plan,
    dossier,
    drone_briefing,
    exports,
    exports_web,
    external,
    frame_style,
    gear,
    instagram_references,
    integrations,
    locations,
    media,
    mobile,
    montage,
    places,
    projects,
    reference_search,
    scouting,
    share,
    spend,
    studio,
    weather,
    workspace,
)
from lightwake_api.routes import (
    live as live_routes,
)
from lightwake_api.routes import narrators as narrator_routes
from lightwake_api.routes import settings as settings_routes
from lightwake_api.routes import space_keys as space_key_routes
from lightwake_api.routes import support as support_routes
from lightwake_api.routes.batch import router as batch_router
from lightwake_api.routes.chain import router as chain_router
from lightwake_api.settings import get_settings
from lightwake_domain import audit_events, logsetup, mail
from lightwake_domain.ai import tracing
from lightwake_domain.ai.transport import ProviderError
from lightwake_domain.db import make_engine, make_sessionmaker
from lightwake_domain.errors import (
    AccountDeletionBlockedError,
    BudgetError,
    ConflictError,
    DomainError,
    EntitlementDeniedError,
    ForbiddenError,
    GoneError,
    NotFoundError,
    QuotaExceededError,
    TooLargeError,
    ValidationError,
)
from lightwake_domain.request_context import RequestContextMiddleware
from lightwake_domain.services.concurrency import StaleError
from lightwake_domain.storage import storage_from_env

STATUS = {
    NotFoundError: 404,
    ForbiddenError: 403,
    ValidationError: 422,
    ConflictError: 409,
    TooLargeError: 413,
    GoneError: 410,
    BudgetError: 402,
    EntitlementDeniedError: 402,
    ProviderError: 502,
    QuotaExceededError: 429,
}


def _drop_cached_actors() -> None:
    """Access changed: forget the cached people of the web session and of the capture tokens."""
    drop_cached_actors()
    capture_auth.drop_cached()


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None]:
    settings = get_settings()
    logsetup.configure(json=False)  # credentials never reach a log line (lightwake_domain.logsafe)
    app_engine = make_engine(settings.database_url)
    owner_engine = make_engine(settings.owner_database_url, pool_size=2)
    app.state.settings = settings
    mount_extension_routers(app)  # routes contributed by ee/ or Cloud, if registered
    # assistant traces to Lens; a no-op unless LENS_TRACING_ENABLED with AI_BACKEND=litellm
    if (lens := settings.lens_config(VERSION)) is not None:
        tracing.configure(lens)
    # one mail configuration per instance: `/v1/me.email_enabled` and the invitation answer read it
    mail.configure(settings.smtp_url, settings.smtp_from, settings.web_origin)
    app.state.app_factory = make_sessionmaker(app_engine)
    audit_events.configure(
        env=settings.audit_env,
        retention_days=settings.audit_retention_days,
        factory=app.state.app_factory,
        fingerprint_key=settings.secrets_key.get_secret_value(),
    )
    app.state.owner_factory = make_sessionmaker(owner_engine)
    app.state.storage = storage_from_env(
        settings.storage_backend, settings.storage_local_path, settings.gcs
    )
    hub: Hub | None = None
    if settings.live_enabled:
        hub = Hub(
            HubConfig(
                heartbeat_s=settings.live_heartbeat_s,
                idle_timeout_s=settings.live_idle_timeout_s,
                max_message_bytes=settings.live_max_message_bytes,
                presence_fanout=settings.live_presence_fanout,
                agent_ttl_s=settings.live_agent_ttl_s,
            )
        )
        hub.on_access_event = _drop_cached_actors
        # LISTEN needs a plain asyncpg DSN; it connects (and reconnects) in the background
        hub.start(settings.database_url.replace("+asyncpg", ""))
    app.state.hub = hub
    yield
    # exports what is queued and stops the exporter thread (never raises, bounded wait)
    await asyncio.to_thread(tracing.shutdown)
    await asyncio.to_thread(http_tracing.shutdown)
    if hub is not None:
        await hub.stop()
    await app_engine.dispose()
    await owner_engine.dispose()


# Set by the image build (ARG APP_VERSION, ADR-034); "dev" outside a release image.
VERSION = os.environ.get("LIGHTWAKE_VERSION", "dev")

app = FastAPI(title="lightwake", version=VERSION, lifespan=lifespan)
# HTTP server spans to the operator's collector; a no-op unless OTEL_EXPORTER_OTLP_ENDPOINT is set
http_tracing.instrument(app, VERSION)
app.add_middleware(
    CORSMiddleware,
    allow_origins=[get_settings().web_origin],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
    expose_headers=["X-Request-ID"],
)
# outermost after CORS' own: request id, client address and the refusals/5xx of the audit trail
app.add_middleware(RequestContextMiddleware, trusted_proxies=get_settings().trusted_proxies)


@app.exception_handler(DomainError)
async def domain_error(_: Request, exc: DomainError) -> JSONResponse:
    status = next((v for k, v in STATUS.items() if isinstance(exc, k)), 400)
    info = audit_events.current_request()
    if info is not None and (refusal := audit_events.refusal_for(exc)) is not None:
        info.event, info.event_detail = refusal
    elif info is not None and status >= 500:
        info.event_detail = {"error": type(exc).__name__}
    content: dict[str, object] = {
        "type": f"about:blank#{exc.code}",
        "title": str(exc),
        "status": status,
        "code": exc.code,
        "context": {k: str(v) for k, v in exc.context.items()},
    }
    if isinstance(exc, EntitlementDeniedError):
        # a real boolean (the context above is all strings): the web offers an upgrade or not
        content["upgradable"] = exc.upgradable
    if isinstance(exc, AccountDeletionBlockedError):
        content["blockers"] = exc.blockers
    if isinstance(exc, StaleError):
        # the row as it is now, as real JSON: the sheet shows what changed and offers to overwrite
        content["current"] = exc.current
    return JSONResponse(status_code=status, media_type="application/problem+json", content=content)


@app.get("/healthz")
async def healthz() -> dict[str, str]:
    return {"status": "ok", "version": VERSION}


app.include_router(admission.router)
app.include_router(workspace.router)
app.include_router(access.router)
app.include_router(projects.router)
app.include_router(locations.router)
app.include_router(places.router)
app.include_router(gear.router)
app.include_router(live_routes.router)
app.include_router(canvas.router)
app.include_router(media.router)
app.include_router(exports.router)
app.include_router(exports_web.router)
app.include_router(ai.router)
app.include_router(batch_router)
app.include_router(spend.router)
app.include_router(chain_router)
app.include_router(audio.router)
app.include_router(studio.router)
app.include_router(settings_routes.router)
app.include_router(space_key_routes.router)
app.include_router(narrator_routes.router)
app.include_router(external.router)
app.include_router(integrations.router)
app.include_router(reference_search.router)
app.include_router(instagram_references.router)
app.include_router(assistant.router)
app.include_router(weather.router)
app.include_router(drone_briefing.router)
app.include_router(scouting.router)
app.include_router(day_plan.router)
app.include_router(dossier.router)
app.include_router(share.router)
app.include_router(montage.router)
app.include_router(cine.router)
app.include_router(collab.router)
app.include_router(support_routes.router)
app.include_router(brief.router)
app.include_router(frame_style.router)
app.include_router(captures.router)
app.include_router(capture_grants.router)
app.include_router(mobile.router)
