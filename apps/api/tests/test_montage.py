# SPDX-License-Identifier: AGPL-3.0-or-later
"""Takes and the montage: runner upload (idempotent), rating, best, order, the conform package,
roles, project scoping and that no read model leaks `source_ref`.
Database `lightwake_test_api_montage`."""

from datetime import UTC, datetime, timedelta
import json
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_domain.db import bind_workspace

from .conftest import ROOT, database_urls, running_app

OWNER, APP = database_urls("api_montage")
EXAMPLE = json.loads((ROOT / "fixtures/example/planos.json").read_text())
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
PATH = "/Volumes/SSD/rushes/A001_C001.mov"  # the sentinel that must never come back on a read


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


async def _project(client, title: str) -> str:
    r = await client.post("/v1/import/v0", json={**EXAMPLE, "proyecto": title})
    assert r.status_code == 201, r.text
    return r.json()["slug"]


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


def _take(i: int, shot: str | None = "1.1", **over) -> dict:
    return {
        "source_ref": f"{PATH}#{i}",
        "clip_name": f"A001_C00{i}.mov",
        "in_s": 0,
        "out_s": 4 + i,
        "shot": shot,
        "still": f"still{i}.png",
        **over,
    }


async def _upload(client, slug: str, takes: list[dict], png: bytes = PNG, headers=None):
    files = [("stills", (t["still"], png, "image/png")) for t in takes if t.get("still")]
    return await client.put(
        f"/v1/runner/rushes/{slug}",
        data={"report": json.dumps({"takes": takes})},
        files=files or None,
        headers=headers,
    )


async def _takes(client, slug: str, **params) -> list[dict]:
    r = await client.get(f"/v1/projects/{slug}/takes", params=params)
    assert r.status_code == 200, r.text
    return r.json()


async def test_upload_is_idempotent_and_keeps_the_editors_calls(client):
    slug = await _project(client, "Montage upload")
    r = await _upload(client, slug, [_take(1), _take(2, shot=None), _take(3, shot="9.9")])
    assert r.status_code == 200, r.text
    assert r.json() == {"created": 3, "updated": 0, "unmatched_shots": ["9.9"]}
    rows = await _takes(client, slug)
    assert len(rows) == 3
    first = next(t for t in rows if t["clip_name"] == "A001_C001.mov")
    assert first["shot"] == "1.1"
    assert first["thumbnail_asset_id"]
    assert (
        await client.patch(f"/v1/projects/{slug}/takes/{first['id']}", json={"rating": 4})
    ).status_code == 200

    again = await _upload(client, slug, [_take(1), _take(2, shot=None), _take(3, shot="9.9")])
    assert again.json()["created"] == 0 and again.json()["updated"] == 3
    rows = await _takes(client, slug)
    assert len(rows) == 3
    kept = next(t for t in rows if t["id"] == first["id"])
    assert kept["rating"] == 4
    assert kept["thumbnail_asset_id"] == first["thumbnail_asset_id"]  # same picture, same asset

    changed = await _upload(client, slug, [_take(1)], png=PNG + b"1")
    assert changed.status_code == 200
    new = next(t for t in await _takes(client, slug) if t["id"] == first["id"])
    assert new["thumbnail_asset_id"] != first["thumbnail_asset_id"]


async def test_upload_refuses_bad_reports_and_non_images(client):
    slug = await _project(client, "Montage bad")
    r = await client.put(f"/v1/runner/rushes/{slug}", data={"report": "not json"})
    assert r.status_code == 422
    r = await _upload(client, slug, [_take(1, out_s=0)])
    assert r.status_code == 422
    files = [("stills", ("still1.png", b"<script>", "text/html"))]
    r = await client.put(
        f"/v1/runner/rushes/{slug}",
        data={"report": json.dumps({"takes": [_take(1)]})},
        files=files,
    )
    assert r.status_code == 422
    assert (await _takes(client, slug)) == []


async def test_best_orders_the_montage_and_unmarking_removes_it(client):
    slug = await _project(client, "Montage order")
    await _upload(client, slug, [_take(i) for i in (1, 2, 3)])
    ids = {t["clip_name"]: t["id"] for t in await _takes(client, slug)}
    a, b, c = ids["A001_C001.mov"], ids["A001_C002.mov"], ids["A001_C003.mov"]
    for tid in (c, a, b):
        r = await client.patch(f"/v1/projects/{slug}/takes/{tid}", json={"best": True})
        assert r.status_code == 200
    assert [t["id"] for t in (await client.get(f"/v1/projects/{slug}/montage")).json()] == [c, a, b]

    put = await client.put(f"/v1/projects/{slug}/montage", json={"take_ids": [a, b, c]})
    assert [t["id"] for t in put.json()] == [a, b, c]
    assert [t["montage_pos"] for t in put.json()] == [0, 1, 2]

    await client.patch(f"/v1/projects/{slug}/takes/{b}", json={"best": False})
    assert [t["id"] for t in (await client.get(f"/v1/projects/{slug}/montage")).json()] == [a, c]
    # a subset leaves the others best but out of the montage
    put = await client.put(f"/v1/projects/{slug}/montage", json={"take_ids": [c]})
    assert [t["id"] for t in put.json()] == [c]
    best = await _takes(client, slug, best="true")
    assert {t["id"] for t in best} == {a, c}

    # a take that is not best, or a duplicate, cannot be ordered
    assert (
        await client.put(f"/v1/projects/{slug}/montage", json={"take_ids": [b]})
    ).status_code == 422
    assert (
        await client.put(f"/v1/projects/{slug}/montage", json={"take_ids": [a, a]})
    ).status_code == 422
    assert (
        await client.patch(f"/v1/projects/{slug}/takes/{a}", json={"rating": 6})
    ).status_code == 422


async def test_note_metaphor_and_shot_can_be_set_and_cleared(client):
    slug = await _project(client, "Montage notes")
    await _upload(client, slug, [_take(1)])
    tid = (await _takes(client, slug))[0]["id"]
    r = await client.patch(
        f"/v1/projects/{slug}/takes/{tid}", json={"note": "soft light", "metaphor": "a held breath"}
    )
    assert r.json()["metaphor"] == "a held breath" and r.json()["note"] == "soft light"
    r = await client.patch(
        f"/v1/projects/{slug}/takes/{tid}", json={"metaphor": None, "shot": None}
    )
    assert r.json()["metaphor"] is None and r.json()["shot"] is None
    assert r.json()["note"] == "soft light"  # untouched
    assert (
        await client.patch(f"/v1/projects/{slug}/takes/{tid}", json={"shot": "9.9"})
    ).status_code == 404


async def test_conform_package_freezes_the_order_and_keeps_paths_off_reads(client):
    slug = await _project(client, "Montage conform")
    empty = await client.post(f"/v1/projects/{slug}/montage/conform")
    assert empty.status_code == 422
    await _upload(client, slug, [_take(1), _take(2)])
    rows = await _takes(client, slug)
    assert all(PATH not in json.dumps(t) and "source_ref" not in t for t in rows)
    for t in rows:
        await client.patch(f"/v1/projects/{slug}/takes/{t['id']}", json={"best": True})
    order = [t["id"] for t in reversed(rows)]
    await client.put(f"/v1/projects/{slug}/montage", json={"take_ids": order})
    assert PATH not in (await client.get(f"/v1/projects/{slug}/montage")).text

    made = await client.post(f"/v1/projects/{slug}/montage/conform")
    assert made.status_code == 201
    pid = made.json()["package_id"]
    manifest = (await client.get(f"/v1/runner/conform/{pid}")).json()
    assert manifest["format"] == "lightwake-conform-package/1"
    assert manifest["project"] == slug
    assert [i["take_id"] for i in manifest["items"]] == order
    assert manifest["items"][0]["source_ref"].startswith(PATH)

    # frozen: reordering later does not change the package
    await client.put(f"/v1/projects/{slug}/montage", json={"take_ids": list(reversed(order))})
    again = (await client.get(f"/v1/runner/conform/{pid}")).json()
    assert [i["take_id"] for i in again["items"]] == order
    assert (await client.get(f"/v1/runner/conform/{uuid.uuid4()}")).status_code == 404


async def test_a_viewer_reads_but_cannot_write_or_fetch_paths(client):
    slug = await _project(client, "Montage roles")
    await _upload(client, slug, [_take(1)])
    tid = (await _takes(client, slug))[0]["id"]
    await client.patch(f"/v1/projects/{slug}/takes/{tid}", json={"best": True})
    pid = (await client.post(f"/v1/projects/{slug}/montage/conform")).json()["package_id"]
    viewer = await _member(client, "viewer")

    ok = await client.get(f"/v1/projects/{slug}/takes", headers=viewer)
    assert ok.status_code == 200 and PATH not in ok.text and len(ok.json()) == 1
    assert (await client.get(f"/v1/projects/{slug}/montage", headers=viewer)).status_code == 200
    denied = [
        await client.patch(f"/v1/projects/{slug}/takes/{tid}", json={"rating": 1}, headers=viewer),
        await client.put(f"/v1/projects/{slug}/montage", json={"take_ids": [tid]}, headers=viewer),
        await client.post(f"/v1/projects/{slug}/montage/conform", headers=viewer),
        await client.get(f"/v1/runner/conform/{pid}", headers=viewer),
        await _upload(client, slug, [_take(2)], headers=viewer),
    ]
    assert [r.status_code for r in denied] == [403] * 5


async def test_takes_are_scoped_to_their_project(client):
    one = await _project(client, "Montage scope one")
    two = await _project(client, "Montage scope two")
    await _upload(client, one, [_take(1)])
    tid = (await _takes(client, one))[0]["id"]
    assert await _takes(client, two) == []
    assert (
        await client.patch(f"/v1/projects/{two}/takes/{tid}", json={"rating": 3})
    ).status_code == 404
    await client.patch(f"/v1/projects/{one}/takes/{tid}", json={"best": True})
    r = await client.put(f"/v1/projects/{two}/montage", json={"take_ids": [tid]})
    assert r.status_code == 404


async def test_rls_hides_takes_from_another_workspace(client):
    slug = await _project(client, "Montage rls")
    await _upload(client, slug, [_take(1)])
    (ws,) = (await _sql("SELECT workspace_id FROM shot_takes LIMIT 1"))[0]
    engine = create_async_engine(APP)
    try:
        async with engine.begin() as conn:
            await bind_workspace(conn, ws)  # ty: ignore[invalid-argument-type]
            assert (await conn.execute(text("SELECT count(*) FROM shot_takes"))).scalar_one() > 0
        async with engine.begin() as conn:
            await bind_workspace(conn, uuid.uuid4())
            assert (await conn.execute(text("SELECT count(*) FROM shot_takes"))).scalar_one() == 0
        async with engine.begin() as conn:
            assert (await conn.execute(text("SELECT count(*) FROM shot_takes"))).scalar_one() == 0
    finally:
        await engine.dispose()


async def test_deleting_a_shot_keeps_the_take_unlinked(client):
    slug = await _project(client, "Montage restore")
    await _upload(client, slug, [_take(1)])
    tid = (await _takes(client, slug))[0]["id"]
    await client.patch(f"/v1/projects/{slug}/takes/{tid}", json={"rating": 5})
    await _sql(
        "DELETE FROM shots WHERE id IN (SELECT shot_id FROM shot_takes WHERE id = :t)", t=tid
    )
    (row,) = await _takes(client, slug)
    assert row["shot"] is None and row["rating"] == 5
