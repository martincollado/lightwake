# SPDX-License-Identifier: AGPL-3.0-or-later
"""The project brief over the API: read, PATCH, the assistant's organize (offline reader, so no
model is ever called), the estimate, the structure prompt and the roles."""

import json
from pathlib import Path

CONTRACT = json.loads(
    (Path(__file__).resolve().parents[1] / "contracts" / "brief.v1.keys.json").read_text()
)


async def _project(client, title: str) -> str:
    return (await client.post("/v1/projects", json={"title": title})).json()["slug"]


async def test_a_new_project_has_an_empty_brief(client):
    slug = await _project(client, "Brief vacío")
    r = await client.get(f"/v1/projects/{slug}/brief")
    assert r.status_code == 200
    body = r.json()
    assert body["exists"] is False and body["written"] == [] and body["total_fields"] == 11


async def test_patch_writes_only_what_is_sent_and_is_idempotent(client):
    slug = await _project(client, "Brief parcial")
    payload = {
        "client": "Turismo Costa Norte",
        "due_date": "2026-12-12",
        "key_points": ["Uno", "Dos"],
        "deliverables": [{"name": "Principal", "duration_s": 60, "orientation": "landscape"}],
    }
    first = await client.patch(f"/v1/projects/{slug}/brief", json=payload)
    assert first.status_code == 200, first.text
    again = await client.patch(f"/v1/projects/{slug}/brief", json=payload)
    assert again.json()["updated_at"] == first.json()["updated_at"]
    r = await client.patch(f"/v1/projects/{slug}/brief", json={"objective": "Que quieran ir"})
    body = r.json()
    assert body["client"] == "Turismo Costa Norte" and body["objective"] == "Que quieran ir"
    assert body["deliverables"][0]["orientation"] == "landscape"


async def test_bad_input_is_a_problem_json_422(client):
    slug = await _project(client, "Brief malo")
    for bad in (
        {"budget_amount": -5, "budget_currency": "EUR"},
        {"budget_currency": "EURO"},
        {"unknown_field": 1},
        {"reference_ids": ["00000000-0000-4000-8000-000000000000"]},
        {"budget_amount": 10},  # no currency
    ):
        r = await client.patch(f"/v1/projects/{slug}/brief", json=bad)
        assert r.status_code == 422, (bad, r.text)
    # the domain's refusals are problem+json
    r = await client.patch(f"/v1/projects/{slug}/brief", json={"budget_amount": 10})
    assert r.headers["content-type"].startswith("application/problem+json")


async def test_stale_write_is_a_409(client):
    slug = await _project(client, "Brief stale")
    first = (await client.patch(f"/v1/projects/{slug}/brief", json={"objective": "a"})).json()
    await client.patch(f"/v1/projects/{slug}/brief", json={"objective": "b"})
    r = await client.patch(
        f"/v1/projects/{slug}/brief",
        json={"objective": "c", "expected_updated_at": first["updated_at"]},
    )
    assert r.status_code == 409 and r.json()["code"] == "stale"


async def test_unknown_project_is_a_404(client):
    r = await client.get("/v1/projects/no-such-project/brief")
    assert r.status_code == 404


async def test_organize_reads_labelled_lines_offline_and_writes_nothing(client):
    slug = await _project(client, "Brief ordenar")
    text = "Cliente: Marca\nObjetivo: Que quieran ir\nEntrega: 2026-12-12"
    r = await client.post(f"/v1/projects/{slug}/brief/organize", json={"text": text})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["offline"] is True and body["cost"] is None
    assert body["fields"] == {
        "client": "Marca",
        "objective": "Que quieran ir",
        "due_date": "2026-12-12",
    }
    assert (await client.get(f"/v1/projects/{slug}/brief")).json()["exists"] is False
    empty = await client.post(f"/v1/projects/{slug}/brief/organize", json={"text": " "})
    assert empty.status_code == 422


async def test_estimate_is_free_offline(client):
    slug = await _project(client, "Brief estimar")
    r = await client.get(f"/v1/projects/{slug}/brief/organize/estimate", params={"chars": 500})
    assert r.status_code == 200
    assert r.json()["free"] is True and r.json()["estimated_cost"] is None


async def test_structure_prompt_needs_a_brief_and_fits_the_message_limit(client):
    slug = await _project(client, "Brief prompt")
    assert (await client.get(f"/v1/projects/{slug}/brief/structure-prompt")).status_code == 422
    await client.patch(
        f"/v1/projects/{slug}/brief",
        json={"objective": "Que quieran ir", "key_points": [f"punto {i} " * 20 for i in range(30)]},
    )
    r = await client.get(f"/v1/projects/{slug}/brief/structure-prompt", params={"locale": "en"})
    assert r.status_code == 200
    body = r.json()
    assert "Objective: Que quieran ir" in body["text"] and len(body["text"]) <= 2000
    assert body["truncated"] in (True, False)


async def test_a_viewer_reads_and_cannot_write(client, make_member):
    slug = await _project(client, "Brief roles")
    await client.patch(f"/v1/projects/{slug}/brief", json={"objective": "Que quieran ir"})
    viewer = await make_member("viewer")
    seen = await client.get(f"/v1/projects/{slug}/brief", headers=viewer)
    assert seen.status_code == 200 and seen.json()["objective"] == "Que quieran ir"
    denied = await client.patch(f"/v1/projects/{slug}/brief", headers=viewer, json={"tone": "x"})
    assert denied.status_code == 403
    organize = await client.post(
        f"/v1/projects/{slug}/brief/organize", headers=viewer, json={"text": "Objetivo: x"}
    )
    assert organize.status_code == 403


async def test_the_responses_match_the_contract_the_web_is_typed_from(client):
    slug = await _project(client, "Brief contrato")
    empty = (await client.get(f"/v1/projects/{slug}/brief")).json()
    assert sorted(empty) == CONTRACT["brief"]
    written = (
        await client.patch(f"/v1/projects/{slug}/brief", json={"objective": "Que quieran ir"})
    ).json()
    assert sorted(written) == CONTRACT["brief"]  # an empty and a written brief have one shape
    est = (await client.get(f"/v1/projects/{slug}/brief/organize/estimate")).json()
    assert sorted(est) == CONTRACT["estimate"]
    out = (
        await client.post(f"/v1/projects/{slug}/brief/organize", json={"text": "Objetivo: x"})
    ).json()
    assert sorted(out) == CONTRACT["organize"]
