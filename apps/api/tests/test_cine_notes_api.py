# SPDX-License-Identifier: AGPL-3.0-or-later
"""/v1/cine/notes: private notes CRUD; another member of the same workspace sees nothing."""

BODY = {
    "title": "Ajustes de dron para un amanecer en costa",
    "body": "## Ajustes\nISO 100, 1/50, ND16.",
    "language": "es",
    "topics": ["dron"],
}


async def test_crud_is_private_to_the_author(client, make_member):
    editor = await make_member("editor")
    other = await make_member("editor")
    created = await client.post("/v1/cine/notes", json=BODY, headers=editor)
    assert created.status_code == 201, created.text
    note = created.json()
    assert note["indexed"] is False and note["topics"] == ["dron"]
    nid = note["id"]

    listed = await client.get("/v1/cine/notes", headers=editor)
    assert [n["id"] for n in listed.json()] == [nid]
    assert (await client.get("/v1/cine/notes", headers=other)).json() == []
    for method in ("get", "delete"):
        r = await getattr(client, method)(f"/v1/cine/notes/{nid}", headers=other)
        assert r.status_code == 404
    assert (await client.put(f"/v1/cine/notes/{nid}", json=BODY, headers=other)).status_code == 404

    edited = await client.put(
        f"/v1/cine/notes/{nid}", json={**BODY, "title": "Otro título"}, headers=editor
    )
    assert edited.json()["title"] == "Otro título"
    assert (await client.delete(f"/v1/cine/notes/{nid}", headers=editor)).status_code == 204
    assert (await client.get(f"/v1/cine/notes/{nid}", headers=editor)).status_code == 404


async def test_validation_and_viewer(client, make_member):
    viewer = await make_member("viewer")
    bad = await client.post("/v1/cine/notes", json={**BODY, "language": "fr"})
    assert bad.status_code == 422
    assert (await client.post("/v1/cine/notes", json=BODY, headers=viewer)).status_code == 403
