# SPDX-License-Identifier: AGPL-3.0-or-later
"""The «Preparation» screen over HTTP: permits, people, image releases, checklists and shoot
dates, their shapes and refusals."""

from datetime import datetime
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from .conftest import database_urls

OWNER, _APP = database_urls("api")
SENTINEL = "ZQX-CONTACT"
PERMIT_KEYS = {
    "id", "updated_at", "entity", "scope", "kind", "contact", "status", "requested_on", "on_date",
    "notes", "shots",
}  # fmt: skip
ZONE = "Pacific/Kiritimati"  # UTC+14: its date differs from UTC's most of the day


async def _sql(sql: str, **params):
    engine = create_async_engine(OWNER)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(text(sql), params)
            return result.all() if result.returns_rows else []
    finally:
        await engine.dispose()


async def _project(client, title: str, **fields) -> str:
    r = await client.post("/v1/projects", json={"title": title, **fields})
    assert r.status_code == 201, r.text
    slug = r.json()["slug"]
    r = await client.put(f"/v1/projects/{slug}/parts", json=[{"order": 1, "name": "One"}])
    assert r.status_code == 200, r.text
    r = await client.put(
        f"/v1/projects/{slug}/shots",
        json=[{"code": "1.1", "what": "A"}, {"code": "1.2", "what": "B"}],
    )
    assert r.status_code == 200, r.text
    return slug


async def _doc(client, slug: str) -> dict:
    return (await client.get(f"/v1/projects/{slug}")).json()


async def test_permit_create_patch_clash_and_shots(client):
    slug = await _project(client, "Permits", timezone=ZONE)
    url = f"/v1/projects/{slug}/permits"
    r = await client.post(url, json={"entity": "Harbour office", "shots": ["1.2", "1.1"]})
    assert r.status_code == 201, r.text
    permit = r.json()
    assert set(permit) == PERMIT_KEYS
    assert (permit["shots"], permit["requested_on"]) == (["1.1", "1.2"], None)
    assert (await client.post(url, json={"entity": "HARBOUR OFFICE"})).status_code == 409
    other = (await client.post(url, json={"entity": "Town hall"})).json()
    one = f"{url}/{permit['id']}"
    assert (await client.patch(one, json={"entity": "town hall"})).status_code == 409
    r = await client.patch(one, json={"entity": "Harbour Office"})  # its own name, another case
    assert r.status_code == 200, r.text

    today = datetime.now(ZoneInfo(ZONE)).date().isoformat()
    body = (await client.patch(one, json={"status": "requested", "on_date": "2027-03-02"})).json()
    assert (body["requested_on"], body["on_date"]) == (today, "2027-03-02")
    body = (await client.patch(one, json={"on_date": None, "contact": "x"})).json()
    assert (body["on_date"], body["requested_on"], body["contact"]) == (None, today, "x")
    body = (await client.patch(one, json={"contact": None, "shots": ["1.2"]})).json()
    assert (body["contact"], body["shots"]) == (None, ["1.2"])
    doc = await _doc(client, slug)
    assert [s["permits"] for s in doc["shots"]] == [[], ["Harbour Office"]]
    exported = {p["entity"]: p for p in doc["permits"]}["Harbour Office"]
    assert (exported["requested_on"], exported["on_date"]) == (today, None)

    assert (await client.patch(one, json={"shots": ["9.9"]})).status_code == 404
    assert (await client.patch(one, json={"status": None})).status_code == 422
    assert (await client.patch(one, json={"entity": ""})).status_code == 422
    assert (await client.patch(f"{url}/{uuid.uuid4()}", json={})).status_code == 404
    stale = {"expected_updated_at": permit["updated_at"], "notes": "late"}
    r = await client.patch(one, json=stale)
    assert r.status_code == 409 and r.json()["current"]["shots"] == ["1.2"], r.text

    # a change of links alone moves `updated_at`, so a sheet opened before it is stale
    seen = (await client.patch(one, json={})).json()["updated_at"]
    await client.patch(one, json={"shots": ["1.1"]})
    r = await client.patch(one, json={"expected_updated_at": seen, "notes": "late"})
    assert r.status_code == 409
    assert other["shots"] == []


async def test_stamp_rule_bulk_undo_and_atomicity(client):
    slug = await _project(client, "Bulk")
    url = f"/v1/projects/{slug}/permits"
    ids = [(await client.post(url, json={"entity": name})).json()["id"] for name in ("A", "B")]
    today = datetime.now(ZoneInfo("Europe/Madrid")).date().isoformat()

    r = await client.patch(url, json={"items": [{"id": i, "status": "requested"} for i in ids]})
    assert [(p["status"], p["requested_on"]) for p in r.json()] == [("requested", today)] * 2
    # moving back clears it, unless a date is sent: what undo relies on
    r = await client.patch(url, json={"items": [{"id": ids[0], "status": "not_requested"}]})
    assert r.json()[0]["requested_on"] is None
    r = await client.patch(
        url,
        json={"items": [{"id": ids[0], "status": "requested", "requested_on": "2026-01-05"}]},
    )
    assert r.json()[0]["requested_on"] == "2026-01-05"
    r = await client.patch(
        url,
        json={"items": [{"id": ids[0], "status": "not_requested", "requested_on": "2026-01-05"}]},
    )
    assert r.json()[0]["requested_on"] == "2026-01-05"
    r = await client.patch(
        url, json={"items": [{"id": ids[0], "status": "requested", "requested_on": None}]}
    )
    assert r.json()[0]["requested_on"] is None
    # already requested: sending it again invents no date
    r = await client.patch(url, json={"items": [{"id": ids[0], "status": "requested"}]})
    assert r.json()[0]["requested_on"] is None

    bad = {"items": [{"id": ids[0], "contact": "no"}, {"id": str(uuid.uuid4()), "contact": "no"}]}
    assert (await client.patch(url, json=bad)).status_code == 404
    old = "2000-01-01T00:00:00Z"
    stale = {
        "items": [
            {"id": ids[0], "contact": "no"},
            {"id": ids[1], "contact": "no", "expected_updated_at": old},
        ]
    }
    assert (await client.patch(url, json=stale)).status_code == 409
    twice = {"items": [{"id": ids[0]}, {"id": ids[0]}]}
    assert (await client.patch(url, json=twice)).status_code == 422
    assert [p["contact"] for p in (await _doc(client, slug))["permits"]] == [None, None]


async def test_people(client):
    slug = await _project(client, "People")
    elsewhere = await _project(client, "Elsewhere")
    url = f"/v1/projects/{slug}/people"
    r = await client.post(
        url,
        json=[
            {"name": "Invented One", "image_release": "requested"},
            {"name": "Shared contact", "role": "contact", "project_level": False},
        ],
    )
    assert r.status_code == 201, r.text
    mine, shared = r.json()
    assert (mine["image_release"], mine["shots"], mine["updated_at"] > "") == (
        "requested",
        [],
        True,
    )
    assert shared["workspace_level"] is True

    body = (await client.patch(f"{url}/{mine['id']}", json={"shots": ["1.2"]})).json()
    assert body["shots"] == ["1.2"]
    listed = {p["name"]: p for p in (await client.get(url)).json()}
    assert (listed["Invented One"]["shots"], listed["Shared contact"]["shots"]) == (["1.2"], [])
    r = await client.patch(f"{url}/{mine['id']}", json={"name": "Renamed", "contact": None})
    assert (r.json()["name"], r.json()["shots"]) == ("Renamed", ["1.2"])
    r = await client.patch(url, json={"items": [{"id": mine["id"], "image_release": "granted"}]})
    assert r.json()[0]["image_release"] == "granted"

    [theirs] = (
        await client.post(f"/v1/projects/{elsewhere}/people", json=[{"name": "Far"}])
    ).json()
    for other in (shared["id"], theirs["id"]):
        assert (await client.patch(f"{url}/{other}", json={"notes": "n"})).status_code == 404
        items = [{"id": mine["id"], "image_release": "denied"}]
        items.append({"id": other, "image_release": "denied"})
        assert (await client.patch(url, json={"items": items})).status_code == 404
    listed = {p["name"]: p for p in (await client.get(url)).json()}
    assert listed["Renamed"]["image_release"] == "granted"
    assert (await client.patch(f"{url}/{mine['id']}", json={"shots": ["7.7"]})).status_code == 404
    bad = {"image_release": "signed"}
    assert (await client.patch(f"{url}/{mine['id']}", json=bad)).status_code == 422
    r = await client.patch(
        f"{url}/{mine['id']}", json={"expected_updated_at": "2000-01-01T00:00:00Z", "notes": "n"}
    )
    assert r.status_code == 409, r.text


async def test_checklists_by_id_never_touch_another_project_or_the_template(client):
    slug = await _project(client, "Lists")
    elsewhere = await _project(client, "Other lists")
    url = f"/v1/projects/{slug}/checklists"
    r = await client.post(url, json={"list": "before_leaving", "texts": ["Cards", "Tape"]})
    assert r.status_code == 201, r.text
    cards, tape = r.json()["items"]
    assert set(cards) == {"id", "list", "text", "order", "done"} and r.json()["count"] == 2

    r = await client.patch(f"{url}/{cards['id']}", json={"done": True, "text": "Empty cards"})
    assert (r.json()["done"], r.json()["text"]) == (True, "Empty cards")
    assert (await client.patch(f"{url}/{cards['id']}", json={"done": None})).status_code == 422
    listed = (await client.get(url)).json()
    assert [(x["text"], x["done"]) for x in listed] == [("Empty cards", True), ("Tape", False)]
    assert [x["done"] for x in (await _doc(client, slug))["checklists"]] == [True, False]

    order = f"{url}/order"
    ids = [tape["id"], cards["id"]]
    r = await client.put(order, json={"list": "before_leaving", "ids": ids})
    assert [x["id"] for x in r.json()] == ids, r.text
    assert [x["id"] for x in (await client.get(url)).json()] == ids
    for wrong in (ids[:1], [*ids, str(uuid.uuid4())], ids + ids[:1]):
        r = await client.put(order, json={"list": "before_leaving", "ids": wrong})
        assert r.status_code == 422, r.text

    [(workspace,)] = await _sql("SELECT workspace_id FROM projects WHERE slug = :s", s=slug)
    template = uuid.uuid4()
    await _sql(
        'INSERT INTO checklist_items (id, workspace_id, project_id, list, text, "order") '
        "VALUES (:i, :w, NULL, 'before_leaving', 'Template line', 1)",
        i=template,
        w=workspace,
    )
    far = f"/v1/projects/{elsewhere}/checklists"
    r = await client.post(far, json={"list": "before_leaving", "texts": ["Far line"]})
    theirs = r.json()["items"][0]["id"]
    for other in (str(template), theirs):
        assert (await client.patch(f"{url}/{other}", json={"done": True})).status_code == 404
        assert (await client.delete(f"{url}/{other}")).status_code == 204
        r = await client.put(order, json={"list": "before_leaving", "ids": [*ids, other]})
        assert r.status_code == 422
    rows = await _sql(
        "SELECT done FROM checklist_items WHERE id IN (:a, :b)", a=template, b=uuid.UUID(theirs)
    )
    assert [r[0] for r in rows] == [False, False]

    for _ in range(2):
        assert (await client.delete(f"{url}/{tape['id']}")).status_code == 204
    assert [x["text"] for x in (await client.get(url)).json()] == ["Empty cards"]


async def test_shoot_dates(client):
    slug = await _project(client, "Dates")
    url = f"/v1/projects/{slug}"
    window = {"dates": ["2027-03-01"]}
    r = await client.put(f"{url}/shots", json=[{"code": "1.1", "what": "A", "window": window}])
    assert r.status_code == 200, r.text
    dates = {"shoot_from": "2027-03-10", "shoot_to": "2027-03-12"}
    assert (await client.patch(url, json=dates)).status_code == 200
    assert (await client.patch(url, json={"shoot_to": "2027-03-09"})).status_code == 422
    assert (await client.patch(url, json={"shoot_from": "2027-03-13"})).status_code == 422
    reversed_ = {"shoot_from": "2027-04-02", "shoot_to": "2027-04-01"}
    assert (await client.patch(url, json=reversed_)).status_code == 422
    r = await client.patch(url, json={"shoot_from": None, "shoot_to": None})
    assert r.status_code == 200, r.text
    doc = await _doc(client, slug)
    assert (doc["project"]["shoot_from"], doc["project"]["shoot_to"]) == (None, None)
    assert doc["shots"][0]["window"] == window  # a shot with its own dates does not move


async def test_a_viewer_reads_and_writes_nothing(client, make_member):
    slug = await _project(client, "Viewer")
    base = f"/v1/projects/{slug}"
    permit = (await client.post(f"{base}/permits", json={"entity": "A"})).json()["id"]
    [person] = (await client.post(f"{base}/people", json=[{"name": "P"}])).json()
    lines = await client.post(f"{base}/checklists", json={"list": "sounds", "texts": ["Wind"]})
    line = lines.json()["items"][0]["id"]
    viewer = await make_member("viewer")
    assert (await client.get(f"{base}/checklists", headers=viewer)).status_code == 200
    assert (await client.get(f"{base}/people", headers=viewer)).status_code == 200
    writes = [
        ("POST", "permits", {"entity": "B"}),
        ("PATCH", "permits", {"items": [{"id": permit}]}),
        ("PATCH", f"permits/{permit}", {"notes": "n"}),
        ("POST", "people", [{"name": "Q"}]),
        ("PATCH", "people", {"items": [{"id": person["id"], "image_release": "granted"}]}),
        ("PATCH", f"people/{person['id']}", {"notes": "n"}),
        ("POST", "checklists", {"list": "sounds", "texts": ["Sea"]}),
        ("PUT", "checklists/order", {"list": "sounds", "ids": [line]}),
        ("PATCH", f"checklists/{line}", {"done": True}),
        ("DELETE", f"checklists/{line}", None),
    ]
    for method, path, body in writes:
        r = await client.request(method, f"{base}/{path}", json=body, headers=viewer)
        assert r.status_code == 403, (method, path, r.text)


async def test_contacts_never_reach_the_client_share(client):
    slug = await _project(client, "Contacts")
    base = f"/v1/projects/{slug}"
    await client.patch(base, json={"privacy": "public"})
    r = await client.post(
        f"{base}/permits",
        json={"entity": "Port", "contact": f"{SENTINEL}-permit", "shots": ["1.1"]},
    )
    assert r.status_code == 201, r.text
    [person] = (await client.post(f"{base}/people", json=[{"name": "Invented"}])).json()
    r = await client.patch(
        f"{base}/people/{person['id']}",
        json={"contact": f"{SENTINEL}-person", "shots": ["1.1"]},
    )
    assert r.status_code == 200, r.text
    token = (await client.post(f"{base}/shares", json={})).json()["token"]
    view = await client.get(f"/v1/share/{token}")
    assert view.status_code == 200, view.text
    assert SENTINEL not in view.text
