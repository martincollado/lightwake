# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-038 §1: the workspace OWNER is never locked out, through every entry path of the API, under
the REAL access rule (no legacy trigger). The world has the two projects an owner could lose:

- `orphan`: no `project_members` row at all (everyone who had it was removed);
- `theirs`: created by an editor, who is its only member (the owner is on no row of it).

A plain member of the workspace, with no project, is the control: they see none of it. And a plain
workspace invitation lands with ZERO projects until the owner adds the person.

Entry paths here: web session (the Better Auth cookie) and a personal `rdj_` token on the runner's
endpoints and on `GET /v1/assets/<id>`. The MCP's paths (OAuth with a write-only scope, `MCP_API_KEY`,
a personal token on `/mcp`) are in `apps/mcp/tests/test_owner_never_locked_out.py` and the worker's
system actor in `packages/shared-domain/tests/test_access.py`.

Database `lightwake_test_api_owner_access` (or the TEST_* env vars).
"""

from datetime import UTC, datetime, timedelta
import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_api.auth import COOKIE

from .conftest import ROOT, database_urls, running_app

OWNER, APP = database_urls("api", "owner_access")
EXAMPLE = json.loads((ROOT / "fixtures/example/planos.json").read_text())
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32


async def _sql(sql: str, **params):
    engine = create_async_engine(OWNER)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(text(sql), params)
            return result.all() if result.returns_rows else []
    finally:
        await engine.dispose()


async def _user(uid: str) -> str:
    """A Better Auth user with a live session; returns the session token."""
    token = f"tok-{uid}"
    await _sql(
        """INSERT INTO "user"(id,name,email,"emailVerified") VALUES (:i,:i,:e,true)""",
        i=uid,
        e=f"{uid}@example.org",
    )
    await _sql(
        """INSERT INTO session(id,"expiresAt",token,"userId") VALUES (:i,:x,:t,:u)""",
        i=f"s-{uid}",
        x=datetime.now(UTC) + timedelta(days=1),
        t=token,
        u=uid,
    )
    return token


async def _invited(client, uid: str, role: str, **landing) -> dict[str, str]:
    token = await _user(uid)
    inv = await client.post(
        "/v1/invitations", json={"email": f"{uid}@example.org", "role": role, **landing}
    )
    assert inv.status_code == 201, inv.text
    headers = {"Authorization": f"Bearer {token}", "X-Invitation": inv.json()["token"]}
    assert (await client.get("/v1/me", headers=headers)).status_code == 200  # joins
    return {"Authorization": f"Bearer {token}"}


@pytest.fixture(scope="module")
async def world(tmp_path_factory):
    async with running_app(
        OWNER, APP, tmp_path_factory.mktemp("storage"), legacy_access=False
    ) as client:
        orphan = (await client.post("/v1/import/v0", json={**EXAMPLE, "proyecto": "Orphan"})).json()
        editor = await _invited(client, "u-editor", "editor")
        theirs = await client.post(
            "/v1/import/v0", json={**EXAMPLE, "proyecto": "Theirs"}, headers=editor
        )
        assert theirs.status_code == 201, theirs.text
        theirs = theirs.json()
        await _sql(
            "DELETE FROM project_members WHERE project_id = (SELECT id FROM projects WHERE slug = :s)",
            s=orphan["slug"],
        )
        # a second owner who signs in with a web session (the cookie); the dev user is the other
        ws = (await _sql("SELECT workspace_id FROM projects LIMIT 1"))[0][0]
        await _user("u-owner-web")
        await _sql(
            """INSERT INTO members(id,workspace_id,user_id,email,role,theme,created_at,updated_at)
               VALUES (gen_random_uuid(), :w, 'u-owner-web', 'u-owner-web@example.org', 'owner',
                       'system', now(), now())""",
            w=ws,
        )
        yield {
            "client": client,
            "orphan": orphan["slug"],
            "theirs": theirs["slug"],
            "editor": editor,
            "cookie": {"Cookie": f"{COOKIE}=tok-u-owner-web.signature"},
        }


async def test_the_world_is_what_the_tests_assume(world):
    client = world["client"]
    for slug in (world["orphan"], world["theirs"]):
        rows = await _sql(
            "SELECT count(*) FROM project_members WHERE project_id = (SELECT id FROM projects WHERE slug=:s)",
            s=slug,
        )
        assert rows[0][0] == (0 if slug == world["orphan"] else 1)
    mine = (await client.get("/v1/projects", headers=world["editor"])).json()
    assert [p["slug"] for p in mine] == [world["theirs"]]  # the editor made it: theirs only


# ── Web session ──────────────────────────────────────────────────────────────


async def test_an_owner_session_sees_and_writes_every_project(world):
    client, cookie = world["client"], world["cookie"]
    me = await client.get("/v1/me", headers=cookie)
    # the cookie was read (with the dev bypass on, an ignored cookie would fall back to the dev owner)
    assert me.status_code == 200 and me.json()["user_id"] == "u-owner-web"
    assert me.json()["role"] == "owner"
    slugs = {p["slug"] for p in (await client.get("/v1/projects", headers=cookie)).json()}
    assert {world["orphan"], world["theirs"]} <= slugs
    for slug in (world["orphan"], world["theirs"]):
        assert (await client.get(f"/v1/projects/{slug}", headers=cookie)).status_code == 200
        put = await client.put(
            f"/v1/projects/{slug}/shots",
            json=[{"code": "9.1", "what": "owner wrote this"}],
            headers=cookie,
        )
        assert put.status_code < 300, put.text
        members = await client.get(f"/v1/projects/{slug}/members", headers=cookie)
        assert members.status_code == 200
        # and the owner manages who else sees it
        assert (await client.get(f"/v1/projects/{slug}/canvas", headers=cookie)).status_code == 200


# ── A personal rdj_ token: the runner's endpoints and the asset download ────


async def _mint(client, headers) -> str:
    r = await client.post("/v1/settings/mcp-tokens", json={"name": "Mac"}, headers=headers)
    assert r.status_code == 201, r.text
    return r.json()["token"]


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _rush(client, token: str, slug: str):
    take = {
        "source_ref": "/Volumes/x/A.mov",
        "clip_name": "A.mov",
        "in_s": 0,
        "out_s": 3,
        "still": "s.png",
    }
    return await client.put(
        f"/v1/runner/rushes/{slug}",
        data={"report": json.dumps({"takes": [take]})},
        files=[("stills", ("s.png", PNG, "image/png"))],
        headers=_bearer(token),
    )


async def test_the_owners_runner_token_reaches_every_project(world):
    client = world["client"]
    token = await _mint(client, world["cookie"])
    assert (await client.get("/v1/runner/whoami", headers=_bearer(token))).json()["role"] == "owner"
    for slug in (world["orphan"], world["theirs"]):
        up = await _rush(client, token, slug)
        assert up.status_code == 200, (slug, up.text)  # a write to the project, as the runner
        takes = (await client.get(f"/v1/projects/{slug}/takes", headers=world["cookie"])).json()
        asset = takes[0]["thumbnail_asset_id"]
        got = await client.get(f"/v1/assets/{asset}", headers=_bearer(token))
        assert got.status_code == 200, (slug, got.text)  # the project's asset, by the token
        package = await client.post(f"/v1/projects/{slug}/runner/packages", headers=world["cookie"])
        assert package.status_code == 201, package.text
        manifest = await client.get(
            f"/v1/runner/packages/{package.json()['package_id']}", headers=_bearer(token)
        )
        assert manifest.status_code == 200, manifest.text


async def test_a_plain_members_runner_token_sees_none_of_it(world):
    """The control: the same calls as a member with no project are refused as not found."""
    client = world["client"]
    plain = await _invited(client, "u-plain-runner", "editor")
    token = await _mint(client, plain)
    owner_token = await _mint(client, world["cookie"])
    for slug in (world["orphan"], world["theirs"]):
        assert (await _rush(client, owner_token, slug)).status_code == 200  # so there is an asset
        assert (await _rush(client, token, slug)).status_code == 404
        takes = (await client.get(f"/v1/projects/{slug}/takes", headers=world["cookie"])).json()
        asset = takes[0]["thumbnail_asset_id"]
        assert (await client.get(f"/v1/assets/{asset}", headers=_bearer(token))).status_code == 404


# ── A plain workspace invitation lands with no project ──────────────────────


@pytest.mark.parametrize("role", ["editor", "viewer"])
async def test_a_plain_invitation_sees_no_project_until_added(world, role):
    client = world["client"]
    uid = f"u-plain-{role}-{uuid.uuid4().hex[:5]}"
    headers = await _invited(client, uid, role)
    assert (await client.get("/v1/projects", headers=headers)).json() == []
    for slug in (world["orphan"], world["theirs"]):
        assert (await client.get(f"/v1/projects/{slug}", headers=headers)).status_code == 404
        assert (await client.get(f"/v1/projects/{slug}/canvas", headers=headers)).status_code == 404
    # the owner adds them to one project: that one, and only that one, appears
    members = (await client.get("/v1/members")).json()
    mid = next(m["id"] for m in members if m["email"] == f"{uid}@example.org")
    added = await client.post(
        f"/v1/projects/{world['orphan']}/members", json={"role": role, "member_id": mid}
    )
    assert added.status_code == 201, added.text
    seen = (await client.get("/v1/projects", headers=headers)).json()
    assert [p["slug"] for p in seen] == [world["orphan"]]
    assert (await client.get(f"/v1/projects/{world['theirs']}", headers=headers)).status_code == 404
