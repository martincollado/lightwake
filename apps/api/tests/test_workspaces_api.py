# SPDX-License-Identifier: AGPL-3.0-or-later
"""`/v1/workspaces` and the active workspace of a web session (ADR-002 phase B, issue #43), with
real session tokens. Database `lightwake_test_api_workspaces`."""

import asyncio
from datetime import UTC, datetime, timedelta
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from lightwake_domain import live, oauth_tokens
from lightwake_domain.extensions import reset_extensions
from lightwake_domain.services import mcp_oauth
from lightwake_domain.testing import lift_workspace_limit

from .conftest import database_urls, running_app

OWNER, APP = database_urls("api_workspaces")
BASE = "https://lightwake.test"
SECRET = "workspaces-test-secret-workspaces-test-0001"


@pytest.fixture(scope="module")
async def client(tmp_path_factory, monkeypatch_module):
    monkeypatch_module.setenv("MCP_PUBLIC_URL", BASE)  # capture tokens are verified against these
    monkeypatch_module.setenv("MCP_JWT_SECRET", SECRET)
    async with running_app(OWNER, APP, tmp_path_factory.mktemp("storage")) as c:
        yield c


@pytest.fixture(scope="module")
def monkeypatch_module():
    with pytest.MonkeyPatch.context() as mp:
        yield mp


@pytest.fixture
def multi():
    lift_workspace_limit()
    yield
    reset_extensions()


async def _login(uid: str, token: str | None = None, role: str | None = None) -> dict[str, str]:
    """A signed-in person; `role` makes them a member of the default workspace (the first one)."""
    token = token or f"tok-{uid}"
    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                'INSERT INTO "user"(id,name,email,"emailVerified") VALUES (:i,:i,:e,true) '
                "ON CONFLICT DO NOTHING"
            ),
            {"i": uid, "e": f"{uid}@example.org"},
        )
        await conn.execute(
            text('INSERT INTO session(id,"expiresAt",token,"userId") VALUES (:s,:x,:t,:u)'),
            {"s": f"s-{token}", "x": datetime.now(UTC) + timedelta(days=1), "t": token, "u": uid},
        )
        if role:
            await conn.execute(
                text(
                    "INSERT INTO members(id, workspace_id, user_id, email, role, theme) "
                    "SELECT gen_random_uuid(), id, :u, :e, :r, 'system' FROM workspaces "
                    "ORDER BY created_at LIMIT 1 ON CONFLICT DO NOTHING"
                ),
                {"u": uid, "e": f"{uid}@example.org", "r": role},
            )
    await engine.dispose()
    return {"Authorization": f"Bearer {token}"}


async def test_community_refuses_a_second_workspace_with_409(client):
    ana = await _login("ana")  # the first person in claims the instance
    me = (await client.get("/v1/me", headers=ana)).json()
    assert me["role"] == "owner"
    assert me["can_create_workspace"] is False  # Community holds one: the switcher dims the row
    r = await client.post("/v1/workspaces", json={"name": "Second"}, headers=ana)
    assert r.status_code == 409 and r.json()["code"] == "workspace_limit"
    assert len((await client.get("/v1/workspaces", headers=ana)).json()) == 1


async def test_create_list_switch_and_isolation(client, multi):
    ana = await _login("ana2", role="owner")
    first = (await client.get("/v1/me", headers=ana)).json()["workspace"]
    r = await client.post("/v1/workspaces", json={"name": "Studio B"}, headers=ana)
    assert r.status_code == 201, r.text
    second = r.json()
    assert second["role"] == "owner" and second["active"] is False

    assert (await client.get("/v1/me", headers=ana)).json()["can_create_workspace"] is True
    listed = (await client.get("/v1/workspaces", headers=ana)).json()
    assert [(w["id"], w["active"]) for w in listed] == [(first["id"], True), (second["id"], False)]
    assert [w["project_count"] for w in listed] == [0, 0]

    await client.post("/v1/projects", json={"title": "Only in first"}, headers=ana)
    other_session = await _login("ana2", "tok-ana2-other", role="owner")  # another device
    await client.post(
        "/v1/workspaces/active", json={"workspace_id": first["id"]}, headers=other_session
    )

    switched = await client.post(
        "/v1/workspaces/active", json={"workspace_id": second["id"]}, headers=ana
    )
    assert switched.status_code == 200, switched.text
    assert switched.json()["workspace_id"] == second["id"]
    assert (await client.get("/v1/me", headers=ana)).json()["workspace"]["id"] == second["id"]
    assert (await client.get("/v1/projects", headers=ana)).json() == []
    await client.post("/v1/projects", json={"title": "Only in second"}, headers=ana)

    # the choice is per session: the other device still acts in the first (and sees its project)
    assert (await client.get("/v1/me", headers=other_session)).json()["workspace"] == first
    titles = [p["title"] for p in (await client.get("/v1/projects", headers=other_session)).json()]
    assert titles == ["Only in first"]
    assert [p["title"] for p in (await client.get("/v1/projects", headers=ana)).json()] == [
        "Only in second"
    ]


async def test_cannot_activate_a_workspace_one_does_not_belong_to(client, multi):
    ana = await _login("ana3", role="owner")
    await client.get("/v1/me", headers=ana)
    second = (await client.post("/v1/workspaces", json={"name": "Private"}, headers=ana)).json()
    bob = await _login("bob3")
    inv = (
        await client.post("/v1/invitations", json={"email": "bob3@example.org"}, headers=ana)
    ).json()
    assert (
        await client.get("/v1/me", headers={**bob, "X-Invitation": inv["token"]})
    ).status_code == 200
    r = await client.post("/v1/workspaces/active", json={"workspace_id": second["id"]}, headers=bob)
    assert r.status_code == 403
    assert [w["name"] for w in (await client.get("/v1/workspaces", headers=bob)).json()] == [
        "Workspace"
    ]
    r = await client.post("/v1/workspaces", json={"name": "Not mine"}, headers=bob)  # a viewer
    assert r.status_code == 403
    assert (await client.get("/v1/me", headers=bob)).json()["can_create_workspace"] is False


async def test_an_invitation_from_the_second_workspace_lands_there(client, multi):
    ana = await _login("ana4", role="owner")
    await client.get("/v1/me", headers=ana)
    second = (await client.post("/v1/workspaces", json={"name": "Invite-only"}, headers=ana)).json()
    await client.post("/v1/workspaces/active", json={"workspace_id": second["id"]}, headers=ana)
    inv = (
        await client.post(
            "/v1/invitations", json={"email": "cleo4@example.org", "role": "editor"}, headers=ana
        )
    ).json()
    cleo = await _login("cleo4")
    me = (await client.get("/v1/me", headers={**cleo, "X-Invitation": inv["token"]})).json()
    assert me["workspace"] == {"id": second["id"], "name": "Invite-only"} and me["role"] == "editor"


async def test_bad_names_and_unknown_workspaces_are_refused(client, multi):
    ana = await _login("ana5", role="owner")
    await client.get("/v1/me", headers=ana)
    assert (
        await client.post("/v1/workspaces", json={"name": "   "}, headers=ana)
    ).status_code == 422
    r = await client.post(
        "/v1/workspaces/active",
        json={"workspace_id": "00000000-0000-0000-0000-000000000001"},
        headers=ana,
    )
    assert r.status_code == 403


async def test_an_existing_member_accepts_an_invitation_to_another_workspace(client, multi):
    ana = await _login("ana6", role="owner")
    await client.get("/v1/me", headers=ana)
    second = (await client.post("/v1/workspaces", json={"name": "Elsewhere"}, headers=ana)).json()
    await client.post("/v1/workspaces/active", json={"workspace_id": second["id"]}, headers=ana)
    dan = await _login("dan6", role="viewer")  # a member of the default workspace
    me = (await client.get("/v1/me", headers=dan)).json()  # warm cache: dan acts in the default one
    assert me["workspace"]["name"] == "Workspace"
    inv = (
        await client.post(
            "/v1/invitations", json={"email": "dan6@example.org", "role": "editor"}, headers=ana
        )
    ).json()
    r = await client.post("/v1/invitations/accept", json={"token": inv["token"]}, headers=dan)
    assert r.status_code == 200 and r.json()["workspace_id"] == second["id"], r.text
    me = (await client.get("/v1/me", headers=dan)).json()  # the cache was dropped: now there
    assert me["workspace"]["id"] == second["id"] and me["role"] == "editor"
    assert len((await client.get("/v1/workspaces", headers=dan)).json()) == 2
    again = await client.post("/v1/invitations/accept", json={"token": inv["token"]}, headers=dan)
    assert again.status_code == 404  # used once


async def test_a_session_stays_put_while_the_same_person_acts_elsewhere(client, multi):
    """Two sessions of one person: neither jumps because the other one switched."""
    from lightwake_api import auth

    laptop = await _login("ana7", "tok-ana7-laptop", role="owner")
    first = (await client.get("/v1/me", headers=laptop)).json()["workspace"]  # resolved, pinned
    second = (
        await client.post("/v1/workspaces", json={"name": "Phone side"}, headers=laptop)
    ).json()
    phone = await _login("ana7", "tok-ana7-phone", role="owner")
    # a session opened before anyone chose lands in the first one they joined
    assert (await client.get("/v1/me", headers=phone)).json()["workspace"] == first
    await client.post("/v1/workspaces/active", json={"workspace_id": second["id"]}, headers=phone)
    assert (await client.get("/v1/me", headers=phone)).json()["workspace"]["id"] == second["id"]

    auth._cache.clear()  # what the 15 s expiry does
    assert (await client.get("/v1/me", headers=laptop)).json()["workspace"] == first  # did not jump
    assert (await client.get("/v1/me", headers=phone)).json()["workspace"]["id"] == second["id"]
    # a session opened now lands where the person was last
    tablet = await _login("ana7", "tok-ana7-tablet", role="owner")
    assert (await client.get("/v1/me", headers=tablet)).json()["workspace"]["id"] == second["id"]


async def test_accepting_an_invitation_moves_only_the_session_that_accepts(client, multi):
    from lightwake_api import auth

    ana = await _login("ana8", role="owner")
    await client.get("/v1/me", headers=ana)
    second = (await client.post("/v1/workspaces", json={"name": "Other roof"}, headers=ana)).json()
    await client.post("/v1/workspaces/active", json={"workspace_id": second["id"]}, headers=ana)
    inv = (
        await client.post(
            "/v1/invitations", json={"email": "eli8@example.org", "role": "viewer"}, headers=ana
        )
    ).json()
    desk = await _login("eli8", "tok-eli8-desk", role="viewer")
    phone = await _login("eli8", "tok-eli8-phone", role="viewer")
    home = (await client.get("/v1/me", headers=desk)).json()["workspace"]
    assert (await client.get("/v1/me", headers=phone)).json()["workspace"] == home
    r = await client.post("/v1/invitations/accept", json={"token": inv["token"]}, headers=phone)
    assert r.status_code == 200, r.text
    auth._cache.clear()
    assert (await client.get("/v1/me", headers=phone)).json()["workspace"]["id"] == second["id"]
    assert (await client.get("/v1/me", headers=desk)).json()["workspace"] == home


# ── Audit of the paths that cross workspaces (who can read or write another one) ────────────────


async def _sql(sql: str, **params):
    engine = create_async_engine(OWNER)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(text(sql), params)
            return list(result.all()) if result.returns_rows else []
    finally:
        await engine.dispose()


async def _owner_of_two(client, uid: str) -> tuple[dict, dict, dict, str, str]:
    """`uid` owns the default workspace (session `one`) and a second one (session `two`)."""
    one = await _login(uid, f"tok-{uid}-1", role="owner")
    first = (await client.get("/v1/me", headers=one)).json()["workspace"]["id"]
    second = (await client.post("/v1/workspaces", json={"name": f"{uid} two"}, headers=one)).json()
    two = await _login(uid, f"tok-{uid}-2", role="owner")
    await client.post("/v1/workspaces/active", json={"workspace_id": second["id"]}, headers=two)
    assert (await client.get("/v1/me", headers=two)).json()["workspace"]["id"] == second["id"]
    return one, two, {}, first, second["id"]


async def _member_id(client, headers: dict, email: str) -> str:
    members = (await client.get("/v1/members", headers=headers)).json()
    return next(m["id"] for m in members if m["email"] == email)


async def _invite_and_accept(client, inviter: dict, person: dict, uid: str, role: str) -> None:
    inv = (
        await client.post(
            "/v1/invitations", json={"email": f"{uid}@example.org", "role": role}, headers=inviter
        )
    ).json()
    r = await client.post("/v1/invitations/accept", json={"token": inv["token"]}, headers=person)
    assert r.status_code == 200, r.text


async def test_the_app_role_of_the_suite_cannot_bypass_rls():
    """Every isolation test is only worth something if it talks as the application role."""
    engine = create_async_engine(APP)
    try:
        async with engine.connect() as conn:
            row = (
                await conn.execute(
                    text(
                        "SELECT current_user, rolsuper, rolbypassrls FROM pg_roles "
                        "WHERE rolname = current_user"
                    )
                )
            ).one()
    finally:
        await engine.dispose()
    assert row == ("lightwake_app", False, False)


async def test_a_member_removed_from_the_workspace_a_session_acts_in_loses_it(client, multi):
    from lightwake_api import auth

    one, two, _, first, second = await _owner_of_two(client, "rm1")
    bob = await _login("rm1b", role="viewer")  # a viewer of the default workspace
    await client.get("/v1/me", headers=bob)
    await _invite_and_accept(client, two, bob, "rm1b", "editor")  # and an editor of the second
    secret = (await client.post("/v1/projects", json={"title": "W2 secret"}, headers=two)).json()
    me = (await client.get("/v1/me", headers=bob)).json()
    assert me["workspace"]["id"] == second and me["role"] == "editor"
    assert (await client.get(f"/v1/projects/{secret['slug']}", headers=bob)).status_code == 200

    gone = await _member_id(client, two, "rm1b@example.org")
    assert (await client.delete(f"/v1/members/{gone}", headers=two)).status_code == 204
    auth._cache.clear()  # what the access event, or at worst the 15 s expiry, does
    me = (await client.get("/v1/me", headers=bob)).json()
    assert me["workspace"]["id"] == first and me["role"] == "viewer"  # the choice was only a hint
    assert (await client.get(f"/v1/projects/{secret['slug']}", headers=bob)).status_code == 404
    assert (
        await client.post("/v1/workspaces/active", json={"workspace_id": second}, headers=bob)
    ).status_code == 403


async def test_a_person_removed_from_their_only_workspace_is_out_not_moved_elsewhere(client, multi):
    from lightwake_api import auth

    one, two, _, first, second = await _owner_of_two(client, "rm2")
    cleo = await _login("rm2c")  # no membership at all
    inv = (
        await client.post(
            "/v1/invitations", json={"email": "rm2c@example.org", "role": "editor"}, headers=two
        )
    ).json()
    me = (await client.get("/v1/me", headers={**cleo, "X-Invitation": inv["token"]})).json()
    assert me["workspace"]["id"] == second  # joined only the one that invited her
    gone = await _member_id(client, two, "rm2c@example.org")
    assert (await client.delete(f"/v1/members/{gone}", headers=two)).status_code == 204
    auth._cache.clear()
    assert (await client.get("/v1/me", headers=cleo)).status_code == 403
    assert (await client.get("/v1/workspaces", headers=cleo)).status_code == 403


async def test_a_text_plain_post_with_the_cookie_cannot_switch_workspace(client, multi):
    """A cross-site form can send a `text/plain` body with the cookie of the victim: it must be
    parsed as nothing, and the session must not move."""
    one, two, _, first, second = await _owner_of_two(client, "csrf1")
    token = two["Authorization"].removeprefix("Bearer ")
    client.cookies.set("better-auth.session_token", f"{token}.signature")
    try:
        for content_type in (
            "text/plain",
            "application/x-www-form-urlencoded",
            "multipart/form-data",
        ):
            r = await client.post(
                "/v1/workspaces/active",
                content=f'{{"workspace_id": "{first}"}}',
                headers={"content-type": content_type},
            )
            assert r.status_code in (400, 415, 422), (content_type, r.status_code)
        me = await client.get("/v1/me")
    finally:
        client.cookies.clear()
    assert me.json()["workspace"]["id"] == second


async def test_a_switch_tells_every_replica_to_forget_the_old_workspace(client, multi):
    """The 15 s actor cache of the OTHER replicas is cut by an access event for the workspace the
    person leaves (the live hub drops every cached actor when it hears it)."""
    import asyncpg

    one, two, _, first, second = await _owner_of_two(client, "ntf1")
    heard: list[str] = []
    conn = await asyncpg.connect(OWNER.replace("+asyncpg", ""))
    try:
        await conn.add_listener(live.CHANNEL, lambda *a: heard.append(a[3]))
        r = await client.post("/v1/workspaces/active", json={"workspace_id": first}, headers=two)
        assert r.status_code == 200, r.text
        for _ in range(50):
            if heard:
                break
            await asyncio.sleep(0.05)
    finally:
        await conn.close()
    import json

    events = [json.loads(h) for h in heard]
    revoked = [e for e in events if e["kind"] == live.ACCESS_REVOKED]
    assert [e["ws"] for e in revoked] == [second]  # the one that was left, nothing else


async def test_a_personal_token_stays_in_the_workspace_it_was_made_in(client, multi):
    from lightwake_api import auth

    one, two, _, first, second = await _owner_of_two(client, "tk1")
    cy = await _login("tk1c", role="viewer")  # a viewer of the default workspace
    await client.get("/v1/me", headers=cy)
    minted = await client.post("/v1/settings/mcp-tokens", json={"name": "Mac"}, headers=cy)
    token = minted.json()["token"]
    await _invite_and_accept(client, two, cy, "tk1c", "editor")  # cy's session moves to the second
    assert (await client.get("/v1/me", headers=cy)).json()["workspace"]["id"] == second
    who = (
        await client.get("/v1/runner/whoami", headers={"Authorization": f"Bearer {token}"})
    ).json()
    assert who == {"role": "viewer", "workspace_id": first}  # not the session's workspace or role

    gone = await _member_id(client, one, "tk1c@example.org")
    assert (await client.delete(f"/v1/members/{gone}", headers=one)).status_code == 204
    r = await client.get("/v1/runner/whoami", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 401  # leaving that workspace ends it, though cy is still in the other
    auth._cache.clear()
    assert (await client.get("/v1/me", headers=cy)).json()["role"] == "editor"


async def _capture_grant(
    uid: str, workspace_id: str, scope: str = mcp_oauth.CAPTURE
) -> tuple[str, str]:
    from lightwake_domain.persistence.oauth_models import McpOAuthClient, McpOAuthGrant

    engine = create_async_engine(OWNER)
    try:
        async with AsyncSession(engine) as s, s.begin():
            c = McpOAuthClient(client_name="clipper", redirect_uris=["https://x.test/cb"])
            s.add(c)
            await s.flush()
            g = McpOAuthGrant(
                workspace_id=uuid.UUID(workspace_id),
                client_id=c.id,
                user_id=uid,
                scope=scope,
            )
            s.add(g)
            await s.flush()
            jwt = oauth_tokens.sign(
                SECRET.encode(),
                issuer=BASE,
                audience=(
                    oauth_tokens.mobile_audience(BASE)
                    if scope == mcp_oauth.MOBILE
                    else oauth_tokens.capture_audience(BASE)
                ),
                ttl=900,
                user_id=uid,
                scopes=[scope],
                grant_id=g.id,
                client_id=str(c.id),
            )
            return str(g.id), jwt
    finally:
        await engine.dispose()


async def test_a_capture_grant_stays_in_its_workspace_and_is_invisible_from_the_other(
    client, multi
):
    from lightwake_api import auth, capture_auth

    one, two, _, first, second = await _owner_of_two(client, "cp1")
    zed = await _login("cp1z", role="editor")  # an editor of the default workspace
    await client.get("/v1/me", headers=zed)
    grant_id, jwt = await _capture_grant("cp1z", first)
    await client.post("/v1/projects", json={"title": "Only in the first"}, headers=one)
    await client.post("/v1/projects", json={"title": "Only in the second"}, headers=two)
    await _invite_and_accept(client, two, zed, "cp1z", "editor")
    assert (await client.get("/v1/me", headers=zed)).json()["workspace"]["id"] == second

    # the session now acts in the second: the first one's grant is neither listed nor revocable
    assert (await client.get("/v1/capture-grants", headers=zed)).json() == []
    assert (await client.delete(f"/v1/capture-grants/{grant_id}", headers=zed)).status_code == 404
    # the token still captures into the first, whatever the session says
    targets = await client.get("/v1/captures/targets", headers={"Authorization": f"Bearer {jwt}"})
    titles = [p["title"] for p in targets.json()["projects"]]
    assert "Only in the first" in titles and "Only in the second" not in titles, titles

    gone = await _member_id(client, one, "cp1z@example.org")
    assert (await client.delete(f"/v1/members/{gone}", headers=one)).status_code == 204
    capture_auth.drop_cached()
    auth._cache.clear()
    r = await client.get("/v1/captures/targets", headers={"Authorization": f"Bearer {jwt}"})
    assert r.status_code == 401  # no longer a member of THAT workspace; the other one is no help


async def test_a_mobile_grant_acts_in_its_workspace_with_the_role_the_person_has_there(
    client, multi
):
    """ADR-049: the app's token belongs to one workspace and to the person's role in THAT one,
    whatever the web session is doing in another."""
    from lightwake_api import auth, capture_auth

    one, two, _, first, second = await _owner_of_two(client, "mb1")
    bob = await _login("mb1b", role="viewer")  # a viewer of the default workspace
    await client.get("/v1/me", headers=bob)
    await _invite_and_accept(client, two, bob, "mb1b", "editor")  # and an editor of the second
    mine = (await client.post("/v1/projects", json={"title": "Mobile first"}, headers=one)).json()
    theirs = (
        await client.post("/v1/projects", json={"title": "Mobile second"}, headers=two)
    ).json()
    _, jwt = await _capture_grant("mb1b", first, mcp_oauth.MOBILE)
    app = {"Authorization": f"Bearer {jwt}"}

    # the web session of bob acts in the second workspace as an editor; the token in the first
    assert (await client.get("/v1/me", headers=bob)).json()["workspace"]["id"] == second
    listed = await client.get("/v1/mobile/projects", headers=app)
    titles = [p["title"] for p in listed.json()]
    assert "Mobile first" in titles and "Mobile second" not in titles, titles
    spaces = (await client.get("/v1/mobile/workspaces", headers=app)).json()
    assert {(w["id"], w["connected"], w["role"]) for w in spaces} == {
        (first, True, "viewer"),
        (second, False, "editor"),
    }
    # the second workspace's project does not exist for the first one's token, by slug or by id
    for ref in (theirs["slug"], theirs["id"]):
        r = await client.get(f"/v1/mobile/projects/{ref}/notes", headers=app)
        assert r.status_code == 404, ref
        r = await client.get(f"/v1/mobile/projects/{ref}/sketches", headers=app)
        assert r.status_code == 404, ref
    # and in the first one he is only a viewer (his role there, not his editor role in the other):
    # he reads and never writes, even into the project the session could write to elsewhere
    assert (await client.get(f"/v1/mobile/projects/{mine['slug']}/notes", headers=app)).json() == []
    for ref in (mine["slug"], theirs["slug"]):
        r = await client.post(f"/v1/mobile/projects/{ref}/notes", json={"text": "x"}, headers=app)
        assert r.status_code == 403, ref
    await _sql("DELETE FROM mcp_oauth_grants WHERE user_id = 'mb1b'")
    capture_auth.drop_cached()
    auth._cache.clear()
    assert (await client.get("/v1/mobile/projects", headers=app)).status_code == 401


async def test_only_a_fresh_owner_row_may_create_a_workspace(client, multi):
    """The cached actor says owner for up to 15 s after a demotion: the row decides."""
    from lightwake_api import auth

    ana = await _login("fr1", role="owner")
    await client.get("/v1/me", headers=ana)  # caches an owner actor
    await _sql("UPDATE members SET role = 'viewer' WHERE user_id = 'fr1'")
    # (another owner exists in the instance, so the demotion is legitimate)
    r = await client.post("/v1/workspaces", json={"name": "Sneaky"}, headers=ana)
    assert r.status_code == 403
    auth._cache.clear()
