# SPDX-License-Identifier: AGPL-3.0-or-later
"""Suspension (ADR-054) through the real API: a suspended person or workspace is refused with its
code on every authenticated route (the dependency does it, not each route), signing in again
changes nothing, share links answer 404, and another workspace of the same person keeps working."""

from datetime import UTC, datetime, timedelta
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from lightwake_api import auth, capture_auth
from lightwake_domain.services import suspension

from .conftest import OWNER

OP = "operator:ops@example.org"


async def _suspend(fn, *args, **kw):
    engine = create_async_engine(OWNER)
    try:
        async with AsyncSession(engine) as s, s.begin():
            return await fn(s, *args, **kw)
    finally:
        await engine.dispose()


async def _sql(sql: str, **params):
    engine = create_async_engine(OWNER)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(text(sql), params)
            return result.all() if result.returns_rows else []
    finally:
        await engine.dispose()


async def _user_id(headers: dict[str, str]) -> str:
    token = headers["Authorization"].removeprefix("Bearer ")
    return (await _sql('SELECT "userId" FROM session WHERE token = :t', t=token))[0][0]


async def _workspace_of(client, headers) -> str:
    return (await client.get("/v1/me", headers=headers)).json()["workspace"]["id"]


async def _new_session(user_id: str) -> dict[str, str]:
    token = f"tok-{uuid.uuid4().hex}"
    await _sql(
        'INSERT INTO session(id,"expiresAt",token,"userId") VALUES (:i,:x,:t,:u)',
        i=f"s-{token}",
        x=datetime.now(UTC) + timedelta(days=1),
        t=token,
        u=user_id,
    )
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(autouse=True)
def _forget_actors():
    auth._cache.clear()
    capture_auth.drop_cached()
    yield
    auth._cache.clear()


async def test_a_suspended_person_is_signed_out_and_refused_with_its_code(client, make_member):
    headers = await make_member("editor")
    uid = await _user_id(headers)
    assert (await client.get("/v1/me", headers=headers)).status_code == 200
    out = await _suspend(suspension.suspend_user, uid, reason="abuse", operator=OP)
    assert out["changed"] is True
    auth._cache.clear()
    # the session was deleted: signed out at once
    assert (await client.get("/v1/me", headers=headers)).status_code == 401
    # signing in again (a new session) does not help: the dependency refuses, whatever the route
    again = await _new_session(uid)
    for path in ("/v1/me", "/v1/projects", "/v1/workspaces"):
        res = await client.get(path, headers=again)
        assert res.status_code == 403, path
        assert res.json()["code"] == "account_suspended", path
    # reactivated: the same session works again
    await _suspend(suspension.reactivate_user, uid, reason="sorted out", operator=OP)
    auth._cache.clear()
    assert (await client.get("/v1/me", headers=again)).status_code == 200


async def test_a_suspended_account_cannot_get_a_new_login_from_admission(client, make_member):
    headers = await make_member("viewer")
    uid = await _user_id(headers)
    email = (await _sql('SELECT email FROM "user" WHERE id = :i', i=uid))[0][0]
    ok = await client.post("/internal/auth/admission", json={"email": email})
    assert ok.status_code == 200
    await _suspend(suspension.suspend_user, uid, reason="abuse", operator=OP)
    res = await client.post("/internal/auth/admission", json={"email": email})
    assert res.json() == {"allowed": False}


async def test_a_suspended_workspace_is_refused_but_the_persons_other_workspace_works(
    client, make_member
):
    headers = await make_member("editor")
    uid = await _user_id(headers)
    first = await _workspace_of(client, headers)
    other = str(uuid.uuid4())
    await _sql(
        "INSERT INTO workspaces(id,name,default_language,settings) VALUES (:i,'Other','es','{}'::jsonb)",
        i=other,
    )
    await _sql(
        "INSERT INTO members(id,workspace_id,user_id,email,role,theme) "
        "VALUES (:m,:w,:u,'e@example.org','owner','system')",
        m=str(uuid.uuid4()),
        w=other,
        u=uid,
    )
    solo = await make_member("viewer")  # only in the first workspace; joins on this call
    assert (await client.get("/v1/me", headers=solo)).status_code == 200
    await _suspend(suspension.suspend_workspace, uuid.UUID(first), reason="unpaid", operator=OP)
    auth._cache.clear()
    # NO FALLBACK (ADR-054): pinned to the suspended workspace, a workspace route is refused with its
    # code (a stale tab must not create things in the other workspace)
    res = await client.get("/v1/projects", headers=headers)
    assert res.status_code == 403 and res.json()["code"] == "workspace_suspended"
    res = await client.post("/v1/projects", json={"title": "Stale tab"}, headers=headers)
    assert res.status_code == 403 and res.json()["code"] == "workspace_suspended"
    # what the web needs to show the way out stays open: who am I, the list, the switch
    me = await client.get("/v1/me", headers=headers)
    assert me.status_code == 200
    assert me.json()["workspace"]["id"] == first and me.json()["workspace_suspended"] is True
    listing = {w["id"]: w for w in (await client.get("/v1/workspaces", headers=headers)).json()}
    assert listing[first]["suspended"] is True and listing[other]["suspended"] is False
    assert listing[first]["active"] is True
    # the lenient actor never leaks into the cache the other routes read
    assert (await client.get("/v1/projects", headers=headers)).status_code == 403
    # choosing the suspended one on purpose is refused with its code
    res = await client.post("/v1/workspaces/active", json={"workspace_id": first}, headers=headers)
    assert res.status_code == 403 and res.json()["code"] == "workspace_suspended"
    # switching to the other workspace works, and then that one works
    res = await client.post("/v1/workspaces/active", json={"workspace_id": other}, headers=headers)
    assert res.status_code == 200 and res.json()["workspace_id"] == other
    auth._cache.clear()
    me = await client.get("/v1/me", headers=headers)
    assert me.status_code == 200 and me.json()["workspace"]["id"] == other
    assert me.json()["workspace_suspended"] is False
    assert (await client.get("/v1/projects", headers=headers)).status_code == 200
    # a person with ONLY the suspended workspace is refused on every workspace route; the list still
    # answers (it shows them that there is nowhere else to go)
    assert (await client.get("/v1/projects", headers=solo)).json()["code"] == "workspace_suspended"
    assert (await client.get("/v1/me", headers=solo)).json()["workspace_suspended"] is True
    assert (await client.get("/v1/workspaces", headers=solo)).status_code == 200
    await _suspend(suspension.reactivate_workspace, uuid.UUID(first), reason="paid", operator=OP)
    auth._cache.clear()
    assert (await client.get("/v1/me", headers=solo)).status_code == 200


async def test_keys_tokens_and_links_of_a_suspended_workspace_are_refused(client):
    """The dev user owns the instance workspace: it makes a space key, a personal token and a public
    share link, then the workspace is suspended (and reactivated, so the module's other tests run)."""
    workspace = uuid.UUID(await _workspace_of(client, {}))
    key = (
        await client.post("/v1/settings/space-keys", json={"name": "Aerset", "monthly_quota": 5})
    ).json()["key"]
    personal = (await client.post("/v1/settings/mcp-tokens", json={"name": "runner"})).json()
    slug = (
        await client.post("/v1/projects", json={"title": "Susp film", "privacy": "public"})
    ).json()["slug"]
    link = (await client.post(f"/v1/projects/{slug}/shares", json={})).json()["token"]
    bearer = {"Authorization": f"Bearer {key}"}
    runner = {"Authorization": f"Bearer {personal['token']}"}
    assert (await client.get("/v1/external/whoami", headers=bearer)).status_code == 200
    assert (await client.get("/v1/runner/whoami", headers=runner)).status_code == 200
    assert (await client.get(f"/v1/share/{link}")).status_code == 200
    await _suspend(suspension.suspend_workspace, workspace, reason="unpaid", operator=OP)
    try:
        res = await client.get("/v1/external/whoami", headers=bearer)
        assert res.status_code == 403 and res.json()["code"] == "workspace_suspended"
        res = await client.get("/v1/runner/whoami", headers=runner)
        assert res.status_code == 403 and res.json()["code"] == "workspace_suspended"
        # a client link does not reveal the space: 404, never «expired»
        assert (await client.get(f"/v1/share/{link}")).status_code == 404
    finally:
        await _suspend(suspension.reactivate_workspace, workspace, reason="paid", operator=OP)
        auth._cache.clear()
    assert (await client.get(f"/v1/share/{link}")).status_code == 200
    assert (await client.get("/v1/external/whoami", headers=bearer)).status_code == 200
