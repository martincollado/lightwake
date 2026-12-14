# SPDX-License-Identifier: AGPL-3.0-or-later
"""The native app's permission (ADR-049): the `lightwake:mobile` token, `/v1/mobile` and what a
mobile token may NOT reach.

Runs under the REAL per-project access rule (ADR-038), with tokens signed the way the MCP's
authorization server signs them. Database `lightwake_test_api_mobile`.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
import itertools
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_api import app_tokens, capture_auth, deps, ratelimit, space_key_auth
from lightwake_domain import oauth_tokens
from lightwake_domain.ratelimit import SlidingWindow
from lightwake_domain.services import mcp_oauth
from lightwake_domain.testing import database_urls

from .live_support import closes_with, make_member, running_client

OWNER, APP = database_urls("api", "mobile")
BASE = "https://lightwake.test"
SECRET = "mobile-test-secret-mobile-test-secret-0001"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"1" * 64
HEIC = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 64
MOBILE = mcp_oauth.MOBILE
_n = itertools.count(1)


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    with running_client(
        OWNER,
        APP,
        tmp_path_factory.mktemp("storage"),
        legacy_access=False,
        MCP_PUBLIC_URL=BASE,
        MCP_JWT_SECRET=SECRET,
    ) as c:
        yield c


@pytest.fixture(autouse=True)
def _fresh():
    ratelimit.reset()
    capture_auth.drop_cached()


def _sql(sql: str, **params):
    async def run():
        engine = create_async_engine(OWNER)
        try:
            async with engine.begin() as conn:
                result = await conn.execute(text(sql), params)
                return list(result.all()) if result.returns_rows else []
        finally:
            await engine.dispose()

    return asyncio.run(run())


def _editor(client, role="editor", **kw) -> dict[str, str]:
    return make_member(client, OWNER, role, next(_n), join=True, **kw)


def _uid(headers: dict[str, str]) -> str:
    return "u-" + headers["Authorization"].removeprefix("Bearer tok-")


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


async def _insert_grant(uid: str, scope: str, revoked: bool) -> tuple[uuid.UUID, str]:
    from sqlalchemy.ext.asyncio import AsyncSession

    from lightwake_domain.persistence.oauth_models import McpOAuthClient, McpOAuthGrant

    engine = create_async_engine(OWNER)
    try:
        async with AsyncSession(engine) as s, s.begin():
            ws = (await s.execute(text("SELECT id FROM workspaces"))).scalar_one()
            c = McpOAuthClient(
                client_name="Lightwake", redirect_uris=["lightwake://oauth/callback"]
            )
            s.add(c)
            await s.flush()
            g = McpOAuthGrant(
                workspace_id=ws,
                client_id=c.id,
                user_id=uid,
                scope=scope,
                revoked_at=datetime.now(UTC) if revoked else None,
            )
            s.add(g)
            await s.flush()
            return g.id, str(c.id)
    finally:
        await engine.dispose()


def _token(
    uid: str,
    *,
    scope: str = MOBILE,
    audience: str | None = None,
    revoked: bool = False,
    ttl: int = 900,
) -> str:
    gid, cid = asyncio.run(_insert_grant(uid, scope, revoked))
    return oauth_tokens.sign(
        SECRET.encode(),
        issuer=BASE,
        audience=audience or oauth_tokens.mobile_audience(BASE),
        ttl=ttl,
        user_id=uid,
        scopes=scope.split(),
        grant_id=gid,
        client_id=cid,
    )


def _app(client, role="editor", **kw) -> tuple[dict[str, str], dict[str, str]]:
    """A member (web headers) and their mobile token's headers."""
    h = _editor(client, role, **kw)
    return h, _bearer(_token(_uid(h)))


def _project(client, title: str, shots: int = 2, headers=None) -> dict:
    p = client.post("/v1/projects", json={"title": f"{title} {next(_n)}"}, headers=headers).json()
    if shots:
        rows = [{"code": f"1.{i + 1}", "what": f"Shot {i + 1}"} for i in range(shots)]
        r = client.put(f"/v1/projects/{p['slug']}/shots", json=rows, headers=headers)
        assert r.status_code == 200, r.text
    return p


def _site(client, slug: str, name: str, shot: str | None = None) -> None:
    made = client.post(f"/v1/projects/{slug}/locations", json={"name": name})
    assert made.status_code == 201, made.text
    if shot:
        r = client.put(f"/v1/projects/{slug}/locations/{made.json()['id']}/shots/{shot}", json={})
        assert r.status_code in (200, 201, 204), r.text


def _mobile(slug: str, path: str = "") -> str:
    return f"/v1/mobile/projects/{slug}{path}"


# ── Auth and scope ──────────────────────────────────────────────────────────


def test_the_mobile_token_reaches_the_app_routes(client):
    _, tok = _app(client)
    for path in ("/v1/mobile/workspaces", "/v1/mobile/projects", "/v1/captures/targets"):
        assert client.get(path, headers=tok).status_code == 200, path


def test_other_tokens_do_not_work_at_the_app_routes(client):
    h = _editor(client)
    uid = _uid(h)
    capture_aud = oauth_tokens.capture_audience(BASE)
    mcp_aud = oauth_tokens.mcp_audience(BASE)
    mobile_aud = oauth_tokens.mobile_audience(BASE)
    refused = {
        "capture token": (_token(uid, scope=mcp_oauth.CAPTURE, audience=capture_aud), 403),
        "mobile scope, capture audience": (_token(uid, audience=capture_aud), 403),
        "mcp token": (_token(uid, scope="lightwake:write", audience=mcp_aud), 401),
        "mobile audience without the scope": (
            _token(uid, scope="lightwake:write", audience=mobile_aud),
            403,
        ),
        "expired": (_token(uid, ttl=-10), 401),
        "revoked": (_token(uid, revoked=True), 401),
        "garbage": ("a.b.c", 401),
        "a web session": ("tok-" + h["Authorization"].removeprefix("Bearer tok-"), 401),
    }
    for name, (token, status) in refused.items():
        r = client.get("/v1/mobile/projects", headers=_bearer(token))
        assert r.status_code == status, (name, r.status_code, r.text)
    # a personal runner token is for the runner only
    minted = client.post("/v1/settings/mcp-tokens", json={"name": "Mac"}).json()["token"]
    assert client.get("/v1/mobile/projects", headers=_bearer(minted)).status_code == 401
    # the owner's own web session (no bearer at all) is not the app either
    assert client.get("/v1/mobile/projects").status_code == 401


def test_a_wrong_signature_is_refused(client):
    token = _token(_uid(_editor(client)))
    head, body, sig = token.split(".")
    assert (
        client.get(
            "/v1/mobile/projects", headers=_bearer(".".join([head, body, sig[::-1]]))
        ).status_code
        == 401
    )


def test_a_revoked_grant_stops_working_and_a_demoted_client_loses_the_scope(client):
    h = _editor(client)
    uid = _uid(h)
    token = _token(uid)
    assert client.get("/v1/mobile/projects", headers=_bearer(token)).status_code == 200
    _sql("UPDATE mcp_oauth_grants SET revoked_at = now() WHERE user_id = :u", u=uid)
    capture_auth.drop_cached()
    assert client.get("/v1/mobile/projects", headers=_bearer(token)).status_code == 401
    h2 = _editor(client)
    t2 = _bearer(_token(_uid(h2)))
    assert client.get("/v1/mobile/projects", headers=t2).status_code == 200
    _sql("UPDATE members SET role = 'client' WHERE user_id = :u", u=_uid(h2))
    capture_auth.drop_cached()
    assert client.get("/v1/mobile/projects", headers=t2).status_code == 401


def test_the_mobile_token_keeps_capturing_and_the_audit_says_mobile(client):
    h, tok = _app(client)
    project = _project(client, "Capture from the app", headers=h)
    me = client.get("/v1/me", headers=h).json()["email"]
    assert me
    r = client.post(
        "/v1/captures",
        data={"url": f"https://example.org/m-{next(_n)}", "client": "mobile", "project_id": ""},
        headers=tok,
    )
    assert r.status_code == 201, r.text
    mine = _sql("SELECT actor FROM audit_log WHERE action = 'reference.captured' ORDER BY at DESC")
    assert mine[0][0] == f"mobile:{_uid(h)}"
    assert (
        client.get(f"/v1/captures/targets?project={project['id']}", headers=tok).status_code == 200
    )


# ── What a mobile token must never reach ────────────────────────────────────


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


APP_DEPS = {capture_auth.mobile_actor, capture_auth.capture_actor}
#: a space key (F5b) is its own caller: `tests/test_space_keys.py` pins which routes depend on it
KEY_DEPS = {space_key_auth.space_key_auth}
SESSION_DEPS = {deps.current_actor, deps.current_session_user, deps.lenient_actor}
#: routes with no caller resolution at all: probes, the web's internal call (shared secret) and the
#: public client links (the link is the credential). A NEW route lands here or fails the walker.
PUBLIC = {
    ("GET", "/healthz"),
    ("POST", "/internal/auth/admission"),
    ("POST", "/internal/mail/magic-link"),
    ("GET", "/v1/share/{token}"),
    ("GET", "/v1/share/{token}/frames/{code}"),
    ("PUT", "/v1/share/{token}/shots/{code}"),
}


def _api_routes(client):
    for r in _flat(client.app.router.routes):
        dep = getattr(r, "dependant", None)
        methods = getattr(r, "methods", None)
        if dep is None or not methods:
            continue
        yield r, set(_calls(dep)), sorted(m for m in methods if m not in ("HEAD", "OPTIONS"))


def test_the_router_walker_only_the_allowlisted_routes_depend_on_the_app_tokens(client):
    app_routes = set()
    unclassified = []
    for r, calls, methods in _api_routes(client):
        if calls & APP_DEPS:
            app_routes |= {(m, r.path) for m in methods}
        elif not calls & (SESSION_DEPS | KEY_DEPS):
            unclassified += [(m, r.path) for m in methods if (m, r.path) not in PUBLIC]
    assert app_routes == app_tokens.MOBILE_ROUTES
    assert not unclassified, f"a route resolves nobody and is not listed as public: {unclassified}"
    assert {p for p in PUBLIC} == {
        (m, r.path)
        for r, calls, methods in _api_routes(client)
        if not calls & (APP_DEPS | SESSION_DEPS | KEY_DEPS)
        for m in methods
    }, "PUBLIC lists a route that does not exist"


def test_the_router_walker_every_other_route_refuses_a_mobile_token_with_403(client):
    token = _bearer(_token(_uid(_editor(client))))
    checked = 0
    for r, calls, methods in _api_routes(client):
        if calls & APP_DEPS or not calls & SESSION_DEPS:
            continue
        path = r.path
        for name in r.param_convertors:
            path = path.replace("{" + name + "}", str(uuid.uuid4()))
            path = path.replace("{" + name + ":path}", str(uuid.uuid4()))
        for method in methods:
            res = client.request(method, path, headers=token)
            assert res.status_code == 403, (method, r.path, res.status_code, res.text[:200])
            assert "Lightwake app" in res.text, (method, r.path)
            checked += 1
    assert checked > 150  # the whole API, not a sample
    # websocket routes resolve the caller in their body: every one must close as forbidden too
    from lightwake_api.live.hub import CLOSE_FORBIDDEN

    sockets = _websocket_paths(client)
    assert sockets == {"/v1/projects/{ref}/live"}, "a new websocket route needs its walker case"
    for path in sockets:
        ref = path.split("/")[3]  # the project segment: any value, the caller is refused first
        assert ref == "{ref}"
        assert closes_with(client, "any", token) == CLOSE_FORBIDDEN


def _websocket_paths(client) -> set[str]:
    out = set()
    for r in _flat(client.app.router.routes):
        if getattr(r, "methods", None):
            continue
        route = getattr(r, "starlette_route", None) or r
        if type(route).__name__.endswith("WebSocketRoute"):
            out.add(route.path)
    return out


def test_a_mobile_token_does_not_pass_the_route_allowlist_on_the_captures_router_either(
    client, monkeypatch
):
    token = _bearer(_token(_uid(_editor(client))))
    assert client.get("/v1/captures/targets", headers=token).status_code == 200
    # if an allowlist entry disappears, the app dependency itself fails closed (403)
    monkeypatch.setattr(
        app_tokens,
        "MOBILE_ROUTES",
        frozenset(r for r in app_tokens.MOBILE_ROUTES if r != ("GET", "/v1/captures/targets")),
    )
    capture_auth.drop_cached()
    assert client.get("/v1/captures/targets", headers=token).status_code == 403
    assert client.get("/v1/mobile/projects", headers=token).status_code == 200


def test_the_app_never_acts_above_an_editor_and_account_routes_stay_shut(client):
    _, tok = _app(client)
    for method, path in (
        ("GET", "/v1/me"),
        ("GET", "/v1/members"),
        ("POST", "/v1/projects"),
        ("DELETE", f"/v1/projects/{uuid.uuid4()}"),
        ("GET", "/v1/settings/mcp-tokens"),
        ("GET", "/v1/capture-grants"),
        ("DELETE", "/v1/me"),
    ):
        assert client.request(method, path, headers=tok).status_code == 403, (method, path)


# ── Projects, shots and sites ───────────────────────────────────────────────


def test_the_person_sees_their_workspace_and_only_their_projects(client):
    owner_project = _project(client, "Owners only")
    h_in, tok_in = _app(client, project_id=owner_project["id"], project_role="editor")
    _, tok_out = _app(client)  # an editor of the workspace, member of no project
    seen = client.get("/v1/mobile/projects", headers=tok_in).json()
    mine = next(p for p in seen if p["id"] == owner_project["id"])
    assert mine["slug"] == owner_project["slug"] and mine["role"] == "editor" and mine["can_write"]
    assert set(mine) == {"id", "slug", "title", "kind", "status", "role", "can_write", "updated_at"}
    assert owner_project["id"] not in {
        p["id"] for p in client.get("/v1/mobile/projects", headers=tok_out).json()
    }
    # a project the person does not see does not exist for them
    for path in ("/shots", "/sites", "/notes", "/sketches"):
        assert (
            client.get(_mobile(owner_project["slug"], path), headers=tok_out).status_code == 404
        ), path
    ws = client.get("/v1/mobile/workspaces", headers=tok_in).json()
    assert len(ws) == 1 and ws[0]["connected"] is True and ws[0]["role"] == "editor"
    assert set(ws[0]) == {"id", "name", "role", "connected", "project_count"}


def test_a_viewer_reads_but_cannot_write(client):
    p = _project(client, "Read only")
    _, tok = _app(client, "viewer", project_id=p["id"], project_role="viewer")
    assert client.get("/v1/mobile/projects", headers=tok).json()[0]["can_write"] is False
    for path in ("/shots", "/sites", "/notes", "/sketches"):
        assert client.get(_mobile(p["slug"], path), headers=tok).status_code == 200, path
    note = client.post(_mobile(p["slug"], "/notes"), json={"text": "no"}, headers=tok)
    assert note.status_code == 403
    assert client.post(_mobile(p["slug"], "/sketches"), json={}, headers=tok).status_code == 403
    assert (
        client.post(
            _mobile(p["slug"], "/photos"), files={"file": ("a.png", PNG, "image/png")}, headers=tok
        ).status_code
        == 403
    )
    # and captures need an editor too
    assert client.post("/v1/captures", data={"text": "x"}, headers=tok).status_code == 403


def test_an_editor_of_the_workspace_who_only_views_the_project_cannot_write_there(client):
    p = _project(client, "Project viewer")
    _, tok = _app(client, "editor", project_id=p["id"], project_role="viewer")
    assert client.get(_mobile(p["slug"], "/notes"), headers=tok).status_code == 200
    assert (
        client.post(_mobile(p["slug"], "/notes"), json={"text": "x"}, headers=tok).status_code
        == 403
    )


def test_a_viewer_cannot_change_or_delete_what_exists(client):
    p = _project(client, "Viewer edits")
    _, ed = _app(client, project_id=p["id"], project_role="editor")
    _, ro = _app(client, "viewer", project_id=p["id"], project_role="viewer")
    note = client.post(_mobile(p["slug"], "/notes"), json={"text": "a"}, headers=ed).json()
    sketch = client.post(_mobile(p["slug"], "/sketches"), json={}, headers=ed).json()
    patch = client.patch(_mobile(p["slug"], f"/notes/{note['id']}"), json={"text": "b"}, headers=ro)
    assert patch.status_code == 403
    assert client.delete(_mobile(p["slug"], f"/notes/{note['id']}"), headers=ro).status_code == 403
    put = client.put(_mobile(p["slug"], f"/sketches/{sketch['id']}"), json={"v": 1}, headers=ro)
    assert put.status_code == 403
    assert client.get(_mobile(p["slug"], "/notes"), headers=ro).json()[0]["text"] == "a"


def test_proposal_ghosts_are_not_notes_or_sketches_and_other_keys_survive_a_patch(client):
    p = _project(client, "Ghosts")
    _, tok = _app(client, project_id=p["id"], project_role="editor")
    note = client.post(_mobile(p["slug"], "/notes"), json={"text": "real"}, headers=tok).json()
    sketch = client.post(_mobile(p["slug"], "/sketches"), json={}, headers=tok).json()
    # another writer's key on the note survives a patch from the app
    _sql(
        'UPDATE canvas_nodes SET content = content || \'{"color": "amber"}\'::jsonb WHERE id = :i',
        i=note["id"],
    )
    client.patch(_mobile(p["slug"], f"/notes/{note['id']}"), json={"text": "edited"}, headers=tok)
    kept = _sql("SELECT content FROM canvas_nodes WHERE id = :i", i=note["id"])[0][0]
    assert kept == {"text": "edited", "color": "amber"}
    # a node that is only a proposal's ghost is neither listed nor reachable
    _sql(
        "INSERT INTO proposals(id, workspace_id, project_id, request, summary, changes, origin, context, criteria, status) "
        "SELECT gen_random_uuid(), workspace_id, project_id, 'x', 's', '[]'::jsonb, 'canvas', '{}'::jsonb, '[]'::jsonb, 'pending' "
        "FROM canvases WHERE project_id = :p LIMIT 1",
        p=p["id"],
    )
    _sql(
        "UPDATE canvas_nodes SET proposal_id = (SELECT id FROM proposals WHERE project_id = :p LIMIT 1) "
        "WHERE id IN (:a, :b)",
        p=p["id"],
        a=note["id"],
        b=sketch["id"],
    )
    assert client.get(_mobile(p["slug"], "/notes"), headers=tok).json() == []
    assert client.get(_mobile(p["slug"], "/sketches"), headers=tok).json() == []
    assert (
        client.patch(
            _mobile(p["slug"], f"/notes/{note['id']}"), json={"text": "z"}, headers=tok
        ).status_code
        == 404
    )
    assert (
        client.put(
            _mobile(p["slug"], f"/sketches/{sketch['id']}"), json={"v": 1}, headers=tok
        ).status_code
        == 404
    )


def test_shots_and_sites(client):
    p = _project(client, "Shots and sites", shots=3)
    _site(client, p["slug"], "Playa", "1.2")
    _site(client, p["slug"], "Faro")
    _, tok = _app(client, project_id=p["id"], project_role="editor")
    shots = client.get(_mobile(p["slug"], "/shots"), headers=tok).json()
    assert [s["code"] for s in shots] == ["1.1", "1.2", "1.3"]
    assert set(shots[0]) == {"id", "code", "part", "what", "reality", "frame_asset_id", "site_ids"}
    sites = client.get(_mobile(p["slug"], "/sites"), headers=tok).json()
    assert [s["name"] for s in sites] == ["Faro", "Playa"]
    assert set(sites[0]) == {
        "id",
        "name",
        "lat",
        "lon",
        "timezone",
        "map_query",
        "access",
        "notes",
        "shots",
    }
    playa = next(s for s in sites if s["name"] == "Playa")
    assert playa["shots"] == ["1.2"] and shots[1]["site_ids"] == [playa["id"]]
    # by id too
    by_id = client.get(_mobile(p["id"], "/shots"), headers=tok)
    assert by_id.status_code == 200 and len(by_id.json()) == 3


# ── Notes ───────────────────────────────────────────────────────────────────


def _ids(client, slug, tok):
    shots = {s["code"]: s["id"] for s in client.get(_mobile(slug, "/shots"), headers=tok).json()}
    sites = {s["name"]: s["id"] for s in client.get(_mobile(slug, "/sites"), headers=tok).json()}
    return shots, sites


def _photo(client, slug, tok, data=PNG, name="p.png") -> dict:
    r = client.post(
        _mobile(slug, "/photos"),
        files={"file": (name, data, "application/octet-stream")},
        headers=tok,
    )
    assert r.status_code == 201, r.text
    return r.json()


def test_notes_are_created_listed_updated_and_deleted(client):
    p = _project(client, "Notes")
    h, tok = _app(client, project_id=p["id"], project_role="editor")
    shots, sites = _ids(client, p["slug"], tok)
    _site(client, p["slug"], "Playa")
    shots, sites = _ids(client, p["slug"], tok)
    assert client.get(_mobile(p["slug"], "/notes"), headers=tok).json() == []

    photo = _photo(client, p["slug"], tok)
    created = client.post(
        _mobile(p["slug"], "/notes"),
        json={
            "text": "  Luz dura a las 12  ",
            "shot_id": shots["1.1"],
            "site_id": sites["Playa"],
            "photo_asset_id": photo["asset_id"],
        },
        headers=tok,
    )
    assert created.status_code == 201, created.text
    note = created.json()
    assert note["text"] == "Luz dura a las 12" and note["shot_code"] == "1.1"
    assert note["site_name"] == "Playa" and note["photo_asset_id"] == photo["asset_id"]
    assert set(note) == {
        "id", "canvas", "text", "shot_id", "shot_code", "site_id", "site_name",
        "photo_asset_id", "asset_ids", "tags", "pinned", "created_at", "updated_at",
    }  # fmt: skip
    assert (
        note["asset_ids"] == [photo["asset_id"]] and note["tags"] == [] and note["pinned"] is False
    )
    plain = client.post(
        _mobile(p["slug"], "/notes"), json={"text": "Solo texto"}, headers=tok
    ).json()
    assert plain["shot_id"] is None and plain["photo_asset_id"] is None

    listed = client.get(_mobile(p["slug"], "/notes"), headers=tok).json()
    assert [n["text"] for n in listed] == ["Luz dura a las 12", "Solo texto"]

    # the web sees them too, as notes on the canvas, with the text first
    view = client.get(f"/v1/projects/{p['slug']}/canvas").json()
    stored = next(n for n in view["nodes"] if n["id"] == note["id"])
    assert stored["kind"] == "note" and stored["content"]["text"] == "Luz dura a las 12"
    assert stored["ref"] is None and stored["data"] is None  # a note is never a shot's card

    patched = client.patch(
        _mobile(p["slug"], f"/notes/{note['id']}"),
        json={"text": "Mejor a las 8", "site_id": None},
        headers=tok,
    ).json()
    assert patched["text"] == "Mejor a las 8" and patched["site_id"] is None
    assert patched["shot_code"] == "1.1" and patched["photo_asset_id"] == photo["asset_id"]
    cleared = client.patch(
        _mobile(p["slug"], f"/notes/{note['id']}"),
        json={"shot_id": None, "photo_asset_id": None, "text": "x"},
        headers=tok,
    ).json()
    assert cleared["shot_id"] is None and cleared["photo_asset_id"] is None

    assert (
        client.delete(_mobile(p["slug"], f"/notes/{plain['id']}"), headers=tok).status_code == 204
    )
    assert [n["id"] for n in client.get(_mobile(p["slug"], "/notes"), headers=tok).json()] == [
        note["id"]
    ]
    assert (
        client.delete(_mobile(p["slug"], f"/notes/{plain['id']}"), headers=tok).status_code == 404
    )
    # the audit trail names the app and the person
    actors = {
        r[0]
        for r in _sql(
            "SELECT actor FROM audit_log WHERE action IN "
            "('canvas.nodes_added','canvas.note_updated','canvas.node_removed')"
        )
    }
    assert f"mobile:{_uid(h)}" in actors


def test_a_note_needs_text_or_a_photo_and_validates_its_links(client):
    p, other = _project(client, "Links"), _project(client, "Other project")
    _, mine = _app(client, project_id=p["id"], project_role="editor")
    _, theirs = _app(client, project_id=other["id"], project_role="editor")
    other_shots, _ = _ids(client, other["slug"], theirs)
    other_photo = _photo(client, other["slug"], theirs)
    base = _mobile(p["slug"], "/notes")
    assert client.post(base, json={}, headers=mine).status_code == 422
    assert client.post(base, json={"text": "   "}, headers=mine).status_code == 422
    assert client.post(base, json={"text": "x" * 20001}, headers=mine).status_code == 422
    assert client.post(base, json={"text": "x", "extra": 1}, headers=mine).status_code == 422
    # another project's shot, a missing shot and another project's photo do not exist here
    for body in (
        {"text": "x", "shot_id": other_shots["1.1"]},
        {"text": "x", "shot_id": str(uuid.uuid4())},
        {"text": "x", "site_id": str(uuid.uuid4())},
        {"text": "x", "photo_asset_id": other_photo["asset_id"]},
        {"photo_asset_id": str(uuid.uuid4())},
    ):
        assert client.post(base, json=body, headers=mine).status_code == 404, body
    # a photo-only note is fine; its text may be empty
    photo = _photo(client, p["slug"], mine)
    ok = client.post(base, json={"photo_asset_id": photo["asset_id"]}, headers=mine)
    assert ok.status_code == 201 and ok.json()["text"] == ""
    # and clearing the photo of a note with no text is refused
    r = client.patch(f"{base}/{ok.json()['id']}", json={"photo_asset_id": None}, headers=mine)
    assert r.status_code == 422


def test_a_note_belongs_to_one_project_and_only_notes_are_notes(client):
    a, b = _project(client, "Project A"), _project(client, "Project B")
    _, ta = _app(client, project_id=a["id"], project_role="editor")
    _, tb = _app(client, project_id=b["id"], project_role="editor")
    note = client.post(_mobile(a["slug"], "/notes"), json={"text": "A"}, headers=ta).json()
    sketch = client.post(_mobile(a["slug"], "/sketches"), json={}, headers=ta).json()
    # b's person cannot touch it through b (404: that project's note list does not hold it)
    assert (
        client.patch(
            _mobile(b["slug"], f"/notes/{note['id']}"), json={"text": "x"}, headers=tb
        ).status_code
        == 404
    )
    assert client.delete(_mobile(b["slug"], f"/notes/{note['id']}"), headers=tb).status_code == 404
    # nor through a, which they do not see
    assert (
        client.patch(
            _mobile(a["slug"], f"/notes/{note['id']}"), json={"text": "x"}, headers=tb
        ).status_code
        == 404
    )
    # a sketch is not a note, and a note is not a sketch
    assert (
        client.delete(_mobile(a["slug"], f"/notes/{sketch['id']}"), headers=ta).status_code == 404
    )
    assert (
        client.put(
            _mobile(a["slug"], f"/sketches/{note['id']}"), json={"v": 1}, headers=ta
        ).status_code
        == 404
    )
    assert client.get(_mobile(a["slug"], f"/sketches/{note['id']}"), headers=ta).status_code == 404


def test_notes_listing_never_creates_a_canvas(client):
    p = _project(client, "No canvas yet", shots=0)
    _, tok = _app(client, "viewer", project_id=p["id"], project_role="viewer")
    assert client.get(_mobile(p["slug"], "/notes"), headers=tok).json() == []
    assert client.get(_mobile(p["slug"], "/sketches"), headers=tok).json() == []
    assert _sql("SELECT count(*) FROM canvases WHERE project_id = :p", p=p["id"])[0][0] == 0


# ── Photos ──────────────────────────────────────────────────────────────────


def test_photo_upload_is_checked_by_its_bytes_and_served_back_only_for_the_project(client):
    p, other = _project(client, "Photos"), _project(client, "Photos elsewhere")
    _, tok = _app(client, project_id=p["id"], project_role="editor")
    _, tok2 = _app(client, project_id=other["id"], project_role="editor")
    for data, mime in ((PNG, "image/png"), (JPEG, "image/jpeg"), (HEIC, "image/heic")):
        got = _photo(client, p["slug"], tok, data)
        assert got["mime"] == mime and got["bytes"] == len(data)
    bad = client.post(
        _mobile(p["slug"], "/photos"),
        files={"file": ("x.html", b"<script>", "image/png")},
        headers=tok,
    )
    assert bad.status_code == 422
    photo = _photo(client, p["slug"], tok, PNG)
    served = client.get(_mobile(p["slug"], f"/images/{photo['asset_id']}"), headers=tok)
    assert served.status_code == 200 and served.content == PNG
    assert served.headers["content-security-policy"] == "sandbox"
    # not through another project, not for someone who does not see this one
    assert (
        client.get(_mobile(other["slug"], f"/images/{photo['asset_id']}"), headers=tok2).status_code
        == 404
    )
    assert (
        client.get(_mobile(p["slug"], f"/images/{photo['asset_id']}"), headers=tok2).status_code
        == 404
    )
    # a file of the project that is not an image of a note or a shot (a PDF export, say) is not served
    pdf = client.post(
        f"/v1/projects/{p['slug']}/assets",
        files={"file": ("a.pdf", b"%PDF-1.4 x", "application/pdf")},
    ).json()
    assert client.get(_mobile(p["slug"], f"/images/{pdf['id']}"), headers=tok).status_code == 404
    # an image of kind FILE is not a note photo either, and cannot be attached as one
    img = client.post(
        f"/v1/projects/{p['slug']}/assets",
        files={"file": ("a.png", PNG, "image/png")},
        data={"kind": "file"},
    ).json()
    assert client.get(_mobile(p["slug"], f"/images/{img['id']}"), headers=tok).status_code == 404
    r = client.post(_mobile(p["slug"], "/notes"), json={"photo_asset_id": img["id"]}, headers=tok)
    assert r.status_code == 404
    # a shot's frame is shown
    frame = client.post(
        f"/v1/projects/{p['slug']}/assets",
        files={"file": ("f.png", PNG, "image/png")},
        data={"kind": "frame"},
    ).json()
    assert client.get(_mobile(p["slug"], f"/images/{frame['id']}"), headers=tok).status_code == 200


def test_photo_size_limit(client, monkeypatch):
    from lightwake_domain.services import mobile

    p = _project(client, "Big photo")
    _, tok = _app(client, project_id=p["id"], project_role="editor")
    monkeypatch.setattr(mobile, "MAX_PHOTO_BYTES", 100)
    r = client.post(
        _mobile(p["slug"], "/photos"),
        files={"file": ("a.png", PNG + b"0" * 200, "image/png")},
        headers=tok,
    )
    assert r.status_code == 413 and r.json()["code"] == "too_large"


# ── Sketches ────────────────────────────────────────────────────────────────

DRAWING = {
    "v": 1,
    "h": 600,
    "title": "Encuadre",
    "strokes": [{"c": "fg", "w": 4, "p": [10, 10, 50, 20, 30, 60]}],
}


def test_sketches_are_created_listed_and_saved_last_write_wins(client):
    p = _project(client, "Sketches")
    h, tok = _app(client, project_id=p["id"], project_role="editor")
    empty = client.post(_mobile(p["slug"], "/sketches"), json={}, headers=tok)
    assert empty.status_code == 201, empty.text
    assert empty.json()["content"] == {"v": 1, "h": 750, "title": "", "strokes": []}
    drawn = client.post(
        _mobile(p["slug"], "/sketches"), json={"content": DRAWING}, headers=tok
    ).json()
    assert drawn["content"]["title"] == "Encuadre"

    listed = client.get(_mobile(p["slug"], "/sketches"), headers=tok).json()
    assert [s["id"] for s in listed] == [empty.json()["id"], drawn["id"]]
    assert listed[1]["content"]["strokes"][0]["p"] == [10, 10, 50, 20, 30, 60]
    light = client.get(_mobile(p["slug"], "/sketches?content=false"), headers=tok).json()
    assert all("content" not in s for s in light)
    assert (
        client.get(_mobile(p["slug"], f"/sketches/{drawn['id']}"), headers=tok).json()["content"][
            "h"
        ]
        == 600
    )

    first = {**DRAWING, "title": "uno"}
    second = {**DRAWING, "title": "dos", "strokes": []}
    for body in (first, second):
        r = client.put(_mobile(p["slug"], f"/sketches/{drawn['id']}"), json=body, headers=tok)
        assert r.status_code == 200, r.text
    final = client.get(_mobile(p["slug"], f"/sketches/{drawn['id']}"), headers=tok).json()
    assert final["content"]["title"] == "dos" and final["content"]["strokes"] == []
    # the web's canvas reads the same row
    web = next(
        n
        for n in client.get(f"/v1/projects/{p['slug']}/canvas").json()["nodes"]
        if n["id"] == drawn["id"]
    )
    assert web["kind"] == "sketch" and web["content"]["title"] == "dos"
    assert f"mobile:{_uid(h)}" in {
        r[0] for r in _sql("SELECT actor FROM audit_log WHERE action = 'canvas.sketch_updated'")
    }


def test_a_whole_save_from_an_older_app_keeps_the_stroke_tools(client):
    p = _project(client, "Tools")
    _, tok = _app(client, project_id=p["id"], project_role="editor")
    marker = {"c": "info", "w": 12, "p": [10, 10, 50, 200, 10, 50], "t": "highlighter"}
    node = client.post(
        _mobile(p["slug"], "/sketches"),
        json={"content": {**DRAWING, "strokes": [marker]}},
        headers=tok,
    ).json()
    assert node["content"]["strokes"] == [marker]
    # an app that does not know `t` loaded the stroke without it and saves the whole drawing
    plain = {k: v for k, v in marker.items() if k != "t"}
    pen = {"c": "fg", "w": 4, "p": [5, 5, 50, 9, 9, 50]}
    r = client.put(
        _mobile(p["slug"], f"/sketches/{node['id']}"),
        json={**DRAWING, "strokes": [plain, pen]},
        headers=tok,
    )
    assert r.status_code == 200, r.text
    assert r.json()["content"]["strokes"] == [marker, pen]


def test_invalid_sketches_are_refused_by_the_one_gate(client):
    p = _project(client, "Bad sketches")
    _, tok = _app(client, project_id=p["id"], project_role="editor")
    node = client.post(_mobile(p["slug"], "/sketches"), json={}, headers=tok).json()
    for bad in ({"v": 2}, {"v": 1, "strokes": [{"p": [5000, 1, 1]}]}, {"v": 1, "extra": True}, {}):
        r = client.put(_mobile(p["slug"], f"/sketches/{node['id']}"), json=bad, headers=tok)
        assert r.status_code == 422, bad
        assert (
            client.post(
                _mobile(p["slug"], "/sketches"), json={"content": bad}, headers=tok
            ).status_code
            == 422
        )
    assert (
        client.get(_mobile(p["slug"], f"/sketches/{node['id']}"), headers=tok).json()["content"][
            "strokes"
        ]
        == []
    )


def test_a_sketch_is_only_saved_through_its_own_project(client):
    a, b = _project(client, "Sketch A"), _project(client, "Sketch B")
    _, ta = _app(client, project_id=a["id"], project_role="editor")
    _, tb = _app(client, project_id=b["id"], project_role="editor")
    node = client.post(
        _mobile(a["slug"], "/sketches"), json={"content": DRAWING}, headers=ta
    ).json()
    # b's editor owns project b, and the node id is valid in the workspace: still not b's sketch
    assert (
        client.put(
            _mobile(b["slug"], f"/sketches/{node['id']}"), json={"v": 1}, headers=tb
        ).status_code
        == 404
    )
    assert (
        client.put(
            _mobile(a["slug"], f"/sketches/{node['id']}"), json={"v": 1}, headers=tb
        ).status_code
        == 404
    )
    assert client.get(_mobile(a["slug"], f"/sketches/{node['id']}"), headers=tb).status_code == 404
    assert (
        client.get(_mobile(a["slug"], f"/sketches/{node['id']}"), headers=ta).json()["content"][
            "title"
        ]
        == "Encuadre"
    )


def test_oversized_bodies_are_cut_before_they_are_parsed(client):
    p = _project(client, "Body limits")
    h, tok = _app(client, project_id=p["id"], project_role="editor")
    # a note is small (20000 characters, up to 128 KiB of JSON): 130 KiB is refused (413), and
    # before anyone is asked who calls
    big_note = {"text": "x" * (130 * 1024)}
    r = client.post(_mobile(p["slug"], "/notes"), json=big_note, headers=tok)
    assert r.status_code == 413, r.text
    assert client.post(_mobile(p["slug"], "/notes"), json=big_note).status_code == 413
    # a sketch may be up to 2 MiB, no more
    node = client.post(_mobile(p["slug"], "/sketches"), json={}, headers=tok).json()
    huge = {"v": 1, "title": "t" * (3 * 1024 * 1024)}
    r = client.put(_mobile(p["slug"], f"/sketches/{node['id']}"), json=huge, headers=tok)
    assert r.status_code == 413, r.text
    r = client.post(_mobile(p["slug"], "/sketches"), json={"content": huge}, headers=tok)
    assert r.status_code == 413
    # a photo may be 25 MiB; one past that and its framing is refused whole
    over = PNG + b"0" * (26 * 1024 * 1024)
    r = client.post(
        _mobile(p["slug"], "/photos"), files={"file": ("a.png", over, "image/png")}, headers=tok
    )
    assert r.status_code == 413, r.status_code
    # the limits do not touch a normal request
    assert (
        client.post(_mobile(p["slug"], "/notes"), json={"text": "ok"}, headers=tok).status_code
        == 201
    )
    assert _photo(client, p["slug"], tok)["asset_id"]


# ── Limits and permissions screen ───────────────────────────────────────────


def test_the_app_routes_are_rate_limited_per_person(client, monkeypatch):
    monkeypatch.setattr(
        ratelimit, "_window", SlidingWindow({"mobile_read": (3, 60.0), "mobile_write": (2, 60.0)})
    )
    p = _project(client, "Rate")
    _, tok = _app(client, project_id=p["id"], project_role="editor")
    codes = [client.get("/v1/mobile/projects", headers=tok).status_code for _ in range(5)]
    assert codes[:3] == [200, 200, 200] and codes[3:] == [429, 429]
    assert client.get("/v1/mobile/projects", headers=tok).headers["retry-after"]
    ratelimit.reset()
    monkeypatch.setattr(
        ratelimit,
        "_window",
        SlidingWindow({"mobile_read": (99, 60.0), "mobile_write": (2, 60.0)}),
    )
    writes = [
        client.post(_mobile(p["slug"], "/notes"), json={"text": f"n{i}"}, headers=tok).status_code
        for i in range(4)
    ]
    assert writes == [201, 201, 429, 429]
    _, other = _app(client)
    assert client.get("/v1/mobile/projects", headers=other).status_code == 200  # not throttled


def test_the_permissions_screen_lists_the_app_with_its_kind_and_revokes_it(client):
    h = _editor(client)
    uid = _uid(h)
    mobile_tok = _bearer(_token(uid))
    clipper = _token(uid, scope=mcp_oauth.CAPTURE, audience=oauth_tokens.capture_audience(BASE))
    _token(uid, scope="lightwake:write", audience=oauth_tokens.mcp_audience(BASE))  # a connector
    grants = client.get("/v1/capture-grants", headers=h).json()
    assert sorted((g["kind"], g["scope"]) for g in grants) == [
        ("capture", "lightwake:capture"),
        ("mobile", MOBILE),
    ]
    assert all(g["client_name"] == "Lightwake" for g in grants)
    assert client.get("/v1/mobile/projects", headers=mobile_tok).status_code == 200
    gid = next(g["id"] for g in grants if g["kind"] == "mobile")
    # the app's own token cannot manage permissions, a session can
    assert client.delete(f"/v1/capture-grants/{gid}", headers=mobile_tok).status_code == 403
    assert client.delete(f"/v1/capture-grants/{gid}", headers=h).status_code == 204
    assert client.get("/v1/mobile/projects", headers=mobile_tok).status_code == 401
    assert (
        client.get("/v1/captures/targets", headers=_bearer(clipper)).status_code == 200
    )  # untouched
    scopes = [
        r[0]
        for r in _sql(
            "SELECT detail->>'scope' FROM audit_log WHERE action = 'capture.grant_revoked'"
        )
    ]
    assert MOBILE in scopes


# ── Rich notes: tags, pin, photos, Markdown text, promote, parts ────────────


def test_a_note_carries_tags_pin_and_several_photos(client):
    p = _project(client, "Rich")
    _, tok = _app(client, project_id=p["id"], project_role="editor")
    base = _mobile(p["slug"], "/notes")
    one, two = _photo(client, p["slug"], tok), _photo(client, p["slug"], tok)
    made = client.post(
        base,
        json={
            "text": "# Título\n\n- [ ] pila\n\n**luz**",
            "tags": ["  Luz ", "dron", "luz", "DRON", "playa"],
            "pinned": True,
            "asset_ids": [two["asset_id"], one["asset_id"], two["asset_id"]],
        },
        headers=tok,
    )
    assert made.status_code == 201, made.text
    note = made.json()
    assert note["tags"] == ["Luz", "dron", "playa"] and note["pinned"] is True
    assert note["asset_ids"] == [two["asset_id"], one["asset_id"]]
    assert note["photo_asset_id"] == two["asset_id"]  # legacy field: the first photo
    stored = _sql("SELECT content FROM canvas_nodes WHERE id = :i", i=note["id"])[0][0]
    assert stored["tags"] == ["Luz", "dron", "playa"] and stored["pinned"] is True
    assert stored["assets"] == [two["asset_id"], one["asset_id"]] and "asset" not in stored
    assert client.get(base, headers=tok).json() == [note]

    url = f"{base}/{note['id']}"
    # a missing or null field changes nothing
    same = client.patch(url, json={"tags": None, "pinned": None, "asset_ids": None}, headers=tok)
    assert same.status_code == 200
    assert {k: same.json()[k] for k in ("tags", "pinned", "asset_ids")} == {
        k: note[k] for k in ("tags", "pinned", "asset_ids")
    }
    edited = client.patch(url, json={"tags": ["solo"], "pinned": False}, headers=tok).json()
    assert edited["tags"] == ["solo"] and edited["pinned"] is False
    assert edited["asset_ids"] == note["asset_ids"]
    # an empty list clears
    cleared = client.patch(url, json={"tags": [], "asset_ids": []}, headers=tok).json()
    assert (
        cleared["tags"] == [] and cleared["asset_ids"] == [] and cleared["photo_asset_id"] is None
    )
    stored = _sql("SELECT content FROM canvas_nodes WHERE id = :i", i=note["id"])[0][0]
    assert set(stored) == {"text"}  # a plain note stays `{text}` (the web reads it as a string)


def test_note_text_goes_up_to_20000_and_tags_assets_are_bounded(client):
    p, other = _project(client, "Bounds"), _project(client, "Bounds other")
    _, tok = _app(client, project_id=p["id"], project_role="editor")
    _, theirs = _app(client, project_id=other["id"], project_role="editor")
    base = _mobile(p["slug"], "/notes")
    big = "\U0001f3ac" * 20000  # 4 bytes each (80 KB of text): over the old 64 KiB body limit
    ok = client.post(base, json={"text": big}, headers=tok)
    assert ok.status_code == 201 and len(ok.json()["text"]) == 20000
    again = client.patch(f"{base}/{ok.json()['id']}", json={"text": big}, headers=tok)
    assert again.status_code == 200
    assert (
        client.patch(
            f"{base}/{ok.json()['id']}", json={"text": "x" * 20001}, headers=tok
        ).status_code
        == 422
    )
    eleven = [f"t{i}" for i in range(11)]
    assert client.post(base, json={"text": "x", "tags": eleven}, headers=tok).status_code == 422
    assert (
        client.post(base, json={"text": "x", "tags": eleven[:10]}, headers=tok).status_code == 201
    )
    for bad in ([""], ["   "], ["x" * 31]):
        assert client.post(base, json={"text": "x", "tags": bad}, headers=tok).status_code == 422
    assert client.post(base, json={"text": "x", "tags": ["x" * 30]}, headers=tok).status_code == 201
    twelve_plus = [str(uuid.uuid4()) for _ in range(13)]
    assert (
        client.post(base, json={"text": "x", "asset_ids": twelve_plus}, headers=tok).status_code
        == 422
    )
    # another project's photo does not exist here, in a list either
    foreign = _photo(client, other["slug"], theirs)
    mine = _photo(client, p["slug"], tok)
    r = client.post(
        base, json={"text": "x", "asset_ids": [mine["asset_id"], foreign["asset_id"]]}, headers=tok
    )
    assert r.status_code == 404
    assert client.post(base, json={"text": "x", "pinned": "maybe"}, headers=tok).status_code == 422


def test_photo_asset_id_still_works_for_the_old_app(client):
    p = _project(client, "Compat")
    _, tok = _app(client, project_id=p["id"], project_role="editor")
    base = _mobile(p["slug"], "/notes")
    a, b = _photo(client, p["slug"], tok), _photo(client, p["slug"], tok)
    note = client.post(base, json={"photo_asset_id": a["asset_id"]}, headers=tok).json()
    assert note["asset_ids"] == [a["asset_id"]] and note["photo_asset_id"] == a["asset_id"]
    swapped = client.patch(
        f"{base}/{note['id']}", json={"photo_asset_id": b["asset_id"]}, headers=tok
    )
    assert swapped.json()["asset_ids"] == [b["asset_id"]]
    # asset_ids wins when both come
    both = client.patch(
        f"{base}/{note['id']}",
        json={"photo_asset_id": b["asset_id"], "asset_ids": [a["asset_id"]]},
        headers=tok,
    )
    assert both.json()["asset_ids"] == [a["asset_id"]]
    # the old app only knows the first photo: editing text with it keeps the others
    c = _photo(client, p["slug"], tok)
    url = f"{base}/{note['id']}"
    client.patch(url, json={"asset_ids": [a["asset_id"], b["asset_id"]]}, headers=tok)
    kept = client.patch(url, json={"text": "otra", "photo_asset_id": a["asset_id"]}, headers=tok)
    assert kept.json()["asset_ids"] == [a["asset_id"], b["asset_id"]]
    first = client.patch(url, json={"photo_asset_id": c["asset_id"]}, headers=tok).json()
    assert first["asset_ids"] == [c["asset_id"], b["asset_id"]]
    gone = client.patch(url, json={"photo_asset_id": None}, headers=tok).json()
    assert gone["asset_ids"] == [b["asset_id"]] and gone["photo_asset_id"] == b["asset_id"]
    # a note the old app wrote (`asset`, no `assets`) reads as one photo and migrates on edit
    _sql(
        "UPDATE canvas_nodes SET content = jsonb_build_object('text', 'viejo', 'asset', CAST(:a AS text)) "
        "WHERE id = :i",
        a=a["asset_id"], i=note["id"],
    )  # fmt: skip
    legacy = client.get(base, headers=tok).json()[0]
    assert legacy["asset_ids"] == [a["asset_id"]] and legacy["photo_asset_id"] == a["asset_id"]
    assert legacy["tags"] == [] and legacy["pinned"] is False
    edited = client.patch(f"{base}/{note['id']}", json={"text": "nuevo"}, headers=tok).json()
    assert edited["asset_ids"] == [a["asset_id"]]
    stored = _sql("SELECT content FROM canvas_nodes WHERE id = :i", i=note["id"])[0][0]
    assert stored["assets"] == [a["asset_id"]] and "asset" not in stored


def test_parts_are_listed_in_order_for_readers(client):
    p = _project(client, "Parts", shots=0)
    h, tok = _app(client, project_id=p["id"], project_role="editor")
    _, ro = _app(client, "viewer", project_id=p["id"], project_role="viewer")
    assert client.get(_mobile(p["slug"], "/parts"), headers=tok).json() == []
    rows = [{"code": "2.1", "what": "b"}, {"code": "1.1", "what": "a"}]
    assert client.put(f"/v1/projects/{p['slug']}/shots", json=rows, headers=h).status_code == 200
    parts = client.get(_mobile(p["slug"], "/parts"), headers=ro)
    assert parts.status_code == 200
    got = parts.json()
    assert [x["position"] for x in got] == [1, 2]
    assert all(set(x) == {"id", "name", "position"} for x in got)
    assert client.get(_mobile(p["slug"], "/parts")).status_code == 401


def test_a_note_is_promoted_to_a_shot_without_its_markdown(client):
    p = _project(client, "Promote", shots=0)
    h, tok = _app(client, project_id=p["id"], project_role="editor")
    rows = [{"code": "1.1", "what": "a"}, {"code": "2.1", "what": "b"}]
    assert client.put(f"/v1/projects/{p['slug']}/shots", json=rows, headers=h).status_code == 200
    parts = client.get(_mobile(p["slug"], "/parts"), headers=tok).json()
    first, last = parts[0], parts[-1]
    photo = _photo(client, p["slug"], tok)
    base = _mobile(p["slug"], "/notes")
    text = (
        "# Amanecer\n\n**Llegar** a las *6:30*\n\n- [ ] dron\n\n> luz baja\n\n"
        f"[el sitio](lw://site/{uuid.uuid4()}) ![](lw://asset/{photo['asset_id']})"
    )
    note = client.post(
        base, json={"text": text, "asset_ids": [photo["asset_id"]]}, headers=tok
    ).json()
    url = f"{base}/{note['id']}/promote"

    done = client.post(url, json={"part_id": first["id"]}, headers=tok)
    assert done.status_code == 200, done.text
    out = done.json()
    assert set(out) == {"shot_id", "code", "part_id"}
    assert out["code"] == "1.2" and out["part_id"] == first["id"]
    what = next(
        s
        for s in client.get(_mobile(p["slug"], "/shots"), headers=tok).json()
        if s["id"] == out["shot_id"]
    )["what"]
    assert what == "Amanecer\n\nLlegar a las 6:30\n\ndron\n\nluz baja\n\nel sitio"
    # the node is a shot now: no longer a note, and promoting again gives the same shot
    assert client.get(base, headers=tok).json() == []
    again = client.post(url, json={"part_id": last["id"]}, headers=tok)
    assert again.status_code == 200 and again.json() == out  # the same shot, whatever part asked

    # null part: the last one; and Idempotency-Key replays the first answer
    second = client.post(base, json={"text": "Otra"}, headers=tok).json()
    key = _key()
    r1 = client.post(
        f"{base}/{second['id']}/promote", json={"part_id": None}, headers={**tok, **key}
    )
    assert (
        r1.status_code == 200 and r1.json()["part_id"] == last["id"] and r1.json()["code"] == "2.2"
    )
    r2 = client.post(
        f"{base}/{second['id']}/promote", json={"part_id": None}, headers={**tok, **key}
    )
    assert r2.json() == r1.json() and r2.headers["Idempotent-Replayed"] == "true"
    conflict = client.post(
        f"{base}/{second['id']}/promote", json={"part_id": first["id"]}, headers={**tok, **key}
    )
    assert conflict.status_code == 409


def test_promote_refuses_what_it_should(client):
    p, other = _project(client, "Promote bad"), _project(client, "Promote other")
    _, tok = _app(client, project_id=p["id"], project_role="editor")
    _, ro = _app(client, "viewer", project_id=p["id"], project_role="viewer")
    _, theirs = _app(client, project_id=other["id"], project_role="editor")
    base = _mobile(p["slug"], "/notes")
    note = client.post(base, json={"text": "nota"}, headers=tok).json()
    url = f"{base}/{note['id']}/promote"
    assert client.post(url, json={}, headers=ro).status_code == 403  # editors only
    foreign_part = client.get(_mobile(other["slug"], "/parts"), headers=theirs).json()[0]["id"]
    assert client.post(url, json={"part_id": foreign_part}, headers=tok).status_code == 404
    assert client.post(url, json={"part_id": str(uuid.uuid4())}, headers=tok).status_code == 404
    assert client.post(url, json={"extra": 1}, headers=tok).status_code == 422
    # only marks, nothing left to say
    marks = client.post(base, json={"text": f"![](lw://asset/{uuid.uuid4()})"}, headers=tok)
    assert marks.status_code == 201
    assert (
        client.post(f"{base}/{marks.json()['id']}/promote", json={}, headers=tok).status_code == 422
    )
    # another project's note is not found through this one
    assert (
        client.post(
            _mobile(other["slug"], f"/notes/{note['id']}/promote"), json={}, headers=theirs
        ).status_code
        == 404
    )
    # without a part there is nowhere to go
    empty = _project(client, "Promote empty", shots=0)
    _, te = _app(client, project_id=empty["id"], project_role="editor")
    n = client.post(_mobile(empty["slug"], "/notes"), json={"text": "x"}, headers=te).json()
    assert (
        client.post(
            _mobile(empty["slug"], f"/notes/{n['id']}/promote"), json={}, headers=te
        ).status_code
        == 404
    )


# ── Idempotency-Key on creates (ADR-049 §9) ─────────────────────────────────


def _key(name: str = "k") -> dict[str, str]:
    return {"Idempotency-Key": f"{name}-{uuid.uuid4().hex}"}


def _count(table_sql: str, **params) -> int:
    return _sql(table_sql, **params)[0][0]


def test_a_retried_note_create_returns_the_first_answer_once(client):
    p = _project(client, "Idem notes")
    _, tok = _app(client, project_id=p["id"], project_role="editor")
    key = _key()
    first = client.post(_mobile(p["slug"], "/notes"), json={"text": "Una"}, headers={**tok, **key})
    assert first.status_code == 201 and "idempotent-replayed" not in first.headers
    again = client.post(_mobile(p["slug"], "/notes"), json={"text": "Una"}, headers={**tok, **key})
    assert again.status_code == 201 and again.json() == first.json()
    assert again.headers["Idempotent-Replayed"] == "true"
    listed = client.get(_mobile(p["slug"], "/notes"), headers=tok).json()
    assert [n["id"] for n in listed] == [first.json()["id"]]  # one note, not two
    # the replay survives the note being deleted: it is the answer the app was given
    client.delete(_mobile(p["slug"], f"/notes/{first.json()['id']}"), headers=tok)
    gone = client.post(_mobile(p["slug"], "/notes"), json={"text": "Una"}, headers={**tok, **key})
    assert gone.status_code == 201 and gone.json() == first.json()
    assert client.get(_mobile(p["slug"], "/notes"), headers=tok).json() == []


def test_the_same_key_with_another_body_or_kind_is_a_409(client):
    p = _project(client, "Idem a")
    _, tok = _app(client, project_id=p["id"], project_role="editor")
    key = _key()
    ok = client.post(_mobile(p["slug"], "/notes"), json={"text": "A"}, headers={**tok, **key})
    assert ok.status_code == 201
    other = client.post(_mobile(p["slug"], "/notes"), json={"text": "B"}, headers={**tok, **key})
    assert other.status_code == 409, other.text
    sketch = client.post(_mobile(p["slug"], "/sketches"), json={}, headers={**tok, **key})
    assert sketch.status_code == 409  # one key is one request: not reusable for another kind
    assert len(client.get(_mobile(p["slug"], "/notes"), headers=tok).json()) == 1
    assert client.get(_mobile(p["slug"], "/sketches"), headers=tok).json() == []


def test_the_same_key_for_another_project_is_a_409(client):
    h = _editor(client)
    p, q = _project(client, "Idem p", headers=h), _project(client, "Idem q", headers=h)
    tok = _bearer(_token(_uid(h)))
    key = _key()
    first = client.post(_mobile(p["slug"], "/notes"), json={"text": "A"}, headers={**tok, **key})
    assert first.status_code == 201, first.text
    again = client.post(_mobile(q["slug"], "/notes"), json={"text": "A"}, headers={**tok, **key})
    assert again.status_code == 409
    assert client.get(_mobile(q["slug"], "/notes"), headers=tok).json() == []


def test_keys_are_per_person_and_validated_and_optional(client):
    p = _project(client, "Idem scope")
    _, a = _app(client, project_id=p["id"], project_role="editor")
    _, b = _app(client, project_id=p["id"], project_role="editor")
    key = _key()
    one = client.post(_mobile(p["slug"], "/notes"), json={"text": "x"}, headers={**a, **key})
    two = client.post(_mobile(p["slug"], "/notes"), json={"text": "x"}, headers={**b, **key})
    assert one.status_code == two.status_code == 201
    assert one.json()["id"] != two.json()["id"]  # another person's key is another key
    for bad in ("short", "x" * 129, "has space in it", "bad/key/chars!"):
        r = client.post(
            _mobile(p["slug"], "/notes"), json={"text": "x"}, headers={**a, "Idempotency-Key": bad}
        )
        assert r.status_code == 422, (bad, r.status_code)
    # no key: as before, two requests are two notes
    before = len(client.get(_mobile(p["slug"], "/notes"), headers=a).json())
    for _ in range(2):
        assert (
            client.post(_mobile(p["slug"], "/notes"), json={"text": "y"}, headers=a).status_code
            == 201
        )
    assert len(client.get(_mobile(p["slug"], "/notes"), headers=a).json()) == before + 2


def test_a_failed_create_does_not_burn_the_key(client):
    p = _project(client, "Idem fail")
    _, tok = _app(client, project_id=p["id"], project_role="editor")
    key = _key()
    bad = client.post(
        _mobile(p["slug"], "/notes"),
        json={"text": "x", "shot_id": str(uuid.uuid4())},
        headers={**tok, **key},
    )
    assert bad.status_code == 404
    fine = client.post(_mobile(p["slug"], "/notes"), json={"text": "x"}, headers={**tok, **key})
    assert (
        fine.status_code == 201
    )  # the key was free again (the claim rolled back with the request)


def test_a_retried_sketch_create_returns_the_first_answer_once(client):
    p = _project(client, "Idem sketch")
    _, tok = _app(client, project_id=p["id"], project_role="editor")
    key = _key()
    first = client.post(_mobile(p["slug"], "/sketches"), json={}, headers={**tok, **key})
    again = client.post(_mobile(p["slug"], "/sketches"), json={}, headers={**tok, **key})
    assert first.status_code == again.status_code == 201
    assert again.json() == first.json() and again.headers["Idempotent-Replayed"] == "true"
    assert len(client.get(_mobile(p["slug"], "/sketches"), headers=tok).json()) == 1


def test_a_retried_photo_upload_stores_one_asset(client):
    p = _project(client, "Idem photo")
    _, tok = _app(client, project_id=p["id"], project_role="editor")
    key = _key()

    def post(data):
        return client.post(
            _mobile(p["slug"], "/photos"),
            files={"file": ("p.png", data, "application/octet-stream")},
            headers={**tok, **key},
        )

    first, again = post(PNG), post(PNG)
    assert first.status_code == again.status_code == 201
    assert again.json() == first.json() and again.headers["Idempotent-Replayed"] == "true"
    assert post(PNG + b"1").status_code == 409  # same key, other bytes


def _race(client, url, headers, kw, n=8):
    with ThreadPoolExecutor(n) as pool:
        return list(pool.map(lambda _: client.post(url, headers=headers, **kw), range(n)))


def test_concurrent_duplicates_create_exactly_one_thing(client):
    p = _project(client, "Idem race")
    _, tok = _app(client, project_id=p["id"], project_role="editor")
    for path, kw in (
        ("/notes", {"json": {"text": "carrera"}}),
        ("/sketches", {"json": {}}),
        ("/photos", {"files": {"file": ("p.png", PNG, "application/octet-stream")}}),
    ):
        rs = _race(client, _mobile(p["slug"], path), {**tok, **_key("race")}, kw)
        assert {r.status_code for r in rs} == {201}, [r.text for r in rs]
        assert all(r.json() == rs[0].json() for r in rs)  # everyone got the one answer
        assert sum("idempotent-replayed" not in r.headers for r in rs) == 1  # one ran, 7 replayed
    assert len(client.get(_mobile(p["slug"], "/notes"), headers=tok).json()) == 1
    assert len(client.get(_mobile(p["slug"], "/sketches"), headers=tok).json()) == 1
    assert _count("SELECT count(*) FROM capture_receipts WHERE response IS NOT NULL") >= 3
