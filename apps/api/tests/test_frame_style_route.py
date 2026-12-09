# SPDX-License-Identifier: AGPL-3.0-or-later
"""The frame style over the API (E101): the presets, the project PATCH, «Mejorar con IA» with the
offline reader (no model is ever called) and its estimate, and the roles."""


async def _project(client, title: str, **extra) -> str:
    return (await client.post("/v1/projects", json={"title": title, **extra})).json()["slug"]


async def _doc(client, slug: str) -> dict:
    return (await client.get(f"/v1/projects/{slug}")).json()["project"]


async def test_presets_list_the_five_styles_with_their_prompt(client):
    r = await client.get("/v1/frame-styles")
    assert r.status_code == 200
    keys = [p["key"] for p in r.json()["presets"]]
    assert keys == ["cinematic", "wireframe", "comic", "charcoal", "watercolor"]
    assert all(p["prompt"].strip() for p in r.json()["presets"])


async def test_a_new_project_is_cinematic_and_custom_when_it_brings_a_style(client):
    plain = await _project(client, "Estilo por defecto")
    body = await _doc(client, plain)
    assert body["frame_style_preset"] == "cinematic"
    assert body["frame_style_prompt"].startswith("Cinematic film still")
    own = await _project(client, "Estilo propio", frame_style="Ink on rice paper")
    body = await _doc(client, own)
    assert (body["frame_style_preset"], body["frame_style_prompt"]) == (
        "custom",
        "Ink on rice paper",
    )


async def test_patch_switches_the_preset_and_rejects_an_unknown_one(client):
    slug = await _project(client, "Estilo cambia")
    r = await client.patch(f"/v1/projects/{slug}", json={"frame_style_preset": "watercolor"})
    assert r.status_code == 200, r.text
    assert (await _doc(client, slug))["frame_style_preset"] == "watercolor"
    bad = await client.patch(f"/v1/projects/{slug}", json={"frame_style_preset": "oil"})
    assert bad.status_code == 422
    long = await client.patch(f"/v1/projects/{slug}", json={"frame_style": "x" * 2001})
    assert long.status_code == 422


async def test_improve_is_free_offline_and_writes_nothing(client):
    slug = await _project(client, "Estilo mejorar")
    est = await client.get(
        f"/v1/projects/{slug}/frame-style/improve/estimate", params={"chars": 120}
    )
    assert est.status_code == 200
    assert est.json()["free"] is True and est.json()["estimated_cost"] is None
    r = await client.post(
        f"/v1/projects/{slug}/frame-style/improve",
        json={"text": "  tinta   y acuarela  ", "locale": "es"},
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["offline"] is True and body["cost"] is None and body["prompt"] == "tinta y acuarela"
    project = await _doc(client, slug)
    assert project["frame_style_preset"] == "cinematic" and not project.get("frame_style")
    empty = await client.post(f"/v1/projects/{slug}/frame-style/improve", json={"text": ""})
    assert empty.status_code == 422


async def test_a_viewer_reads_the_presets_and_cannot_improve_or_switch(client, make_member):
    slug = await _project(client, "Estilo roles")
    viewer = await make_member("viewer")
    assert (await client.get("/v1/frame-styles", headers=viewer)).status_code == 200
    improve = await client.post(
        f"/v1/projects/{slug}/frame-style/improve", headers=viewer, json={"text": "tinta"}
    )
    assert improve.status_code == 403
    switch = await client.patch(
        f"/v1/projects/{slug}", headers=viewer, json={"frame_style_preset": "comic"}
    )
    assert switch.status_code == 403


async def test_unknown_project_is_a_404(client):
    r = await client.get("/v1/projects/no-such-project/frame-style/improve/estimate")
    assert r.status_code == 404
