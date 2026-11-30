# SPDX-License-Identifier: AGPL-3.0-or-later
"""The project list carries what a card shows: the number of shots and the duration."""


def _mine(listing, slug):
    return next(p for p in listing if p["slug"] == slug)


async def test_a_new_project_has_no_shots_and_no_duration(client):
    slug = (await client.post("/v1/projects", json={"title": "Vacío"})).json()["slug"]
    p = _mine((await client.get("/v1/projects")).json(), slug)
    assert p["shot_count"] == 0 and p["duration_s"] is None


async def test_the_card_counts_shots_and_ends_at_the_last_one(client):
    slug = (await client.post("/v1/projects", json={"title": "Con planos"})).json()["slug"]
    await client.put(
        f"/v1/projects/{slug}/shots",
        json=[
            {"code": "1.1", "what": "A", "start_s": 0, "end_s": 12},
            {"code": "1.2", "what": "B", "start_s": 12, "end_s": 360},
            {"code": "1.3", "what": "C"},
        ],
    )
    p = _mine((await client.get("/v1/projects")).json(), slug)
    assert p["shot_count"] == 3
    assert p["duration_s"] == 360.0
