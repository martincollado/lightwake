# SPDX-License-Identifier: AGPL-3.0-or-later
"""The routes of the private places (ADR-057): statuses and shapes; the rules are tested on the
services."""

import uuid

import pytest

pytestmark = pytest.mark.asyncio(loop_scope="module")

FIELDS = {
    "id",
    "name",
    "setting",
    "map_query",
    "lat",
    "lon",
    "timezone",
    "access",
    "tide_station",
    "notes",
    "project_count",
    "updated_at",
}


async def test_the_life_of_a_place_over_http(client):
    slug = (await client.post("/v1/projects", json={"title": "Places"})).json()["slug"]
    await client.put(f"/v1/projects/{slug}/parts", json=[{"order": 1, "name": "a"}])
    await client.put(f"/v1/projects/{slug}/shots", json=[{"code": "1.1", "what": "x"}])

    made = await client.post("/v1/places", json={"name": "Kitchen"})
    assert made.status_code == 201, made.text
    place = made.json()
    assert set(place) == FIELDS and place["setting"] == "interior"
    assert (await client.post("/v1/places", json={"name": "kitchen"})).status_code == 409
    assert (await client.post("/v1/places", json={"name": "x", "shared": True})).status_code == 422
    assert (
        await client.post("/v1/places", json={"name": "x", "setting": "roof"})
    ).status_code == 422

    url = f"/v1/projects/{slug}/shots/1.1/place"
    used = await client.put(url, json={"place_id": place["id"]})
    assert used.status_code == 200, used.text
    assert used.json()["place_linked"] is True and "place_id" not in used.json()
    for body in ({}, {"place_id": place["id"], "new": {"name": "y"}}):
        assert (await client.put(url, json=body)).status_code == 422
    assert (await client.put(url, json={"place_id": str(uuid.uuid4())})).status_code == 404

    many = f"/v1/projects/{slug}/shots/place"
    bulk = await client.put(many, json={"codes": ["1.1"], "new": {"name": "Kitchen"}})
    assert bulk.status_code == 200, bulk.text
    assert bulk.json()["id"] == used.json()["id"]
    same = await client.put(many, json={"codes": ["1.1"], "location_id": used.json()["id"]})
    assert same.status_code == 200, same.text
    unknown = await client.put(many, json={"codes": ["1.1", "7.7"], "place_id": place["id"]})
    assert unknown.status_code == 404 and "7.7" in unknown.text
    assert (await client.put(many, json={"codes": [], "place_id": place["id"]})).status_code == 422
    left = (await client.get(f"/v1/projects/{slug}/pending")).json()
    assert left["no_site"] == [] and left["no_coords"] == []  # the kitchen is indoors

    moved = await client.put(
        many, json={"codes": ["1.1"], "new": {"name": "Yard"}, "replace": True}
    )
    assert [x["code"] for x in moved.json()["previous"]] == ["1.1"], moved.text
    undo = {"items": moved.json()["previous"], "expected": moved.json()["current"]}
    exact = f"/v1/projects/{slug}/shots/locations"
    assert moved.json()["created"] is True and used.json()["created"] is True
    kitchen = {"id": used.json()["id"], "name": "Kitchen"}
    assert moved.json()["dropped_sites"] == [kitchen]
    undo["drop"] = [moved.json()["id"]]
    assert (await client.put(exact, json=undo)).json() == {
        "changed": ["1.1"],
        "dropped": [moved.json()["id"]],
        "kept": [],
    }
    assert (await client.put(exact, json={"items": []})).status_code == 422
    assert [x["id"] for x in (await client.get(f"/v1/projects/{slug}/locations")).json()] == [
        kitchen["id"]
    ]
    off = f"/v1/projects/{slug}/locations/{kitchen['id']}/shots/1.1"
    gone = (await client.delete(off)).json()
    assert gone["id"] == kitchen["id"] and gone["dropped_sites"] == [kitchen]
    assert (await client.get(f"/v1/projects/{slug}/locations")).json() == []
    assert (await client.delete(off)).status_code == 404
    back = {"items": gone["previous"], "expected": gone["current"]}
    assert (await client.put(exact, json=back)).json()["changed"] == ["1.1"]
    yard = f"/v1/places/{next(p['id'] for p in (await client.get('/v1/places')).json() if p['name'] == 'Yard')}"
    await client.delete(yard)

    listed = (await client.get("/v1/places")).json()
    assert [(p["name"], p["project_count"]) for p in listed] == [("Kitchen", 1)]
    patch = f"/v1/places/{place['id']}"
    changed = await client.patch(
        patch, json={"notes": "n", "expected_updated_at": place["updated_at"]}
    )
    assert changed.status_code == 200 and changed.json()["notes"] == "n"
    stale = await client.patch(
        patch, json={"notes": "m", "expected_updated_at": place["updated_at"]}
    )
    assert stale.status_code == 409 and stale.json()["current"]["notes"] == "n"

    location = f"/v1/projects/{slug}/locations/{used.json()['id']}"
    said = await client.patch(location, json={"setting": "exterior"})
    assert said.json()["setting"] == "exterior"
    assert (await client.patch(location, json={"setting": None})).json()["setting"] is None

    gone = await client.delete(patch)
    assert gone.status_code == 200 and gone.json()["deleted"] == ["Kitchen"]
    assert (await client.delete(patch)).status_code == 404
    kept = (await client.get(f"/v1/projects/{slug}/locations")).json()
    assert [(x["name"], x["place_linked"]) for x in kept] == [("Kitchen", False)]
