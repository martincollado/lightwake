# SPDX-License-Identifier: AGPL-3.0-or-later
"""Client dossier over the API: request, list, download, roles and privacy.
Database `lightwake_test_dossier` (TEST_OWNER_DATABASE_URL / TEST_DATABASE_URL). The PDF itself is
rendered by the worker and tested there (apps/worker/tests/test_dossier.py)."""

from datetime import UTC, datetime, timedelta
import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from .conftest import ROOT, database_urls, running_app

OWNER, APP = database_urls("api_dossier")
EXAMPLE = json.loads((ROOT / "fixtures/example/planos.json").read_text())
PDF = b"%PDF-1.7\n% fake\n"


@pytest.fixture(scope="module")
async def client(tmp_path_factory):
    async with running_app(OWNER, APP, tmp_path_factory.mktemp("storage")) as c:
        yield c


async def _sql(sql: str, **params):
    engine = create_async_engine(OWNER)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(text(sql), params)
            return result.all() if result.returns_rows else []
    finally:
        await engine.dispose()


async def _project(client, title: str, *, public: bool = False) -> str:
    r = await client.post("/v1/import/v0", json={**EXAMPLE, "proyecto": title})
    slug = r.json()["slug"]
    if public:
        await client.patch(f"/v1/projects/{slug}", json={"privacy": "public"})
    return slug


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


async def test_request_queues_the_worker_job_and_lists_it(client):
    slug = await _project(client, "Dossier request", public=True)
    r = await client.post(f"/v1/projects/{slug}/dossier", json={"dates": ["2026-11-25"]})
    assert r.status_code == 202, r.text
    body = r.json()
    assert (
        body["kind"] == "dossier_pdf" and body["status"] == "pending" and body["asset_id"] is None
    )
    [(kind, payload)] = await _sql("SELECT kind, payload FROM jobs WHERE id = :i", i=body["job_id"])
    assert kind == "generate_dossier"
    assert payload["export_id"] == body["id"] and payload["dates"] == ["2026-11-25"]
    assert payload["references"] == []  # nothing from the library unless it is picked

    listed = (await client.get(f"/v1/projects/{slug}/dossier")).json()
    assert [e["id"] for e in listed] == [body["id"]]
    # other kinds of export do not show up in the dossier list
    await client.post(f"/v1/projects/{slug}/exports", json={"kind": "guide"})
    assert len((await client.get(f"/v1/projects/{slug}/dossier")).json()) == 1


async def test_download_only_when_done_and_only_from_its_own_project(client):
    slug = await _project(client, "Dossier download", public=True)
    other = await _project(client, "Dossier download other", public=True)
    export = (await client.post(f"/v1/projects/{slug}/dossier", json={})).json()
    url = f"/v1/projects/{slug}/dossier/{export['id']}/download"
    assert (await client.get(url)).status_code == 404  # not rendered yet

    # what the worker does when it finishes
    from lightwake_api.main import app

    [(ws, pid)] = await _sql("SELECT workspace_id, id FROM projects WHERE slug = :s", s=slug)
    key, sha = await app.state.storage.put(ws, PDF, ".pdf")
    [(asset_id,)] = await _sql(
        """INSERT INTO assets(id, workspace_id, project_id, kind, storage, key, sha256, mime, origin,
           original_name) VALUES (gen_random_uuid(), :w, :p, 'file', 'object', :k, :h,
           'application/pdf', 'generated', 'dossier.pdf') RETURNING id""",
        w=ws,
        p=pid,
        k=key,
        h=sha,
    )
    await _sql(
        "UPDATE exports SET status = 'done', asset_id = :a WHERE id = :e",
        a=asset_id,
        e=export["id"],
    )

    r = await client.get(url)
    assert r.status_code == 200 and r.content == PDF
    assert r.headers["content-type"] == "application/pdf"
    assert r.headers["content-disposition"] == 'attachment; filename="dossier.pdf"'
    assert r.headers["cache-control"] == "private, no-store"
    # the same export id through another project's URL is not found
    assert (
        await client.get(f"/v1/projects/{other}/dossier/{export['id']}/download")
    ).status_code == 404
    assert (
        await client.get(f"/v1/projects/{slug}/dossier/{uuid.uuid4()}/download")
    ).status_code == 404


async def test_an_export_of_another_kind_is_not_a_dossier(client):
    slug = await _project(client, "Dossier kinds", public=True)
    guide = (await client.post(f"/v1/projects/{slug}/exports", json={"kind": "guide"})).json()
    r = await client.get(f"/v1/projects/{slug}/dossier/{guide['id']}/download")
    assert r.status_code == 404


async def test_roles(client):
    slug = await _project(client, "Dossier roles", public=True)
    viewer = await _member(client, "viewer")
    editor = await _member(client, "editor")
    assert (
        await client.post(f"/v1/projects/{slug}/dossier", json={}, headers=viewer)
    ).status_code == 403
    assert (await client.get(f"/v1/projects/{slug}/dossier", headers=viewer)).status_code == 200
    assert (
        await client.post(f"/v1/projects/{slug}/dossier", json={}, headers=editor)
    ).status_code == 202


async def test_a_private_projects_dossier_is_for_its_owner_only(client):
    slug = await _project(client, "Dossier private")  # imported projects are private
    editor = await _member(client, "editor")
    assert (
        await client.post(f"/v1/projects/{slug}/dossier", json={}, headers=editor)
    ).status_code == 403
    mine = await client.post(f"/v1/projects/{slug}/dossier", json={})
    assert mine.status_code == 202
    # and the file is the owner's to download, not the editor's
    assert (
        await client.get(
            f"/v1/projects/{slug}/dossier/{mine.json()['id']}/download", headers=editor
        )
    ).status_code == 403


async def test_references_must_exist_in_this_workspace_and_are_capped(client):
    slug = await _project(client, "Dossier refs", public=True)
    r = await client.post(f"/v1/projects/{slug}/dossier", json={"references": [str(uuid.uuid4())]})
    assert r.status_code == 422
    too_many = [str(uuid.uuid4()) for _ in range(13)]
    assert (
        await client.post(f"/v1/projects/{slug}/dossier", json={"references": too_many})
    ).status_code == 422
    too_many_days = [f"2026-12-{d:02d}" for d in range(1, 10)]
    assert (
        await client.post(f"/v1/projects/{slug}/dossier", json={"dates": too_many_days})
    ).status_code == 422
