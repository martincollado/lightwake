# SPDX-License-Identifier: AGPL-3.0-or-later
"""The gear catalogue over HTTP (ADR-031): CRUD, catalogue, import, kits, papers, maintenance, the
gear of a shot, checklist, drone check, roles and workspace isolation. Database `lightwake_test_api_gear`.
All names and numbers are invented."""

from datetime import UTC, datetime, timedelta
import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from .conftest import database_urls, running_app

OWNER, APP = database_urls("api_gear")
PNG = b"\x89PNG\r\n\x1a\n" + b"7" * 16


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


async def _item(client, name: str, category: str = "accessory", **extra) -> dict:
    r = await client.post("/v1/gear", json={"category": category, "name": name, **extra})
    assert r.status_code == 201, r.text
    return r.json()


async def _project(client, title: str) -> str:
    slug = (await client.post("/v1/projects", json={"title": title})).json()["slug"]
    r = await client.put(
        f"/v1/projects/{slug}/shots",
        json=[
            {"code": "1.1", "what": "A", "window": {"dates": ["2026-12-05"]}},
            {"code": "1.2", "what": "B", "window": {"dates": ["2026-12-06"]}},
        ],
    )
    assert r.status_code == 200, r.text
    return slug


async def test_crud_and_patch_semantics(client):
    made = await _item(client, "Body one", "camera", brand="Acme", specs={"mount": "e"})
    assert made["id"] and made["status"] == "ready" and "summary" in made
    got = (await client.get(f"/v1/gear/{made['id']}")).json()
    assert got["name"] == "Body one" and got["kits"] == [] and got["shots"] == []
    assert got["maintenance"] == [] and got["documents"] == [] and "alerts" in got

    r = await client.patch(f"/v1/gear/{made['id']}", json={"notes": "scratch", "brand": None})
    assert r.status_code == 200
    out = r.json()
    assert out["notes"] == "scratch" and out["brand"] is None  # sent null clears
    assert out["name"] == "Body one" and out["specs"] == {"mount": "e"}  # not sent: untouched

    listed = (await client.get("/v1/gear", params={"category": "camera"})).json()
    assert [i["id"] for i in listed] == [made["id"]]
    assert (await client.get("/v1/gear", params={"q": "body"})).json()
    assert (await client.get("/v1/gear", params={"status": "lost"})).json() == []

    assert (await client.delete(f"/v1/gear/{made['id']}")).status_code == 204
    assert (await client.get(f"/v1/gear/{made['id']}")).status_code == 404
    assert (
        await client.post("/v1/gear", json={"category": "nope", "name": "x"})
    ).status_code == 422


async def test_catalog_and_from_catalog_quantity(client):
    found = (await client.get("/v1/gear/catalog", params={"q": "mini 4 pro"})).json()
    assert found and any(m["key"] == "dji-mini-4-pro" for m in found)
    assert (await client.get("/v1/gear/catalog", params={"category": "drone"})).json()

    r = await client.post(
        "/v1/gear/from-catalog", json={"catalog_key": "dji-mini-4-pro", "quantity": 2}
    )
    assert r.status_code == 201, r.text
    items = r.json()
    assert len(items) == 2 and items[0]["name"] != items[1]["name"]
    assert all(i["category"] == "drone" and i["catalog_key"] == "dji-mini-4-pro" for i in items)
    r = await client.post("/v1/gear/from-catalog", json={"catalog_key": "no-such-model"})
    assert r.status_code == 404


async def test_import_preview_and_commit(client):
    pasted = "- 2x Test tripod widget\n- Some odd cable SN 12345\n"
    lines = (await client.post("/v1/gear/import/preview", json={"text": pasted})).json()
    assert len(lines) == 2
    assert lines[0]["quantity"] == 2 and lines[0]["matched"] is False
    assert lines[1]["serial_number"] == "12345"
    before = len((await client.get("/v1/gear")).json())  # preview wrote nothing

    r = await client.post(
        "/v1/gear/import",
        json={
            "lines": [
                {
                    "category": ln["category"],
                    "name": ln["name"],
                    "quantity": ln["quantity"],
                    "serial_number": ln["serial_number"],
                    "raw": ln["raw"],
                }
                for ln in lines
            ]
        },
    )
    assert r.status_code == 201, r.text
    assert len(r.json()) == 3  # 2 + 1
    assert len((await client.get("/v1/gear")).json()) == before + 3


async def test_kits(client):
    a = await _item(client, "Kit piece A")
    b = await _item(client, "Kit piece B")
    r = await client.post("/v1/gear/kits", json={"name": "Day kit", "item_ids": [a["id"], b["id"]]})
    assert r.status_code == 201, r.text
    kit = r.json()
    assert [i["id"] for i in kit["items"]] == [a["id"], b["id"]]
    assert any(k["id"] == kit["id"] for k in (await client.get("/v1/gear/kits")).json())
    r = await client.patch(f"/v1/gear/kits/{kit['id']}", json={"item_ids": [b["id"]]})
    assert [i["id"] for i in r.json()["items"]] == [b["id"]]
    assert r.json()["name"] == "Day kit"  # not sent: untouched
    got = (await client.get(f"/v1/gear/{b['id']}")).json()
    assert [k["name"] for k in got["kits"]] == ["Day kit"]
    assert (await client.delete(f"/v1/gear/kits/{kit['id']}")).status_code == 204
    assert (await client.get(f"/v1/gear/{b['id']}")).status_code == 200  # the piece stays


async def test_documents_and_alerts(client):
    drone = await _item(client, "Doc drone", "drone")
    soon = (datetime.now(UTC) + timedelta(days=10)).date().isoformat()
    r = await client.post(
        "/v1/gear/documents",
        json={
            "kind": "insurance",
            "holder": "Test Holder",
            "valid_until": "2020-01-01",
            "item_id": drone["id"],
        },
    )
    assert r.status_code == 201, r.text
    doc = r.json()
    assert doc["state"] == "expired" and doc["item_id"] == drone["id"]
    undated = (
        await client.post("/v1/gear/documents", json={"kind": "operator_registration"})
    ).json()
    assert undated["state"] == "undated"
    r = await client.patch(
        f"/v1/gear/documents/{doc['id']}", json={"kind": "insurance", "valid_until": soon}
    )
    assert r.json()["state"] == "expiring"
    states = {d["id"]: d["state"] for d in (await client.get("/v1/gear/documents")).json()}
    assert states[doc["id"]] == "expiring" and states[undated["id"]] == "undated"
    alerts = (await client.get("/v1/gear/alerts")).json()
    assert any(a["kind"] == "doc_expiring" for a in alerts)
    assert (await client.delete(f"/v1/gear/documents/{undated['id']}")).status_code == 204
    # a document may not point at an unknown piece
    r = await client.post(
        "/v1/gear/documents", json={"kind": "other", "item_id": str(uuid.uuid4())}
    )
    assert r.status_code == 404


async def test_maintenance_moves_firmware_and_service(client):
    cam = await _item(client, "Maint body", "camera")
    r = await client.post(
        f"/v1/gear/{cam['id']}/maintenance",
        json={
            "kind": "firmware",
            "done_on": "2026-11-01",
            "firmware_version": "2.0",
            "next_due_on": "2027-05-01",
        },
    )
    assert r.status_code == 201, r.text
    assert r.json()["kind"] == "firmware" and r.json()["item_id"] == cam["id"]
    got = (await client.get(f"/v1/gear/{cam['id']}")).json()
    assert got["firmware_version"] == "2.0" and got["firmware_checked_on"] == "2026-11-01"
    assert got["next_service_on"] == "2027-05-01"
    assert len(got["maintenance"]) == 1


async def test_photo_upload_is_an_image_only_and_readable_by_members(client):
    item = await _item(client, "Photo lens", "lens")
    r = await client.post(
        f"/v1/gear/{item['id']}/photo",
        files={"file": ("notes.txt", b"hello", "text/plain")},
    )
    assert r.status_code == 422, r.text  # not an image
    r = await client.post(
        f"/v1/gear/{item['id']}/photo", files={"file": ("p.png", PNG, "image/png")}
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["photo_asset_id"] and out["photo_url"] == f"/v1/assets/{out['photo_asset_id']}"
    [(kind, project_id)] = await _sql(
        "SELECT kind, project_id FROM assets WHERE id = :i", i=out["photo_asset_id"]
    )
    assert kind == "gear_photo" and project_id is None
    assert (await client.get(out["photo_url"])).status_code == 200
    viewer = await _member(client, "viewer")
    assert (await client.get(out["photo_url"], headers=viewer)).status_code == 200


async def test_photo_over_one_mib_replace_and_remove_keep_the_originals(client):
    item = await _item(client, "Photo body")
    big = PNG + b"\x00" * (2 * 1024 * 1024)  # past Starlette's 1 MiB spool: goes through /tmp
    r = await client.post(
        f"/v1/gear/{item['id']}/photo", files={"file": ("big.png", big, "image/png")}
    )
    assert r.status_code == 200, r.text
    first = r.json()
    assert first["photo_thumb_url"] == f"/v1/assets/{first['photo_asset_id']}?w=320"
    assert first["photo_medium_url"] == f"/v1/assets/{first['photo_asset_id']}?w=640"
    assert (await client.get(first["photo_url"])).content == big  # no rendition yet: the original
    [(jobs,)] = await _sql(
        "SELECT count(*) FROM jobs WHERE kind = 'derive_asset' AND payload->>'asset_id' = :a",
        a=first["photo_asset_id"],
    )
    assert jobs == 1  # the renditions are queued through the existing job

    jpeg = b"\xff\xd8\xff\xe0" + b"1" * 32
    r = await client.post(
        f"/v1/gear/{item['id']}/photo", files={"file": ("b.jpg", jpeg, "image/jpeg")}
    )
    second = r.json()
    assert second["photo_asset_id"] != first["photo_asset_id"]

    r = await client.delete(f"/v1/gear/{item['id']}/photo")
    assert r.status_code == 200, r.text
    gone = r.json()
    assert gone["photo_asset_id"] is None and gone["photo_thumb_url"] is None
    assert (await client.delete(f"/v1/gear/{item['id']}/photo")).status_code == 200  # idempotent
    # the rows (and the files behind them) of both photos are still there
    [(kept,)] = await _sql(
        "SELECT count(*) FROM assets WHERE id IN (:a, :b)",
        a=first["photo_asset_id"],
        b=second["photo_asset_id"],
    )
    assert kept == 2
    [(audited,)] = await _sql(
        "SELECT count(*) FROM audit_log WHERE action = 'gear.photo_removed' AND target = :t",
        t=item["id"],
    )
    assert audited == 1


async def test_a_viewer_cannot_change_or_remove_a_photo(client):
    item = await _item(client, "Photo guarded")
    await client.post(f"/v1/gear/{item['id']}/photo", files={"file": ("p.png", PNG, "image/png")})
    viewer = await _member(client, "viewer")
    r = await client.delete(f"/v1/gear/{item['id']}/photo", headers=viewer)
    assert r.status_code == 403
    r = await client.post(
        f"/v1/gear/{item['id']}/photo",
        files={"file": ("p.png", PNG, "image/png")},
        headers=viewer,
    )
    assert r.status_code == 403
    r = await client.post(
        f"/v1/gear/{item['id']}/photo/from-url",
        json={"url": "https://x.test/a.png"},
        headers=viewer,
    )
    assert r.status_code == 403
    assert (await client.get(f"/v1/gear/{item['id']}")).json()["photo_asset_id"]


async def test_photo_from_url_is_refused_when_off_and_queues_one_job_when_on(client, monkeypatch):
    from lightwake_api.main import app

    item = await _item(client, "Photo link")
    url = f"/v1/gear/{item['id']}/photo/from-url"
    r = await client.post(url, json={"url": "https://cdn.example.test/lens.jpg"})
    assert r.status_code == 422, r.text  # off by default
    monkeypatch.setattr(app.state.settings, "gear_photo_network_enabled", True)
    for bad in ("ftp://x.test/a.png", "https://user:pw@x.test/a.png", "not a url", ""):
        assert (await client.post(url, json={"url": bad})).status_code == 422, bad
    r = await client.post(url, json={"url": "https://cdn.example.test/lens.jpg#frag"})
    assert r.status_code == 202, r.text
    job = r.json()
    assert job["status"] == "pending"
    [(payload,)] = await _sql("SELECT payload FROM jobs WHERE id = :i", i=job["id"])
    assert payload == {"item_id": item["id"], "url": "https://cdn.example.test/lens.jpg"}
    polled = await client.get(f"/v1/gear/{item['id']}/photo/jobs/{job['id']}")
    assert polled.status_code == 200 and polled.json()["status"] == "pending"
    missing = await client.get(f"/v1/gear/{item['id']}/photo/jobs/{uuid.uuid4()}")
    assert missing.status_code == 404


async def test_shot_gear_put_get_and_kit(client):
    slug = await _project(client, "Gear shots")
    a = await _item(client, "Shot piece A")
    b = await _item(client, "Shot piece B")
    c = await _item(client, "Shot piece C")
    path = f"/v1/projects/{slug}/shots/1.1/gear"
    assert (await client.get(path)).json() == []
    r = await client.put(path, json={"item_ids": [b["id"], a["id"]]})
    assert r.status_code == 200, r.text
    assert [i["id"] for i in r.json()] == [b["id"], a["id"]]  # list order kept
    assert [i["id"] for i in (await client.get(path)).json()] == [b["id"], a["id"]]
    kit = (
        await client.post(
            "/v1/gear/kits", json={"name": "Shot kit", "item_ids": [a["id"], c["id"]]}
        )
    ).json()
    r = await client.post(f"{path}/kit", json={"kit_id": kit["id"]})
    assert [i["id"] for i in r.json()] == [b["id"], a["id"], c["id"]]  # only the missing one added
    got = (await client.get(f"/v1/gear/{c['id']}")).json()
    assert [(s["project_slug"], s["code"]) for s in got["shots"]] == [(slug, "1.1")]
    assert (await client.put(path, json={"item_ids": []})).json() == []


async def test_checklist_by_date(client):
    slug = await _project(client, "Gear checklist")
    cam = await _item(client, "Check body", "camera")
    bat = await _item(client, "Check battery", "battery")
    await client.put(f"/v1/projects/{slug}/shots/1.1/gear", json={"item_ids": [cam["id"]]})
    await client.put(f"/v1/projects/{slug}/shots/1.2/gear", json={"item_ids": [bat["id"]]})
    base = f"/v1/projects/{slug}/gear/checklist"
    day1 = (await client.get(base, params={"date": "2026-12-05"})).json()
    assert day1["shots"] == ["1.1"] and [i["id"] for i in day1["items"]] == [cam["id"]]
    assert day1["lines"] and all("key" in ln and "text_key" in ln for ln in day1["lines"])
    day2 = (await client.get(base, params={"date": "2026-12-06"})).json()
    assert day2["shots"] == ["1.2"] and [i["id"] for i in day2["items"]] == [bat["id"]]
    whole = (await client.get(base)).json()
    assert whole["shots"] == ["1.1", "1.2"] and len(whole["items"]) == 2


async def test_drone_check(client):
    slug = await _project(client, "Gear drone")
    drone = await _item(client, "Check drone", "drone", weight_g=249, drone_class="C0")
    await client.put(f"/v1/projects/{slug}/shots/1.1/gear", json={"item_ids": [drone["id"]]})
    r = await client.get(
        f"/v1/projects/{slug}/shots/1.1/drone-check", params={"date": "2026-12-05"}
    )
    assert r.status_code == 200, r.text
    out = r.json()
    assert out["date"] == "2026-12-05" and len(out["drones"]) == 1
    assert out["drones"][0]["item"]["id"] == drone["id"]
    assert out["drones"][0]["profile"] is not None  # weight known
    assert "serial_number" not in out["drones"][0]["item"]
    kinds = {c["kind"] for c in out["conflicts"]}
    assert "drone_registration_missing" in kinds  # no operator paper yet


async def test_roles_viewer_reads_but_cannot_write_and_client_is_refused(client):
    item = await _item(client, "Role piece")
    viewer = await _member(client, "viewer")
    assert (await client.get("/v1/gear", headers=viewer)).status_code == 200
    assert (await client.get(f"/v1/gear/{item['id']}", headers=viewer)).status_code == 200
    writes = [
        ("post", "/v1/gear", {"json": {"category": "accessory", "name": "x"}}),
        ("patch", f"/v1/gear/{item['id']}", {"json": {"notes": "x"}}),
        ("delete", f"/v1/gear/{item['id']}", {}),
        ("post", "/v1/gear/kits", {"json": {"name": "k"}}),
        ("post", "/v1/gear/documents", {"json": {"kind": "other"}}),
        (
            "post",
            f"/v1/gear/{item['id']}/maintenance",
            {"json": {"kind": "check", "done_on": "2026-11-01"}},
        ),
        ("post", f"/v1/gear/{item['id']}/photo", {"files": {"file": ("p.png", PNG, "image/png")}}),
    ]
    for method, url, kwargs in writes:
        r = await getattr(client, method)(url, headers=viewer, **kwargs)
        assert r.status_code == 403, (method, url, r.status_code)
    client_role = await _member(client, "client")
    for url in ("/v1/gear", f"/v1/gear/{item['id']}", "/v1/gear/kits", "/v1/gear/alerts"):
        assert (await client.get(url, headers=client_role)).status_code == 403, url
    assert (await client.get(f"/v1/gear/{item['id']}")).status_code == 200  # still there


async def test_another_workspaces_ids_are_refused(client):
    slug = await _project(client, "Gear isolation")
    ws = uuid.uuid4()
    other_item, other_kit, other_asset = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    await _sql(
        "INSERT INTO workspaces (id, name, default_language, settings) "
        "VALUES (:w, 'Other', 'es', '{}'::jsonb)",
        w=ws,
    )
    await _sql(
        "INSERT INTO gear_items (id, workspace_id, category, name, status, specs) "
        "VALUES (:i, :w, 'accessory', 'Foreign piece', 'ready', '{}'::jsonb)",
        i=other_item,
        w=ws,
    )
    await _sql(
        "INSERT INTO gear_kits (id, workspace_id, name) VALUES (:k, :w, 'Foreign kit')",
        k=other_kit,
        w=ws,
    )
    await _sql(
        "INSERT INTO assets (id, workspace_id, kind, storage, key, sha256, mime, origin, bytes) "
        "VALUES (:a, :w, 'gear_photo', 'object', 'x/foreign.png', 'h', 'image/png', 'uploaded', 8)",
        a=other_asset,
        w=ws,
    )
    mine = await _item(client, "Local piece")
    assert (await client.get(f"/v1/gear/{other_item}")).status_code == 404
    assert (await client.patch(f"/v1/gear/{other_item}", json={"notes": "x"})).status_code == 404
    assert (await client.delete(f"/v1/gear/{other_item}")).status_code == 404
    assert all(i["id"] != str(other_item) for i in (await client.get("/v1/gear")).json())
    shot = f"/v1/projects/{slug}/shots/1.1/gear"
    assert (await client.put(shot, json={"item_ids": [str(other_item)]})).status_code == 404
    assert (await client.post(f"{shot}/kit", json={"kit_id": str(other_kit)})).status_code == 404
    r = await client.post("/v1/gear/kits", json={"name": "Mixed", "item_ids": [str(other_item)]})
    assert r.status_code == 404
    r = await client.patch(f"/v1/gear/{mine['id']}", json={"photo_asset_id": str(other_asset)})
    assert r.status_code == 404
    r = await client.post("/v1/gear/documents", json={"kind": "other", "item_id": str(other_item)})
    assert r.status_code == 404
    assert (await client.get(f"/v1/assets/{other_asset}")).status_code == 404


async def test_gear_for_many_shots_and_its_undo(client):
    slug = await _project(client, "Bulk gear")
    piece = await _item(client, "Bulk slider")
    url = f"/v1/projects/{slug}/shots/gear"
    body = {"codes": ["1.1", "1.2"], "item_ids": [piece["id"]]}
    r = await client.put(url, json=body)
    assert r.status_code == 200, r.text
    added = r.json()["added"]
    assert [x["code"] for x in added] == ["1.1", "1.2"]
    assert (await client.put(url, json=body)).json() == {"added": []}
    viewer = await _member(client, "viewer")
    assert (await client.put(url, json=body, headers=viewer)).status_code in (403, 404)
    r = await client.put(url, json={**body, "codes": ["1.1", "9.9"]})
    assert r.status_code == 404
    r = await client.request("DELETE", url, json={"items": added})
    assert r.status_code == 200, r.text
    assert r.json() == {"removed": added}
    assert (await client.get(f"/v1/projects/{slug}/shots/1.1/gear")).json() == []
