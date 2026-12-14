# SPDX-License-Identifier: AGPL-3.0-or-later
"""API over ASGI against a real PostgreSQL: schema and RLS by the owner role, requests as the app role.

`TEST_OWNER_DATABASE_URL` / `TEST_DATABASE_URL` choose the database (default `lightwake_test_api`, see `lightwake_domain.testing`).
No test reaches the network: AI is off by default and tests inject fakes.
"""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
import os
from pathlib import Path

import httpx
from pydantic_ai import models as _pydantic_ai_models
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_domain.byok import BYOK_TERMS_VERSION
from lightwake_domain.testing import (
    DB_DOWN,
    DB_HOST,
    database_urls,
    db_unavailable,
    install_legacy_access,
    reset_schema,
)

# A test never reaches a real model: only TestModel/FunctionModel run (ADR-040).
_pydantic_ai_models.ALLOW_MODEL_REQUESTS = False

OWNER, APP = database_urls("api")
#: what a request that stores a provider key must carry (the BYOK notice, lightwake_domain.byok)
ACCEPT = {"accepted_terms_version": BYOK_TERMS_VERSION}
ROOT = Path(__file__).resolve().parents[3]


@asynccontextmanager
async def running_app(
    owner_url: str, app_url: str, storage: Path, *, legacy_access: bool = True
) -> AsyncIterator[httpx.AsyncClient]:
    """Fresh schema + RLS, then the real FastAPI app served in-process over ASGI.

    `legacy_access` (default) makes every member see every project, as before ADR-038, so the
    suites about something else keep their meaning; the suites about access turn it off."""
    try:
        await reset_schema(owner_url)
        if legacy_access:
            await install_legacy_access(owner_url)
    except DB_DOWN:
        db_unavailable(f"no PostgreSQL on {DB_HOST}")

    os.environ.update(
        DATABASE_URL=app_url,
        OWNER_DATABASE_URL=owner_url,
        DEV_AUTH_BYPASS="true",
        SECRETS_KEY="test-secrets-key",
        AI_NETWORK_ENABLED="false",
        STORAGE_LOCAL_PATH=str(storage),
        STORAGE_BACKEND="local",  # pinned: a developer .env pointing at GCS must not leak in
    )
    os.environ["OWNER_EMAIL"] = ""  # pinned: a developer .env must not leak into the suite
    from lightwake_api import auth
    from lightwake_api.settings import get_settings

    get_settings.cache_clear()
    auth._cache.clear()  # the previous module's actors point at a database that was just dropped
    from lightwake_api.main import app

    async with app.router.lifespan_context(app):
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            yield c
    app.dependency_overrides.clear()


@pytest.fixture(scope="module")
async def client(tmp_path_factory):
    async with running_app(OWNER, APP, tmp_path_factory.mktemp("storage")) as c:
        yield c


@pytest.fixture(scope="module")
async def make_member(client):
    """Creates a signed-in user with a role (via invitation) and returns its auth headers."""
    counter = 0

    async def make(role: str) -> dict[str, str]:
        nonlocal counter
        counter += 1
        uid, email, token = (
            f"u-{role}-{counter}",
            f"{role}{counter}@example.org",
            f"tok-{role}-{counter}",
        )
        engine = create_async_engine(OWNER)
        async with engine.begin() as conn:
            await conn.execute(
                text(
                    """INSERT INTO "user"(id,name,email,"emailVerified") VALUES (:i,:n,:e,true)"""
                ),
                {"i": uid, "n": role, "e": email},
            )
            await conn.execute(
                text("""INSERT INTO session(id,"expiresAt",token,"userId") VALUES (:i,:x,:t,:u)"""),
                {"i": f"s-{uid}", "x": datetime.now(UTC) + timedelta(days=1), "t": token, "u": uid},
            )
        await engine.dispose()
        inv = (await client.post("/v1/invitations", json={"email": email, "role": role})).json()
        return {"Authorization": f"Bearer {token}", "X-Invitation": inv["token"]}

    return make


@pytest.fixture(autouse=True)
def _no_seat_limit():
    """These suites make many editors; the 5-seat rule has its own tests (shared-domain)."""
    from lightwake_domain.extensions import reset_extensions
    from lightwake_domain.testing import lift_seat_limit

    lift_seat_limit()
    yield
    reset_extensions()


@pytest.fixture(autouse=True)
def _forget_failed_weather_calls():
    """The weather backoff after a failed call is per process: no test inherits another's."""
    from lightwake_domain.services import weather as _weather_svc

    _weather_svc._FAILED_UNTIL.clear()
    yield
    _weather_svc._FAILED_UNTIL.clear()


@pytest.fixture(autouse=True)
def _fresh_rate_limits():
    """The limiter is per process and the module client shares one workspace: every test starts
    with empty buckets (the limits themselves have their own tests)."""
    from lightwake_api import ratelimit

    ratelimit.reset()
    yield
    ratelimit.reset()


async def drain_generations(app, factory, **kw):
    """Runs the queued `run_generation` jobs as the worker would (E2E-08) with the test's generator
    factory (`factory(provider, kind, key)`): the run routes only queue them now."""
    from lightwake_domain.testing_generations import drain_generation_jobs

    async def make_provider(gen):
        return factory(gen.provider, gen.kind, None)

    return await drain_generation_jobs(
        app.state.owner_factory, app.state.app_factory, app.state.storage, make_provider, **kw
    )
