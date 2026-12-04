# SPDX-License-Identifier: AGPL-3.0-or-later
"""Real PostgreSQL, used as in production: schema and RLS by the owner role, tools as the app role.

The MCP app is driven in-process over ASGI with the FastMCP client, so the auth middleware,
the tools, the services and the row-level security are all exercised together.
"""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
import httpx2
from pydantic_ai import models as _pydantic_ai_models
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_domain.ai.transport import Transport, no_network
from lightwake_domain.persistence import models, rls  # noqa: F401  (models register the tables)
from lightwake_domain.persistence.base import Base
from lightwake_domain.testing import DB_DOWN, DB_HOST, database_urls, db_unavailable, reset_schema
from lightwake_mcp.main import create_app
from lightwake_mcp.settings import Settings

# A test never reaches a real model: only TestModel/FunctionModel run (ADR-040).
_pydantic_ai_models.ALLOW_MODEL_REQUESTS = False

OWNER_URL, APP_URL = database_urls("mcp")
API_KEY = "test-api-key"
SECRETS_KEY = "test-secrets-key"


@pytest.fixture(scope="session")
async def engines():
    try:
        await reset_schema(OWNER_URL)
    except DB_DOWN:
        db_unavailable(f"no PostgreSQL on {DB_HOST} (docker compose up -d postgres)")
    owner = create_async_engine(OWNER_URL)
    yield owner
    await owner.dispose()


@pytest.fixture(autouse=True)
async def _clean(engines):
    yield
    async with engines.begin() as conn:
        names = ", ".join(f'"{t.name}"' for t in Base.metadata.sorted_tables)
        await conn.execute(text(f"TRUNCATE {names} CASCADE"))


ClientFor = Callable[[str], "asynccontextmanager"]


@pytest.fixture
def storage_dir(tmp_path: Path) -> Path:
    """Where the app under test stores uploaded images; tests read it back from here."""
    return tmp_path / "storage"


@pytest.fixture
def ai_network() -> bool:
    """Whether the app under test has AI_NETWORK_ENABLED; a test module overrides it."""
    return False


@pytest.fixture
def references_network() -> bool:
    """Whether the app under test has REFERENCES_NETWORK_ENABLED; a test module overrides it."""
    return False


@pytest.fixture
def references_transport() -> Transport:
    """The HTTP seam of the reference search. Tests never reach the network: a module that turns
    the switch on overrides this with a fake."""
    return no_network


@pytest.fixture
async def connect(
    engines,
    storage_dir: Path,
    ai_network: bool,
    references_network: bool,
    references_transport: Transport,
    monkeypatch: pytest.MonkeyPatch,
) -> AsyncIterator[ClientFor]:
    # every app builds its own connection pools; dispose them after the test, or the suite runs out
    # of the server's connection slots
    from lightwake_mcp import main as mcp_main

    pools: list = []
    make_engine = mcp_main.make_engine

    def tracked(*args, **kwargs):
        pools.append(engine := make_engine(*args, **kwargs))
        return engine

    monkeypatch.setattr(mcp_main, "make_engine", tracked)
    app = create_app(
        Settings(
            database_url=APP_URL,
            owner_database_url=OWNER_URL,
            mcp_api_key=API_KEY,
            owner_email=None,  # not read from a developer .env
            storage_backend="local",
            storage_local_path=str(storage_dir),
            ai_network_enabled=ai_network,
            references_network_enabled=references_network,
            secrets_key=SECRETS_KEY,
        ),
        transport=references_transport,
    )

    def factory(headers=None, timeout=None, auth=None, **_kwargs) -> httpx2.AsyncClient:
        return httpx2.AsyncClient(
            transport=httpx2.ASGITransport(app=app),
            headers=headers,
            timeout=timeout or 30,
            auth=auth,
            follow_redirects=True,
        )

    @asynccontextmanager
    async def client(token: str) -> AsyncIterator[Client]:
        transport = StreamableHttpTransport(
            "http://test/mcp",
            headers={"Authorization": f"Bearer {token}"},
            httpx_client_factory=factory,
        )
        async with app.router.lifespan_context(app), Client(transport) as c:
            yield c

    yield client
    for pool in pools:
        await pool.dispose()


def pytest_configure(config: pytest.Config) -> None:
    config.addinivalue_line(
        "markers", "acceptance: end-to-end phase acceptance (real HTTP path, real PostgreSQL)"
    )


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
