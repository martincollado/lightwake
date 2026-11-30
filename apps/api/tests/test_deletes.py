# SPDX-License-Identifier: AGPL-3.0-or-later
"""DELETE routes of parts, shots, locations, permits, people and documents (ADR-036): thin calls
into the delete services. Database `lightwake_test_api_deletes`."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from .conftest import database_urls, running_app

OWNER, APP = database_urls("api_deletes")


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
    await client.put(f"/v1/projects/{slug}/permits", json=[{"entity": "Puerto"}])
    await client.put(f"/v1/projects/{slug}/documents", json=[{"kind": "note", "title": "Nota"}])
    await client.post(f"/v1/projects/{slug}/people", json=[{"name": "Ana"}])
    r = await client.put(
        f"/v1/projects/{slug}/shots",
        json=[
            {"code": "1.1", "what": "A", "locations": ["Plaza"], "permits": ["Puerto"]},
            {"code": "1.2", "what": "B"},
            {"code": "1.3", "what": "C"},
        ],
    )
    assert r.status_code == 200, r.text
    return slug


async def _delete(client, url: str, body: dict, **kw):
    return await client.request("DELETE", url, json=body, **kw)


async def test_delete_shots_reports_snapshot_missing_and_renumbers(client):
    slug = await _project(client, "Shots")
    r = await _delete(client, f"/v1/projects/{slug}/shots", {"refs": ["1.2", "8.8"]})
    assert r.status_code == 200, r.text
    body = r.json()
    assert (body["deleted"], body["missing"]) == (["1.2"], ["8.8"])
    snaps = (await client.get(f"/v1/projects/{slug}/snapshots")).json()
    assert [s["id"] for s in snaps] == [body["snapshot_id"]]
    assert snaps[0]["label"] == "auto: before deleting shots 1.2"
    doc = (await client.get(f"/v1/projects/{slug}")).json()
    assert [s["code"] for s in doc["shots"]] == ["1.1", "1.2"]  # 1.3 became 1.2
    again = await _delete(client, f"/v1/projects/{slug}/shots", {"refs": ["1.3"]})
    assert again.json()["missing"] == ["1.3"] and again.json()["snapshot_id"] is None
    # undo: the owner restores the snapshot
    r = await client.post(f"/v1/projects/{slug}/snapshots/{body['snapshot_id']}/restore")
    assert r.status_code == 200
    doc = (await client.get(f"/v1/projects/{slug}")).json()
    assert [s["code"] for s in doc["shots"]] == ["1.1", "1.2", "1.3"]


async def test_part_with_shots_conflicts_then_goes_with_the_flag(client):
    slug = await _project(client, "Parts")
    r = await _delete(client, f"/v1/projects/{slug}/parts", {"refs": ["1"]})
    assert r.status_code == 409
    r = await _delete(client, f"/v1/projects/{slug}/parts", {"refs": ["1"], "with_shots": True})
    assert r.status_code == 200 and r.json()["deleted"] == ["1"]
    assert (await client.get(f"/v1/projects/{slug}")).json()["shots"] == []


async def test_locations_permits_people_documents(client):
    slug = await _project(client, "Rest")
    for kind, ref in [
        ("locations", "Plaza"),
        ("permits", "Puerto"),
        ("people", "Ana"),
        ("documents", "Nota"),
    ]:
        r = await _delete(client, f"/v1/projects/{slug}/{kind}", {"refs": [ref]})
        assert r.status_code == 200 and r.json()["deleted"] == [ref], (kind, r.text)
        again = await _delete(client, f"/v1/projects/{slug}/{kind}", {"refs": [ref]})
        assert again.json()["missing"] == [ref]
    doc = (await client.get(f"/v1/projects/{slug}")).json()
    assert (doc["locations"], doc["permits"], doc["documents"]) == ([], [], [])
    assert len(doc["shots"]) == 3


async def test_viewer_is_refused_and_a_wrong_project_is_not_found(client, viewer):
    slug = await _project(client, "Roles")
    r = await _delete(client, f"/v1/projects/{slug}/shots", {"refs": ["1.1"]}, headers=viewer)
    assert r.status_code == 403
    r = await _delete(client, "/v1/projects/nope/shots", {"refs": ["1.1"]})
    assert r.status_code == 404
    assert len((await client.get(f"/v1/projects/{slug}")).json()["shots"]) == 3
