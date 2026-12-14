# SPDX-License-Identifier: AGPL-3.0-or-later
"""`GET /v1/projects/{ref}/chain` over ASGI. Run against its own database (lightwake_test_chain):

TEST_OWNER_DATABASE_URL=postgresql+asyncpg://lightwake:lightwake@localhost:5440/lightwake_test_chain
TEST_DATABASE_URL=postgresql+asyncpg://lightwake_app:lightwake_app@localhost:5440/lightwake_test_chain
"""

import json

from .conftest import ROOT


def by_stage(chain: dict) -> dict[str, dict]:
    return {s["stage"]: s for s in chain["stages"]}


async def test_empty_project_starts_at_vision(client):
    slug = (await client.post("/v1/projects", json={"title": "Cadena vacía"})).json()["slug"]
    r = await client.get(f"/v1/projects/{slug}/chain")
    assert r.status_code == 200
    chain = r.json()
    # A new project already has a frame style (the cinematic preset), so only that stage is done.
    assert (chain["total"], chain["done_count"], chain["current"]) == (11, 1, "vision")
    assert [s["number"] for s in chain["stages"]] == list(range(1, 12))
    stages = by_stage(chain)
    assert stages["style"]["status"] != "not_started"
    assert {s["status"] for k, s in stages.items() if k != "style"} == {"not_started"}


async def test_fixture_chain_follows_the_rows(client):
    example = json.loads((ROOT / "fixtures/example/planos.json").read_text())
    slug = (await client.post("/v1/import/v0", json=example)).json()["slug"]
    stages = by_stage((await client.get(f"/v1/projects/{slug}/chain")).json())
    reality = stages["reality"]
    assert reality["status"] == "in_progress"
    assert [i["params"]["code"] for i in reality["items"] if i["blocking"]] == ["1.3"]
    assert reality["items"][0]["link"] == "planos/1.3"
    assert reality["prompt"]["key"] == "prompt_reality"

    # fixing the shot moves the chain: computed on every request, nothing stored
    await client.put(
        f"/v1/projects/{slug}/shots/1.3/reality", json={"status": "safe", "note": "ok"}
    )
    stages = by_stage((await client.get(f"/v1/projects/{slug}/chain")).json())
    assert stages["reality"]["status"] == "done"
    assert stages["reality"]["missing_count"] == 0


async def test_photo_project_leaves_out_video_stages(client):
    slug = (await client.post("/v1/projects", json={"title": "Foto", "kind": "photo"})).json()[
        "slug"
    ]
    chain = (await client.get(f"/v1/projects/{slug}/chain")).json()
    assert chain["total"] == 8
    assert not {"texts", "sound", "animatic"} & set(by_stage(chain))


async def test_unknown_project_is_404_and_a_viewer_can_read(client, make_member):
    r = await client.get("/v1/projects/no-such-project/chain")
    assert r.status_code == 404
    assert r.headers["content-type"].startswith("application/problem+json")

    slug = (await client.post("/v1/projects", json={"title": "Para lector"})).json()["slug"]
    viewer = await make_member("viewer")
    r = await client.get(f"/v1/projects/{slug}/chain", headers=viewer)
    assert r.status_code == 200
