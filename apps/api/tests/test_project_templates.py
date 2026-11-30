# SPDX-License-Identifier: AGPL-3.0-or-later
"""Project templates over HTTP (ADR-043): the gallery, creating from a template, the example flag
turning false on an edit, the bulk delete, and the shooting guide leaving the examples out."""


async def test_gallery_lists_the_templates(client):
    r = await client.get("/v1/templates")
    assert r.status_code == 200
    items = r.json()
    assert items[0]["id"] == "blank"
    assert {i["id"]: (i["kind"], i["parts"], i["shots"]) for i in items[1:]} == {
        "cortometraje": ("video", 5, 24),
        "documental-corto": ("video", 4, 20),
        "pieza-de-marca": ("video", 3, 12),
        "viaje-o-familia": ("video", 4, 18),
        "videoclip": ("video", 6, 30),
        "sesion-de-foto": ("photo", 3, 15),
    }
    corto = next(i for i in items if i["id"] == "cortometraje")
    assert [p["name"] for p in corto["structure"]][:2] == ["Planteamiento", "Detonante"]
    assert set(corto["structure"][0]) == {"order", "name", "start_s", "end_s", "shots", "tone"}


async def test_gallery_and_created_parts_follow_the_locale(client):
    r = await client.get("/v1/templates", params={"locale": "en"})
    corto = next(i for i in r.json() if i["id"] == "cortometraje")
    assert corto["name"] == "Short film" and corto["language"] == "en"
    assert [p["name"] for p in corto["structure"]][:2] == ["Setup", "Inciting incident"]
    assert (await client.get("/v1/templates", params={"locale": "fr"})).status_code == 422
    r = await client.post(
        "/v1/projects/from-template",
        json={"template_id": "cortometraje", "name": "Lighthouse", "locale": "en"},
    )
    assert r.status_code == 201
    doc = (await client.get(f"/v1/projects/{r.json()['slug']}")).json()
    assert doc["project"]["language"] == "en"
    assert [p["name"] for p in doc["parts"]][:2] == ["Setup", "Inciting incident"]


async def test_create_from_template_options_and_unknown_id(client):
    r = await client.post(
        "/v1/projects/from-template",
        json={"template_id": "pieza-de-marca", "name": "Marca API"},
    )
    assert r.status_code == 201, r.text
    slug = r.json()["slug"]
    doc = (await client.get(f"/v1/projects/{slug}")).json()
    assert len(doc["shots"]) == 12 and all(s["is_example"] for s in doc["shots"])
    assert (await client.get(f"/v1/projects/{slug}/brief")).json()["piece_type"] == "Pieza de marca"

    off = await client.post(
        "/v1/projects/from-template",
        json={
            "template_id": "pieza-de-marca",
            "name": "Marca sin ejemplos",
            "options": {"example_shots": False, "checklists": False},
        },
    )
    assert off.status_code == 201
    bare = (await client.get(f"/v1/projects/{off.json()['slug']}")).json()
    assert bare["shots"] == [] and bare["checklists"] == [] and len(bare["parts"]) == 3

    assert (
        await client.post("/v1/projects/from-template", json={"template_id": "nope", "name": "X"})
    ).status_code == 404
    assert (
        await client.post(
            "/v1/projects/from-template",
            json={"template_id": "blank", "name": "X", "options": {"bogus": 1}},
        )
    ).status_code == 422


async def test_edit_adopts_a_shot_delete_removes_the_rest_and_guide_skips_examples(client):
    slug = (
        await client.post(
            "/v1/projects/from-template", json={"template_id": "pieza-de-marca", "name": "Flujo"}
        )
    ).json()["slug"]
    r = await client.put(
        f"/v1/projects/{slug}/shots", json=[{"code": "1.1", "what": "Mi primer plano"}]
    )
    assert r.status_code == 200, r.text
    flags = {
        s["code"]: s["is_example"]
        for s in (await client.get(f"/v1/projects/{slug}")).json()["shots"]
    }
    assert flags["1.1"] is False and flags["1.2"] is True

    r = await client.delete(f"/v1/projects/{slug}/shots/examples")
    assert r.status_code == 200, r.text
    body = r.json()
    assert len(body["deleted"]) == 11 and body["snapshot_id"]
    shots = (await client.get(f"/v1/projects/{slug}")).json()["shots"]
    assert [(s["code"], s["what"]) for s in shots] == [("1.1", "Mi primer plano")]
    again = (await client.delete(f"/v1/projects/{slug}/shots/examples")).json()
    assert again["deleted"] == [] and again["snapshot_id"] is None


async def test_the_guide_export_skips_the_examples(client):
    slug = (
        await client.post(
            "/v1/projects/from-template", json={"template_id": "pieza-de-marca", "name": "Guía"}
        )
    ).json()["slug"]
    await client.put(f"/v1/projects/{slug}/shots", json=[{"code": "1.2", "what": "Plano real"}])
    r = await client.post(f"/v1/projects/{slug}/exports/guide")
    assert r.status_code == 200, r.text
    assert "Plano real" in r.text
    assert "Un gesto cotidiano muy cercano que anuncia el producto" not in r.text
    # the example voice texts do not reach the guide either
    assert "Una frase breve que plantee el problema o el deseo" not in r.text


async def test_viewer_cannot_create_or_bulk_delete(client, make_member):
    viewer = await make_member("viewer")
    r = await client.post(
        "/v1/projects/from-template",
        json={"template_id": "videoclip", "name": "No"},
        headers=viewer,
    )
    assert r.status_code == 403
    slug = (
        await client.post(
            "/v1/projects/from-template", json={"template_id": "videoclip", "name": "Del dueño"}
        )
    ).json()["slug"]
    assert (await client.get("/v1/templates", headers=viewer)).status_code == 200
    gone = await client.delete(f"/v1/projects/{slug}/shots/examples", headers=viewer)
    assert gone.status_code in (403, 404)


async def test_client_share_skips_the_examples(client):
    slug = (
        await client.post(
            "/v1/projects/from-template", json={"template_id": "pieza-de-marca", "name": "Cliente"}
        )
    ).json()["slug"]
    assert (
        await client.patch(f"/v1/projects/{slug}", json={"privacy": "public"})
    ).status_code == 200
    await client.put(f"/v1/projects/{slug}/shots", json=[{"code": "1.2", "what": "Plano real"}])
    token = (await client.post(f"/v1/projects/{slug}/shares", json={})).json()["token"]
    body = (await client.get(f"/v1/share/{token}")).json()
    assert [s["code"] for s in body["shots"]] == ["1.2"]
    # an example cannot be marked or have its frame asked for by code
    mark = await client.put(f"/v1/share/{token}/shots/1.1", json={"favorite": True})
    assert mark.status_code == 404
    assert (await client.get(f"/v1/share/{token}/frames/1.1")).status_code == 404
    assert (
        await client.put(f"/v1/share/{token}/shots/1.2", json={"favorite": True})
    ).status_code == 200
