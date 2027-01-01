# SPDX-License-Identifier: AGPL-3.0-or-later
"""Archive, recover and delete a project over HTTP: the answers the web reads."""

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from .conftest import OWNER


async def _generation(project_id: str, status: str) -> None:
    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        await conn.execute(
            text(
                "INSERT INTO generations (id, workspace_id, project_id, provider, kind, target, "
                "params, external_ids, cost_unit, status) SELECT gen_random_uuid(), workspace_id, "
                "id, 'test', 'image', '{}', '{}', '{}', 'USD', :status FROM projects "
                "WHERE id = CAST(:id AS uuid)"
            ),
            {"id": project_id, "status": status},
        )
    await engine.dispose()


async def test_archive_recover_and_delete(client):
    project = (await client.post("/v1/projects", json={"title": "Se va entero"})).json()
    base = f"/v1/projects/{project['slug']}"

    gone = (await client.post(f"{base}/archive")).json()
    assert gone["status"] == "archived" and gone["archived_at"]
    back = (await client.post(f"{base}/recover")).json()
    assert back["status"] == project["status"] and back["archived_at"] is None

    await _generation(project["id"], "running")
    preview = (await client.get(f"{base}/deletion")).json()
    assert preview["title"] == "Se va entero" and preview["generating"] == 1
    r = await client.delete(base, params={"confirm": "Se va entero"})
    assert r.status_code == 409, r.text
    assert r.json()["code"] == "project_generating"
    assert r.json()["context"]["generating"] == "1"

    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        await conn.execute(
            text("UPDATE generations SET status = 'failed' WHERE project_id = CAST(:id AS uuid)"),
            {"id": project["id"]},
        )
    await engine.dispose()
    assert (await client.delete(base, params={"confirm": "Otro"})).status_code == 422
    assert (await client.delete(base, params={"confirm": "Se va entero"})).status_code == 204
    assert (await client.get(base)).status_code == 404
