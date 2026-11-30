# SPDX-License-Identifier: AGPL-3.0-or-later
"""The generic asset route and export files: a reader must not fetch a private project's
dossier PDF by id. Database `lightwake_test_api_assetacl`."""

from datetime import UTC, datetime, timedelta
import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from .conftest import ROOT, database_urls, running_app

OWNER, APP = database_urls("api_assetacl")
EXAMPLE = json.loads((ROOT / "fixtures/example/planos.json").read_text())
PDF = b"%PDF-1.7\n% fake\n"


@pytest.fixture(scope="module")
async def client(tmp_path_factory):
    async with running_app(
        OWNER, APP, tmp_path_factory.mktemp("storage"), legacy_access=False
    ) as c:
        yield c


async def _sql(sql: str, **params):
    engine = create_async_engine(OWNER)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(text(sql), params)
            return result.all() if result.returns_rows else []
    finally:
        await engine.dispose()


async def _reader(client, slug: str | None = None) -> dict[str, str]:
    """A viewer; with `slug`, on that project (ADR-038: a member sees only their projects)."""
    uid = f"u-viewer-{uuid.uuid4().hex[:6]}"
    email = f"{uid}@example.org"
    await _sql(
        """INSERT INTO "user"(id,name,email,"emailVerified") VALUES (:i,:n,:e,true)""",
        i=uid,
        n="viewer",
        e=email,
    )
    await _sql(
        """INSERT INTO session(id,"expiresAt",token,"userId") VALUES (:i,:x,:t,:u)""",
        i=f"s-{uid}",
        x=datetime.now(UTC) + timedelta(days=1),
        t=f"tok-{uid}",
        u=uid,
    )
    body: dict = {"email": email, "role": "viewer"}
    if slug:
        [(pid,)] = await _sql("SELECT id FROM projects WHERE slug = :s", s=slug)
        body.update(project_id=str(pid), project_role="viewer")
    inv = (await client.post("/v1/invitations", json=body)).json()
    return {"Authorization": f"Bearer tok-{uid}", "X-Invitation": inv["token"]}


async def _asset(slug: str, *, export_kind: str | None) -> str:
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
    if export_kind:
        await _sql(
            """INSERT INTO exports(id, workspace_id, project_id, kind, params, asset_id, status)
               VALUES (gen_random_uuid(), :w, :p, :k, '{}'::jsonb, :a, 'done')""",
            w=ws,
            p=pid,
            k=export_kind,
            a=asset_id,
        )
    return str(asset_id)


async def test_a_reader_cannot_fetch_a_private_projects_export_file(client):
    r = await client.post("/v1/import/v0", json={**EXAMPLE, "proyecto": "Asset acl private"})
    slug = r.json()["slug"]  # imported projects are private
    reader = await _reader(client, slug)
    outsider = await _reader(client)  # a member of the workspace who is not on the project
    dossier = await _asset(slug, export_kind="dossier_pdf")
    assert (await client.get(f"/v1/assets/{dossier}", headers=reader)).status_code == 403
    assert (await client.get(f"/v1/assets/{dossier}", headers=outsider)).status_code == 404
    assert (await client.get(f"/v1/assets/{dossier}")).status_code == 200  # the owner


async def test_plain_assets_stay_readable_by_readers(client):
    r = await client.post("/v1/import/v0", json={**EXAMPLE, "proyecto": "Asset acl plain"})
    slug = r.json()["slug"]
    reader = await _reader(client, slug)
    outsider = await _reader(client)
    plain = await _asset(slug, export_kind=None)
    assert (await client.get(f"/v1/assets/{plain}", headers=reader)).status_code == 200
    assert (await client.get(f"/v1/assets/{plain}", headers=outsider)).status_code == 404
    assert (  # nor its renditions list
        await client.get(f"/v1/assets/{plain}/derivatives", headers=outsider)
    ).status_code == 404
