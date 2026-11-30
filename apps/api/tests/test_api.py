# SPDX-License-Identifier: AGPL-3.0-or-later
"""API end to end over ASGI, real PostgreSQL (database lightwake_test_api), app role + RLS."""

from datetime import UTC, datetime, timedelta
import json

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from .conftest import OWNER, ROOT


async def test_health_and_me_with_dev_bypass(client):
    health = (await client.get("/healthz")).json()
    assert health["status"] == "ok"
    assert isinstance(health["version"], str) and health["version"]
    me = (await client.get("/v1/me")).json()
    assert me["role"] == "owner"  # first user of the instance becomes owner


async def test_project_flow(client):
    example = json.loads((ROOT / "fixtures/example/planos.json").read_text())
    r = await client.post("/v1/import/v0", json=example)
    assert r.status_code == 201, r.text
    slug = r.json()["slug"]

    doc = (await client.get(f"/v1/projects/{slug}")).json()
    assert [s["code"] for s in doc["shots"]] == ["1.1", "1.2", "1.3", "2.1", "2.2"]
    assert (await client.get(f"/v1/projects/{slug}/v0")).json() == example

    r = await client.put(
        f"/v1/projects/{slug}/shots/1.3/reality", json={"status": "safe", "note": "ok"}
    )
    assert r.json()["status"] == "safe"

    pending = (await client.get(f"/v1/projects/{slug}/pending")).json()
    assert "1.3" not in pending["to_check"]
    assert pending["no_frame"] == ["1.1", "1.2", "1.3", "2.1", "2.2"]

    r = await client.post(f"/v1/projects/{slug}/exports/guide", json={"dates": ["2026-11-25"]})
    assert r.status_code == 200
    assert r.headers["content-type"].startswith("text/html")
    assert "Marea baja" in r.text


async def test_canvas_and_proposal_flow(client):
    r = await client.post("/v1/projects", json={"title": "Lienzo de prueba"})
    slug = r.json()["slug"]
    await client.put(
        f"/v1/projects/{slug}/shots",
        json=[{"code": "1.1", "what": "A"}, {"code": "1.2", "what": "B"}],
    )
    assert (await client.post(f"/v1/projects/{slug}/canvas/layout")).json()["count"] == 2
    view = (await client.get(f"/v1/projects/{slug}/canvas")).json()
    assert {n["data"]["code"] for n in view["nodes"] if n["kind"] == "shot"} == {"1.1", "1.2"}

    prop = (
        await client.post(
            f"/v1/projects/{slug}/proposals",
            json={
                "request": "uno más",
                "changes": [{"op": "upsert_shot", "data": {"code": "1.3", "what": "C"}}],
            },
        )
    ).json()
    assert prop["status"] == "pending"
    r = await client.post(f"/v1/projects/{slug}/proposals/{prop['id']}/accept", json={})
    assert r.json()["status"] == "accepted"
    doc = (await client.get(f"/v1/projects/{slug}")).json()
    assert [s["code"] for s in doc["shots"]] == ["1.1", "1.2", "1.3"]
    snaps = (await client.get(f"/v1/projects/{slug}/snapshots")).json()
    assert len(snaps) == 1


async def test_problem_json_on_missing_project(client):
    r = await client.get("/v1/projects/does-not-exist")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/problem+json")
    assert r.json()["code"] == "not_found"


async def test_validation_error_on_bad_code(client):
    r = await client.post("/v1/projects", json={"title": "Validación"})
    slug = r.json()["slug"]
    r = await client.put(f"/v1/projects/{slug}/shots", json=[{"code": "x"}])
    assert r.status_code == 422


async def test_sun_endpoint(client):
    r = await client.get(
        "/v1/sun",
        params={"lat": 51.4769, "lon": -0.0005, "date": "2026-06-21", "tz": "Europe/London"},
    )
    body = r.json()
    # ISO-8601 instants with the zone offset (the web parses them), not "HH:MM".
    assert body["sunrise"].startswith("2026-06-21T04:") and body["sunrise"].endswith("+01:00")
    assert body["noon"].startswith("2026-06-21T13:")
    assert all(w["start"].endswith("+01:00") for w in body["windows"])


async def test_real_better_auth_session_is_accepted(client):
    """A session row as Better Auth writes it authenticates a second user only if invited."""
    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """INSERT INTO "user"(id,name,email,"emailVerified") VALUES ('u2','Dos','dos@example.org',true)"""
            )
        )
        await conn.execute(
            text(
                """INSERT INTO session(id,"expiresAt",token,"userId") VALUES ('s2',:exp,'tok-2','u2')"""
            ),
            {"exp": datetime.now(UTC) + timedelta(days=1)},
        )
    await engine.dispose()
    r = await client.get("/v1/me", headers={"Authorization": "Bearer tok-2"})
    assert r.status_code == 403  # not invited: membership is decided by the API (ADR-005)

    inv = (
        await client.post("/v1/invitations", json={"email": "dos@example.org", "role": "editor"})
    ).json()
    r = await client.get(
        "/v1/me", headers={"Authorization": "Bearer tok-2", "X-Invitation": inv["token"]}
    )
    assert r.status_code == 200
    assert r.json()["role"] == "editor"


async def test_invitations_list_says_when_each_was_sent(client):
    made = (
        await client.post("/v1/invitations", json={"email": "cuando@example.org", "role": "viewer"})
    ).json()
    listed = {i["id"]: i for i in (await client.get("/v1/invitations")).json()}
    sent = datetime.fromisoformat(listed[made["id"]]["created_at"])
    assert abs((datetime.now(UTC) - sent).total_seconds()) < 60
    assert "token" not in listed[made["id"]]  # the clear token is shown once, on creation


async def test_upload_frame_and_reference(client):
    slug = (await client.post("/v1/projects", json={"title": "Medios"})).json()["slug"]
    await client.put(f"/v1/projects/{slug}/shots", json=[{"code": "1.1", "what": "A"}])
    png = b"\x89PNG\r\n\x1a\n" + b"1" * 16
    up = await client.post(
        f"/v1/projects/{slug}/assets",
        files={"file": ("f.png", png, "image/png")},
        data={"kind": "frame"},
    )
    assert up.status_code == 201, up.text
    asset = up.json()["id"]
    fr = await client.post(f"/v1/projects/{slug}/shots/1.1/frames", json={"asset_id": asset})
    assert fr.json()["active"] is True
    got = await client.get(f"/v1/assets/{asset}")
    assert got.content == png
    ref = await client.post(
        "/v1/references/upload",
        files={"file": ("r.png", png, "image/png")},
        data={"title": "Luz", "tags": "luz,plano"},
    )
    assert ref.json()["tags"] == ["luz", "plano"]
    assert len((await client.get("/v1/references", params={"tag": "luz"})).json()) == 1
    assert (await client.delete(f"/v1/references/{ref.json()['id']}")).status_code == 204
    assert (await client.get("/v1/references")).json() == []
    assert (await client.delete(f"/v1/references/{ref.json()['id']}")).status_code == 404


async def test_photo_fields_on_a_photo_project_and_validation(client):
    photo = {
        "orientation": "square",
        "takes_target": 4,
        "delivery_target": "print",
        "delivery": "30x40 cm",
    }
    slug = (await client.post("/v1/projects", json={"title": "Fotos", "kind": "photo"})).json()[
        "slug"
    ]
    r = await client.put(f"/v1/projects/{slug}/shots", json=[{"code": "1.1", "what": "A", **photo}])
    assert r.status_code == 200, r.text
    shot = (await client.get(f"/v1/projects/{slug}")).json()["shots"][0]
    assert {k: shot[k] for k in photo} == photo
    for bad in ({"orientation": "tilted"}, {"takes_target": 100}, {"delivery_target": "tv"}):
        r = await client.put(f"/v1/projects/{slug}/shots", json=[{"code": "1.1", **bad}])
        assert r.status_code == 422, bad

    # a video project accepts the same body and keeps none of it
    video = (await client.post("/v1/projects", json={"title": "Video"})).json()["slug"]
    r = await client.put(
        f"/v1/projects/{video}/shots", json=[{"code": "1.1", "what": "A", **photo}]
    )
    assert r.status_code == 200, r.text
    shot = (await client.get(f"/v1/projects/{video}")).json()["shots"][0]
    assert all(shot[k] is None for k in photo)
