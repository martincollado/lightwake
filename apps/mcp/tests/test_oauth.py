# SPDX-License-Identifier: AGPL-3.0-or-later
"""The MCP authorization server end to end, over ASGI against a real PostgreSQL.

Run it on its own database so it does not collide with other test runs:

    TEST_OWNER_DATABASE_URL=postgresql+asyncpg://lightwake:lightwake@localhost:5440/lightwake_test_oauth \
    TEST_DATABASE_URL=postgresql+asyncpg://lightwake_app:lightwake_app@localhost:5440/lightwake_test_oauth \
    uv run pytest apps/mcp -q
"""

import asyncio
import base64
from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
import hashlib
import html
import json
import re
import secrets
from urllib.parse import parse_qs, urlsplit
import uuid

import asyncpg
from fastmcp import Client
from fastmcp.client.transports import StreamableHttpTransport
from fastmcp.exceptions import ToolError
import httpx2
import pytest
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.persistence.models import AuthSession, AuthUser, Member
from lightwake_domain.persistence.oauth_models import McpOAuthClient, McpOAuthGrant
from lightwake_domain.services import mcp_oauth
from lightwake_domain.services.workspaces import instance_workspace
from lightwake_mcp.main import create_app
from lightwake_mcp.oauth.config import OAuthConfig
from lightwake_mcp.oauth.messages import MESSAGES
from lightwake_mcp.oauth.tokens import sign_access_token
from lightwake_mcp.scopes import required_scope
from lightwake_mcp.server import build_server
from lightwake_mcp.settings import Settings

from .conftest import API_KEY, APP_URL, OWNER_URL

BASE = "https://lightwake.test"
SECRET = "unit-test-secret-unit-test-secret-0123456789"
REDIRECT = "https://claude.ai/api/mcp/auth_callback"


@pytest.fixture
def settings() -> Settings:
    return Settings(
        database_url=APP_URL,
        owner_database_url=OWNER_URL,
        mcp_api_key=API_KEY,
        mcp_public_url=BASE,
        mcp_jwt_secret=SECRET,  # ty: ignore[invalid-argument-type]
    )


@pytest.fixture
async def app(engines, settings):
    """The app with its lifespan running in ITS OWN task: anyio cancel scopes must be entered and
    left by the same task, and pytest-asyncio sets up and tears down fixtures in different ones."""
    application = create_app(settings)
    started, stop = asyncio.Event(), asyncio.Event()

    async def run() -> None:
        async with application.router.lifespan_context(application):  # ty: ignore[unresolved-attribute]
            started.set()
            await stop.wait()

    task = asyncio.create_task(run())
    await started.wait()
    yield application
    stop.set()
    await task


@pytest.fixture
async def http(app) -> AsyncIterator[httpx2.AsyncClient]:
    async with httpx2.AsyncClient(
        transport=httpx2.ASGITransport(app=app), base_url=BASE, follow_redirects=False
    ) as client:
        yield client


@pytest.fixture
def mcp_client(app):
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
            f"{BASE}/mcp",
            headers={"Authorization": f"Bearer {token}"},
            httpx_client_factory=factory,
        )
        async with Client(transport) as c:
            yield c

    return client


@pytest.fixture
def make_user(engines) -> Callable:
    """A signed-in Better Auth user who is a member with the given role."""

    async def make(role: str, name: str = "User") -> tuple[str, str]:
        uid = f"u-{uuid.uuid4().hex[:8]}"
        token = secrets.token_urlsafe(24)
        async with AsyncSession(engines) as s, s.begin():
            ws = await instance_workspace(s)
            s.add(AuthUser(id=uid, email=f"{uid}@example.test", name=name, emailVerified=True))
            await s.flush()
            s.add(
                AuthSession(
                    id=f"s-{uid}", token=token, userId=uid,
                    expiresAt=datetime.now(UTC) + timedelta(days=1),
                )
            )  # fmt: skip
            s.add(Member(workspace_id=ws.id, user_id=uid, email=f"{uid}@example.test", role=role))
        return uid, token

    return make


def pkce() -> tuple[str, str]:
    verifier = secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b"=")
    return verifier, challenge.decode()


async def register(http, *, uris=None, name="Claude") -> str:
    r = await http.post(
        "/oauth/register",
        json={"client_name": name, "redirect_uris": uris or [REDIRECT]},
    )
    assert r.status_code == 201, r.text
    return r.json()["client_id"]


def cookies(session_token: str) -> dict[str, str]:
    return {"better-auth.session_token": f"{session_token}.signature"}


def query(client_id, challenge, *, scope=None, redirect=REDIRECT, method="S256", state="xyz"):
    q = {
        "response_type": "code",
        "client_id": client_id,
        "redirect_uri": redirect,
        "code_challenge": challenge,
        "state": state,
    }
    if method:
        q["code_challenge_method"] = method
    if scope:
        q["scope"] = scope
    return q


def hidden_fields(page: str) -> dict[str, str]:
    found = re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)">', page)
    return {k: html.unescape(v) for k, v in found}


async def consent(http, session_token, q, decision="allow") -> tuple[int, dict[str, list[str]]]:
    """Walks the consent screen. Returns the status and the parameters of the redirect back."""
    page = await http.get("/oauth/authorize", params=q, cookies=cookies(session_token))
    assert page.status_code == 200, page.text
    done = await http.post(
        "/oauth/authorize",
        data={**hidden_fields(page.text), "decision": decision},
        cookies=cookies(session_token),
    )
    return done.status_code, parse_qs(urlsplit(done.headers["location"]).query)


async def get_tokens(http, client_id, verifier, code, redirect=REDIRECT):
    return await http.post(
        "/oauth/token",
        data={
            "grant_type": "authorization_code",
            "client_id": client_id,
            "code": code,
            "redirect_uri": redirect,
            "code_verifier": verifier,
        },
    )


async def connect_user(http, session_token, *, scope=None, name="Claude") -> dict:
    """Register, authorize, consent and exchange: the whole flow, returns the token response."""
    client_id = await register(http, name=name)
    verifier, challenge = pkce()
    status, params = await consent(http, session_token, query(client_id, challenge, scope=scope))
    assert status == 302 and "code" in params, params
    r = await get_tokens(http, client_id, verifier, params["code"][0])
    assert r.status_code == 200, r.text
    return {**r.json(), "client_id": client_id}


# ── Discovery ───────────────────────────────────────────────────────────────


async def test_metadata_and_challenge(http):
    prm = await http.get("/.well-known/oauth-protected-resource")
    assert prm.status_code == 200
    assert prm.json()["resource"] == f"{BASE}/mcp"
    assert prm.json()["authorization_servers"] == [BASE]
    assert (await http.get("/.well-known/oauth-protected-resource/mcp")).json() == prm.json()

    meta = (await http.get("/.well-known/oauth-authorization-server")).json()
    assert meta["issuer"] == BASE
    assert meta["code_challenge_methods_supported"] == ["S256"]
    assert meta["token_endpoint_auth_methods_supported"] == ["none"]
    assert meta["registration_endpoint"] == f"{BASE}/oauth/register"
    assert "refresh_token" in meta["grant_types_supported"]

    r = await http.post("/mcp", json={})
    assert r.status_code == 401
    assert (
        f'resource_metadata="{BASE}/.well-known/oauth-protected-resource/mcp"'
        in (r.headers["www-authenticate"])
    )


async def test_api_key_still_owner_with_every_scope(mcp_client):
    async with mcp_client(API_KEY) as c:
        r = await c.call_tool("create_project", {"data": {"title": "By key"}})
        assert r.data["title"] == "By key"


# ── The whole flow ──────────────────────────────────────────────────────────


async def test_full_flow(http, mcp_client, make_user):
    uid, session = await make_user("owner")
    client_id = await register(http)
    verifier, challenge = pkce()
    q = query(client_id, challenge)

    # No web session: sent to the web sign-in, which brings the person back here.
    anon = await http.get("/oauth/authorize", params=q)
    assert anon.status_code == 302
    where = urlsplit(anon.headers["location"])
    assert f"{where.scheme}://{where.netloc}{where.path}" == f"{BASE}/entrar"
    back = parse_qs(where.query)["next"][0]
    assert back.startswith("/oauth/authorize?") and f"client_id={client_id}" in back

    status, params = await consent(http, session, q)
    assert status == 302
    assert params["state"] == ["xyz"] and params["iss"] == [BASE]
    tokens = await get_tokens(http, client_id, verifier, params["code"][0])
    body = tokens.json()
    assert tokens.headers["cache-control"] == "no-store"
    assert body["token_type"] == "Bearer" and body["expires_in"] == 900
    assert set(body["scope"].split()) == set(mcp_oauth.SCOPES)

    async with mcp_client(body["access_token"]) as c:
        created = await c.call_tool("create_project", {"data": {"title": "Via OAuth"}})
        assert created.data["title"] == "Via OAuth"

    # Refresh rotates: the new pair works, the old refresh token is dead and burns the grant.
    refreshed = await http.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": client_id,
            "refresh_token": body["refresh_token"],
        },
    )
    assert refreshed.status_code == 200
    new = refreshed.json()
    assert new["refresh_token"] != body["refresh_token"]
    async with mcp_client(new["access_token"]) as c:
        assert await c.list_tools()

    replay = await http.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": client_id,
            "refresh_token": body["refresh_token"],
        },
    )
    assert replay.status_code == 400 and replay.json()["error"] == "invalid_grant"
    with pytest.raises(Exception):  # noqa: B017  (the whole grant is revoked: transport 401)
        async with mcp_client(new["access_token"]) as c:
            await c.list_tools()


async def test_revoke_gives_401_at_once(http, mcp_client, make_user):
    _, session = await make_user("owner")
    tokens = await connect_user(http, session)
    async with mcp_client(tokens["access_token"]) as c:
        assert await c.list_tools()  # warms the grant cache

    r = await http.post(
        "/oauth/revoke",
        data={"token": tokens["refresh_token"], "client_id": tokens["client_id"]},
    )
    assert r.status_code == 200
    unauthorized = await http.post(
        "/mcp", headers={"Authorization": f"Bearer {tokens['access_token']}"}, json={}
    )
    assert unauthorized.status_code == 401
    assert 'error="invalid_token"' in unauthorized.headers["www-authenticate"]
    refresh = await http.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": tokens["client_id"],
            "refresh_token": tokens["refresh_token"],
        },
    )
    assert refresh.json()["error"] == "invalid_grant"


async def test_revoking_the_access_token_revokes_the_grant(http, make_user):
    _, session = await make_user("owner")
    tokens = await connect_user(http, session)
    await http.post("/oauth/revoke", data={"token": tokens["access_token"]})
    r = await http.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": tokens["client_id"],
            "refresh_token": tokens["refresh_token"],
        },
    )
    assert r.json()["error"] == "invalid_grant"


async def test_code_replay_revokes_the_grant(http, make_user):
    _, session = await make_user("owner")
    client_id = await register(http)
    verifier, challenge = pkce()
    _, params = await consent(http, session, query(client_id, challenge))
    code = params["code"][0]
    first = await get_tokens(http, client_id, verifier, code)
    assert first.status_code == 200
    again = await get_tokens(http, client_id, verifier, code)
    assert again.json()["error"] == "invalid_grant"
    refresh = await http.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": client_id,
            "refresh_token": first.json()["refresh_token"],
        },
    )
    assert refresh.json()["error"] == "invalid_grant"


# ── Refusals ────────────────────────────────────────────────────────────────


@pytest.mark.parametrize("method", ["plain", None])
async def test_pkce_plain_and_missing_method_refused(http, make_user, method):
    _, session = await make_user("owner")
    client_id = await register(http)
    verifier, _ = pkce()
    r = await http.get(
        "/oauth/authorize",
        params=query(client_id, verifier, method=method),  # plain: challenge == verifier
        cookies=cookies(session),
    )
    assert r.status_code == 302
    sent = parse_qs(urlsplit(r.headers["location"]).query)
    assert sent["error"] == ["invalid_request"] and "code" not in sent


async def test_wrong_redirect_uri_never_redirects(http, make_user):
    _, session = await make_user("owner")
    client_id = await register(http)
    _, challenge = pkce()
    r = await http.get(
        "/oauth/authorize",
        params=query(client_id, challenge, redirect="https://evil.test/cb"),
        cookies=cookies(session),
    )
    assert r.status_code == 400 and "location" not in r.headers

    # And at the token endpoint the redirect URI must be the one the code was issued for.
    verifier, challenge = pkce()
    _, params = await consent(http, session, query(client_id, challenge))
    bad = await get_tokens(
        http, client_id, verifier, params["code"][0], redirect="https://evil.test/cb"
    )
    assert bad.json()["error"] == "invalid_grant"


async def test_wrong_verifier_refused(http, make_user):
    _, session = await make_user("owner")
    client_id = await register(http)
    _, challenge = pkce()
    _, params = await consent(http, session, query(client_id, challenge))
    other, _ = pkce()
    r = await get_tokens(http, client_id, other, params["code"][0])
    assert r.status_code == 400 and r.json()["error"] == "invalid_grant"


async def test_unknown_client_and_bad_registration(http, make_user):
    _, session = await make_user("owner")
    _, challenge = pkce()
    r = await http.get(
        "/oauth/authorize",
        params=query(str(uuid.uuid4()), challenge),
        cookies=cookies(session),
    )
    assert r.status_code == 400 and "location" not in r.headers
    for uri in ("http://example.test/cb", "javascript:alert(1)", "https://x.test/cb#frag"):
        bad = await http.post("/oauth/register", json={"redirect_uris": [uri]})
        assert bad.status_code == 400 and bad.json()["error"] == "invalid_redirect_uri"
    # What a client asks for beyond a public client is overridden, and the answer says so.
    wants_secret = await http.post(
        "/oauth/register",
        json={
            "redirect_uris": [REDIRECT],
            "token_endpoint_auth_method": "client_secret_basic",
            "grant_types": ["authorization_code", "implicit"],
        },
    )
    assert wants_secret.status_code == 201
    assert wants_secret.json()["token_endpoint_auth_method"] == "none"
    assert wants_secret.json()["grant_types"] == ["authorization_code", "refresh_token"]


async def test_consent_needs_csrf_and_deny_is_access_denied(http, make_user):
    _, session = await make_user("owner")
    client_id = await register(http)
    _, challenge = pkce()
    q = query(client_id, challenge)
    page = await http.get("/oauth/authorize", params=q, cookies=cookies(session))
    forged = {**hidden_fields(page.text), "decision": "allow", "csrf": "0" * 64}
    r = await http.post("/oauth/authorize", data=forged, cookies=cookies(session))
    assert r.status_code == 400 and "location" not in r.headers

    # The token is bound to the session: another user's cannot be replayed.
    _, other = await make_user("viewer")
    stolen = {**hidden_fields(page.text), "decision": "allow"}
    r = await http.post("/oauth/authorize", data=stolen, cookies=cookies(other))
    assert r.status_code == 400

    status, params = await consent(http, session, q, decision="deny")
    assert status == 302 and params["error"] == ["access_denied"]


async def test_consent_page_escapes_and_localises(http, make_user):
    _, session = await make_user("editor")
    client_id = await register(http, name='<script>alert("x")</script>')
    _, challenge = pkce()
    page = await http.get(
        "/oauth/authorize",
        params=query(client_id, challenge),
        cookies={**cookies(session), "rd_lang": "en"},
    )
    text = page.text
    assert "<script>" not in text and "&lt;script&gt;" in text
    assert "claude.ai" in text  # the host it will return to, next to the name
    assert "Allow" in text and "Create and edit" in text
    assert page.headers["content-security-policy"].count("frame-ancestors 'none'") == 1
    assert "form-action" not in page.headers["content-security-policy"]
    es = await http.get(
        "/oauth/authorize", params=query(client_id, challenge), cookies=cookies(session)
    )
    assert "Permitir" in es.text
    # The choice shared with the landing wins over one left on this host alone.
    shared = await http.get(
        "/oauth/authorize",
        params=query(client_id, challenge),
        cookies={**cookies(session), "rd_lang_all": "en", "rd_lang": "es"},
    )
    assert "Allow" in shared.text


async def test_loopback_redirect_may_change_port(http, make_user):
    _, session = await make_user("owner")
    client_id = await register(http, uris=["http://127.0.0.1:1234/callback"])
    _, challenge = pkce()
    ok = await http.get(
        "/oauth/authorize",
        params=query(client_id, challenge, redirect="http://127.0.0.1:55555/callback"),
        cookies=cookies(session),
    )
    assert ok.status_code == 200
    other_path = await http.get(
        "/oauth/authorize",
        params=query(client_id, challenge, redirect="http://127.0.0.1:55555/other"),
        cookies=cookies(session),
    )
    assert other_path.status_code == 400


# ── Expiry ──────────────────────────────────────────────────────────────────


async def test_expired_access_token_is_rejected(http, make_user, settings):
    uid, session = await make_user("owner")
    tokens = await connect_user(http, session)
    config = OAuthConfig.from_settings(settings)
    assert config is not None
    old = sign_access_token(
        config,
        user_id=uid,
        scopes=["lightwake:read"],
        grant_id=uuid.uuid4(),
        client_id=tokens["client_id"],
        now=datetime.now(UTC) - timedelta(hours=1),
    )
    r = await http.post("/mcp", headers={"Authorization": f"Bearer {old}"}, json={})
    assert r.status_code == 401 and 'error="invalid_token"' in r.headers["www-authenticate"]


async def test_tampered_or_foreign_tokens_are_rejected(http, settings):
    config = OAuthConfig.from_settings(settings)
    assert config is not None
    forged = sign_access_token(
        OAuthConfig(public_url=BASE, secret=b"x" * 40),
        user_id="u",
        scopes=["lightwake:admin"],
        grant_id=uuid.uuid4(),
        client_id="c",
    )
    r = await http.post("/mcp", headers={"Authorization": f"Bearer {forged}"}, json={})
    assert r.status_code == 401


# ── Scopes ──────────────────────────────────────────────────────────────────


async def test_read_token_cannot_write(http, mcp_client, make_user):
    _, session = await make_user("owner")
    tokens = await connect_user(http, session, scope="lightwake:read")
    assert tokens["scope"] == "lightwake:read"
    async with mcp_client(tokens["access_token"]) as c:
        assert await c.list_tools()
        names = {t.name for t in await c.list_tools()}
        assert "list_projects" in names and "create_project" not in names
        assert (await c.call_tool("list_projects", {})).data == []
        with pytest.raises(ToolError, match="forbidden"):
            await c.call_tool("create_project", {"data": {"title": "Nope"}})


async def test_viewer_cannot_get_write_scope(http, mcp_client, make_user):
    _, session = await make_user("viewer")
    tokens = await connect_user(http, session, scope="lightwake:read lightwake:write")
    assert tokens["scope"] == "lightwake:read"
    async with mcp_client(tokens["access_token"]) as c:
        with pytest.raises(ToolError, match="forbidden"):
            await c.call_tool("create_project", {"data": {"title": "Nope"}})

    client_id = await register(http)
    _, challenge = pkce()
    page = await http.get(
        "/oauth/authorize",
        params=query(client_id, challenge, scope="lightwake:write"),
        cookies=cookies(session),
    )
    assert page.status_code == 302
    assert parse_qs(urlsplit(page.headers["location"]).query)["error"] == ["access_denied"]


async def test_demotion_applies_to_tokens_already_issued(http, mcp_client, make_user, engines):
    uid, session = await make_user("editor")
    tokens = await connect_user(http, session)
    assert set(tokens["scope"].split()) == {"lightwake:read", "lightwake:write"}
    async with mcp_client(tokens["access_token"]) as c:
        await c.call_tool("create_project", {"data": {"title": "While editor"}})

    async with AsyncSession(engines) as s, s.begin():
        member = (await s.execute(select(Member).where(Member.user_id == uid))).scalar_one()
        member.role = "viewer"
    # The grant lookup is cached for a few seconds; a refresh re-caps at once.
    refreshed = await http.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": tokens["client_id"],
            "refresh_token": tokens["refresh_token"],
        },
    )
    assert refreshed.json()["scope"] == "lightwake:read"
    async with mcp_client(refreshed.json()["access_token"]) as c:
        with pytest.raises(ToolError, match="forbidden"):
            await c.call_tool("create_project", {"data": {"title": "As viewer"}})


async def test_client_role_gets_nothing(http, make_user):
    _, session = await make_user("client")
    client_id = await register(http)
    _, challenge = pkce()
    r = await http.get(
        "/oauth/authorize", params=query(client_id, challenge), cookies=cookies(session)
    )
    assert parse_qs(urlsplit(r.headers["location"]).query)["error"] == ["access_denied"]


async def test_refresh_scope_can_only_narrow(http, make_user):
    _, session = await make_user("owner")
    tokens = await connect_user(http, session, scope="lightwake:read")
    r = await http.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": tokens["client_id"],
            "refresh_token": tokens["refresh_token"],
            "scope": "lightwake:write",
        },
    )
    assert r.json()["error"] == "invalid_scope"


async def test_every_tool_declares_one_scope():
    """Other lanes add tools: each one must say what it needs, or it needs `lightwake:admin`."""
    tools = await build_server(None).list_tools(run_middleware=False)  # ty: ignore[invalid-argument-type]
    assert tools
    for tool in tools:
        tagged = [s for s in mcp_oauth.SCOPES if s in tool.tags]
        assert len(tagged) == 1, (
            f"{tool.name}: declare exactly one scope tag (see lightwake_mcp.scopes)"
        )
        assert required_scope(set(tool.tags)) == tagged[0]


def test_scope_helpers():
    assert mcp_oauth.has_scope(["lightwake:admin"], "lightwake:read")
    assert mcp_oauth.has_scope(["lightwake:write"], "lightwake:read")
    assert not mcp_oauth.has_scope(["lightwake:read"], "lightwake:write")
    assert not mcp_oauth.has_scope([], "lightwake:read")
    assert mcp_oauth.cap_scopes(["lightwake:admin", "lightwake:read"], "editor") == [
        "lightwake:read"
    ]
    assert mcp_oauth.allowed_scopes("client") == []
    assert mcp_oauth.parse_scope("lightwake:read offline_access") == ["lightwake:read"]
    assert mcp_oauth.parse_scope("offline_access") is None
    assert mcp_oauth.parse_scope("") is None


def test_catalogues_have_the_same_keys():
    assert MESSAGES["es"].keys() == MESSAGES["en"].keys()


def test_oauth_is_off_without_a_secret_and_rejects_a_short_one():
    assert OAuthConfig.from_settings(Settings(mcp_public_url=BASE)) is None
    empty = Settings(mcp_public_url=BASE, mcp_jwt_secret="")  # ty: ignore[invalid-argument-type]
    assert OAuthConfig.from_settings(empty) is None  # compose passes an empty variable through
    with pytest.raises(ValueError, match="32 bytes"):
        OAuthConfig.from_settings(
            Settings(mcp_public_url=BASE, mcp_jwt_secret="short")  # ty: ignore[invalid-argument-type]
        )


async def test_grants_are_stored_hashed(http, make_user, engines):
    _, session = await make_user("owner")
    tokens = await connect_user(http, session)
    async with AsyncSession(engines) as s:
        grants = (await s.execute(select(McpOAuthGrant))).scalars().all()
        assert len(grants) == 1
        row = (
            await s.execute(
                mcp_oauth.McpOAuthRefreshToken.__table__.select()  # ty: ignore[unresolved-attribute]
            )
        ).all()
    assert all(tokens["refresh_token"] not in str(r) for r in row)


async def test_read_scope_cannot_create_a_canvas_through_a_read_tool(http, mcp_client, make_user):
    """`view_canvas` is a read tool that creates the canvas on first use: the services see a
    read-only token as a viewer, so that write is refused instead of slipping through."""
    _, session = await make_user("owner")
    async with mcp_client(API_KEY) as c:
        slug = (await c.call_tool("create_project", {"data": {"title": "Canvasless"}})).data["slug"]
    read = await connect_user(http, session, scope="lightwake:read")
    async with mcp_client(read["access_token"]) as c:
        with pytest.raises(ToolError, match="forbidden"):
            await c.call_tool("view_canvas", {"project": slug})
    full = await connect_user(http, session)
    async with mcp_client(full["access_token"]) as c:
        assert (await c.call_tool("view_canvas", {"project": slug})).data is not None


# ── The owner is never locked out, whatever the scopes lower their role to ──


async def test_an_owner_with_a_narrow_scope_still_sees_and_edits_every_project(
    http, mcp_client, make_user
):
    """ADR-038: visibility follows `Actor.owner`, not the role a token's scopes lower it to. One
    project nobody is on and one an editor made (the owner is on no row of either)."""
    _, editor_session = await make_user("editor")
    async with mcp_client(API_KEY) as c:
        orphan = (await c.call_tool("create_project", {"data": {"title": "Orphan"}})).data["slug"]
    async with mcp_client(editor_session) as c:
        theirs = (await c.call_tool("create_project", {"data": {"title": "Theirs"}})).data["slug"]
        mine = {p["slug"] for p in (await c.call_tool("list_projects", {})).data}
    assert mine == {theirs}  # the control: an editor sees only what they are on

    _, owner_session = await make_user("owner")
    shot = {"code": "1.1", "what": "Owner wrote this"}
    write_only = await connect_user(http, owner_session, scope="lightwake:write")
    assert "lightwake:write" in write_only["scope"].split()
    assert (
        "lightwake:admin" not in write_only["scope"].split()
    )  # else the role would not be lowered
    async with mcp_client(write_only["access_token"]) as c:  # acts as an editor of the workspace
        seen = {p["slug"] for p in (await c.call_tool("list_projects", {})).data}
        assert {orphan, theirs} <= seen
        for slug in (orphan, theirs):
            await c.call_tool("upsert_shots", {"project": slug, "shots": [shot]})
            assert await c.call_tool("view_project", {"project": slug}) is not None

    read_only = await connect_user(http, owner_session, scope="lightwake:read")
    async with mcp_client(read_only["access_token"]) as c:  # acts as a viewer
        seen = {p["slug"] for p in (await c.call_tool("list_projects", {})).data}
        assert {orphan, theirs} <= seen
        for slug in (orphan, theirs):
            assert await c.call_tool("view_project", {"project": slug}) is not None
            with pytest.raises(ToolError, match="forbidden"):
                await c.call_tool("upsert_shots", {"project": slug, "shots": [shot]})


# ── Abuse bounds (the public host) ──────────────────────────────────────────


async def test_registration_is_rate_limited_per_client_address(http):
    """20 registrations an hour per address; the address is the first X-Forwarded-For hop from the
    right that is not a trusted proxy, so a forged left-hand entry does not get a fresh bucket."""
    limit = 20
    for i in range(limit):
        forged = f"198.51.100.{i}"  # the client writes this; the gateway appends the real one
        r = await http.post(
            "/oauth/register",
            json={"redirect_uris": [REDIRECT]},
            headers={"x-forwarded-for": f"{forged}, 203.0.113.9"},
        )
        assert r.status_code == 201, r.text
    over = await http.post(
        "/oauth/register",
        json={"redirect_uris": [REDIRECT]},
        headers={"x-forwarded-for": "198.51.100.250, 203.0.113.9"},
    )
    assert over.status_code == 429
    assert over.json()["error"] == "temporarily_unavailable"
    assert int(over.headers["retry-after"]) > 0
    # another client address is untouched, and so is the rest of the flow for the first one
    other = await http.post(
        "/oauth/register",
        json={"redirect_uris": [REDIRECT]},
        headers={"x-forwarded-for": "203.0.113.10"},
    )
    assert other.status_code == 201
    meta = await http.get("/.well-known/oauth-authorization-server")
    assert meta.status_code == 200


async def test_token_endpoint_is_rate_limited(http):
    for _ in range(120):
        r = await http.post(
            "/oauth/token",
            data={"grant_type": "refresh_token", "refresh_token": "nope"},
            headers={"x-forwarded-for": "203.0.113.20"},
        )
        assert r.status_code == 400
    over = await http.post(
        "/oauth/token",
        data={"grant_type": "refresh_token", "refresh_token": "nope"},
        headers={"x-forwarded-for": "203.0.113.20"},
    )
    assert over.status_code == 429


async def test_a_full_client_table_makes_room_instead_of_locking_the_connector_out(
    engines, monkeypatch
):
    """At the cap, the oldest clients that never got a grant (and are past a few minutes) go, so a
    flood of registrations cannot keep claude.ai from connecting until they expire."""
    monkeypatch.setattr(mcp_oauth, "MAX_CLIENTS", 3)
    async with AsyncSession(engines) as s, s.begin():
        await s.execute(delete(McpOAuthClient))
        old = [await mcp_oauth.register_client(s, f"junk {i}", [REDIRECT]) for i in range(3)]
        for i, c in enumerate(old):
            c.created_at = datetime.now(UTC) - timedelta(hours=1, minutes=i)
    async with AsyncSession(engines) as s, s.begin():
        await mcp_oauth.register_client(s, "Claude", [REDIRECT])
        left = (await s.execute(select(McpOAuthClient.client_name))).scalars().all()
    assert sorted(left) == ["Claude", "junk 0", "junk 1"]  # the oldest one (junk 2) went

    # clients younger than the minimum age are never evicted: then the table really is full
    async with AsyncSession(engines) as s, s.begin():
        await s.execute(delete(McpOAuthClient))
        for i in range(3):
            await mcp_oauth.register_client(s, f"new {i}", [REDIRECT])
    with pytest.raises(mcp_oauth.OAuthError) as full:
        async with AsyncSession(engines) as s, s.begin():
            await mcp_oauth.register_client(s, "Claude", [REDIRECT])
    assert full.value.status == 429


# ── Several workspaces per instance (ADR-002 phase B) ───────────────────────


async def test_a_grant_belongs_to_the_workspace_chosen_at_consent(http, mcp_client, engines):
    """A person in two workspaces consents while their session acts in the second: the connector is
    in the second, keeps working (and refreshes) after the session goes back to the first, and
    never sees the first's projects."""
    from sqlalchemy import update

    from lightwake_domain.db import bind_workspace
    from lightwake_domain.persistence.models import Project, Workspace

    uid, session = f"u-{uuid.uuid4().hex[:8]}", secrets.token_urlsafe(24)
    async with AsyncSession(engines) as s, s.begin():
        first = await instance_workspace(s)
        second = Workspace(name="Second")
        s.add(second)
        s.add(AuthUser(id=uid, email=f"{uid}@example.test", name="Two", emailVerified=True))
        await s.flush()
        for ws_id, title in ((first.id, "In first"), (second.id, "In second")):
            s.add(
                Member(workspace_id=ws_id, user_id=uid, email=f"{uid}@example.test", role="owner")
            )
            s.add(Project(workspace_id=ws_id, slug=title.replace(" ", "-").lower(), title=title))
        s.add(
            AuthSession(
                id=f"s-{uid}", token=session, userId=uid, active_workspace_id=second.id,
                expiresAt=datetime.now(UTC) + timedelta(days=1),
            )
        )  # fmt: skip
        first_id, second_id = first.id, second.id
        await bind_workspace(s, second_id)

    tokens = await connect_user(http, session)
    async with AsyncSession(engines) as s:
        grant = (await s.execute(select(McpOAuthGrant))).scalar_one()
        assert grant.workspace_id == second_id

    async with mcp_client(tokens["access_token"]) as c:
        assert [p["title"] for p in (await c.call_tool("list_projects", {})).data] == ["In second"]

    async with AsyncSession(engines) as s, s.begin():  # the session goes back to the first
        await s.execute(update(AuthSession).values(active_workspace_id=first_id))
    async with mcp_client(tokens["access_token"]) as c:  # the grant does not follow it
        assert [p["title"] for p in (await c.call_tool("list_projects", {})).data] == ["In second"]
    refreshed = await http.post(
        "/oauth/token",
        data={
            "grant_type": "refresh_token",
            "client_id": tokens["client_id"],
            "refresh_token": tokens["refresh_token"],
        },
    )
    assert refreshed.status_code == 200, refreshed.text

    async with AsyncSession(engines) as s, s.begin():  # leaving the second ends the connector
        await s.execute(delete(Member).where(Member.workspace_id == second_id))
    async with AsyncSession(engines) as s:  # (the resolver trusts a lookup for 15 s: ask the rule)
        assert await mcp_oauth.actor_for_grant(s, grant.id, [mcp_oauth.READ]) is None


async def test_the_session_token_follows_the_active_workspace_in_the_mcp(mcp_client, engines):
    from lightwake_domain.persistence.models import Project, Workspace

    uid, session = f"u-{uuid.uuid4().hex[:8]}", secrets.token_urlsafe(24)
    async with AsyncSession(engines) as s, s.begin():
        first = await instance_workspace(s)
        second = Workspace(name="Second")
        s.add(second)
        s.add(AuthUser(id=uid, email=f"{uid}@example.test", name="Two", emailVerified=True))
        await s.flush()
        for ws_id, title in ((first.id, "In first"), (second.id, "In second")):
            s.add(
                Member(workspace_id=ws_id, user_id=uid, email=f"{uid}@example.test", role="owner")
            )
            s.add(Project(workspace_id=ws_id, slug=title.replace(" ", "-").lower(), title=title))
        s.add(
            AuthSession(
                id=f"s-{uid}", token=session, userId=uid, active_workspace_id=second.id,
                expiresAt=datetime.now(UTC) + timedelta(days=1),
            )
        )  # fmt: skip
    async with mcp_client(session) as c:
        assert [p["title"] for p in (await c.call_tool("list_projects", {})).data] == ["In second"]


async def test_consent_is_bound_to_the_workspace_it_showed(http, engines):
    """The workspace the connector will join is in the form and the CSRF token: if the session
    moves to another workspace between drawing the screen and the click, nothing is granted and the
    screen is drawn again; a forged workspace fails the CSRF check."""
    from sqlalchemy import func, update

    from lightwake_domain.persistence.models import Workspace
    from lightwake_domain.persistence.oauth_models import McpOAuthCode

    uid, session = f"u-{uuid.uuid4().hex[:8]}", secrets.token_urlsafe(24)
    async with AsyncSession(engines) as s, s.begin():
        first = await instance_workspace(s)
        second = Workspace(name="Second")
        s.add(second)
        s.add(AuthUser(id=uid, email=f"{uid}@example.test", name="Two", emailVerified=True))
        await s.flush()
        for ws_id in (first.id, second.id):
            s.add(
                Member(workspace_id=ws_id, user_id=uid, email=f"{uid}@example.test", role="owner")
            )
        s.add(
            AuthSession(
                id=f"s-{uid}", token=session, userId=uid, active_workspace_id=first.id,
                expiresAt=datetime.now(UTC) + timedelta(days=1),
            )
        )  # fmt: skip
        first_id, second_id = first.id, second.id

    client_id = await register(http)
    _, challenge = pkce()
    page = await http.get(
        "/oauth/authorize", params=query(client_id, challenge), cookies=cookies(session)
    )
    form = hidden_fields(page.text)
    assert form["workspace_id"] == str(first_id)

    async with AsyncSession(engines) as s, s.begin():  # another tab moves the session
        await s.execute(update(AuthSession).values(active_workspace_id=second_id))
    done = await http.post(
        "/oauth/authorize", data={**form, "decision": "allow"}, cookies=cookies(session)
    )
    assert done.status_code == 200  # drawn again, not redirected with a code
    assert hidden_fields(done.text)["workspace_id"] == str(second_id)
    async with AsyncSession(engines) as s:
        assert (await s.execute(select(func.count()).select_from(McpOAuthCode))).scalar_one() == 0

    forged = {**form, "workspace_id": str(second_id), "decision": "allow"}  # old CSRF, new space
    bad = await http.post("/oauth/authorize", data=forged, cookies=cookies(session))
    assert bad.status_code != 302

    again = await http.post(
        "/oauth/authorize",
        data={**hidden_fields(done.text), "decision": "allow"},
        cookies=cookies(session),
    )
    assert again.status_code == 302 and "code" in parse_qs(
        urlsplit(again.headers["location"]).query
    )
    async with AsyncSession(engines) as s:
        code = (await s.execute(select(McpOAuthCode))).scalar_one()
        assert code.workspace_id == second_id


async def test_an_oauth_grant_acts_as_the_client_that_was_registered(http, mcp_client, make_user):
    """ADR-052: the grant's `client_name` is the agent's name, and its id is in the peer id."""
    _uid, session = await make_user("owner", name="Nora")
    heard: list[dict] = []
    conn = await asyncpg.connect(OWNER_URL.replace("+asyncpg", ""))
    await conn.add_listener(
        live.PRESENCE_CHANNEL, lambda _c, _p, _ch, payload: heard.append(json.loads(payload))
    )
    try:
        tokens = await connect_user(http, session, name="Cursor <b>Agent</b>")
        async with mcp_client(tokens["access_token"]) as c:
            slug = (await c.call_tool("create_project", {"data": {"title": "Grant"}})).data["slug"]
            await c.call_tool("view_project", {"project": slug})
        await asyncio.sleep(0.2)
    finally:
        await conn.close()
    working = next(b for b in heard if b["state"]["activity"]["status"] == "working")
    assert working["info"]["name"] == "Cursor bAgent/b"  # cleaned, never HTML
    assert working["info"]["onBehalfOf"]["name"] == "Nora"
    prefix, grant, session_id = working["peer"].split(":")
    assert prefix == "agent" and uuid.UUID(grant) and session_id == "na"
