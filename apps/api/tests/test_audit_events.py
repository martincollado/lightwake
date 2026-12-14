# SPDX-License-Identifier: AGPL-3.0-or-later
"""The API's part of the audit trail: request context and the sampled refusals and 5xx."""

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_api import ratelimit
from lightwake_domain import audit_events
from tests.conftest import OWNER

pytestmark = pytest.mark.usefixtures("_fresh_audit")


@pytest.fixture
def _fresh_audit():
    audit_events.SAMPLER.reset()
    yield
    audit_events.SAMPLER.reset()


async def _events(action: str) -> list[dict]:
    engine = create_async_engine(OWNER)
    try:
        async with engine.connect() as c:
            rows = await c.execute(
                text("SELECT * FROM audit_events WHERE action = :a ORDER BY at"), {"a": action}
            )
            return [dict(r._mapping) for r in rows]
    finally:
        await engine.dispose()


async def test_a_request_id_is_made_echoed_and_a_valid_incoming_one_is_kept(client):
    r = await client.get("/healthz")
    assert len(r.headers["x-request-id"]) >= 16
    r = await client.get("/healthz", headers={"X-Request-ID": "trace-abc-12345"})
    assert r.headers["x-request-id"] == "trace-abc-12345"
    r = await client.get("/healthz", headers={"X-Request-ID": "bad id\twith spaces"})
    assert r.headers["x-request-id"] != "bad id\twith spaces"


async def test_a_refusal_is_a_sampled_access_denied_event_with_the_request_context(
    client, make_member
):
    headers = {
        **await make_member("viewer"),
        "X-Request-ID": "req-denied-0001",
        "X-Forwarded-For": "198.51.100.23",
        "User-Agent": "audit-test/1",
    }
    # two refusals in a row: one row, the second counted as suppressed
    for _ in range(2):
        r = await client.post("/v1/projects", json={"title": "x"}, headers=headers)
        assert r.status_code == 403
    (e,) = await _events("access.denied")
    assert (e["category"], e["outcome"], e["product"]) == ("security", "denied", "lightwake")
    assert e["request_id"] == "req-denied-0001" and e["user_agent"] == "audit-test/1"
    assert e["actor_type"] == "user" and e["actor_id"].startswith("u-viewer")
    assert e["workspace_id"] is not None
    assert e["target_id"] == "/v1/projects"  # the route template, never the raw path
    assert str(e["ip"]) == "198.51.100.23"  # past the trusted proxy (the test peer is loopback)


async def test_rate_limited_requests_are_a_sampled_event(client, monkeypatch):
    monkeypatch.setitem(ratelimit.LIMITS, "admission", (1, 60.0))
    ratelimit.reset()
    for _ in range(3):
        await client.post("/internal/auth/admission", json={"email": "x@example.org"})
    (e,) = await _events("ratelimit.rejected")
    assert e["outcome"] == "denied" and e["target_id"] == "/internal/auth/admission"
    assert e["metadata"]["status"] == 429


async def test_a_5xx_is_a_sampled_error_event_with_the_route_template(client):
    from lightwake_api.main import app

    @app.get("/__boom/{n}")
    async def boom(n: int) -> None:
        raise RuntimeError("secret detail sk-ant-abcdefghijklmnopqrstuvwxyz")

    # The route lives on the shared app only for this test: the route walkers of other tests
    # would otherwise find it and fail.
    added = app.router.routes[-1]
    try:
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        async with httpx.AsyncClient(transport=transport, base_url="http://test") as c:
            for n in (1, 2, 3):
                assert (await c.get(f"/__boom/{n}")).status_code == 500
    finally:
        app.router.routes.remove(added)
        app.openapi_schema = None
    (e,) = await _events("http.5xx")
    assert (e["category"], e["outcome"]) == ("error", "failure")
    assert e["target_id"] == "/__boom/{n}"
    assert e["metadata"]["exception"] == "RuntimeError" and "secret detail" not in str(
        e["metadata"]
    )
    assert e["request_id"]
