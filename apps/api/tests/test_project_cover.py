# SPDX-License-Identifier: AGPL-3.0-or-later
"""The project cover over the API: PUT/DELETE /v1/projects/{ref}/cover, the summary and the
export that carry it, and the problem+json answers."""

import uuid

PNG = b"\x89PNG\r\n\x1a\n" + b"1" * 16


async def _project_with_frame(client, title: str, salt: int = 0) -> tuple[str, str]:
    slug = (await client.post("/v1/projects", json={"title": title})).json()["slug"]
    await client.put(f"/v1/projects/{slug}/shots", json=[{"code": "1.1", "what": "A"}])
    up = await client.post(
        f"/v1/projects/{slug}/assets",
        files={"file": ("f.png", PNG + bytes([salt]), "image/png")},
        data={"kind": "frame"},
    )
    asset = up.json()["id"]
    await client.post(f"/v1/projects/{slug}/shots/1.1/frames", json={"asset_id": asset})
    return slug, asset


async def test_a_project_starts_without_a_cover(client):
    slug = (await client.post("/v1/projects", json={"title": "Sin portada"})).json()["slug"]
    [p] = [p for p in (await client.get("/v1/projects")).json() if p["slug"] == slug]
    assert p["cover"] is None and p["cover_asset_id"] is None


async def test_put_sets_the_cover_and_the_list_and_the_export_show_it(client):
    slug, asset = await _project_with_frame(client, "Con portada")
    r = await client.put(f"/v1/projects/{slug}/cover", json={"asset_id": asset})
    assert r.status_code == 200, r.text
    assert r.json()["cover"] == {
        "asset_id": asset,
        "url": f"/v1/assets/{asset}",
        "w320": f"/v1/assets/{asset}?w=320",
        "w640": f"/v1/assets/{asset}?w=640",
    }
    [p] = [p for p in (await client.get("/v1/projects")).json() if p["slug"] == slug]
    assert p["cover"]["w640"].endswith("?w=640")
    doc = (await client.get(f"/v1/projects/{slug}")).json()
    assert doc["project"]["cover_asset_id"] == asset
    # the URL the API hands out is served
    assert (await client.get(p["cover"]["w640"])).content.startswith(PNG)


async def test_delete_clears_the_cover(client):
    slug, asset = await _project_with_frame(client, "Quitar portada")
    await client.put(f"/v1/projects/{slug}/cover", json={"asset_id": asset})
    r = await client.delete(f"/v1/projects/{slug}/cover")
    assert r.status_code == 200 and r.json()["cover"] is None
    assert (await client.get(f"/v1/projects/{slug}")).json()["project"]["cover_asset_id"] is None


async def test_an_asset_the_project_does_not_use_is_a_problem_json_422(client):
    slug, _ = await _project_with_frame(client, "Propia")
    _, other = await _project_with_frame(client, "Ajena", salt=1)
    for bad in (other, str(uuid.uuid4())):
        r = await client.put(f"/v1/projects/{slug}/cover", json={"asset_id": bad})
        assert r.status_code == 422
        assert r.headers["content-type"].startswith("application/problem+json")
    assert (
        await client.put(f"/v1/projects/{slug}/cover", json={"asset_id": "nope"})
    ).status_code == 422
    assert (
        await client.put("/v1/projects/no-such/cover", json={"asset_id": other})
    ).status_code == 404


async def test_a_viewer_cannot_change_the_cover(client, make_member):
    slug, asset = await _project_with_frame(client, "Solo mirar")
    viewer = await make_member("viewer")
    r = await client.put(f"/v1/projects/{slug}/cover", json={"asset_id": asset}, headers=viewer)
    assert r.status_code == 403
    assert (await client.delete(f"/v1/projects/{slug}/cover", headers=viewer)).status_code == 403


async def test_without_a_pinned_cover_the_list_shows_the_first_active_frame(client):
    slug = (await client.post("/v1/projects", json={"title": "Derivada"})).json()["slug"]
    await client.put(
        f"/v1/projects/{slug}/shots",
        json=[{"code": "1.1", "what": "A"}, {"code": "1.2", "what": "B"}],
    )

    async def frame(code: str, salt: int, *, activate: bool = True) -> str:
        up = await client.post(
            f"/v1/projects/{slug}/assets",
            files={"file": ("f.png", PNG + bytes([salt]), "image/png")},
            data={"kind": "frame"},
        )
        asset = up.json()["id"]
        await client.post(
            f"/v1/projects/{slug}/shots/{code}/frames",
            json={"asset_id": asset, "activate": activate},
        )
        return asset

    def mine(listing):
        return next(p for p in listing if p["slug"] == slug)

    # no frames yet: no cover
    assert mine((await client.get("/v1/projects")).json())["cover"] is None
    # only the second shot has one: that is the cover
    second = await frame("1.2", 2)
    p = mine((await client.get("/v1/projects")).json())
    assert p["cover"]["asset_id"] == second
    assert p["cover_asset_id"] is None  # derived, not pinned
    assert "derived_cover_asset_id" not in p
    # the first shot gets one: the first shot wins
    first = await frame("1.1", 1)
    assert mine((await client.get("/v1/projects")).json())["cover"]["asset_id"] == first
    # a pinned cover always wins
    await client.put(f"/v1/projects/{slug}/cover", json={"asset_id": second})
    p = mine((await client.get("/v1/projects")).json())
    assert p["cover"]["asset_id"] == second and p["cover_asset_id"] == second
