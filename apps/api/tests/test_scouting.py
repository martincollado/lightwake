# SPDX-License-Identifier: AGPL-3.0-or-later
"""E12/E26 scouting photos over the API, on its own database (`lightwake_test_api_scout`).

Photos are synthetic JPEGs with hand-written EXIF (`exif_fixtures`); the point is an invented spot
in a public square. Nothing here is a real project or a real photo.
"""

import pytest

from . import conftest
from .exif_fixtures import make_jpeg

DB = "scout"  # lightwake_test_api_scout, see lightwake_domain.testing
LAT, LON = 43.7623, -3.8100
TAKEN = "2026:11:14 08:41:00"


@pytest.fixture(scope="module")
def _scout_db():
    owner, app = conftest.OWNER, conftest.APP
    # TEST_* env vars win (CI and isolated runs), like every other module.
    conftest.OWNER, conftest.APP = conftest.database_urls("api", DB)
    yield
    conftest.OWNER, conftest.APP = owner, app


@pytest.fixture(scope="module")
async def client(_scout_db, client):
    return client


@pytest.fixture(scope="module")
async def viewer(_scout_db, make_member):
    return await make_member("viewer")


def gps_photo(**over) -> bytes:
    args = {
        "lat": LAT,
        "lon": LON,
        "taken": TAKEN,
        "offset": "+01:00",
        "heading": 312.0,
        "make": "Acme",
        "model": "X1",
        "focal": 40,
    }
    return make_jpeg(**{**args, **over})


def files(*items: tuple[str, bytes, str]):
    return [("files", item) for item in items]


async def project(client, title: str) -> str:
    return (await client.post("/v1/projects", json={"title": title})).json()["slug"]


async def upload(client, slug: str, *items, **form):
    r = await client.post(f"/v1/projects/{slug}/scouting", files=files(*items), data=form)
    assert r.status_code == 201, r.text
    return r.json()["items"]


async def test_batch_upload_reports_each_file_and_one_bad_file_stops_nobody(client):
    slug = await project(client, "Scout batch")
    heic = b"\x00\x00\x00\x18ftypheic\x00\x00\x00\x00mif1heic"
    items = await upload(
        client,
        slug,
        ("a.jpg", gps_photo(), "image/jpeg"),
        ("b.jpg", make_jpeg(), "image/jpeg"),
        ("c.heic", heic, "image/heic"),
        ("d.pdf", b"%PDF-1.4", "application/pdf"),
        ("empty.jpg", b"", "image/jpeg"),
        ("e.jpg", make_jpeg(lat=43.7, lon=-3.7, taken=TAKEN, offset="+01:00"), "image/jpeg"),
    )
    by_name = {i["name"]: i for i in items}
    assert by_name["a.jpg"]["photo"]["has_gps"] is True
    assert by_name["b.jpg"]["photo"]["has_gps"] is False  # «sin GPS», a state, not an error
    assert by_name["c.heic"]["photo"] is None and "HEIC" in by_name["c.heic"]["error"]
    assert by_name["d.pdf"]["error"] and by_name["d.pdf"]["photo"] is None
    # an empty file is refused by the storage layer: it must not sink the photos around it
    assert by_name["empty.jpg"]["error"] and by_name["empty.jpg"]["photo"] is None
    assert by_name["e.jpg"]["photo"] is not None
    listed = (await client.get(f"/v1/projects/{slug}/scouting")).json()
    assert len(listed) == 3  # the refused files left no trace


async def test_exif_summary_and_sun_at_the_photo(client):
    slug = await project(client, "Scout sun")
    (item,) = await upload(client, slug, ("a.jpg", gps_photo(), "image/jpeg"))
    photo = item["photo"]
    assert photo["name"] == "a.jpg" and photo["url"].startswith("/v1/assets/")
    assert photo["facts"]["heading"] == 312.0 and photo["facts"]["model"] == "X1"
    assert photo["taken"]["instant"].endswith("+01:00") and photo["taken"]["needs_zone"] is False
    sun = photo["sun"]
    assert 115 < sun["azimuth"] < 140 and sun["behind_camera"] is True
    assert (await client.get(photo["url"])).status_code == 200  # the file is served back


async def test_a_photo_with_gps_proposes_a_site_and_writes_nothing_until_accepted(client):
    slug = await project(client, "Scout propose")
    (item,) = await upload(client, slug, ("a.jpg", gps_photo(), "image/jpeg"))
    photo = item["photo"]
    assert photo["proposal"]["status"] == "pending" and photo["location"] is None
    assert photo["suggestion"] is None
    pending = (await client.get(f"/v1/projects/{slug}/proposals")).json()
    assert len(pending) == 1 and pending[0]["origin"] == "scouting"
    (change,) = pending[0]["changes"]
    assert change["op"] == "create_location"
    assert change["data"]["name"] == "Sitio de la foto 2026-11-14 08:41"
    assert change["data"]["lat"] == LAT
    assert (await client.get(f"/v1/projects/{slug}/locations")).json() == []  # nothing applied

    accepted = await client.post(
        f"/v1/projects/{slug}/proposals/{pending[0]['id']}/accept", json={}
    )
    assert accepted.status_code == 200, accepted.text
    locs = (await client.get(f"/v1/projects/{slug}/locations")).json()
    assert [(loc["name"], loc["lat"], loc["lon"]) for loc in locs] == [
        ("Sitio de la foto 2026-11-14 08:41", LAT, LON)
    ]
    assert locs[0]["reality"] == "to_check"  # a place from a photo is not checked
    after = (await client.get(f"/v1/projects/{slug}/scouting")).json()[0]
    assert after["location"]["id"] == locs[0]["id"] and after["proposal"]["status"] == "accepted"
    mine = (await client.get(f"/v1/locations/{locs[0]['id']}/scouting")).json()
    assert [p["id"] for p in mine] == [photo["id"]]


async def test_discarding_leaves_the_photo_without_a_site(client):
    slug = await project(client, "Scout discard")
    (item,) = await upload(client, slug, ("a.jpg", gps_photo(), "image/jpeg"))
    pid = item["photo"]["proposal"]["id"]
    assert (await client.post(f"/v1/projects/{slug}/proposals/{pid}/discard")).status_code == 200
    photo = (await client.get(f"/v1/projects/{slug}/scouting")).json()[0]
    assert photo["location"] is None and photo["proposal"]["status"] == "discarded"
    assert (await client.get(f"/v1/projects/{slug}/locations")).json() == []


async def test_photos_of_the_same_spot_share_one_proposal_with_unique_names(client):
    slug = await project(client, "Scout group")
    close = gps_photo(lon=LON + 0.0008, taken="2026:11:14 08:50:00")  # ~65 m
    far = gps_photo(lon=LON + 0.01)  # ~800 m
    same_minute = gps_photo(lat=LAT + 0.01, lon=LON + 0.02)
    items = await upload(
        client,
        slug,
        ("a.jpg", gps_photo(), "image/jpeg"),
        ("b.jpg", close, "image/jpeg"),
        ("c.jpg", far, "image/jpeg"),
        ("d.jpg", same_minute, "image/jpeg"),
    )
    ids = [i["photo"]["proposal"]["id"] for i in items]
    assert ids[0] == ids[1] and len({ids[0], ids[2], ids[3]}) == 3
    names = [
        p["changes"][0]["data"]["name"]
        for p in (await client.get(f"/v1/projects/{slug}/proposals")).json()
    ]
    assert len(names) == len(set(names)) == 3  # two the same minute never share a name


async def test_a_nearby_location_is_suggested_not_proposed_and_attaching_is_the_users_call(client):
    slug = await project(client, "Scout near")
    await client.put(
        f"/v1/projects/{slug}/locations",
        json=[
            {"name": "Plaza Uno", "lat": LAT + 0.0005, "lon": LON, "timezone": "Europe/Madrid"},
            {"name": "Muelle Dos"},
        ],
    )
    await client.put(
        f"/v1/projects/{slug}/shots",
        json=[{"code": "1.1", "what": "Plaza al amanecer", "locations": ["Plaza Uno"]}],
    )
    (item,) = await upload(client, slug, ("a.jpg", gps_photo(), "image/jpeg"))
    photo = item["photo"]
    assert photo["proposal"] is None and photo["location"] is None
    assert (
        photo["suggestion"]["name"] == "Plaza Uno" and 40 < photo["suggestion"]["distance_m"] < 70
    )
    assert photo["suggestion"]["shots"] == [{"code": "1.1", "what": "Plaza al amanecer"}]
    assert (await client.get(f"/v1/projects/{slug}/proposals")).json() == []

    plaza = photo["suggestion"]["id"]
    assert (await client.get(f"/v1/locations/{plaza}/scouting")).json() == []  # not attached yet
    patched = await client.patch(
        f"/v1/projects/{slug}/scouting/{photo['id']}", json={"location_id": plaza}
    )
    assert patched.status_code == 200 and patched.json()["location"]["id"] == plaza
    assert [p["id"] for p in (await client.get(f"/v1/locations/{plaza}/scouting")).json()] == [
        photo["id"]
    ]
    cleared = await client.patch(
        f"/v1/projects/{slug}/scouting/{photo['id']}", json={"clear_location": True}
    )
    assert cleared.json()["location"] is None
    other = await client.patch(
        f"/v1/projects/{slug}/scouting/{photo['id']}",
        json={"location_id": "00000000-0000-0000-0000-000000000000"},
    )
    assert other.status_code == 404


async def test_time_without_zone_has_no_sun_until_the_user_picks_a_zone(client):
    slug = await project(client, "Scout zone")
    (item,) = await upload(client, slug, ("a.jpg", gps_photo(offset=None), "image/jpeg"))
    photo = item["photo"]
    assert photo["taken"]["needs_zone"] is True and photo["taken"]["instant"] is None
    assert photo["sun"] is None
    r = await client.patch(
        f"/v1/projects/{slug}/scouting/{photo['id']}", json={"timezone": "Europe/Madrid"}
    )
    done = r.json()
    assert done["taken"]["needs_zone"] is False and done["taken"]["timezone_source"] == "user"
    assert done["sun"]["at"].endswith("+01:00") and done["sun"]["behind_camera"] is True
    bad = await client.patch(
        f"/v1/projects/{slug}/scouting/{photo['id']}", json={"timezone": "Mars/Olympus"}
    )
    assert bad.status_code == 422


async def test_the_shoot_day_shows_when_the_sun_is_behind_the_camera_again(client):
    slug = await project(client, "Scout shoot day")
    await client.patch(f"/v1/projects/{slug}", json={"shoot_from": "2026-11-25"})
    await client.put(
        f"/v1/projects/{slug}/locations", json=[{"name": "Plaza", "lat": LAT, "lon": LON}]
    )
    (item,) = await upload(client, slug, ("a.jpg", gps_photo(), "image/jpeg"))
    shoot = item["photo"]["shoot_day"]
    assert shoot["date"] == "2026-11-25" and shoot["behind_camera"]
    assert shoot["behind_camera"][0]["start"].startswith("2026-11-25T0")


async def test_the_same_file_twice_is_one_photo(client):
    slug = await project(client, "Scout twice")
    data = gps_photo()
    await upload(client, slug, ("a.jpg", data, "image/jpeg"))
    again = await upload(client, slug, ("copy.jpg", data, "image/jpeg"))
    assert again[0]["duplicate"] is True
    assert len((await client.get(f"/v1/projects/{slug}/scouting")).json()) == 1
    assert len((await client.get(f"/v1/projects/{slug}/proposals")).json()) == 1


async def test_a_drop_on_the_canvas_places_the_ghost_where_it_fell(client):
    slug = await project(client, "Scout canvas")
    await upload(client, slug, ("a.jpg", gps_photo(), "image/jpeg"), x="320", y="140")
    nodes = (await client.get(f"/v1/projects/{slug}/canvas")).json()["nodes"]
    ghost = next(n for n in nodes if n["kind"] == "location")
    assert ghost["proposal"] and (ghost["x"], ghost["y"]) == (320, 140)


async def test_a_viewer_can_read_but_not_upload(client, viewer):
    slug = await project(client, "Scout roles")
    await upload(client, slug, ("a.jpg", gps_photo(), "image/jpeg"))
    r = await client.post(
        f"/v1/projects/{slug}/scouting",
        files=files(("a.jpg", make_jpeg(), "image/jpeg")),
        headers=viewer,
    )
    assert r.status_code == 403


async def test_a_discarded_photo_dropped_again_gets_a_new_proposal(client):
    slug = await project(client, "Scout redo")
    data = gps_photo()
    (first,) = await upload(client, slug, ("a.jpg", data, "image/jpeg"))
    pid = first["photo"]["proposal"]["id"]
    await client.post(f"/v1/projects/{slug}/proposals/{pid}/discard")
    (again,) = await upload(client, slug, ("a.jpg", data, "image/jpeg"))
    assert again["duplicate"] is True
    fresh = again["photo"]["proposal"]
    assert fresh["status"] == "pending" and fresh["id"] != pid
    # dropped a third time while it is pending: nothing new
    (third,) = await upload(client, slug, ("a.jpg", data, "image/jpeg"))
    assert third["photo"]["proposal"]["id"] == fresh["id"]
    assert len((await client.get(f"/v1/projects/{slug}/proposals")).json()) == 1


async def test_the_save_time_is_not_shown_as_the_time_of_the_shot(client):
    slug = await project(client, "Scout modified")
    (item,) = await upload(
        client,
        slug,
        ("a.jpg", make_jpeg(lat=LAT, lon=LON, modified="2026:11:20 10:00:00"), "image/jpeg"),
    )
    assert item["photo"]["taken"]["local"] is None and item["photo"]["sun"] is None
