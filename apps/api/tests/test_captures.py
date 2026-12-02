# SPDX-License-Identifier: AGPL-3.0-or-later
"""The capture contract (ADR-044): `POST /v1/captures` and `GET /v1/captures/targets`, used by the
browser clipper and the mobile share sheet.

Runs under the REAL per-project access rule (ADR-038), with OAuth capture tokens signed the way the
MCP's authorization server signs them. Database `lightwake_test_api_captures`.
"""

import asyncio
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime, timedelta
import itertools
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_api import capture_auth, ratelimit
from lightwake_domain import oauth_tokens
from lightwake_domain.ratelimit import SlidingWindow
from lightwake_domain.services import captures, mcp_oauth
from lightwake_domain.testing import database_urls

from .live_support import make_member, running_client

OWNER, APP = database_urls("api", "captures")
BASE = "https://lightwake.test"
SECRET = "capture-test-secret-capture-test-secret-01"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 64
JPEG = b"\xff\xd8\xff\xe0" + b"1" * 64
HEIC = b"\x00\x00\x00\x18ftypheic" + b"\x00" * 64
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


def _project(client, title: str, shots: int = 0) -> dict:
    p = client.post("/v1/projects", json={"title": f"{title} {next(_n)}"}).json()
    if shots:
        rows = [{"code": f"1.{i + 1}", "what": f"Shot {i + 1}"} for i in range(shots)]
        assert client.put(f"/v1/projects/{p['slug']}/shots", json=rows).status_code == 200
    return p


def _shot_ids(project_id: str) -> dict[str, str]:
    rows = _sql(
        'SELECT p."order", s."order", s.id FROM shots s JOIN parts p ON p.id = s.part_id '
        "WHERE s.project_id = :p",
        p=project_id,
    )
    return {f"{a}.{b}": str(i) for a, b, i in rows}


def _editor(client, **kw) -> dict[str, str]:
    return make_member(client, OWNER, "editor", next(_n), join=True, **kw)


async def _insert_grant(uid: str, scope: str, revoked: bool) -> tuple[uuid.UUID, str]:
    from sqlalchemy.ext.asyncio import AsyncSession

    from lightwake_domain.persistence.oauth_models import McpOAuthClient, McpOAuthGrant

    engine = create_async_engine(OWNER)
    try:
        async with AsyncSession(engine) as s, s.begin():
            ws = (await s.execute(text("SELECT id FROM workspaces"))).scalar_one()
            c = McpOAuthClient(
                client_name="clipper", redirect_uris=["https://abc.chromiumapp.org/cb"]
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
    scope: str = mcp_oauth.CAPTURE,
    audience: str | None = None,
    revoked: bool = False,
    ttl: int = 900,
    token_scopes: list[str] | None = None,
) -> str:
    gid, cid = asyncio.run(_insert_grant(uid, scope, revoked))
    return oauth_tokens.sign(
        SECRET.encode(),
        issuer=BASE,
        audience=audience or oauth_tokens.capture_audience(BASE),
        ttl=ttl,
        user_id=uid,
        scopes=token_scopes or scope.split(),
        grant_id=gid,
        client_id=cid,
    )


def _uid(headers: dict[str, str]) -> str:
    return "u-" + headers["Authorization"].removeprefix("Bearer tok-")


def _bearer(token: str) -> dict[str, str]:
    return {"Authorization": f"Bearer {token}"}


def _post(tc, headers=None, files=None, key=None, **fields):
    """`fields` are the form fields, `client` (extension or mobile) among them."""
    h = dict(headers or {})
    if key:
        h["Idempotency-Key"] = key
    return tc.post(
        "/v1/captures", data={k: str(v) for k, v in fields.items()}, files=files, headers=h
    )


def _refs(client) -> list[dict]:
    return client.get("/v1/references").json()


# ── Auth and scope ──────────────────────────────────────────────────────────


def test_the_clipper_token_captures_and_reaches_nothing_else(client):
    h = _editor(client)
    token = _token(_uid(h))
    r = _post(client, _bearer(token), url="https://example.org/a", client="extension")
    assert r.status_code == 201, r.text
    assert client.get("/v1/captures/targets", headers=_bearer(token)).status_code == 200
    # every other route of the API refuses it: the rest of the API does not know these tokens
    for path in ("/v1/projects", "/v1/references", "/v1/me", "/v1/settings/mcp-tokens"):
        assert client.get(path, headers=_bearer(token)).status_code == 401, path


def test_other_tokens_do_not_work_at_captures(client):
    h = _editor(client)
    uid = _uid(h)
    mcp_aud = oauth_tokens.mcp_audience(BASE)
    wrong_audience = _token(uid, audience=mcp_aud)  # an MCP access token
    no_scope = _token(uid, scope="lightwake:write", audience=oauth_tokens.capture_audience(BASE))
    expired = _token(uid, ttl=-10)
    revoked = _token(uid, revoked=True)
    for token, status in ((wrong_audience, 401), (no_scope, 403), (expired, 401), (revoked, 401)):
        r = client.get("/v1/captures/targets", headers=_bearer(token))
        assert r.status_code == status, (status, r.text)
    # a personal runner token (rdj_) is for the runner only
    minted = client.post("/v1/settings/mcp-tokens", json={"name": "Mac"}).json()["token"]
    assert client.get("/v1/captures/targets", headers=_bearer(minted)).status_code == 403
    # garbage that looks like a JWT
    assert client.get("/v1/captures/targets", headers=_bearer("a.b.c")).status_code == 401


def test_a_wrong_signature_is_refused(client):
    h = _editor(client)
    token = _token(_uid(h))
    head, body, sig = token.split(".")
    forged = ".".join([head, body, sig[::-1]])
    assert client.get("/v1/captures/targets", headers=_bearer(forged)).status_code == 401


def test_a_revoked_grant_stops_working(client):
    h = _editor(client)
    uid = _uid(h)
    token = _token(uid)
    assert client.get("/v1/captures/targets", headers=_bearer(token)).status_code == 200
    _sql("UPDATE mcp_oauth_grants SET revoked_at = now() WHERE user_id = :u", u=uid)
    capture_auth.drop_cached()  # the lookup is trusted for 15 s: the live hub drops it on access changes
    assert client.get("/v1/captures/targets", headers=_bearer(token)).status_code == 401


def test_a_demoted_member_loses_the_capture_scope(client):
    h = _editor(client)
    uid = _uid(h)
    token = _token(uid)
    assert client.get("/v1/captures/targets", headers=_bearer(token)).status_code == 200
    _sql("UPDATE members SET role = 'viewer' WHERE user_id = :u", u=uid)
    capture_auth.drop_cached()
    assert client.get("/v1/captures/targets", headers=_bearer(token)).status_code == 401


# ── Roles ───────────────────────────────────────────────────────────────────


def test_viewers_and_clients_cannot_capture(client):
    for role in ("viewer", "client"):
        h = make_member(client, OWNER, role, next(_n), join=True)
        r = _post(client, h, url="https://example.org/nope")
        assert r.status_code == 403, (role, r.text)
        assert client.get("/v1/captures/targets", headers=h).status_code == 403


def test_owner_and_editor_capture_into_the_inbox(client):
    for headers in (None, _editor(client)):
        url = f"https://example.org/inbox-{next(_n)}"
        r = _post(client, headers, url=url, title="A page", client="extension")
        assert r.status_code == 201, r.text
        body = r.json()
        assert body["outcome"] == "created" and body["destination"]["kind"] == "inbox"
        assert "inbox" in body["reference"]["tags"]
        assert body["needs_review"] == ["license", "author"]
        assert body["reference"]["license"] is None


# ── Destination ─────────────────────────────────────────────────────────────


def test_capture_into_a_project_and_a_shot_by_id(client):
    p = _project(client, "Target", shots=2)
    shots = _shot_ids(p["id"])
    r = _post(client, url="https://example.org/shot-ref", project_id=p["id"], shot_id=shots["1.2"])
    assert r.status_code == 201, r.text
    tags = r.json()["reference"]["tags"]
    assert {"shot:1.2", f"project:{p['slug']}"} <= set(tags) and "inbox" not in tags
    assert r.json()["destination"] == {
        "kind": "shot",
        "project_id": p["id"],
        "shot_id": shots["1.2"],
    }
    only_project = _post(client, url="https://example.org/proj-ref", project_id=p["id"])
    assert only_project.json()["destination"]["kind"] == "project"
    # a shot of another project than the one named is refused
    q = _project(client, "Other", shots=1)
    bad = _post(client, url="https://example.org/x1", project_id=q["id"], shot_id=shots["1.1"])
    assert bad.status_code == 422


def test_a_project_the_person_cannot_see_does_not_exist_and_a_viewer_is_refused(client):
    hidden = _project(client, "Hidden")
    h = _editor(client)
    r = _post(client, h, url="https://example.org/h1", project_id=hidden["id"])
    assert r.status_code == 404
    viewing = _project(client, "Viewing")
    h2 = _editor(client, project_id=viewing["id"], project_role="viewer")
    r2 = _post(client, h2, url="https://example.org/h2", project_id=viewing["id"])
    assert r2.status_code == 403  # a member of the project, but only a viewer there
    mine = _project(client, "Mine")
    h3 = _editor(client, project_id=mine["id"], project_role="editor")
    assert _post(client, h3, url="https://example.org/h3", project_id=mine["id"]).status_code == 201


def test_a_gone_target_fails_or_falls_back_to_the_inbox(client):
    p = _project(client, "Soon gone", shots=1)
    shot = _shot_ids(p["id"])["1.1"]
    gone = client.request("DELETE", f"/v1/projects/{p['slug']}", params={"confirm": p["title"]})
    assert gone.status_code == 204, gone.text
    ghost = {"project_id": str(uuid.uuid4()), "shot_id": shot}
    assert _post(client, url="https://example.org/g1", **ghost).status_code == 404
    r = _post(client, url="https://example.org/g2", on_target_missing="inbox", **ghost)
    assert r.status_code == 201 and r.json()["rerouted"] is True
    assert r.json()["destination"]["kind"] == "inbox"


def test_a_token_capture_into_a_project_leaves_a_project_entry_by_capture(client):
    p = _project(client, "Via token", shots=1)
    h = _editor(client, project_id=p["id"], project_role="editor")
    token = _token(_uid(h))
    r = _post(
        client,
        _bearer(token),
        url=f"https://example.org/via-token-{next(_n)}",
        project_id=p["id"],
        shot_id=_shot_ids(p["id"])["1.1"],
        client="extension",
    )
    assert r.status_code == 201, r.text
    ref_id = r.json()["reference"]["id"]
    rows = _sql(
        "SELECT actor, detail->>'client' FROM audit_log WHERE action = 'reference.attached' "
        "AND target = :t",
        t=f"{p['slug']}/{ref_id}",
    )
    assert rows == [(f"capture:{_uid(h)}", "extension")]


def test_targets_list_only_what_the_person_can_write_to(client):
    own = _project(client, "Writable", shots=2)
    read_only = _project(client, "ReadOnly", shots=1)
    unseen = _project(client, "Unseen")
    h = _editor(client, project_id=own["id"], project_role="editor")
    client.get("/v1/me", headers=h)
    entry = client.post(
        f"/v1/projects/{read_only['slug']}/members",
        json={"role": "viewer", "member_id": _member(client, h)},
    )
    assert entry.is_success, entry.text
    ids = {p["id"] for p in client.get("/v1/captures/targets", headers=h).json()["projects"]}
    assert own["id"] in ids and read_only["id"] not in ids and unseen["id"] not in ids
    with_shots = client.get(f"/v1/captures/targets?project={own['id']}", headers=h).json()
    assert [s["code"] for s in with_shots["shots"]] == ["1.1", "1.2"]
    assert {s["id"] for s in with_shots["shots"]} == set(_shot_ids(own["id"]).values())
    assert (
        client.get(f"/v1/captures/targets?project={read_only['id']}", headers=h).status_code == 403
    )
    assert client.get(f"/v1/captures/targets?project={unseen['id']}", headers=h).status_code == 404
    assert client.get("/v1/captures/targets", headers=h).json()["inbox"] is True


def _member(client, headers) -> str:
    email = client.get("/v1/me", headers=headers).json()["email"]
    return next(m["id"] for m in client.get("/v1/members").json() if m["email"] == email)


# ── Payload ─────────────────────────────────────────────────────────────────


def test_a_link_is_normalised_and_becomes_a_small_text_asset(client):
    r = _post(
        client,
        url="HTTPS://Example.ORG:443/Page?utm_source=x&id=7&fbclid=abc#section",
        title="Moody harbour",
        selection="line one\nline two",
        note="for the opening",
        tags="Harbour, mood",
    )
    assert r.status_code == 201, r.text
    ref = r.json()["reference"]
    assert ref["source"] == "https://example.org/Page?id=7"
    assert ref["mime"] == "text/plain" and ref["title"] == "Moody harbour"
    assert "> line one\n> line two" in ref["note"] and ref["note"].startswith("for the opening")
    assert {"harbour", "mood", "inbox"} <= set(ref["tags"])


def test_only_plain_http_links_are_taken(client):
    for bad in (
        "javascript:alert(1)",
        "file:///etc/passwd",
        "ftp://x.org/a",
        "https://u:p@example.org/",
    ):
        assert _post(client, url=bad).status_code == 422, bad
    assert _post(client).status_code == 422  # nothing to capture


def test_a_note_alone_and_forged_tags(client):
    r = _post(client, text="Remember the low sun on the pier", client="mobile")
    assert r.status_code == 201, r.text
    assert r.json()["reference"]["note"] == "Remember the low sun on the pier"
    assert r.json()["reference"]["source"] is None
    for tag in ("project:anything", "shot:1.1", "via:x", "inbox"):
        assert _post(client, text=f"t {tag}", tags=tag).status_code == 422, tag


def test_an_image_is_stored_by_what_it_is_not_by_what_it_says(client):
    ok = _post(
        client,
        files={"file": ("a.png", PNG, "application/octet-stream")},
        url="https://example.org/i",
    )
    assert ok.status_code == 201, ok.text
    assert ok.json()["reference"]["mime"] == "image/png"
    assert (
        _post(client, files={"file": ("a.png", b"<svg onload=alert(1)>", "image/png")}).status_code
        == 422
    )
    assert _post(client, files={"file": ("e.png", b"", "image/png")}).status_code == 422


def test_heic_is_kept_as_the_original_for_the_worker(client):
    r = _post(client, files={"file": ("IMG_1.HEIC", HEIC, "image/heic")}, client="mobile")
    assert r.status_code == 201, r.text
    assert r.json()["reference"]["mime"] == "image/heic"
    asset = r.json()["reference"]["asset"]
    # the original is queued for the renditions (ADR-028): the conversion is the worker's job
    queued = _sql("SELECT count(*) FROM jobs WHERE payload->>'asset_id' = :a", a=asset)
    assert queued[0][0] == 1


def test_scouting_data_is_kept_on_the_asset(client):
    when = "2026-11-27T10:15:00+01:00"
    r = _post(
        client,
        files={"file": ("p.jpg", JPEG, "image/jpeg")},
        client="mobile",
        captured_at=when,
        lat=43.7623,
        lon=-3.8099,
        heading_deg=212.5,
        accuracy_m=6,
    )
    assert r.status_code == 201, r.text
    exif = _sql("SELECT exif FROM assets WHERE id = :a", a=r.json()["reference"]["asset"])[0][0]
    assert exif["capture"]["location"] == {
        "lat": 43.7623,
        "lon": -3.8099,
        "heading_deg": 212.5,
        "accuracy_m": 6.0,
    }
    assert exif["capture"]["client"] == "mobile" and exif["capture"]["captured_at"].startswith(
        "2026-11-27"
    )
    bad = (
        {"lat": 91, "lon": 0},
        {"lat": 10},
        {"lat": 10, "lon": 10, "heading_deg": 360},
        {"captured_at": "2026-11-27T10:15:00"},
        {"captured_at": (datetime.now(UTC) + timedelta(days=3)).isoformat()},
    )
    for extra in bad:
        r = _post(
            client, files={"file": ("p.jpg", JPEG + bytes(len(str(extra))), "image/jpeg")}, **extra
        )
        assert r.status_code == 422, extra


def test_the_size_limit(client, monkeypatch):
    monkeypatch.setattr(captures, "MAX_IMAGE_BYTES", 200)
    r = _post(client, files={"file": ("big.png", PNG + b"x" * 300, "image/png")})
    assert r.status_code == 413
    assert r.json()["code"] == "too_large" and r.headers["content-type"].startswith(
        "application/problem"
    )
    assert _post(client, files={"file": ("ok.png", PNG, "image/png")}).status_code in (200, 201)


# ── Dedupe ──────────────────────────────────────────────────────────────────


def test_the_same_page_is_one_reference_and_the_second_capture_files_it(client):
    first = _post(client, url="https://example.org/same?utm_campaign=a", title="Same")
    assert first.status_code == 201
    p = _project(client, "Dedupe target")
    again = _post(client, url="https://EXAMPLE.org/same#top", project_id=p["id"])
    assert again.status_code == 200, again.text
    assert again.json()["outcome"] == "existing"
    assert again.json()["reference"]["id"] == first.json()["reference"]["id"]
    assert f"project:{p['slug']}" in again.json()["reference"]["tags"]
    assert sum(r["source"] == "https://example.org/same" for r in _refs(client)) == 1


def test_the_same_image_bytes_are_one_reference(client):
    data = JPEG + uuid.uuid4().bytes
    a = _post(client, files={"file": ("a.jpg", data, "image/jpeg")})
    b = _post(client, files={"file": ("renamed.jpg", data, "image/jpeg")})
    assert a.status_code == 201 and b.status_code == 200 and b.json()["outcome"] == "existing"
    assert a.json()["reference"]["id"] == b.json()["reference"]["id"]


def test_dedupe_never_reveals_what_the_person_cannot_see(client):
    secret = _project(client, "Secret dedupe")
    url = f"https://example.org/secret-{next(_n)}"
    own = _post(
        client, url=url, project_id=secret["id"]
    )  # the owner files it under a hidden project
    assert own.status_code == 201
    h = _editor(client)
    mine = _post(client, h, url=url)
    assert mine.status_code == 201 and mine.json()["outcome"] == "created"
    assert mine.json()["reference"]["id"] != own.json()["reference"]["id"]
    assert f"project:{secret['slug']}" not in mine.json()["reference"]["tags"]


# ── Idempotency ─────────────────────────────────────────────────────────────


def test_a_retry_with_the_same_key_returns_the_first_answer(client):
    key = f"queue-{uuid.uuid4()}"
    first = _post(client, key=key, url="https://example.org/retry", title="Retry")
    assert first.status_code == 201
    second = _post(client, key=key, url="https://example.org/retry", title="Retry")
    assert second.status_code == 200 and second.json()["outcome"] == "replayed"
    assert second.json()["reference"]["id"] == first.json()["reference"]["id"]
    assert sum(r["source"] == "https://example.org/retry" for r in _refs(client)) == 1


def test_the_same_key_with_another_payload_is_a_conflict(client):
    key = f"queue-{uuid.uuid4()}"
    assert _post(client, key=key, text="first thought").status_code == 201
    r = _post(client, key=key, text="a different thought")
    assert r.status_code == 409 and r.json()["code"] == "conflict"


def test_keys_are_per_person_and_checked_for_shape(client):
    key = f"shared-{uuid.uuid4()}"
    a = _post(client, key=key, text="mine one")
    # another person with the same key and another payload: no conflict, keys are per person
    b = _post(client, _editor(client), key=key, text="theirs one")
    assert a.status_code == 201 and b.status_code == 201
    assert a.json()["reference"]["id"] != b.json()["reference"]["id"]
    assert _post(client, key="short", text="x1").status_code == 422
    assert _post(client, key="has spaces in it", text="x2").status_code == 422


def test_a_retry_after_the_reference_was_deleted_is_told_it_is_gone(client):
    key = f"queue-{uuid.uuid4()}"
    first = _post(client, key=key, url="https://example.org/deleted-later")
    assert client.delete(f"/v1/references/{first.json()['reference']['id']}").status_code == 204
    assert _post(client, key=key, url="https://example.org/deleted-later").status_code == 410


def test_a_failed_capture_does_not_burn_the_key(client):
    key = f"queue-{uuid.uuid4()}"
    bad = _post(client, key=key, url="https://example.org/f", project_id=str(uuid.uuid4()))
    assert bad.status_code == 404
    ok = _post(client, key=key, url="https://example.org/f")  # the same key, now a valid payload
    assert ok.status_code == 201


def test_two_concurrent_retries_make_one_reference(client):
    key = f"queue-{uuid.uuid4()}"
    with ThreadPoolExecutor(2) as pool:
        out = list(
            pool.map(lambda _: _post(client, key=key, url="https://example.org/race"), range(2))
        )
    assert sorted(r.status_code for r in out) == [200, 201]
    assert sum(r["source"] == "https://example.org/race" for r in _refs(client)) == 1


# ── Limits and isolation ────────────────────────────────────────────────────


def test_captures_are_rate_limited_per_person(client, monkeypatch):
    monkeypatch.setattr(ratelimit, "_window", SlidingWindow({"capture": (3, 60.0)}))
    h = _editor(client)
    codes = [_post(client, h, text=f"burst {i} {next(_n)}").status_code for i in range(5)]
    assert codes[:3] == [201, 201, 201] and codes[3:] == [429, 429]
    assert _post(client, text="another person is not throttled").status_code == 201


def test_receipts_are_isolated_by_row_level_security(client):
    assert _post(client, key=f"rls-{uuid.uuid4()}", text="rls probe").status_code == 201
    flags = _sql(
        "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = 'capture_receipts'"
    )
    assert flags == [(True, True)]

    async def as_app(workspace: str | None) -> int:
        engine = create_async_engine(APP)
        try:
            async with engine.begin() as conn:
                if workspace:
                    await conn.execute(
                        text("SELECT set_config('app.workspace_id', :w, true)"), {"w": workspace}
                    )
                return (
                    await conn.execute(text("SELECT count(*) FROM capture_receipts"))
                ).scalar_one()
        finally:
            await engine.dispose()

    ws = str(_sql("SELECT id FROM workspaces")[0][0])
    assert asyncio.run(as_app(None)) == 0  # no workspace in the session: no rows
    assert asyncio.run(as_app(str(uuid.uuid4()))) == 0  # another workspace: no rows
    assert asyncio.run(as_app(ws)) > 0


def test_the_client_name_is_checked(client):
    assert _post(client, text="who am i", client="toaster").status_code == 422


# ── Capture permissions per client (settings, ADR-044 open question 2) ──────


def test_a_person_lists_and_revokes_their_capture_permissions(client):
    h, other = _editor(client), _editor(client)
    mine, theirs = _token(_uid(h)), _token(_uid(other))
    _token(_uid(h), scope="lightwake:write")  # a connector's grant is not a capture permission
    _token(_uid(h), revoked=True)  # already revoked: gone from the list
    grants = client.get("/v1/capture-grants", headers=h).json()
    assert [g["client_name"] for g in grants] == ["clipper"]
    assert set(grants[0]) == {
        "id", "client_id", "client_name", "scope", "kind", "granted_at", "last_used_at",
    }  # fmt: skip
    assert grants[0]["kind"] == "capture"
    assert client.get("/v1/captures/targets", headers=_bearer(mine)).status_code == 200
    # someone else's grant is not found, not forbidden: its existence is not revealed
    other_id = client.get("/v1/capture-grants", headers=other).json()[0]["id"]
    assert client.delete(f"/v1/capture-grants/{other_id}", headers=h).status_code == 404
    assert client.get("/v1/captures/targets", headers=_bearer(theirs)).status_code == 200
    # revoking kills the token at once, and the list empties
    assert client.delete(f"/v1/capture-grants/{grants[0]['id']}", headers=h).status_code == 204
    assert client.get("/v1/captures/targets", headers=_bearer(mine)).status_code == 401
    assert client.get("/v1/capture-grants", headers=h).json() == []
    assert client.delete(f"/v1/capture-grants/{grants[0]['id']}", headers=h).status_code == 404
    audit = _sql("SELECT count(*) FROM audit_log WHERE action = 'capture.grant_revoked'")
    assert audit[0][0] >= 1


def test_revoking_a_client_revokes_all_its_grants_for_the_caller_only(client):
    h, other = _editor(client), _editor(client)
    uid = _uid(h)
    _, cid = asyncio.run(_insert_grant(uid, mcp_oauth.CAPTURE, False))
    asyncio.run(_second_grant(uid, cid))  # same client, a second grant (connected twice)
    _token(_uid(other))
    assert len(client.get("/v1/capture-grants", headers=h).json()) == 2
    r = client.delete(f"/v1/capture-grants/clients/{cid}", headers=h)
    assert r.status_code == 204
    assert client.get("/v1/capture-grants", headers=h).json() == []
    assert len(client.get("/v1/capture-grants", headers=other).json()) == 1
    assert client.delete(f"/v1/capture-grants/clients/{cid}", headers=h).status_code == 404


def test_a_capture_token_cannot_manage_capture_permissions(client):
    token = _token(_uid(_editor(client)))
    assert client.get("/v1/capture-grants", headers=_bearer(token)).status_code == 401
    gid = uuid.uuid4()
    assert client.delete(f"/v1/capture-grants/{gid}", headers=_bearer(token)).status_code == 401


async def _second_grant(uid: str, client_id: str) -> None:
    from sqlalchemy.ext.asyncio import AsyncSession

    from lightwake_domain.persistence.oauth_models import McpOAuthGrant

    engine = create_async_engine(OWNER)
    try:
        async with AsyncSession(engine) as s, s.begin():
            ws = (await s.execute(text("SELECT id FROM workspaces"))).scalar_one()
            s.add(
                McpOAuthGrant(
                    workspace_id=ws,
                    client_id=uuid.UUID(client_id),
                    user_id=uid,
                    scope=mcp_oauth.CAPTURE,
                )
            )
    finally:
        await engine.dispose()


# ── Undo, who am I, a page with its preview image (the clipper, issue 55) ───


def test_the_clipper_undoes_a_capture_it_just_made(client):
    h = _editor(client)
    token = _token(_uid(h))
    key = f"clip-{uuid.uuid4()}"
    made = _post(
        client, _bearer(token), key=key, url="https://example.org/undo-me", client="extension"
    )
    assert made.status_code == 201
    ref_id = made.json()["reference"]["id"]
    assert client.delete(f"/v1/captures/{ref_id}", headers=_bearer(token)).status_code == 204
    assert all(r["id"] != ref_id for r in _refs(client))
    # the receipt no longer points anywhere: a second undo finds nothing, a retry is told it is gone
    assert client.delete(f"/v1/captures/{ref_id}", headers=_bearer(token)).status_code == 404
    again = _post(
        client, _bearer(token), key=key, url="https://example.org/undo-me", client="extension"
    )
    assert again.status_code == 410
    # saving it again with a fresh key makes a new reference
    fresh = _post(
        client,
        _bearer(token),
        key=f"clip-{uuid.uuid4()}",
        url="https://example.org/undo-me",
        client="extension",
    )
    assert fresh.status_code == 201


def test_undo_reaches_only_what_that_person_created_with_a_capture(client):
    h = _editor(client)
    token = _token(_uid(h))
    # a reference the owner captured, and one made without a key: neither has a receipt of this person
    theirs = _post(client, key=f"own-{uuid.uuid4()}", url=f"https://example.org/theirs-{next(_n)}")
    assert (
        client.delete(
            f"/v1/captures/{theirs.json()['reference']['id']}", headers=_bearer(token)
        ).status_code
        == 404
    )
    nokey = _post(
        client, _bearer(token), url=f"https://example.org/nokey-{next(_n)}", client="extension"
    )
    assert (
        client.delete(
            f"/v1/captures/{nokey.json()['reference']['id']}", headers=_bearer(token)
        ).status_code
        == 404
    )
    # a capture that only found an existing reference cannot remove it
    url = f"https://example.org/was-there-{next(_n)}"
    _post(client, _bearer(token), key=f"k-{uuid.uuid4()}", url=url, client="extension")
    found = _post(client, _bearer(token), key=f"k-{uuid.uuid4()}", url=url, client="extension")
    assert found.json()["outcome"] == "existing"
    r = client.delete(f"/v1/captures/{found.json()['reference']['id']}", headers=_bearer(token))
    assert r.status_code == 204  # the receipt of the FIRST capture is this person's own creation
    # ... but only the creating capture counts: a fresh existing hit by someone else does not
    other = _token(_uid(_editor(client)))
    url2 = f"https://example.org/shared-{next(_n)}"
    first = _post(client, _bearer(token), key=f"k-{uuid.uuid4()}", url=url2, client="extension")
    hit = _post(client, _bearer(other), key=f"k-{uuid.uuid4()}", url=url2, client="extension")
    assert hit.json()["outcome"] == "existing"
    assert (
        client.delete(
            f"/v1/captures/{first.json()['reference']['id']}", headers=_bearer(other)
        ).status_code
        == 404
    )


def test_undo_has_a_time_limit(client):
    h = _editor(client)
    token = _token(_uid(h))
    key = f"late-{uuid.uuid4()}"
    made = _post(
        client, _bearer(token), key=key, text=f"late thought {next(_n)}", client="extension"
    )
    _sql(
        "UPDATE capture_receipts SET created_at = now() - interval '31 minutes' WHERE idempotency_key = :k",
        k=key,
    )
    r = client.delete(f"/v1/captures/{made.json()['reference']['id']}", headers=_bearer(token))
    assert r.status_code == 409 and r.json()["code"] == "conflict"


def test_who_am_i_gives_the_name_only(client):
    h = _editor(client)
    uid = _uid(h)
    _sql("UPDATE members SET name = 'Martina Quiroga' WHERE user_id = :u", u=uid)
    r = client.get("/v1/captures/me", headers=_bearer(_token(uid)))
    assert r.status_code == 200 and r.json() == {"name": "Martina Quiroga"}
    _sql("UPDATE members SET name = NULL WHERE user_id = :u", u=uid)
    capture_auth.drop_cached()
    assert client.get("/v1/captures/me", headers=_bearer(_token(uid))).json() == {"name": None}


def test_a_page_with_its_preview_image_is_one_reference_per_page(client):
    og = PNG + uuid.uuid4().bytes  # a site's generic preview image: the same bytes on every page
    a = _post(
        client,
        url="https://example.org/og-a",
        title="A",
        files={"file": ("og.png", og, "image/png")},
    )
    b = _post(
        client,
        url="https://example.org/og-b",
        title="B",
        files={"file": ("og.png", og, "image/png")},
    )
    assert a.status_code == 201 and b.status_code == 201, b.text
    assert a.json()["reference"]["id"] != b.json()["reference"]["id"]
    assert b.json()["reference"]["mime"] == "image/png"
    same = _post(
        client, url="https://example.org/og-a", files={"file": ("og.png", og, "image/png")}
    )
    assert same.json()["outcome"] == "existing"
    assert same.json()["reference"]["id"] == a.json()["reference"]["id"]


def test_a_new_quote_on_a_page_already_saved_is_added_to_its_note(client):
    url = f"https://example.org/quoted-{next(_n)}"
    first = _post(client, url=url, note="first look")
    again = _post(client, url=url, selection="The lighthouse turns on at dusk.")
    assert again.json()["outcome"] == "existing"
    note = again.json()["reference"]["note"]
    assert note.startswith("first look") and "> The lighthouse turns on at dusk." in note
    # the same quote twice is not repeated
    third = _post(client, url=url, selection="The lighthouse turns on at dusk.")
    assert third.json()["reference"]["note"] == note
    assert first.json()["reference"]["id"] == third.json()["reference"]["id"]
