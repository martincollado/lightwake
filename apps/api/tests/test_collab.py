# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-038 v2 over HTTP: comments, notifications, spend approval requests, preferences and the
activity feed, through the real app (RLS on). The owner is the dev-bypass person; the others join by
invitation. No provider is called: the network is off and generations only get budgeted/approved."""

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from .conftest import ROOT, database_urls, running_app  # noqa: F401

OWNER, APP = database_urls("api", "collab")


@pytest.fixture(scope="module")
async def client(tmp_path_factory):
    async with running_app(OWNER, APP, tmp_path_factory.mktemp("storage")) as c:
        yield c


async def _join(client, role: str, n: int) -> dict[str, str]:
    from datetime import UTC, datetime, timedelta

    uid, email, token = f"u-{role}-{n}", f"{role}{n}@example.org", f"tok-{role}-{n}"
    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        await conn.execute(
            text("""INSERT INTO "user"(id,name,email,"emailVerified") VALUES (:i,:n,:e,true)"""),
            {"i": uid, "n": f"{role.title()} {n}", "e": email},
        )
        await conn.execute(
            text("""INSERT INTO session(id,"expiresAt",token,"userId") VALUES (:i,:x,:t,:u)"""),
            {"i": f"s-{uid}", "x": datetime.now(UTC) + timedelta(days=1), "t": token, "u": uid},
        )
    await engine.dispose()
    inv = (await client.post("/v1/invitations", json={"email": email, "role": role})).json()
    headers = {"Authorization": f"Bearer {token}", "X-Invitation": inv["token"]}
    assert (await client.get("/v1/me", headers=headers)).status_code == 200
    return headers


@pytest.fixture(scope="module")
async def people(client):
    return {
        "editor": await _join(client, "editor", 1),
        "editor2": await _join(client, "editor", 2),
        "viewer": await _join(client, "viewer", 1),
        "client": await _join(client, "client", 1),
    }


async def _member_id(client, headers) -> str:
    me = (await client.get("/v1/me", headers=headers)).json()
    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        row = (
            await conn.execute(
                text("SELECT id FROM members WHERE user_id = :u"), {"u": me["user_id"]}
            )
        ).first()
    await engine.dispose()
    return str(row[0])


async def _project(client, title: str) -> str:
    return (await client.post("/v1/projects", json={"title": title})).json()["slug"]


async def test_comment_flow_with_roles_mentions_and_the_bell(client, people):
    slug = await _project(client, "Hilos")
    ed2 = await _member_id(client, people["editor2"])
    # a viewer comments; a client cannot (a client has no access to the app at all)
    r = await client.post(
        f"/v1/projects/{slug}/comments",
        json={
            "anchor_kind": "canvas",
            "canvas_x": 10,
            "canvas_y": 20,
            "body": f"@[E2]({ed2}) ¿ok?",
        },
        headers=people["viewer"],
    )
    assert r.status_code == 201, r.text
    thread = r.json()
    assert thread["anchor"]["x"] == 10 and thread["comments"][0]["mentions"] == [ed2]
    r = await client.post(
        f"/v1/projects/{slug}/comments",
        json={"anchor_kind": "canvas", "canvas_x": 1, "canvas_y": 1, "body": "hola"},
        headers=people["client"],
    )
    assert r.status_code == 403
    # an invalid anchor is refused by the schema, a missing body too
    bad = await client.post(
        f"/v1/projects/{slug}/comments",
        json={"anchor_kind": "x", "body": "hola"},
        headers=people["editor"],
    )
    assert bad.status_code == 422
    # the mentioned editor has it in the bell, unread, and opening the thread reads it
    inbox = (await client.get("/v1/notifications", headers=people["editor2"])).json()
    assert inbox["unread"] == 1 and inbox["items"][0]["kind"] == "mention"
    assert (
        await client.get("/v1/notifications/unread-count", headers=people["editor2"])
    ).json() == {"unread": 1}
    # nobody else sees that notification, and cannot mark it read
    nid = inbox["items"][0]["id"]
    r = await client.post("/v1/notifications/read", json={"ids": [nid]}, headers=people["editor"])
    assert r.status_code == 404
    got = await client.get(
        f"/v1/projects/{slug}/comments/{thread['id']}", headers=people["editor2"]
    )
    assert got.status_code == 200
    assert (
        await client.get("/v1/notifications/unread-count", headers=people["editor2"])
    ).json() == {"unread": 0}
    # reply, then resolve by an editor, then the reply is refused until reopened
    r = await client.post(
        f"/v1/projects/{slug}/comments/{thread['id']}/replies",
        json={"body": "sí"},
        headers=people["editor2"],
    )
    assert r.status_code == 201 and len(r.json()["comments"]) == 2
    r = await client.post(
        f"/v1/projects/{slug}/comments/{thread['id']}/resolve", headers=people["editor"]
    )
    assert r.status_code == 200 and r.json()["status"] == "resolved"
    r = await client.post(
        f"/v1/projects/{slug}/comments/{thread['id']}/replies",
        json={"body": "tarde"},
        headers=people["editor2"],
    )
    assert r.status_code == 409
    r = await client.post(
        f"/v1/projects/{slug}/comments/{thread['id']}/resolve", headers=people["editor2"]
    )
    assert r.status_code == 200  # idempotent
    other = await client.post(
        f"/v1/projects/{slug}/comments/{thread['id']}/reopen", headers=people["viewer"]
    )
    assert other.status_code == 200  # the viewer opened it, so they may
    listed = (
        await client.get(f"/v1/projects/{slug}/comments?status=open", headers=people["editor"])
    ).json()
    assert [t["id"] for t in listed] == [thread["id"]]
    counts = (
        await client.get(f"/v1/projects/{slug}/comments/counts", headers=people["editor"])
    ).json()
    assert counts["open"] == 1 and counts["targets"]["canvas"]["open"] == 1
    # a thread of one project is not reachable through another project's URL
    slug2 = await _project(client, "Otro hilo")
    r = await client.get(f"/v1/projects/{slug2}/comments/{thread['id']}", headers=people["editor"])
    assert r.status_code == 404
    # message edit/delete: only the author
    cid = thread["comments"][0]["id"]
    r = await client.patch(
        f"/v1/projects/{slug}/comment-messages/{cid}",
        json={"body": "mío"},
        headers=people["editor"],
    )
    assert r.status_code == 403
    r = await client.patch(
        f"/v1/projects/{slug}/comment-messages/{cid}",
        json={"body": "corregido"},
        headers=people["viewer"],
    )
    assert r.status_code == 200 and r.json()["comments"][0]["text"] == "corregido"
    r = await client.delete(f"/v1/projects/{slug}/comment-messages/{cid}", headers=people["viewer"])
    assert r.status_code == 200 and r.json()["comments"][0]["deleted"] is True


async def test_notification_preferences_and_read_all(client, people):
    r = await client.get("/v1/notifications/prefs", headers=people["editor"])
    assert r.status_code == 200
    kinds = {p["kind"]: p for p in r.json()}
    assert kinds["approval_request"]["locked"] is True and kinds["mention"]["email"] is False
    r = await client.put(
        "/v1/notifications/prefs/mention",
        json={"email": True, "in_app": True},
        headers=people["editor"],
    )
    assert r.json()["email"] is True
    r = await client.put(
        "/v1/notifications/prefs/approval_request", json={"in_app": False}, headers=people["editor"]
    )
    assert r.status_code == 422
    r = await client.put("/v1/notifications/prefs/nope", json={}, headers=people["editor"])
    assert r.status_code == 422
    assert (
        await client.post("/v1/notifications/read-all", headers=people["editor"])
    ).status_code == 200


async def test_approval_request_through_the_routes(client, people, monkeypatch):
    slug = await _project(client, "Aprobar")
    budget = await client.post(
        f"/v1/projects/{slug}/generations",
        json={
            "kind": "image",
            "provider": "gemini",
            "target": {"label": "Cierre"},
            "params": {"prompt": "x"},
        },
    )
    gid = budget.json()["id"]
    # more than one person: the default policy is owner_only. The editor's «approve» becomes a request
    r = await client.post(
        f"/v1/projects/{slug}/generations/{gid}/approve", headers=people["editor"]
    )
    assert r.status_code == 403
    body = r.json()
    assert body["code"] == "spend_owner_only" and body["approval_requested"] is True
    r = await client.post(
        f"/v1/projects/{slug}/generations/{gid}/request-approval", headers=people["editor"]
    )
    assert r.json()["already"] is True
    # the owner (dev bypass person) sees it and may answer; the editor sees theirs without buttons
    inbox = (await client.get("/v1/notifications?filter=approvals")).json()
    [req] = [i for i in inbox["items"] if i["payload"].get("generation_id") == gid]
    assert req["actionable"] is True and req["payload"]["status"] == "pending"
    mine = (await client.get("/v1/notifications?filter=approvals", headers=people["editor"])).json()
    assert all(not i["actionable"] for i in mine["items"])
    # the editor cannot answer it
    r = await client.post(f"/v1/notifications/{req['id']}/approve", headers=people["editor"])
    assert r.status_code == 403
    r = await client.post(f"/v1/notifications/{req['id']}/approve")
    assert r.status_code == 200
    assert r.json()["status"] == "approved" and r.json()["project_slug"] == slug
    # the cap blocks a second one: it stays pending
    gid2 = (
        await client.post(
            f"/v1/projects/{slug}/generations",
            json={"kind": "image", "provider": "gemini", "target": {}, "params": {"prompt": "y"}},
        )
    ).json()["id"]
    await client.post(
        f"/v1/projects/{slug}/generations/{gid2}/request-approval", headers=people["editor"]
    )
    inbox = (await client.get("/v1/notifications?filter=approvals")).json()
    [req2] = [i for i in inbox["items"] if i["payload"].get("generation_id") == gid2]
    await client.put("/v1/settings/monthly-cap", json={"monthly_cap_usd": 0})
    try:
        r = await client.post(f"/v1/notifications/{req2['id']}/approve")
        assert r.status_code == 402
    finally:
        await client.put("/v1/settings/monthly-cap", json={"monthly_cap_usd": None})
    r = await client.post(f"/v1/notifications/{req2['id']}/reject")
    assert r.status_code == 200 and r.json()["status"] == "discarded"
    told = (await client.get("/v1/notifications", headers=people["editor"])).json()
    assert {"approved", "rejected"} <= {
        i["payload"]["status"] for i in told["items"] if i["kind"] == "approval_result"
    }


async def test_activity_route(client, people):
    slug = await _project(client, "Actividad")
    await client.post(
        f"/v1/projects/{slug}/comments",
        json={"anchor_kind": "canvas", "canvas_x": 1, "canvas_y": 1, "body": "primero"},
        headers=people["editor"],
    )
    r = await client.get(f"/v1/projects/{slug}/activity?types=comentario&limit=5")
    assert r.status_code == 200
    out = r.json()
    assert [i["action"] for i in out["items"]] == ["comment.created"]
    assert out["items"][0]["actor"]["name"].startswith("Editor")
    assert out["counts"]["comentario"] == 1
    assert (await client.get(f"/v1/projects/{slug}/activity?types=nope")).status_code == 422
    assert (await client.get(f"/v1/projects/{slug}/activity?cursor=garbage")).status_code == 422
    assert (
        await client.get(f"/v1/projects/{slug}/activity", headers=people["client"])
    ).status_code == 403


async def test_changes_route_counts_what_others_did_since(client, people):
    slug = await _project(client, "Cambios")
    other = await _project(client, "Aparte")
    first = (await client.get(f"/v1/projects/{slug}/changes?since=2020-01-01T00:00:00Z")).json()
    until = first["until"]
    await client.post(
        f"/v1/projects/{slug}/comments",
        json={"anchor_kind": "canvas", "canvas_x": 1, "canvas_y": 1, "body": "mira"},
        headers=people["editor"],
    )
    await client.post(  # another project: never counted
        f"/v1/projects/{other}/comments",
        json={"anchor_kind": "canvas", "canvas_x": 1, "canvas_y": 1, "body": "ruido"},
        headers=people["editor"],
    )
    r = await client.get(f"/v1/projects/{slug}/changes", params={"since": until})
    assert r.status_code == 200
    out = r.json()
    assert out["count"] == 1 and out["kinds"] == ["comments"]
    assert [p["name"] for p in out["by"]] == ["Editor 1"]
    assert out["until"] >= until
    # the author's own web edit is not «new» to them
    own = await client.get(
        f"/v1/projects/{slug}/changes", params={"since": until}, headers=people["editor"]
    )
    assert own.json()["count"] == 0
    # nothing after the last `until`
    quiet = await client.get(f"/v1/projects/{slug}/changes", params={"since": out["until"]})
    assert quiet.json()["count"] == 0
    assert (await client.get(f"/v1/projects/{slug}/changes")).status_code == 422
    assert (await client.get(f"/v1/projects/{slug}/changes?since=ayer")).status_code == 422
    assert (
        await client.get(
            f"/v1/projects/{slug}/changes", params={"since": until}, headers=people["client"]
        )
    ).status_code == 403
    missing = await client.get("/v1/projects/no-existe/changes", params={"since": until})
    assert missing.status_code == 404
    assert missing.headers["content-type"].startswith("application/problem+json")


async def test_email_enabled_and_invitation_email_follow_the_smtp_setting(client):
    from lightwake_domain import mail

    try:
        mail.configure("", None, None)
        assert (await client.get("/v1/me")).json()["email_enabled"] is False
        off = (await client.post("/v1/invitations", json={"email": "m1@example.org"})).json()
        assert off["email_sent"] is False and off["token"]  # the link is there either way
        mail.configure("smtp://localhost:1025", "lw@example.org", "https://lw.example")
        assert (await client.get("/v1/me")).json()["email_enabled"] is True
        on = (await client.post("/v1/invitations", json={"email": "m2@example.org"})).json()
        assert on["email_sent"] is True and on["token"]
    finally:
        mail.reset()


async def test_me_reports_the_edition_that_runs(client):
    from lightwake_domain.extensions import get_extensions

    assert (await client.get("/v1/me")).json()["edition"] == "community"

    class _Cloud:
        name = "cloud"

    extensions = get_extensions()
    original = extensions.edition
    try:
        extensions.edition = _Cloud()  # type: ignore[assignment]
        assert (await client.get("/v1/me")).json()["edition"] == "cloud"
    finally:
        extensions.edition = original
