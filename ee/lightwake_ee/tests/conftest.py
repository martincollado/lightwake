# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
import base64
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Annotated

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from lightwake_domain.extensions import reset_extensions
from lightwake_ee import keys
from lightwake_ee.license import sign_license


@pytest.fixture
def signing_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


@pytest.fixture
def make_token(signing_key: Ed25519PrivateKey) -> Callable[..., str]:
    def make(**overrides: object) -> str:
        document: dict[str, object] = {
            "v": 1,
            "customer": "Acme",
            "editor_seats": 25,
            "expires_at": datetime.now(UTC) + timedelta(days=30),
            "features": {"saml", "scim", "audit_export"},
        }
        document.update(overrides)
        return sign_license(signing_key, document)

    return make


@pytest.fixture
def embedded_key(signing_key: Ed25519PrivateKey, monkeypatch: pytest.MonkeyPatch) -> None:
    """Makes the test key the one 'embedded' in the build."""
    raw = signing_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    monkeypatch.setattr(keys, "PUBLIC_KEY_B64", base64.b64encode(raw).decode())


@pytest.fixture(autouse=True)
def clean_registry(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name in (
        "LIGHTWAKE_LICENSE",
        "LIGHTWAKE_LICENSE_FILE",
        "LIGHTWAKE_EXTENSIONS",
        "LIGHTWAKE_AUDIT_JSONL",
        "LIGHTWAKE_AUDIT_WEBHOOK_URL",
        "LIGHTWAKE_AUDIT_WEBHOOK_SECRET",
    ):
        monkeypatch.delenv(name, raising=False)
    reset_extensions()
    yield
    reset_extensions()


# ── A database and an app for the SCIM suite ─────────────────────────────────

from dataclasses import dataclass  # noqa: E402
from types import SimpleNamespace  # noqa: E402
import uuid  # noqa: E402

from fastapi import Depends, FastAPI, Header  # noqa: E402
import httpx  # noqa: E402

from lightwake_domain.auth import Actor  # noqa: E402
from lightwake_domain.db import (  # noqa: E402
    bind_workspace,
    make_engine,
    make_sessionmaker,
)
from lightwake_domain.enums import Role  # noqa: E402
from lightwake_domain.persistence.models import Workspace  # noqa: E402
from lightwake_domain.testing import (  # noqa: E402
    DB_DOWN,
    add_member,
    database_urls,
    db_unavailable,
    reset_schema,
)

OWNER_URL, APP_URL = database_urls("ee")


@dataclass
class ScimWorld:
    client: httpx.AsyncClient
    workspace_id: uuid.UUID
    owner_engine: object
    app_factory: object
    owner_factory: object


@pytest.fixture(scope="module")
async def world() -> object:
    """Fresh schema, one workspace with an owner, and the SCIM + token routes on a small app wired
    like the API's `ApiContext` (the same shapes, no import of `lightwake_api`)."""
    try:
        await reset_schema(OWNER_URL)
    except DB_DOWN:
        db_unavailable("no PostgreSQL for the ee suite")
    owner_engine = make_engine(OWNER_URL)
    app_engine = make_engine(APP_URL)
    owner_factory = make_sessionmaker(owner_engine)
    app_factory = make_sessionmaker(app_engine)
    async with owner_factory() as s, s.begin():
        ws = Workspace(name="Acme")
        s.add(ws)
        await s.flush()
        workspace_id = ws.id
    await add_member(owner_engine, workspace_id, "boss", Role.OWNER)

    async def current_actor(x_actor: Annotated[str, Header()]) -> Actor:
        user, _, role = x_actor.partition(":")
        return Actor(workspace_id=workspace_id, user_id=user, role=Role(role))

    async def db(actor: Annotated[Actor, Depends(current_actor)]):
        async with app_factory() as session, session.begin():
            await bind_workspace(session, actor.workspace_id)
            yield session

    ctx = SimpleNamespace(
        current_actor=current_actor,
        db=db,
        owner_factory=lambda request: request.app.state.owner_factory,
        app_factory=lambda request: request.app.state.app_factory,
        public_origin=lambda request: "https://lw.example.test",
    )
    from fastapi.responses import JSONResponse

    from lightwake_domain.errors import (
        DomainError,
        EntitlementDeniedError,
        ForbiddenError,
        NotFoundError,
        ValidationError,
    )
    from lightwake_ee.scim import build_router

    app = FastAPI()

    @app.exception_handler(DomainError)
    async def domain_error(_, exc: DomainError) -> JSONResponse:  # the API's handler, in short
        status = {
            ForbiddenError: 403,
            NotFoundError: 404,
            ValidationError: 422,
            EntitlementDeniedError: 402,
        }.get(type(exc), 400)
        return JSONResponse({"code": exc.code, "title": str(exc)}, status_code=status)

    app.state.owner_factory = owner_factory
    app.state.app_factory = app_factory
    app.include_router(build_router(ctx))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        yield ScimWorld(client, workspace_id, owner_engine, app_factory, owner_factory)
    await owner_engine.dispose()
    await app_engine.dispose()


@pytest.fixture
def licensed(
    make_token: Callable[..., str], embedded_key: None, monkeypatch: pytest.MonkeyPatch
) -> Callable[..., None]:
    """Installs a valid Enterprise licence for the test (call it, or not, to switch the gate)."""

    def install(**overrides: object) -> None:
        monkeypatch.setenv("LIGHTWAKE_LICENSE", make_token(**overrides))
        reset_extensions()

    return install
