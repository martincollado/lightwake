# SPDX-License-Identifier: AGPL-3.0-or-later
"""By-id create, patch and delete of project documents (the notes of the texts page), next to the
batch PUT that keys them by (kind, title). Database `lightwake_test_api_documents`."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from .conftest import database_urls, running_app

OWNER, APP = database_urls("api_documents")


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
    return (await client.post("/v1/projects", json={"title": title})).json()["slug"]


async def _documents(client, slug: str) -> list[dict]:
    return (await client.get(f"/v1/projects/{slug}")).json()["documents"]


async def test_create_rename_and_stale(client):
    slug = await _project(client, "Notes")
    url = f"/v1/projects/{slug}/documents"
    made = await client.post(url, json={"title": "Treatment", "body_md": "one"})
    assert made.status_code == 201, made.text
    note = made.json()
    assert (note["kind"], note["title"], note["order"]) == ("note", "Treatment", 0)

    # a used title is refused, never overwritten
    again = await client.post(url, json={"title": "Treatment", "body_md": "other"})
    assert (again.status_code, again.json()["code"]) == (409, "conflict")

    renamed = await client.patch(
        f"{url}/{note['id']}",
        json={"title": "Vision", "expected_updated_at": note["updated_at"]},
    )
    assert renamed.status_code == 200, renamed.text
    assert (renamed.json()["id"], renamed.json()["body_md"]) == (note["id"], "one")
    assert [(d["title"], d["body_md"]) for d in await _documents(client, slug)] == [
        ("Vision", "one")
    ]

    stale = await client.patch(
        f"{url}/{note['id']}",
        json={"body_md": "late", "expected_updated_at": note["updated_at"]},
    )
    assert (stale.status_code, stale.json()["code"]) == (409, "stale")
    assert stale.json()["current"]["updated_at"] == renamed.json()["updated_at"]

    second = (await client.post(url, json={"title": "Second"})).json()
    assert second["order"] == 1
    taken = await client.patch(f"{url}/{second['id']}", json={"title": "Vision"})
    assert (taken.status_code, taken.json()["code"]) == (409, "conflict")

    # the batch PUT still finds a document by (kind, title), the renamed one included
    put = await client.put(url, json=[{"kind": "note", "title": "Vision", "body_md": "two"}])
    assert put.status_code == 200
    docs = await _documents(client, slug)
    assert [(d["id"], d["body_md"]) for d in docs if d["title"] == "Vision"] == [
        (note["id"], "two")
    ]


async def test_delete_by_id(client):
    slug = await _project(client, "Delete notes")
    url = f"/v1/projects/{slug}/documents"
    note = (await client.post(url, json={"title": "Gone"})).json()
    await client.patch(f"{url}/{note['id']}", json={"body_md": "changed"})
    stale = await client.delete(
        f"{url}/{note['id']}", params={"expected_updated_at": note["updated_at"]}
    )
    assert (stale.status_code, stale.json()["code"]) == (409, "stale")
    gone = await client.delete(f"{url}/{note['id']}")
    assert gone.status_code == 200, gone.text
    assert gone.json()["deleted"] == ["Gone"] and gone.json()["snapshot_id"]
    assert await _documents(client, slug) == []
    assert (await client.delete(f"{url}/{note['id']}")).status_code == 404


async def test_bounds_studio_kind_other_project_and_viewer(client, viewer):
    slug = await _project(client, "Guarded notes")
    other = await _project(client, "Another")
    url = f"/v1/projects/{slug}/documents"
    note = (await client.post(url, json={"title": "Mine"})).json()

    for body in ({"title": "  "}, {"title": "x" * 301}, {"title": "a", "kind": "voice_direction"}):
        assert (await client.post(url, json=body)).status_code == 422, body
    for body in ({"title": None}, {"kind": "source"}):
        assert (await client.patch(f"{url}/{note['id']}", json=body)).status_code == 422, body

    await client.put(url, json=[{"kind": "voice_direction", "title": "Direction"}])
    studio = next(d for d in await _documents(client, slug) if d["kind"] == "voice_direction")
    refused = await client.patch(f"{url}/{studio['id']}", json={"body_md": "x"})
    assert refused.status_code == 422
    assert (await client.delete(f"{url}/{studio['id']}")).status_code == 422

    elsewhere = f"/v1/projects/{other}/documents/{note['id']}"
    assert (await client.patch(elsewhere, json={"body_md": "x"})).status_code == 404
    assert (await client.delete(elsewhere)).status_code == 404

    for response in (
        await client.post(url, json={"title": "No"}, headers=viewer),
        await client.patch(f"{url}/{note['id']}", json={"body_md": "no"}, headers=viewer),
        await client.delete(f"{url}/{note['id']}", headers=viewer),
    ):
        assert response.status_code == 403, response.text
