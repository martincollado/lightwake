# SPDX-License-Identifier: AGPL-3.0-or-later
"""Saving a hand-drawn sketch node (PUT /canvas/nodes/{id}/sketch) and reading it back."""

import uuid


async def _sketch_node(client, title: str) -> tuple[str, str]:
    slug = (await client.post("/v1/projects", json={"title": title})).json()["slug"]
    r = await client.post(
        f"/v1/projects/{slug}/canvas/nodes",
        json=[{"kind": "sketch", "x": 0, "y": 0, "width": 320, "height": 240}],
    )
    assert r.status_code == 201, r.text
    [node] = [n for n in r.json()["nodes"] if n["kind"] == "sketch"]
    return slug, node["id"]


CONTENT = {
    "v": 1,
    "h": 750,
    "title": "Pier",
    "strokes": [{"c": "info", "w": 4, "p": [10, 10, 40, 200, 220, 60, 400, 300, 50]}],
}


async def test_save_and_read_back(client):
    slug, node = await _sketch_node(client, "Sketch one")
    r = await client.put(f"/v1/projects/{slug}/canvas/nodes/{node}/sketch", json=CONTENT)
    assert r.status_code == 200, r.text
    view = (await client.get(f"/v1/projects/{slug}/canvas")).json()
    [stored] = [n for n in view["nodes"] if n["id"] == node]
    assert stored["content"] == CONTENT
    assert (stored["width"], stored["height"]) == (320, 240)  # saving strokes never resizes


async def test_a_bad_drawing_is_refused_and_keeps_the_old_one(client):
    slug, node = await _sketch_node(client, "Sketch two")
    ok = await client.put(f"/v1/projects/{slug}/canvas/nodes/{node}/sketch", json=CONTENT)
    assert ok.status_code == 200
    bad = {**CONTENT, "strokes": [{"c": "#fff", "w": 4, "p": [1, 1, 1]}]}
    r = await client.put(f"/v1/projects/{slug}/canvas/nodes/{node}/sketch", json=bad)
    assert r.status_code == 422, r.text
    view = (await client.get(f"/v1/projects/{slug}/canvas")).json()
    [stored] = [n for n in view["nodes"] if n["id"] == node]
    assert stored["content"] == CONTENT


async def test_unknown_node_and_other_kinds(client):
    slug, _ = await _sketch_node(client, "Sketch three")
    r = await client.put(f"/v1/projects/{slug}/canvas/nodes/{uuid.uuid4()}/sketch", json=CONTENT)
    assert r.status_code == 404
    made = await client.post(
        f"/v1/projects/{slug}/canvas/nodes", json=[{"kind": "note", "content": {"text": "n"}}]
    )
    [note] = [n for n in made.json()["nodes"] if n["kind"] == "note"]
    r = await client.put(f"/v1/projects/{slug}/canvas/nodes/{note['id']}/sketch", json=CONTENT)
    assert r.status_code == 422


def _line(y: int, color: str = "fg") -> dict:
    return {"c": color, "w": 6, "p": [10, y, 50, 900, y, 50]}


async def test_two_editors_merge_instead_of_overwriting(client):
    slug, node = await _sketch_node(client, "Sketch merge")
    url = f"/v1/projects/{slug}/canvas/nodes/{node}/sketch"
    assert (await client.put(url, json={**CONTENT, "strokes": [_line(10)]})).status_code == 200
    # both started from the drawing with one line: one adds, the other erases it and adds
    a = await client.patch(url, json={"add_strokes": [_line(100)]})
    assert a.status_code == 200, a.text
    b = await client.patch(
        url, json={"remove_strokes": [_line(10)], "add_strokes": [_line(200, "info")]}
    )
    assert b.status_code == 200, b.text
    assert [s["p"][1] for s in b.json()["content"]["strokes"]] == [100, 200]
    view = (await client.get(f"/v1/projects/{slug}/canvas")).json()
    [stored] = [n for n in view["nodes"] if n["id"] == node]
    assert stored["content"] == b.json()["content"]
    bad = await client.patch(url, json={"add_strokes": [{"c": "#fff", "p": [1, 1, 1]}]})
    assert bad.status_code == 422


async def test_parallel_merges_keep_every_stroke(client):
    import asyncio

    slug, node = await _sketch_node(client, "Sketch parallel")
    url = f"/v1/projects/{slug}/canvas/nodes/{node}/sketch"
    results = await asyncio.gather(
        *(client.patch(url, json={"add_strokes": [_line(10 + 20 * i)]}) for i in range(8))
    )
    assert all(r.status_code == 200 for r in results), [r.text for r in results]
    view = (await client.get(f"/v1/projects/{slug}/canvas")).json()
    [stored] = [n for n in view["nodes"] if n["id"] == node]
    assert len(stored["content"]["strokes"]) == 8  # the row lock lets no merge read a stale drawing
