# SPDX-License-Identifier: AGPL-3.0-or-later
"""Client share links (spec §9.4): tokens, expiry, revocation, privacy, the public allow-list,
rate limits and RLS. Database `lightwake_test_share` (TEST_OWNER_DATABASE_URL / TEST_DATABASE_URL)."""

from datetime import UTC, datetime, timedelta
import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_api import ratelimit
from lightwake_domain.db import bind_workspace

from .conftest import ROOT, database_urls, running_app

OWNER, APP = database_urls("api_share")
EXAMPLE = json.loads((ROOT / "fixtures/example/planos.json").read_text())
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
SENTINEL = "ZQX-INTERNAL"


@pytest.fixture(scope="module")
async def client(tmp_path_factory):
    async with running_app(OWNER, APP, tmp_path_factory.mktemp("storage")) as c:
        yield c


@pytest.fixture(autouse=True)
def _fresh_limits():
    ratelimit.reset()
    yield
    ratelimit.reset()


async def _sql(sql: str, **params):
    engine = create_async_engine(OWNER)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(text(sql), params)
            return result.all() if result.returns_rows else []
    finally:
        await engine.dispose()


async def _project(client, title: str, *, public: bool = True) -> str:
    r = await client.post("/v1/import/v0", json={**EXAMPLE, "proyecto": title})
    assert r.status_code == 201, r.text
    slug = r.json()["slug"]
    if public:
        patched = await client.patch(f"/v1/projects/{slug}", json={"privacy": "public"})
        assert patched.status_code == 200, patched.text
    return slug


async def _share(client, slug: str, **body) -> dict:
    r = await client.post(f"/v1/projects/{slug}/shares", json=body)
    assert r.status_code == 201, r.text
    return r.json()


async def _member(client, role: str) -> dict[str, str]:
    uid = f"u-{role}-{uuid.uuid4().hex[:6]}"
    email = f"{uid}@example.org"
    await _sql(
        """INSERT INTO "user"(id,name,email,"emailVerified") VALUES (:i,:n,:e,true)""",
        i=uid,
        n=role,
        e=email,
    )
    await _sql(
        """INSERT INTO session(id,"expiresAt",token,"userId") VALUES (:i,:x,:t,:u)""",
        i=f"s-{uid}",
        x=datetime.now(UTC) + timedelta(days=1),
        t=f"tok-{uid}",
        u=uid,
    )
    inv = (await client.post("/v1/invitations", json={"email": email, "role": role})).json()
    return {"Authorization": f"Bearer tok-{uid}", "X-Invitation": inv["token"]}


def _keys(value, path="$"):
    """Every key path of a JSON value, lists collapsed to `[]`."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield f"{path}.{k}"
            yield from _keys(v, f"{path}.{k}")
    elif isinstance(value, list):
        for item in value:
            yield from _keys(item, f"{path}[]")


# ── Creating and listing ─────────────────────────────────────────────────────


async def test_create_returns_the_token_once_and_stores_only_a_hash(client):
    slug = await _project(client, "Share create")
    created = await _share(client, slug, label="Acme", expires_in_days=7)
    token = created["token"]
    assert token.startswith("shr_") and created["status"] == "active"
    assert "salt" not in created and "token_hash" not in created

    listed = (await client.get(f"/v1/projects/{slug}/shares")).json()
    assert [r["id"] for r in listed] == [created["id"]]
    assert "token" not in listed[0] and listed[0]["label"] == "Acme"

    [(salt, token_hash, prefix)] = await _sql(
        "SELECT salt, token_hash, prefix FROM client_shares WHERE id = :i", i=created["id"]
    )
    assert token_hash != token and token not in (salt, token_hash, prefix)
    assert token.startswith(prefix)
    secret = token.split("_", 2)[2]
    stored = json.dumps(
        await _sql("SELECT * FROM client_shares WHERE id = :i", i=created["id"]), default=str
    )
    assert secret not in stored


async def test_private_projects_cannot_get_a_link(client):
    slug = await _project(client, "Share private", public=False)
    r = await client.post(f"/v1/projects/{slug}/shares", json={})
    assert r.status_code == 422 and r.json()["code"] == "private_project"
    assert (await client.get(f"/v1/projects/{slug}/shares")).json() == []


@pytest.mark.parametrize("days", [0, 91, -1])
async def test_expiry_is_bounded(client, days):
    slug = await _project(client, f"Share days {days}")
    r = await client.post(f"/v1/projects/{slug}/shares", json={"expires_in_days": days})
    assert r.status_code == 422


async def test_only_editors_manage_links(client):
    slug = await _project(client, "Share roles")
    created = await _share(client, slug)
    for role in ("viewer", "client"):
        headers = await _member(client, role)
        assert (
            await client.post(f"/v1/projects/{slug}/shares", json={}, headers=headers)
        ).status_code == 403
        assert (await client.get(f"/v1/projects/{slug}/shares", headers=headers)).status_code == 403
        url = f"/v1/projects/{slug}/shares/{created['id']}"
        assert (await client.delete(url, headers=headers)).status_code == 403
        assert (await client.get(f"{url}/feedback", headers=headers)).status_code == 403
    editor = await _member(client, "editor")
    assert (await client.get(f"/v1/projects/{slug}/shares", headers=editor)).status_code == 200


# ── The public view ──────────────────────────────────────────────────────────


async def test_public_view_has_exactly_the_allow_listed_keys_and_no_internal_text(client):
    slug = await _project(client, "Share allow-list")
    await _sql(
        """UPDATE projects SET note = :s, frame_style = :s, angle = :s WHERE slug = :slug""",
        s=f"{SENTINEL}-project",
        slug=slug,
    )
    await _sql(
        """UPDATE shots SET why = :s, reality_note = :s, frame_prompt = :s, camera = :s,
           height = :s, light = :s, sound = :s, "when" = :s, text = :s, "window" = CAST('{"x": 1}' AS jsonb),
           external_key = :k, delivery = :k
           WHERE project_id = (SELECT id FROM projects WHERE slug = :slug)""",
        s=f"{SENTINEL}-shot",
        k=f"{SENTINEL}-k",
        slug=slug,
    )
    await _sql(
        """UPDATE locations SET notes = :s, access = :s, map_query = :s, tide_station = :k,
           external_key = :k WHERE project_id = (SELECT id FROM projects WHERE slug = :slug)""",
        s=f"{SENTINEL}-place",
        k=f"{SENTINEL}-k",
        slug=slug,
    )
    await _sql(
        """UPDATE permits SET contact = :s, notes = :s, scope = :s, entity = :k
           WHERE project_id = (SELECT id FROM projects WHERE slug = :slug)""",
        s=f"{SENTINEL}-permit",
        k=f"{SENTINEL}-k",
        slug=slug,
    )
    token = (await _share(client, slug))["token"]

    r = await client.get(f"/v1/share/{token}")
    assert r.status_code == 200, r.text
    assert SENTINEL not in r.text
    body = r.json()
    assert set(_keys(body)) == {
        "$.project",
        "$.project.title",
        "$.project.subtitle",
        "$.project.language",
        "$.expires_at",
        "$.shots",
        "$.shots[].code",
        "$.shots[].part",
        "$.shots[].part.order",
        "$.shots[].part.name",
        "$.shots[].what",
        "$.shots[].site",
        "$.shots[].has_frame",
        "$.shots[].favorite",
        "$.shots[].comment",
    }
    assert [s["code"] for s in body["shots"]] == ["1.1", "1.2", "1.3", "2.1", "2.2"]
    assert body["project"]["title"] == "Share allow-list"
    # security headers on the data answer
    assert r.headers["cache-control"] == "no-store"
    assert r.headers["referrer-policy"] == "no-referrer"
    assert "noindex" in r.headers["x-robots-tag"]


async def test_a_link_shows_only_its_own_project(client):
    one = await _project(client, "Share scope one")
    two = await _project(client, "Share scope two")
    await _sql(
        "UPDATE shots SET what = 'ONLY-IN-TWO' WHERE project_id = (SELECT id FROM projects WHERE slug = :s)",
        s=two,
    )
    token = (await _share(client, one))["token"]
    body = (await client.get(f"/v1/share/{token}")).text
    assert "ONLY-IN-TWO" not in body and "Share scope two" not in body
    # the token is the only way in: a project slug is not a credential
    assert (await client.get(f"/v1/share/{one}")).status_code == 404


async def test_unknown_malformed_and_tampered_tokens_are_404(client):
    slug = await _project(client, "Share tokens")
    token = (await _share(client, slug))["token"]
    prefix, secret = token.rsplit("_", 1)
    for bad in (
        "shr_deadbeef_nope",
        "nonsense",
        "rdj_abcd1234_xxxxxxxxxxxx",  # an MCP token is not a share token
        f"{prefix}_{secret[:-1]}x",
        f"{prefix}_{secret}x",
        "shr__",
    ):
        r = await client.get(f"/v1/share/{bad}")
        assert r.status_code == 404, bad
    assert (await client.get(f"/v1/share/{token}")).status_code == 200


async def test_expiry_and_revocation_end_the_link_everywhere(client):
    slug = await _project(client, "Share lifecycle")
    expiring = await _share(client, slug, label="expiring")
    revoked = await _share(client, slug, label="revoked")
    for t in (expiring["token"], revoked["token"]):
        assert (await client.get(f"/v1/share/{t}")).status_code == 200

    await _sql(
        "UPDATE client_shares SET expires_at = now() - interval '1 minute' WHERE id = :i",
        i=expiring["id"],
    )
    r = await client.delete(f"/v1/projects/{slug}/shares/{revoked['id']}")
    assert r.status_code == 200 and r.json()["status"] == "revoked"
    # revoking twice is harmless
    assert (await client.delete(f"/v1/projects/{slug}/shares/{revoked['id']}")).status_code == 200

    for t in (expiring["token"], revoked["token"]):
        assert (await client.get(f"/v1/share/{t}")).status_code == 410
        assert (await client.get(f"/v1/share/{t}/frames/1.1")).status_code == 410
        put = await client.put(f"/v1/share/{t}/shots/1.1", json={"favorite": True})
        assert put.status_code == 410
    statuses = {
        r["label"]: r["status"] for r in (await client.get(f"/v1/projects/{slug}/shares")).json()
    }
    assert statuses == {"expiring": "expired", "revoked": "revoked"}


async def test_a_link_dies_when_the_project_turns_private_and_returns_if_made_public(client):
    slug = await _project(client, "Share flips")
    token = (await _share(client, slug))["token"]
    assert (await client.get(f"/v1/share/{token}")).status_code == 200

    await client.patch(f"/v1/projects/{slug}", json={"privacy": "private"})
    for call in (
        client.get(f"/v1/share/{token}"),
        client.get(f"/v1/share/{token}/frames/1.1"),
        client.put(f"/v1/share/{token}/shots/1.1", json={"favorite": True}),
    ):
        assert (await call).status_code == 404  # indistinguishable from an unknown link

    await client.patch(f"/v1/projects/{slug}", json={"privacy": "public"})
    assert (await client.get(f"/v1/share/{token}")).status_code == 200


# ── Frames ───────────────────────────────────────────────────────────────────


async def _frame(client, slug: str, code: str, data: bytes = PNG) -> None:
    up = await client.post(
        f"/v1/projects/{slug}/assets", files={"file": ("f.png", data, "image/png")}
    )
    assert up.status_code == 201, up.text
    r = await client.post(
        f"/v1/projects/{slug}/shots/{code}/frames",
        json={"asset_id": up.json()["id"], "activate": True},
    )
    assert r.status_code == 201, r.text


async def test_frames_are_served_by_shot_code_and_only_the_active_one(client):
    slug = await _project(client, "Share frames")
    other = await _project(client, "Share frames other")
    await _frame(client, other, "1.2")
    token = (await _share(client, slug))["token"]

    assert (await client.get(f"/v1/share/{token}/frames/1.1")).status_code == 404
    await _frame(client, slug, "1.1", PNG)
    newer = PNG + b"newer"
    await _frame(client, slug, "1.1", newer)  # a new active version replaces the old one

    r = await client.get(f"/v1/share/{token}/frames/1.1")
    assert r.status_code == 200 and r.content == newer
    assert r.headers["content-type"] == "image/png"
    assert r.headers["x-content-type-options"] == "nosniff"
    assert r.headers["cache-control"] == "private, no-store"
    # the other project's frame is not reachable through this link
    assert (await client.get(f"/v1/share/{token}/frames/1.2")).status_code == 404
    view = (await client.get(f"/v1/share/{token}")).json()
    assert {s["code"]: s["has_frame"] for s in view["shots"]}["1.1"] is True
    assert {s["code"]: s["has_frame"] for s in view["shots"]}["1.2"] is False
    assert (await client.get(f"/v1/share/{token}/frames/9.9")).status_code == 404
    assert (await client.get(f"/v1/share/{token}/frames/nope")).status_code == 422


# ── What the client marks ────────────────────────────────────────────────────


async def test_client_marks_are_stored_per_link_and_visible_to_editors(client):
    slug = await _project(client, "Share marks")
    a = await _share(client, slug, label="client A")
    b = await _share(client, slug, label="client B")

    r = await client.put(
        f"/v1/share/{a['token']}/shots/1.2", json={"favorite": True, "comment": "  Love it  "}
    )
    assert r.status_code == 200 and r.json() == {
        "code": "1.2",
        "favorite": True,
        "comment": "Love it",
    }
    # a second call changes the comment only; the favourite stays
    r = await client.put(f"/v1/share/{a['token']}/shots/1.2", json={"comment": "Warmer light?"})
    assert r.json()["favorite"] is True and r.json()["comment"] == "Warmer light?"
    await client.put(f"/v1/share/{a['token']}/shots/2.1", json={"comment": "Too long?"})

    view = (await client.get(f"/v1/share/{a['token']}")).json()
    by_code = {s["code"]: s for s in view["shots"]}
    assert by_code["1.2"]["favorite"] is True and by_code["1.2"]["comment"] == "Warmer light?"
    # link B sees none of A's marks
    other = {s["code"]: s for s in (await client.get(f"/v1/share/{b['token']}")).json()["shots"]}
    assert other["1.2"]["favorite"] is False and other["1.2"]["comment"] is None

    fb = (await client.get(f"/v1/projects/{slug}/shares/{a['id']}/feedback")).json()
    assert [(f["code"], f["favorite"], f["comment"]) for f in fb] == [
        ("1.2", True, "Warmer light?"),
        ("2.1", False, "Too long?"),
    ]
    assert (await client.get(f"/v1/projects/{slug}/shares/{b['id']}/feedback")).json() == []
    counts = {
        r["label"]: (r["favorites"], r["comments"])
        for r in (await client.get(f"/v1/projects/{slug}/shares")).json()
    }
    assert counts == {"client A": (1, 2), "client B": (0, 0)}
    [(rows,)] = await _sql(
        "SELECT count(*) FROM client_share_feedback WHERE share_id = :i", i=a["id"]
    )
    assert rows == 2  # one row per (link, shot), however many times it is edited

    cleared = await client.put(
        f"/v1/share/{a['token']}/shots/1.2", json={"favorite": False, "comment": ""}
    )
    assert cleared.json() == {"code": "1.2", "favorite": False, "comment": None}


async def test_comments_are_short_and_shots_must_exist(client):
    slug = await _project(client, "Share validation")
    token = (await _share(client, slug))["token"]
    long = await client.put(f"/v1/share/{token}/shots/1.1", json={"comment": "x" * 501})
    assert long.status_code == 422
    assert (
        await client.put(f"/v1/share/{token}/shots/1.1", json={"comment": "x" * 500})
    ).status_code == 200
    assert (
        await client.put(f"/v1/share/{token}/shots/7.7", json={"favorite": True})
    ).status_code == 404
    assert (
        await client.put(f"/v1/share/{token}/shots/1.1", json={"favorite": "maybe"})
    ).status_code == 422


# ── Rate limits ──────────────────────────────────────────────────────────────


async def test_public_endpoints_are_rate_limited_per_link(client, monkeypatch):
    slug = await _project(client, "Share limits")
    one = (await _share(client, slug))["token"]
    two = (await _share(client, slug))["token"]
    monkeypatch.setitem(ratelimit.LIMITS, "mark", (3, 60.0))
    for _ in range(3):
        assert (
            await client.put(f"/v1/share/{one}/shots/1.1", json={"favorite": True})
        ).status_code == 200
    blocked = await client.put(f"/v1/share/{one}/shots/1.1", json={"favorite": False})
    assert blocked.status_code == 429 and int(blocked.headers["retry-after"]) >= 1
    # another link is untouched, and so is reading with the throttled one
    assert (
        await client.put(f"/v1/share/{two}/shots/1.1", json={"favorite": True})
    ).status_code == 200
    assert (await client.get(f"/v1/share/{one}")).status_code == 200

    monkeypatch.setitem(ratelimit.LIMITS, "view", (2, 60.0))
    assert (await client.get(f"/v1/share/{two}")).status_code == 200
    assert (await client.get(f"/v1/share/{two}")).status_code == 200
    assert (await client.get(f"/v1/share/{two}")).status_code == 429


async def test_guessing_tokens_throttles_itself_not_real_clients(client, monkeypatch):
    slug = await _project(client, "Share guessing")
    token = (await _share(client, slug))["token"]
    monkeypatch.setitem(ratelimit.LIMITS, "invalid", (3, 60.0))
    codes = [(await client.get(f"/v1/share/shr_aaaa{n}_zzzz")).status_code for n in range(5)]
    assert codes == [404, 404, 404, 429, 429]
    assert (await client.get(f"/v1/share/{token}")).status_code == 200


def test_the_window_slides():
    ratelimit.LIMITS["probe"] = (2, 10.0)
    try:
        ratelimit.hit("probe", "k", now=0.0)
        ratelimit.hit("probe", "k", now=1.0)
        with pytest.raises(Exception) as err:
            ratelimit.hit("probe", "k", now=2.0)
        assert err.value.status_code == 429  # ty: ignore[unresolved-attribute]
        ratelimit.hit("probe", "k", now=10.5)  # the first hit left the window
    finally:
        del ratelimit.LIMITS["probe"]


# ── RLS ──────────────────────────────────────────────────────────────────────


async def test_rls_isolates_links_and_marks_between_workspaces(client):
    slug = await _project(client, "Share rls")
    created = await _share(client, slug)
    await _client_mark(client, created["token"])

    app = create_async_engine(APP)
    try:
        [(ws,)] = await _sql(
            "SELECT workspace_id FROM client_shares WHERE id = :i", i=created["id"]
        )
        other_ws = uuid.uuid4()
        async with app.connect() as conn:
            async with conn.begin():
                # no workspace context: fails closed
                for table in ("client_shares", "client_share_feedback"):
                    assert (
                        await conn.execute(text(f"SELECT count(*) FROM {table}"))
                    ).scalar_one() == 0
            async with conn.begin():
                await bind_workspace(conn, ws)  # ty: ignore[invalid-argument-type]
                assert (
                    await conn.execute(text("SELECT count(*) FROM client_shares"))
                ).scalar_one() >= 1
                assert (
                    await conn.execute(text("SELECT count(*) FROM client_share_feedback"))
                ).scalar_one() >= 1
            async with conn.begin():
                await bind_workspace(conn, other_ws)  # ty: ignore[invalid-argument-type]
                for table in ("client_shares", "client_share_feedback"):
                    assert (
                        await conn.execute(text(f"SELECT count(*) FROM {table}"))
                    ).scalar_one() == 0
    finally:
        await app.dispose()
    flags = await _sql(
        "SELECT relname, relrowsecurity, relforcerowsecurity FROM pg_class "
        "WHERE relname IN ('client_shares', 'client_share_feedback')"
    )
    assert len(flags) == 2 and all(f[1] and f[2] for f in flags)


async def _client_mark(client, token: str) -> None:
    r = await client.put(f"/v1/share/{token}/shots/1.1", json={"favorite": True, "comment": "ok"})
    assert r.status_code == 200
