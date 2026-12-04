# SPDX-License-Identifier: AGPL-3.0-or-later
"""Space keys (F5b): the keys a workspace owner gives another product to create projects from a
brief. Creation, listing and revocation by the owner only, the two routes a key reaches (and the
rest of the API closed to it), quota, idempotency, rate limit and isolation between workspaces.
Database `lightwake_test_api_spacekeys`."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_api import ratelimit
from lightwake_api.main import app
from lightwake_api.routes.external import KEY_ROUTES
from lightwake_api.space_key_auth import space_key_auth
from lightwake_domain.extensions import reset_extensions
from lightwake_domain.testing import lift_workspace_limit

from .conftest import database_urls, running_app

OWNER, APP = database_urls("api_spacekeys")

BRIEF = {
    "source": "aerset",
    "external_ref": "shoot-1",
    "title": "  Amanecer   en el faro ",
    "locale": "es",
    "place": {"name": "Faro de Cabo Mayor", "lat": 43.49, "lon": -3.79},
    "date": "2026-12-20",
    "is_night": False,
    "window": {"start": "08:00", "end": "10:30"},
    "max_height_m": 120,
    "drones": [{"brand": "DJI", "model": "Mavic 4 Pro"}],
    "restrictions": [{"title": "ENAIRE ZGUAS", "authority": "AESA", "status": "revisar"}],
    "checked_at": "2026-12-04T09:00:00Z",
    "disclaimer": "Consulta siempre la fuente oficial.",
    "equipment_warnings": ["not read at all"],  # an extra the allow-list must drop
}


@pytest.fixture(scope="module")
async def client(tmp_path_factory):
    async with running_app(OWNER, APP, tmp_path_factory.mktemp("storage")) as c:
        yield c


@pytest.fixture(autouse=True)
async def _fresh_limiter():
    ratelimit.reset()
    await _sql("DELETE FROM space_keys")  # each test counts its own keys (ten at most are live)
    yield
    reset_extensions()


@pytest.fixture
def multi():
    lift_workspace_limit()
    yield


async def _sql(sql: str, **params):
    engine = create_async_engine(OWNER)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(text(sql), params)
            return result.fetchall() if result.returns_rows else None
    finally:
        await engine.dispose()


async def _login(uid: str, role: str | None = None, token: str | None = None) -> dict[str, str]:
    token = token or f"tok-{uid}"
    await _sql(
        'INSERT INTO "user"(id,name,email,"emailVerified") VALUES (:i,:i,:e,true) '
        "ON CONFLICT DO NOTHING",
        i=uid,
        e=f"{uid}@example.org",
    )
    await _sql(
        'INSERT INTO session(id,"expiresAt",token,"userId") VALUES (:s,:x,:t,:u)',
        s=f"s-{token}",
        x=datetime.now(UTC) + timedelta(days=1),
        t=token,
        u=uid,
    )
    if role:
        await _sql(
            "INSERT INTO members(id, workspace_id, user_id, email, role, theme) "
            "SELECT gen_random_uuid(), id, :u, :e, :r, 'system' FROM workspaces "
            "ORDER BY created_at LIMIT 1 ON CONFLICT DO NOTHING",
            u=uid,
            e=f"{uid}@example.org",
            r=role,
        )
    return {"Authorization": f"Bearer {token}"}


async def _project(slug: str) -> dict:
    rows = await _sql(
        "SELECT title, privacy, kind, language, shoot_from::text, note, id::text "
        "FROM projects WHERE slug = :s",
        s=slug,
    )
    assert len(rows) == 1
    title, privacy, kind, language, shoot_from, note, pid = rows[0]
    places = await _sql(
        "SELECT name, lat::float, notes FROM locations WHERE project_id = :p", p=pid
    )
    return {
        "title": title,
        "privacy": privacy,
        "kind": kind,
        "language": language,
        "shoot_from": shoot_from,
        "note": note,
        "places": [{"name": n, "lat": la, "notes": no} for n, la, no in places],
    }


def _key(key: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {key}"}


async def _new_key(client, headers, name="Aerset", quota=30) -> dict:
    r = await client.post(
        "/v1/settings/space-keys", json={"name": name, "monthly_quota": quota}, headers=headers
    )
    assert r.status_code == 201, r.text
    return r.json()


async def test_only_the_owner_manages_keys_and_the_clear_key_is_shown_once(client):
    ana = await _login("sk-ana")  # the first person in claims the instance: owner
    ed = await _login("sk-ed", role="editor")
    created = await _new_key(client, ana, quota=5)
    assert created["key"].startswith("lws_") and created["prefix"] in created["key"]
    assert created["scopes"] == ["projects:create"]
    assert created["quota"] == {**created["quota"], "monthly": 5, "used": 0, "remaining": 5}

    listed = (await client.get("/v1/settings/space-keys", headers=ana)).json()
    assert [k["id"] for k in listed] == [created["id"]]
    assert "key" not in listed[0] and created["key"] not in str(listed)

    for call in (
        client.get("/v1/settings/space-keys", headers=ed),
        client.post("/v1/settings/space-keys", json={"name": "x"}, headers=ed),
        client.delete(f"/v1/settings/space-keys/{created['id']}", headers=ed),
    ):
        assert (await call).status_code == 403
    assert (
        await client.post("/v1/settings/space-keys", json={"name": ""}, headers=ana)
    ).status_code == 422
    assert (
        await client.post(
            "/v1/settings/space-keys", json={"name": "big", "monthly_quota": 10_000}, headers=ana
        )
    ).status_code == 422

    ok = await client.get("/v1/external/whoami", headers=_key(created["key"]))
    assert ok.status_code == 200
    body = ok.json()
    assert body["scopes"] == ["projects:create"] and body["quota"]["remaining"] == 5

    assert (
        await client.delete(f"/v1/settings/space-keys/{created['id']}", headers=ana)
    ).status_code == 204
    assert (
        await client.get("/v1/external/whoami", headers=_key(created["key"]))
    ).status_code == 401
    assert (await client.get("/v1/settings/space-keys", headers=ana)).json() == []
    audited = await _sql("SELECT action FROM audit_log WHERE action LIKE 'space_key.%' ORDER BY at")
    assert [a[0] for a in audited][:2] == ["space_key.created", "space_key.revoked"]


async def test_a_key_reaches_two_routes_and_nothing_else(client):
    ana = await _login("sk-closed", role="owner")
    key = (await _new_key(client, ana, name="closed"))["key"]
    for method, path in (
        ("GET", "/v1/projects"),
        ("POST", "/v1/projects"),
        ("GET", "/v1/settings/mcp-tokens"),
        ("GET", "/v1/settings/space-keys"),
        ("GET", "/v1/runner/whoami"),
        ("GET", "/v1/me"),
    ):
        r = await client.request(
            method, path, headers=_key(key), json={} if method == "POST" else None
        )
        assert r.status_code == 403, (method, path, r.status_code)
    # a key never comes from a cookie
    client.cookies.set("better-auth.session_token", key)
    try:
        assert (await client.get("/v1/external/whoami")).status_code == 401
    finally:
        client.cookies.clear()
    # and a personal token or a session is not a key
    mcp = (await client.post("/v1/settings/mcp-tokens", json={"name": "Mac"}, headers=ana)).json()
    assert (await client.get("/v1/external/whoami", headers=_key(mcp["token"]))).status_code == 401
    assert (await client.get("/v1/external/whoami", headers=ana)).status_code == 401
    assert (await client.get("/v1/external/whoami")).status_code == 401


def _flat(routes):
    for r in routes:
        if type(r).__name__ == "_IncludedRouter":
            yield from _flat(r.effective_candidates())
        else:
            yield r


def _calls(dependant):
    for sub in dependant.dependencies:
        yield sub.call
        yield from _calls(sub)


def test_the_router_gives_keys_exactly_the_listed_routes():
    """Every route that depends on the key is in `KEY_ROUTES`, and every listed one does."""
    found = {
        (method, route.path)
        for route in _flat(app.router.routes)
        if getattr(route, "dependant", None) is not None
        and space_key_auth in set(_calls(route.dependant))
        for method in route.methods
        if method not in ("HEAD", "OPTIONS")
    }
    assert found == set(KEY_ROUTES)


async def test_a_brief_makes_a_project_with_its_place_and_a_retry_makes_none(client):
    ana = await _login("sk-brief", role="owner")
    made = await _new_key(client, ana, name="brief", quota=3)
    key = _key(made["key"])

    r = await client.post("/v1/external/projects", json=BRIEF, headers=key)
    assert r.status_code == 201, r.text
    body = r.json()
    assert body["created"] is True and body["quota"]["used"] == 1
    slug = body["project"]["slug"]
    assert body["path"] == f"/p/{slug}"

    project = await _project(slug)
    assert project["title"] == "Amanecer en el faro"
    assert project["privacy"] == "private" and project["kind"] == "video"
    assert project["shoot_from"] == "2026-12-20"
    assert project["note"].startswith("Según Aerset (2026-12-04)")
    assert "08:00–10:30" in project["note"] and "ENAIRE ZGUAS · AESA · revisar" in project["note"]
    assert "not read at all" not in str(project)
    places = project["places"]
    assert [p["name"] for p in places] == ["Faro de Cabo Mayor"]
    assert places[0]["lat"] == 43.49 and "Por comprobar" in places[0]["notes"]

    again = await client.post("/v1/external/projects", json=BRIEF, headers=key)
    assert again.status_code == 200
    assert again.json()["created"] is False and again.json()["project"]["slug"] == slug
    assert again.json()["quota"]["used"] == 1  # a retry spends nothing
    titles = [p["title"] for p in (await client.get("/v1/projects", headers=ana)).json()]
    assert titles.count("Amanecer en el faro") == 1

    audited = await _sql(
        "SELECT actor, detail FROM audit_log WHERE action = 'space_key.project_created'"
    )
    assert audited and audited[-1][0] == "space_key:sk-brief"
    assert audited[-1][1]["key"] == made["prefix"]

    # a place is optional, and the English labels follow `locale`
    plain = {"source": "aerset", "title": "Sin lugar", "locale": "en", "external_ref": "shoot-2"}
    r2 = await client.post("/v1/external/projects", json=plain, headers=key)
    assert r2.status_code == 201
    p2 = await _project(r2.json()["project"]["slug"])
    assert p2["note"].startswith("According to Aerset") and p2["language"] == "en"
    assert p2["places"] == []


async def test_a_bad_brief_is_refused_and_creates_nothing(client):
    ana = await _login("sk-bad", role="owner")
    key = _key((await _new_key(client, ana, name="bad"))["key"])
    before = len((await client.get("/v1/projects", headers=ana)).json())
    for bad in (
        {"title": "no source"},
        {"source": "other", "title": "x"},
        {"source": "aerset"},
        {"source": "aerset", "title": "   "},
        {"source": "aerset", "title": "x", "external_ref": "has space"},
        [1, 2, 3],
    ):
        r = await client.post("/v1/external/projects", json=bad, headers=key)
        assert r.status_code == 422, bad
    assert (
        await client.post("/v1/external/projects", content=b"{not json", headers=key)
    ).status_code == 422
    big = {"source": "aerset", "title": "x", "disclaimer": "y" * 70_000}
    assert (await client.post("/v1/external/projects", json=big, headers=key)).status_code == 413
    assert len((await client.get("/v1/projects", headers=ana)).json()) == before
    # fields that are not what they should be are dropped, never an error
    sloppy = {
        "source": "aerset",
        "title": "Sloppy",
        "date": "2026-13-45",
        "place": {"name": 7, "lat": 999, "lon": 0},
        "drones": "no",
        "restrictions": [None, {"title": ""}, {"title": "ok"}],
        "max_height_m": -3,
    }
    r = await client.post("/v1/external/projects", json=sloppy, headers=key)
    assert r.status_code == 201
    p = await _project(r.json()["project"]["slug"])
    assert p["shoot_from"] is None and "- ok" in p["note"]


async def test_the_quota_is_per_key_and_per_month(client):
    ana = await _login("sk-quota", role="owner")
    key = _key((await _new_key(client, ana, name="quota", quota=2))["key"])
    for n in (1, 2):
        r = await client.post(
            "/v1/external/projects",
            json={"source": "aerset", "title": f"Q{n}", "external_ref": f"q{n}"},
            headers=key,
        )
        assert r.status_code == 201
    over = await client.post(
        "/v1/external/projects",
        json={"source": "aerset", "title": "Q3", "external_ref": "q3"},
        headers=key,
    )
    assert over.status_code == 429 and over.json()["code"] == "quota_exceeded"
    assert over.json()["context"]["limit"] == "2" and over.json()["context"]["used"] == "2"
    # a repeat of one it already made still answers
    repeat = await client.post(
        "/v1/external/projects",
        json={"source": "aerset", "title": "Q2", "external_ref": "q2"},
        headers=key,
    )
    assert repeat.status_code == 200
    me = await client.get("/v1/external/whoami", headers=key)
    assert me.json()["quota"]["remaining"] == 0
    # last month's projects do not count
    await _sql(
        "UPDATE space_key_projects SET created_at = now() - interval '40 days' "
        "WHERE external_ref IN ('q1','q2')"
    )
    assert (await client.get("/v1/external/whoami", headers=key)).json()["quota"]["used"] == 0
    # deleting a project does not give its unit back
    await _sql("UPDATE space_key_projects SET created_at = now() WHERE external_ref = 'q1'")
    await _sql(
        "DELETE FROM projects WHERE id = (SELECT project_id FROM space_key_projects WHERE external_ref='q1')"
    )
    assert (await client.get("/v1/external/whoami", headers=key)).json()["quota"]["used"] == 1
    gone = await client.post(
        "/v1/external/projects",
        json={"source": "aerset", "title": "Q1", "external_ref": "q1"},
        headers=key,
    )
    assert gone.status_code == 410 and gone.json()["code"] == "gone"


async def test_the_plan_can_cap_all_keys_together(client, monkeypatch):
    from lightwake_domain.extensions import get_extensions
    from lightwake_domain.extensions.protocols import Limit

    ana = await _login("sk-plan", role="owner")
    key = _key((await _new_key(client, ana, name="plan", quota=50))["key"])

    async def one(_workspace_id):
        return Limit(1, True)

    monkeypatch.setattr(
        get_extensions().entitlements, "space_key_monthly_limit", one, raising=False
    )
    first = await client.post(
        "/v1/external/projects", json={"source": "aerset", "title": "P1"}, headers=key
    )
    assert first.status_code == 201
    second = await client.post(
        "/v1/external/projects", json={"source": "aerset", "title": "P2"}, headers=key
    )
    assert second.status_code == 429 and second.json()["code"] == "quota_exceeded"


async def test_the_rate_limit_is_per_key_and_bad_keys_share_a_bucket(client):
    ana = await _login("sk-rate", role="owner")
    a = _key((await _new_key(client, ana, name="a"))["key"])
    b = _key((await _new_key(client, ana, name="b"))["key"])
    for _ in range(30):
        assert (await client.get("/v1/external/whoami", headers=a)).status_code == 200
    limited = await client.get("/v1/external/whoami", headers=a)
    assert limited.status_code == 429 and "retry-after" in limited.headers
    assert (await client.get("/v1/external/whoami", headers=b)).status_code == 200  # not b's
    for _ in range(30):
        assert (
            await client.get("/v1/external/whoami", headers=_key("lws_deadbeef_nope"))
        ).status_code == 401
    assert (
        await client.get("/v1/external/whoami", headers=_key("lws_deadbeef_nope"))
    ).status_code == 429
    assert (await client.get("/v1/external/whoami", headers=b)).status_code == 200


async def test_a_key_stops_when_its_maker_is_no_longer_an_owner(client):
    ana = await _login("sk-demote", role="owner")
    key = _key((await _new_key(client, ana, name="maker"))["key"])
    assert (await client.get("/v1/external/whoami", headers=key)).status_code == 200
    await _sql("UPDATE members SET role='editor' WHERE user_id='sk-demote'")
    assert (await client.get("/v1/external/whoami", headers=key)).status_code == 401
    await _sql("UPDATE members SET role='owner' WHERE user_id='sk-demote'")
    assert (await client.get("/v1/external/whoami", headers=key)).status_code == 200
    await _sql("DELETE FROM members WHERE user_id='sk-demote'")
    assert (await client.get("/v1/external/whoami", headers=key)).status_code == 401


async def test_keys_of_two_workspaces_never_see_each_other(client, multi):
    ana = await _login("sk-iso", role="owner")
    first = (await client.get("/v1/me", headers=ana)).json()["workspace"]
    second = (await client.post("/v1/workspaces", json={"name": "Studio B"}, headers=ana)).json()
    key_a = await _new_key(client, ana, name="A")
    ana_b = await _login("sk-iso", token="tok-sk-iso-b")
    await client.post("/v1/workspaces/active", json={"workspace_id": second["id"]}, headers=ana_b)
    key_b = await _new_key(client, ana_b, name="B")

    wa = (await client.get("/v1/external/whoami", headers=_key(key_a["key"]))).json()
    wb = (await client.get("/v1/external/whoami", headers=_key(key_b["key"]))).json()
    assert wa["workspace"] == first["name"] and wb["workspace"] == "Studio B"

    ra = await client.post(
        "/v1/external/projects",
        json={"source": "aerset", "title": "Only A", "external_ref": "same"},
        headers=_key(key_a["key"]),
    )
    rb = await client.post(
        "/v1/external/projects",
        json={"source": "aerset", "title": "Only B", "external_ref": "same"},
        headers=_key(key_b["key"]),
    )
    assert ra.status_code == rb.status_code == 201  # the same ref in two spaces is two projects
    titles_a = [p["title"] for p in (await client.get("/v1/projects", headers=ana)).json()]
    titles_b = [p["title"] for p in (await client.get("/v1/projects", headers=ana_b)).json()]
    assert "Only A" in titles_a and "Only B" not in titles_a
    assert titles_b == ["Only B"]

    # each space lists its own keys only; one cannot revoke the other's
    assert [
        k["name"] for k in (await client.get("/v1/settings/space-keys", headers=ana)).json()
    ] == ["A"]
    assert [
        k["name"] for k in (await client.get("/v1/settings/space-keys", headers=ana_b)).json()
    ] == ["B"]
    cross = await client.delete(f"/v1/settings/space-keys/{key_a['id']}", headers=ana_b)
    assert cross.status_code == 404
    assert (await client.get("/v1/external/whoami", headers=_key(key_a["key"]))).status_code == 200

    # and the ledger rows are visible to their own workspace only (RLS, as the app role)
    engine = create_async_engine(APP)
    async with engine.begin() as conn:
        await conn.execute(
            text("SELECT set_config('app.workspace_id', :w, true)"), {"w": second["id"]}
        )
        rows = (await conn.execute(text("SELECT external_ref FROM space_key_projects"))).fetchall()
        keys = (await conn.execute(text("SELECT name FROM space_keys"))).fetchall()
    await engine.dispose()
    assert len(rows) == 1 and [k[0] for k in keys] == ["B"]
    assert (await client.get("/v1/settings/space-keys", headers=ana)).status_code == 200
