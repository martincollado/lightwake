# SPDX-License-Identifier: AGPL-3.0-or-later
"""Per-row location routes the web uses (create, patch, delete, link and unlink a shot): thin
calls into the location services. Roles, validation, problem+json and the delete snapshot.
Database `lightwake_test_api_sitios`."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from .conftest import database_urls, running_app

OWNER, APP = database_urls("api_sitios")


@pytest.fixture(scope="module")
async def client(tmp_path_factory):
    async with running_app(OWNER, APP, tmp_path_factory.mktemp("storage")) as c:
        yield c


@pytest.fixture(scope="module")
async def viewer(client):
    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                """INSERT INTO "user"(id,name,email,"emailVerified")
                VALUES ('u-viewer','viewer','viewer@example.org',true)"""
            )
        )
        await conn.execute(
            text(
                """INSERT INTO session(id,"expiresAt",token,"userId")
                VALUES ('s-viewer',:x,'tok-viewer','u-viewer')"""
            ),
            {"x": datetime.now(UTC) + timedelta(days=1)},
        )
    await engine.dispose()
    inv = (
        await client.post("/v1/invitations", json={"email": "viewer@example.org", "role": "viewer"})
    ).json()
    return {"Authorization": "Bearer tok-viewer", "X-Invitation": inv["token"]}


async def _project(client, title: str) -> str:
    slug = (await client.post("/v1/projects", json={"title": title})).json()["slug"]
    r = await client.put(
        f"/v1/projects/{slug}/shots",
        json=[
            {"code": "1.1", "what": "A", "locations": ["Plaza", "Muelle"]},
            {"code": "1.2", "what": "B"},
        ],
    )
    assert r.status_code == 200, r.text
    return slug


async def test_create_patch_rename_and_conflict(client):
    slug = await _project(client, "Crear")
    r = await client.post(
        f"/v1/projects/{slug}/locations",
        json={"name": "Faro", "lat": 43.77, "lon": -3.79, "access": "Libre"},
    )
    assert r.status_code == 201, r.text
    faro = r.json()
    assert faro["reality"] == "to_check" and faro["slug"] == "faro"
    dup = await client.post(f"/v1/projects/{slug}/locations", json={"name": "Faro"})
    assert dup.status_code == 409
    assert dup.headers["content-type"].startswith("application/problem+json")
    r = await client.patch(
        f"/v1/projects/{slug}/locations/{faro['id']}",
        json={"name": "Faro de Cabo Mayor", "notes": None, "public": False},
    )
    assert r.status_code == 200, r.text
    assert r.json()["slug"] == "faro-de-cabo-mayor" and r.json()["public"] is False
    listed = (await client.get(f"/v1/projects/{slug}/locations")).json()
    assert sorted(x["name"] for x in listed) == ["Faro de Cabo Mayor", "Muelle", "Plaza"]


async def test_validation_422_for_the_shape_and_problem_json_for_the_rules(client):
    slug = await _project(client, "Validar")
    base = f"/v1/projects/{slug}/locations"
    for body in ({"name": "A", "lat": 95, "lon": 0}, {"name": "A", "bogus": 1}):
        assert (await client.post(base, json=body)).status_code == 422, body
    for body in ({"name": "A", "lat": 43}, {"name": "A", "timezone": "Mars/Base"}):
        r = await client.post(base, json=body)
        assert r.status_code == 422, (body, r.text)
        assert r.headers["content-type"].startswith("application/problem+json"), body
    r = await client.patch(f"{base}/plaza", json={"name": None})
    assert r.status_code == 422
    assert r.headers["content-type"].startswith("application/problem+json")
    r = await client.patch(f"{base}/nope", json={"public": True})
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/problem+json")


async def test_link_and_unlink_a_shot_keep_primary_first(client):
    slug = await _project(client, "Enlazar")
    faro = (await client.post(f"/v1/projects/{slug}/locations", json={"name": "Faro"})).json()
    base = f"/v1/projects/{slug}/locations/{faro['slug']}/shots"
    r = await client.put(f"{base}/1.1", json={"role": "primary"})
    assert r.status_code == 200, r.text
    assert [(s["code"], s["role"]) for s in r.json()["shots"]] == [("1.1", "primary")]
    plaza = (await client.get(f"/v1/projects/{slug}/locations/plaza")).json()
    assert plaza["shots"][0]["role"] == "alternative"
    r = await client.put(f"{base}/1.2", json={"role": "alternative"})
    assert {s["code"]: s["role"] for s in r.json()["shots"]} == {
        "1.1": "primary",
        "1.2": "primary",  # the only place of 1.2
    }
    assert (await client.put(f"{base}/9.9", json={})).status_code == 404
    assert (await client.put(f"{base}/1.2", json={"role": "side"})).status_code in (400, 422)
    r = await client.delete(f"{base}/1.1")
    assert r.status_code == 200 and [s["code"] for s in r.json()["shots"]] == ["1.2"]
    assert (await client.delete(f"{base}/1.1")).status_code == 404


async def test_delete_one_returns_the_snapshot_and_is_undoable(client):
    slug = await _project(client, "Borrar")
    r = await client.delete(f"/v1/projects/{slug}/locations/plaza")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["deleted"] == ["Plaza"] and body["snapshot_id"]
    snaps = (await client.get(f"/v1/projects/{slug}/snapshots")).json()
    assert [s["id"] for s in snaps] == [body["snapshot_id"]]
    left = (await client.get(f"/v1/projects/{slug}/locations")).json()
    assert [x["name"] for x in left] == ["Muelle"]
    assert (await client.delete(f"/v1/projects/{slug}/locations/plaza")).status_code == 404
    r = await client.post(f"/v1/projects/{slug}/snapshots/{body['snapshot_id']}/restore")
    assert r.status_code == 200
    names = [x["name"] for x in (await client.get(f"/v1/projects/{slug}/locations")).json()]
    assert sorted(names) == ["Muelle", "Plaza"]


async def test_a_viewer_reads_but_cannot_write(client, viewer):
    slug = await _project(client, "Roles")
    base = f"/v1/projects/{slug}/locations"
    assert (await client.get(base, headers=viewer)).status_code == 200
    assert (await client.post(base, json={"name": "X"}, headers=viewer)).status_code == 403
    assert (
        await client.patch(f"{base}/plaza", json={"public": False}, headers=viewer)
    ).status_code == 403
    assert (await client.delete(f"{base}/plaza", headers=viewer)).status_code == 403
    assert (
        await client.put(f"{base}/muelle/shots/1.2", json={}, headers=viewer)
    ).status_code == 403
    assert (await client.delete(f"{base}/muelle/shots/1.1", headers=viewer)).status_code == 403
    assert len((await client.get(base)).json()) == 2


async def test_the_sheet_carries_the_source_and_day_of_each_shot_reality(client):
    slug = await _project(client, "Fuente")
    r = await client.put(
        f"/v1/projects/{slug}/shots/1.1/reality",
        json={"status": "safe", "note": "Visita 22/11", "checked_on": "2026-11-22"},
    )
    assert r.status_code == 200, r.text
    plaza = (await client.get(f"/v1/projects/{slug}/locations/plaza")).json()
    shot = plaza["shots"][0]
    assert (shot["reality"], shot["reality_note"], shot["reality_checked_on"]) == (
        "safe",
        "Visita 22/11",
        "2026-11-22",
    )
    assert plaza["reality"] == "safe"
