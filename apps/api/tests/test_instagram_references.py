# SPDX-License-Identifier: AGPL-3.0-or-later
"""Instagram references and the saved-posts import over HTTP (issue #10)."""

import io
import zipfile

import pytest

from .conftest import ROOT

FIX = ROOT / "fixtures" / "instagram"
PNG = b"\x89PNG\r\n\x1a\n" + b"9" * 32


def _f(name: str) -> tuple[str, tuple[str, bytes, str]]:
    return ("files", (name, (FIX / name).read_bytes(), "application/json"))


@pytest.fixture(scope="module")
async def viewer(make_member):
    return await make_member("viewer")


async def test_save_a_link_is_idempotent(client):
    body = {
        "url": "https://www.instagram.com/Api.Maker/reel/AP1AP1AP1/?igsh=1",
        "notes": "the grade",
        "tags": ["Mood"],
    }
    r = await client.post("/v1/references/instagram", json=body)
    assert r.status_code == 201, r.text
    ref = r.json()["reference"]
    assert r.json()["created"] and not r.json()["has_screenshot"]
    assert ref["source"] == "https://www.instagram.com/reel/AP1AP1AP1/"
    assert ref["tags"] == ["instagram", "author:api.maker", "mood"]
    assert ref["instagram"] == {
        "url": ref["source"],
        "shortcode": "AP1AP1AP1",
        "kind": "reel",
        "author": "api.maker",
        "collections": [],
    }
    r2 = await client.post(
        "/v1/references/instagram", json={"url": "https://www.instagram.com/p/AP1AP1AP1/"}
    )
    assert r2.status_code == 200 and r2.json()["reference"]["id"] == ref["id"]
    assert not r2.json()["created"]
    listed = (await client.get("/v1/references", params={"tag": "instagram"})).json()
    assert [x["id"] for x in listed].count(ref["id"]) == 1
    mine = next(x for x in listed if x["id"] == ref["id"])
    assert mine["instagram"] == {**ref["instagram"], "has_screenshot": False}
    plain = (await client.get("/v1/references")).json()
    assert all(x["instagram"] is None for x in plain if "instagram" not in x["tags"])


async def test_bad_links_are_problem_json(client):
    for url in ("https://example.com/p/AAAAA11111/", "https://www.instagram.com/someone/"):
        r = await client.post("/v1/references/instagram", json={"url": url})
        assert r.status_code == 422
        assert r.headers["content-type"].startswith("application/problem+json")
        assert r.json()["code"] == "invalid_instagram_url"


async def test_to_a_shot_and_unknown_shot(client):
    slug = (await client.post("/v1/projects", json={"title": "IG project"})).json()["slug"]
    r = await client.post(
        "/v1/references/instagram",
        json={"url": "https://www.instagram.com/p/AP2AP2AP2/", "shot": "9.9", "project": slug},
    )
    assert r.status_code == 404
    r = await client.post(
        "/v1/references/instagram",
        json={"url": "https://www.instagram.com/p/AP2AP2AP2/", "project": slug},
    )
    assert r.status_code == 201
    assert r.json()["reference"]["tags"] == ["instagram", f"project:{slug}"]


async def test_viewers_cannot_save_or_import(client, viewer):
    r = await client.post(
        "/v1/references/instagram",
        json={"url": "https://www.instagram.com/p/AP3AP3AP3/"},
        headers=viewer,
    )
    assert r.status_code == 403
    r = await client.post(
        "/v1/references/instagram/import", files=[_f("saved_posts.json")], headers=viewer
    )
    assert r.status_code == 403


async def test_import_two_files_then_again(client):
    files = [_f("saved_posts.json"), _f("saved_collections.json")]
    dry = await client.post(
        "/v1/references/instagram/import", params={"dry_run": "true"}, files=files
    )
    assert dry.status_code == 200, dry.text
    assert dry.json()["dry_run"] and dry.json()["created"] == 4
    first = await client.post("/v1/references/instagram/import", files=files)
    assert first.status_code == 200
    out = first.json()
    assert (out["total"], out["created"], out["existing"], out["skipped"]) == (4, 4, 0, 2)
    assert out["collections"] == ["Cocina ñora", "Light & Mood"]
    again = await client.post("/v1/references/instagram/import", files=files)
    assert (again.json()["created"], again.json()["existing"]) == (0, 4)
    tagged = (await client.get("/v1/references", params={"tag": "collection:light & mood"})).json()
    assert {x["source"] for x in tagged} == {
        "https://www.instagram.com/p/AAAAA11111/",
        "https://www.instagram.com/reel/BBBBB22222/",
    }


async def test_import_zip_and_errors(client, monkeypatch):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("x/saved_posts.json", (FIX / "saved_posts_labels.json").read_bytes())
    r = await client.post(
        "/v1/references/instagram/import",
        files=[("files", ("instagram.zip", buf.getvalue(), "application/zip"))],
    )
    assert r.status_code == 200 and r.json()["created"] == 2
    bad = await client.post(
        "/v1/references/instagram/import", files=[("files", ("a.json", b"{oops", "text/plain"))]
    )
    assert bad.status_code == 422  # not a name we read
    bad = await client.post(
        "/v1/references/instagram/import",
        files=[("files", ("saved_posts.json", b"{oops", "text/plain"))],
    )
    assert bad.status_code == 422 and bad.json()["code"] == "invalid_instagram_export"
    from lightwake_domain.references import instagram as ig

    monkeypatch.setattr(ig, "MAX_UPLOAD_BYTES", 50)
    big = await client.post("/v1/references/instagram/import", files=[_f("saved_posts.json")])
    assert big.status_code == 413
    assert big.headers["content-type"].startswith("application/problem+json")
    assert big.json()["code"] == "import_too_large"


async def test_screenshot_attaches_a_stable_image(client):
    ref = (
        await client.post(
            "/v1/references/instagram", json={"url": "https://www.instagram.com/p/AP4AP4AP4/"}
        )
    ).json()["reference"]
    r = await client.post(
        f"/v1/references/{ref['id']}/screenshot",
        files={"file": ("shot.png", PNG, "image/png")},
    )
    assert r.status_code == 200, r.text
    listed = (await client.get("/v1/references", params={"tag": "instagram"})).json()
    assert next(x for x in listed if x["id"] == ref["id"])["instagram"]["has_screenshot"]
    assert r.json()["has_screenshot"] and r.json()["reference"]["asset"] != ref["asset"]
    bad = await client.post(
        f"/v1/references/{ref['id']}/screenshot",
        files={"file": ("a.svg", b"<svg/>", "image/svg+xml")},
    )
    assert bad.status_code == 422
