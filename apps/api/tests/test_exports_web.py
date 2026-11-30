# SPDX-License-Identifier: AGPL-3.0-or-later
"""Export screens (E16/E17): guide filtered by shots, and the package list with its report.

Database: run with TEST_OWNER_DATABASE_URL / TEST_DATABASE_URL pointing at `lightwake_test_export`.
"""

import json

from .conftest import ROOT

EXAMPLE = json.loads((ROOT / "fixtures/example/planos.json").read_text())


async def _imported(client, title: str) -> str:
    r = await client.post("/v1/import/v0", json={**EXAMPLE, "proyecto": title})
    assert r.status_code == 201, r.text
    return r.json()["slug"]


async def test_guide_export_accepts_a_shot_filter(client):
    slug = await _imported(client, "Export shots filter")
    full = await client.post(f"/v1/projects/{slug}/exports/guide", json={})
    part = await client.post(f"/v1/projects/{slug}/exports/guide", json={"shots": ["1.1"]})
    assert full.status_code == part.status_code == 200
    assert len(part.text) < len(full.text)

    queued = await client.post(
        f"/v1/projects/{slug}/exports", json={"kind": "guide", "shots": ["1.1", "2.1"]}
    )
    assert queued.status_code == 202, queued.text
    assert queued.json()["status"] == "pending"


async def test_runner_packages_list_shows_report_only_when_there_is_one(client):
    slug = await _imported(client, "Export runner list")
    assert (await client.get(f"/v1/projects/{slug}/runner/packages")).json() == []

    created = await client.post(f"/v1/projects/{slug}/runner/packages")
    assert created.status_code == 201, created.text
    pid = created.json()["package_id"]

    rows = (await client.get(f"/v1/projects/{slug}/runner/packages")).json()
    assert [r["package_id"] for r in rows] == [pid]
    assert rows[0]["report"] is None and rows[0]["reported_at"] is None
    assert rows[0]["counts"]["shots"] == created.json()["shots"] > 0
    assert rows[0]["version"] == 1

    report = {
        "package_id": pid,
        "dry_run": False,
        "steps": [{"id": "1", "title": "Frame clips", "status": "done", "actions": 5}],
        "measurements": {},
        "voice_vs_bed": [],
        "warnings": [],
    }
    put = await client.put(f"/v1/runner/packages/{pid}/report", json=report)
    assert put.status_code == 200, put.text

    rows = (await client.get(f"/v1/projects/{slug}/runner/packages")).json()
    assert rows[0]["status"] == "done"
    assert rows[0]["report"]["steps"][0]["status"] == "done"
    assert rows[0]["reported_at"] is not None


async def test_runner_packages_list_is_scoped_to_its_project(client):
    one = await _imported(client, "Export scope one")
    two = await _imported(client, "Export scope two")
    await client.post(f"/v1/projects/{one}/runner/packages")
    assert (await client.get(f"/v1/projects/{two}/runner/packages")).json() == []
    assert (await client.get("/v1/projects/nope-nope/runner/packages")).status_code == 404


async def test_open_format_downloads(client):
    slug = await _imported(client, "Export open formats")
    otio = await client.get(f"/v1/projects/{slug}/exports/otio")
    assert otio.status_code == 200, otio.text
    assert otio.headers["content-type"].startswith("application/json")
    assert otio.headers["content-disposition"] == f'attachment; filename="{slug}.otio"'
    doc = otio.json()
    assert doc["OTIO_SCHEMA"] == "Timeline.1"
    assert len(doc["tracks"]["children"][0]["children"]) == len(EXAMPLE["planos"])

    # the import lays the canvas out by parts: one frame per part and one card per shot
    canvas = await client.get(f"/v1/projects/{slug}/exports/json-canvas")
    assert canvas.status_code == 200, canvas.text
    assert canvas.headers["content-disposition"] == f'attachment; filename="{slug}.canvas"'
    doc = canvas.json()
    assert [n["type"] for n in doc["nodes"]].count("group") == 2
    assert len(doc["nodes"]) == 2 + len(EXAMPLE["planos"]) and doc["edges"]

    assert (await client.get("/v1/projects/nope-nope/exports/otio")).status_code == 404
    assert (
        await client.get(f"/v1/projects/{slug}/exports/json-canvas?name=Nope")
    ).status_code == 404


async def test_guide_themes_list_and_preview(client):
    slug = await _imported(client, "Export guide themes")
    listed = (await client.get(f"/v1/projects/{slug}/exports/guide/themes")).json()
    ids = [t["id"] for t in listed["themes"]]
    assert listed["default"] == "neutral" and {"neutral", "night", "dawn"} <= set(ids)
    assert all(set(t["colors"]) == {"night", "paper", "ink", "accent"} for t in listed["themes"])

    night = await client.post(f"/v1/projects/{slug}/exports/guide/preview", json={"theme": "night"})
    assert night.status_code == 200, night.text
    assert "color-scheme:dark" in night.json()["html"]
    carried = night.json()["contents"]
    assert carried["shots"] > 0 and carried["framed"] + carried["unframed"] == carried["shots"]
    plain = await client.post(f"/v1/projects/{slug}/exports/guide/preview", json={})
    assert "color-scheme:light" in plain.json()["html"]

    bad = await client.post(f"/v1/projects/{slug}/exports/guide/preview", json={"theme": "x"})
    assert bad.status_code == 422, bad.text
    queued = await client.post(
        f"/v1/projects/{slug}/exports", json={"kind": "guide", "theme": "night"}
    )
    assert queued.status_code == 202, queued.text
    refused = await client.post(
        f"/v1/projects/{slug}/exports", json={"kind": "guide", "theme": "x"}
    )
    assert refused.status_code == 422, refused.text


async def test_guide_preview_survives_unreadable_frames(client, monkeypatch):
    from lightwake_domain.errors import NotFoundError
    from lightwake_domain.services import derivatives

    async def missing(*_args, **_kwargs):
        raise NotFoundError("object not found")

    slug = await _imported(client, "Export guide no storage")
    up = await client.post(
        f"/v1/projects/{slug}/assets",
        files={"file": ("f.png", b"\x89PNG\r\n\x1a\n" + b"9" * 16, "image/png")},
        data={"kind": "frame"},
    )
    await client.post(f"/v1/projects/{slug}/shots/1.1/frames", json={"asset_id": up.json()["id"]})
    before = await client.post(f"/v1/projects/{slug}/exports/guide/preview", json={})
    assert before.json()["contents"]["framed"] > 0  # the example carries frames: the fix is tested
    monkeypatch.setattr(derivatives, "guide_image", missing)
    r = await client.post(f"/v1/projects/{slug}/exports/guide/preview", json={})
    assert r.status_code == 200, r.text
    assert r.json()["contents"]["framed"] == 0
    assert (await client.post(f"/v1/projects/{slug}/exports/guide", json={})).status_code == 200
