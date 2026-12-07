# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who may get a login at all (the web's `user.create.before` hook asks `/internal/auth/admission`
before Better Auth writes a `user` row): the owner claiming an empty instance, an allowed domain,
or a pending invitation for that email. A stranger gets nothing, so leaves nothing behind.

Database `lightwake_test_api_admission` (or the TEST_* env vars).
"""

from datetime import UTC, datetime, timedelta
import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_api import ratelimit

from .conftest import database_urls, running_app

OWNER, APP = database_urls("api", "admission")


async def _sql(sql: str, **params):
    engine = create_async_engine(OWNER)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(text(sql), params)
            return result.all() if result.returns_rows else []
    finally:
        await engine.dispose()


@pytest.fixture(scope="module")
async def client(tmp_path_factory):
    async with running_app(OWNER, APP, tmp_path_factory.mktemp("storage")) as c:
        yield c


@pytest.fixture(autouse=True)
def _fresh_limits():
    ratelimit.reset()
    yield
    ratelimit.reset()


@pytest.fixture
def owner_email(client):
    """Pins OWNER_EMAIL on the running app for one test."""
    from lightwake_api.main import app

    before = app.state.settings.owner_email

    def pin(value: str | None) -> None:
        app.state.settings.owner_email = value

    yield pin
    app.state.settings.owner_email = before


async def _allowed(client, email: str) -> bool:
    r = await client.post("/internal/auth/admission", json={"email": email})
    assert r.status_code == 200, r.text
    return r.json()["allowed"]


async def _workspace_id() -> uuid.UUID:
    return (await _sql("SELECT id FROM workspaces ORDER BY created_at LIMIT 1"))[0][0]


async def test_an_empty_instance_lets_only_the_pinned_owner_in(client, owner_email):
    # runs first: nobody has signed in yet
    assert (await _sql("SELECT count(*) FROM members"))[0][0] == 0
    owner_email("Owner@Example.org")
    assert await _allowed(client, "owner@example.org")
    assert await _allowed(client, " OWNER@example.org ")
    assert not await _allowed(client, "someone@example.org")
    # unpinned (a dev instance): the first person may claim it
    owner_email("")
    assert await _allowed(client, "someone@example.org")


async def test_after_the_owner_a_stranger_gets_no_login(client):
    # the dev bypass signs in the owner, so the instance now has a member
    assert (await client.get("/v1/me")).status_code == 200
    assert (await _sql("SELECT count(*) FROM members"))[0][0] == 1
    assert not await _allowed(client, "stranger@example.net")
    assert not await _allowed(client, "not-an-email")
    assert not await _allowed(client, "")


async def test_an_allowed_domain_gets_a_login(client):
    ws = await _workspace_id()
    await _sql(
        "UPDATE workspaces SET settings = CAST(:s AS jsonb) WHERE id = :w",
        s=json.dumps({"allowed_domains": ["Studio.Example"], "domain_role": "viewer"}),
        w=ws,
    )
    try:
        assert await _allowed(client, "ana@studio.example")
        assert not await _allowed(client, "ana@studio.example.test")
        assert not await _allowed(client, "ana@other.example")
    finally:
        await _sql("UPDATE workspaces SET settings = '{}'::jsonb WHERE id = :w", w=ws)


async def test_only_a_pending_invitation_for_that_email_counts(client):
    ws = await _workspace_id()
    now = datetime.now(UTC)

    async def invite(email: str, *, expires: datetime, accepted: datetime | None = None) -> None:
        await _sql(
            """INSERT INTO invitations(id, workspace_id, email, role, token_hash, expires_at,
                                       accepted_at, created_at, updated_at)
               VALUES (:i, :w, :e, 'editor', :h, :x, :a, now(), now())""",
            i=uuid.uuid4(), w=ws, e=email, h=uuid.uuid4().hex, x=expires, a=accepted,
        )  # fmt: skip

    await invite("pablo@example.net", expires=now + timedelta(days=3))
    await invite("old@example.net", expires=now - timedelta(minutes=1))
    await invite("done@example.net", expires=now + timedelta(days=3), accepted=now)
    assert await _allowed(client, "Pablo@Example.net")
    assert not await _allowed(client, "old@example.net")
    assert not await _allowed(client, "done@example.net")
    assert not await _allowed(client, "pablo@example.org")


async def test_the_admission_check_is_rate_limited(client, monkeypatch):
    monkeypatch.setitem(ratelimit.LIMITS, "admission", (3, 60.0))
    ratelimit.reset()
    # the limiter holds its own reference to LIMITS: the patched entry is what it reads
    for _ in range(3):
        await _allowed(client, "x@example.org")
    r = await client.post("/internal/auth/admission", json={"email": "x@example.org"})
    assert r.status_code == 429 and int(r.headers["retry-after"]) > 0


async def test_the_admission_route_is_not_under_the_public_prefix(client):
    assert (await client.post("/v1/auth/admission", json={"email": "a@b.c"})).status_code == 404


async def test_the_sign_in_mail_is_rendered_in_the_readers_language(client):
    url = "https://studio.example/api/auth/magic-link/verify?token=abc"
    es = await client.post(
        "/internal/mail/magic-link",
        json={"url": url, "locale": "es-ES", "minutes": 5, "email": "ana@example.org"},
    )
    en = await client.post(
        "/internal/mail/magic-link", json={"url": url, "locale": "en", "minutes": 5}
    )
    assert es.status_code == 200 and en.status_code == 200, es.text
    assert es.json()["subject"] == "Tu enlace para entrar en Lightwake"
    assert en.json()["subject"] == "Your link to sign in to Lightwake"
    body = es.json()
    assert url.replace("&", "&amp;") in body["html"] and url in body["text"]
    assert "5 minutos" in body["text"] and "ana@example.org" in body["html"]


async def test_the_sign_in_mail_refuses_odd_links_and_lifetimes(client):
    for payload in (
        {"url": "javascript:alert(1)", "minutes": 5},
        {"url": "https://x.example/v", "minutes": 0},
        {"url": "https://x.example/v", "minutes": 600},
    ):
        r = await client.post("/internal/mail/magic-link", json=payload)
        assert r.status_code == 422, payload
