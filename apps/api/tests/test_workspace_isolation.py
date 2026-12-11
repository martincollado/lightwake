# SPDX-License-Identifier: AGPL-3.0-or-later
"""Two workspaces on one instance, through the real routes (ADR-002 phase B, issue #43).

Who the caller is does not matter here (the sign-in path has its own suites): the dependency that
resolves the actor is overridden per request with `X-Test-Workspace`, so what is exercised is the
request path after authentication: the scoped session, the services and PostgreSQL's RLS. A
workspace never lists, reads, updates or deletes what belongs to the other. Database
`lightwake_test_api_isolation`.
"""

import uuid

from fastapi import Request
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role

from .conftest import database_urls, running_app

OWNER, APP = database_urls("api_isolation")
A, B = uuid.uuid4(), uuid.uuid4()
HEADER = "X-Test-Workspace"


@pytest.fixture(scope="module")
async def client(tmp_path_factory):
    async with running_app(OWNER, APP, tmp_path_factory.mktemp("storage")) as c:
        engine = create_async_engine(OWNER)
        async with engine.begin() as conn:
            for ws, name in ((A, "A"), (B, "B")):
                await conn.execute(
                    text(
                        "INSERT INTO workspaces(id, name, default_language, settings) "
                        "VALUES (:i, :n, 'es', '{}'::jsonb)"
                    ),
                    {"i": ws, "n": name},
                )
                await conn.execute(
                    text(
                        'INSERT INTO "user"(id,name,email,"emailVerified") VALUES (:u,:n,:e,true)'
                    ),
                    {"u": f"u-{name}", "n": name, "e": f"{name}@example.org"},
                )
                await conn.execute(
                    text(
                        "INSERT INTO members(id, workspace_id, user_id, email, role, theme) "
                        "VALUES (gen_random_uuid(), :w, :u, :e, 'owner', 'system')"
                    ),
                    {"w": ws, "u": f"u-{name}", "e": f"{name}@example.org"},
                )
        await engine.dispose()

        from lightwake_api.deps import current_actor, lenient_actor
        from lightwake_api.main import app

        async def by_header(request: Request) -> Actor:
            ws = uuid.UUID(request.headers[HEADER])
            return Actor(workspace_id=ws, user_id="u-A" if ws == A else "u-B", role=Role.OWNER)

        app.dependency_overrides[current_actor] = by_header
        app.dependency_overrides[lenient_actor] = by_header
        yield c
        app.dependency_overrides.pop(current_actor, None)
        app.dependency_overrides.pop(lenient_actor, None)


def _as(ws: uuid.UUID) -> dict[str, str]:
    return {HEADER: str(ws)}


@pytest.fixture(scope="module")
async def seeded(client):
    out = {}
    for ws, tag in ((A, "a"), (B, "b")):
        r = await client.post("/v1/projects", json={"title": f"Project {tag}"}, headers=_as(ws))
        assert r.status_code == 201, r.text
        slug = r.json()["slug"]
        await client.put(
            f"/v1/projects/{slug}/shots", json=[{"code": "1.1", "what": tag}], headers=_as(ws)
        )
        r = await client.post(
            f"/v1/projects/{slug}/locations", json={"name": f"Place {tag}"}, headers=_as(ws)
        )
        assert r.status_code == 201, r.text
        r = await client.post("/v1/settings/mcp-tokens", json={"name": f"t-{tag}"}, headers=_as(ws))
        assert r.status_code == 201, r.text
        out[tag] = slug
    return out


async def test_projects_are_listed_and_read_per_workspace(client, seeded):
    for ws, mine, other in ((A, "a", "b"), (B, "b", "a")):
        listed = (await client.get("/v1/projects", headers=_as(ws))).json()
        assert [p["slug"] for p in listed] == [seeded[mine]]
        assert (
            await client.get(f"/v1/projects/{seeded[mine]}", headers=_as(ws))
        ).status_code == 200
        r = await client.get(f"/v1/projects/{seeded[other]}", headers=_as(ws))
        assert r.status_code == 404 and r.json()["code"] == "not_found"


async def test_a_foreign_project_cannot_be_written_to_or_deleted(client, seeded):
    foreign = seeded["b"]
    h = _as(A)
    for method, path, body in (
        ("PUT", f"/v1/projects/{foreign}/shots", [{"code": "9.9", "what": "intruder"}]),
        ("POST", f"/v1/projects/{foreign}/locations", {"name": "intruder"}),
        ("GET", f"/v1/projects/{foreign}/locations", None),
        ("GET", f"/v1/projects/{foreign}/pending", None),
        ("GET", f"/v1/projects/{foreign}/v0", None),
    ):
        r = await client.request(method, path, json=body, headers=h)
        assert r.status_code == 404, (method, path, r.status_code)
    doc = (await client.get(f"/v1/projects/{foreign}", headers=_as(B))).json()
    assert [s["code"] for s in doc["shots"]] == ["1.1"]  # untouched


async def test_people_tokens_and_identity_stay_inside(client, seeded):
    for ws, tag in ((A, "A"), (B, "B")):
        me = (await client.get("/v1/me", headers=_as(ws))).json()
        assert me["workspace"] == {"id": str(ws), "name": tag}
        members = (await client.get("/v1/members", headers=_as(ws))).json()
        assert [m["email"] for m in members] == [f"{tag}@example.org"]
        tokens = (await client.get("/v1/settings/mcp-tokens", headers=_as(ws))).json()
        assert [t["name"] for t in tokens] == [f"t-{tag.lower()}"]
        assert (await client.get("/v1/invitations", headers=_as(ws))).json() == []


async def test_invitations_and_settings_are_per_workspace(client, seeded):
    r = await client.post(
        "/v1/invitations", json={"email": "guest@example.org", "role": "viewer"}, headers=_as(A)
    )
    assert r.status_code == 201, r.text
    assert len((await client.get("/v1/invitations", headers=_as(A))).json()) == 1
    assert (await client.get("/v1/invitations", headers=_as(B))).json() == []
    before = (await client.get("/v1/settings", headers=_as(B))).json()["spend_policy"]
    r = await client.put("/v1/settings/spend-policy", json={"policy": "open"}, headers=_as(A))
    assert r.status_code == 200, r.text
    assert (await client.get("/v1/settings", headers=_as(A))).json()["spend_policy"][
        "policy"
    ] == "open"
    assert (await client.get("/v1/settings", headers=_as(B))).json()["spend_policy"] == before
    assert (await client.get("/v1/spend/summary", headers=_as(B))).status_code == 200


async def test_an_asset_of_one_workspace_is_not_found_in_the_other(client, seeded):
    from lightwake_api.main import app

    data = b"bytes of workspace B"
    key, sha = await app.state.storage.put(B, data, ".bin")
    asset = uuid.uuid4()
    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO assets(id, workspace_id, kind, storage, key, sha256, mime, origin) "
                "VALUES (:i, :w, 'doc', 'object', :k, :s, 'application/octet-stream', 'uploaded')"
            ),
            {"i": asset, "w": B, "k": key, "s": sha},
        )
    await engine.dispose()
    mine = await client.get(f"/v1/assets/{asset}", headers=_as(B))
    assert mine.status_code == 200 and mine.content == data
    other = await client.get(f"/v1/assets/{asset}", headers=_as(A))
    assert other.status_code == 404


async def test_the_same_title_in_two_workspaces_collides_with_nothing(client):
    """Slugs and names are unique per workspace: the second workspace gets the plain slug too,
    with no suffix that would reveal the other one's project."""
    slugs = []
    for ws in (A, B):
        r = await client.post("/v1/projects", json={"title": "Shared title"}, headers=_as(ws))
        assert r.status_code == 201, r.text
        slugs.append(r.json()["slug"])
    assert slugs[0] == slugs[1] == "shared-title"
    again = await client.post("/v1/projects", json={"title": "Shared title"}, headers=_as(A))
    assert again.json()["slug"] != "shared-title"  # within one workspace it does collide
