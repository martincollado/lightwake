# SPDX-License-Identifier: AGPL-3.0-or-later
"""Locations for the map and the location sheet: list, read by id or slug, derived status, sun.

Database: run with TEST_OWNER_DATABASE_URL / TEST_DATABASE_URL pointing at `lightwake_test_maps`.
Coordinates are an invented point in a public square; nothing here is a real project.
"""

from datetime import date
import uuid

from lightwake_domain.services.locations import hourly_samples, worst_reality

LAT, LON = 43.7623, -3.8100


async def _project(client, title: str) -> str:
    slug = (await client.post("/v1/projects", json={"title": title})).json()["slug"]
    r = await client.put(
        f"/v1/projects/{slug}/locations",
        json=[
            {"name": "Plaza Uno", "lat": LAT, "lon": LON},
            {"name": "Muelle Dos"},
        ],
    )
    assert r.status_code == 200, r.text
    r = await client.put(
        f"/v1/projects/{slug}/shots",
        json=[
            {"code": "1.1", "what": "A", "locations": ["Plaza Uno"]},
            {"code": "1.2", "what": "B", "locations": ["Plaza Uno"]},
            {"code": "1.3", "what": "C", "locations": ["Muelle Dos"]},
        ],
    )
    assert r.status_code == 200, r.text
    return slug


def test_worst_reality_order():
    assert worst_reality(["safe", "permit"]) == "permit"
    assert worst_reality(["safe", "changed", "permit"]) == "changed"
    assert worst_reality(["safe", "to_check"]) == "to_check"
    assert worst_reality(["safe"]) == "safe"
    assert worst_reality([]) == "to_check"  # nothing known: never «safe»


def test_hourly_samples_follow_the_local_day_across_dst():
    spring = hourly_samples(date(2026, 3, 29), LAT, LON, "Europe/Madrid")
    autumn = hourly_samples(date(2026, 10, 25), LAT, LON, "Europe/Madrid")
    plain = hourly_samples(date(2026, 11, 25), LAT, LON, "Europe/Madrid")
    assert (len(spring), len(plain), len(autumn)) == (23, 24, 25)
    assert [s["time"] for s in spring][:3] == ["00:00", "01:00", "03:00"]  # no 02:00 that day


async def test_list_has_ids_slugs_status_and_shots(client):
    slug = await _project(client, "Maps one")
    await client.put(f"/v1/projects/{slug}/shots/1.1/reality", json={"status": "safe"})
    await client.put(f"/v1/projects/{slug}/shots/1.2/reality", json={"status": "permit"})
    await client.put(f"/v1/projects/{slug}/shots/1.3/reality", json={"status": "safe"})
    items = {i["name"]: i for i in (await client.get(f"/v1/projects/{slug}/locations")).json()}
    plaza, muelle = items["Plaza Uno"], items["Muelle Dos"]
    assert plaza["slug"] == "plaza-uno" and uuid.UUID(plaza["id"])
    assert (plaza["lat"], plaza["lon"]) == (LAT, LON)
    assert plaza["reality"] == "permit"  # the worst of safe + permit
    assert [s["code"] for s in plaza["shots"]] == ["1.1", "1.2"]
    assert muelle["lat"] is None and muelle["reality"] == "safe"
    assert plaza["has_tide_source"] is False


async def test_get_by_id_or_slug_and_scoped_to_project(client):
    slug = await _project(client, "Maps two")
    other = await _project(client, "Maps three")
    plaza = (await client.get(f"/v1/projects/{slug}/locations/plaza-uno")).json()
    by_id = await client.get(f"/v1/projects/{slug}/locations/{plaza['id']}")
    assert by_id.status_code == 200 and by_id.json()["name"] == "Plaza Uno"
    # a location of another project is not found through this one
    other_plaza = (await client.get(f"/v1/projects/{other}/locations/plaza-uno")).json()
    r = await client.get(f"/v1/projects/{slug}/locations/{other_plaza['id']}")
    assert r.status_code == 404
    assert (await client.get(f"/v1/projects/{slug}/locations/nope")).status_code == 404


async def test_sun_of_a_day_has_hourly_samples_and_windows(client):
    slug = await _project(client, "Maps four")
    r = await client.get(f"/v1/projects/{slug}/locations/plaza-uno/sun?date=2026-11-25")
    assert r.status_code == 200, r.text
    day = r.json()
    assert day["timezone"] == "Europe/Madrid" and day["date"] == "2026-11-25"
    assert day["sunrise"].startswith("2026-11-25T08:") and day["sunrise"].endswith("+01:00")
    assert len(day["hourly"]) == 24
    noon = max(day["hourly"], key=lambda h: h["elevation"])
    assert 22 < noon["elevation"] < 30  # late November at 43.5 N
    assert {w["kind"] for w in day["windows"]} >= {"night", "day"}
    assert day["hourly"][0]["kind"] == "night"


async def test_sun_on_a_dst_day_has_23_hours(client):
    slug = await _project(client, "Maps five")
    day = (await client.get(f"/v1/projects/{slug}/locations/plaza-uno/sun?date=2026-03-29")).json()
    assert len(day["hourly"]) == 23
    assert day["sunrise"].endswith("+02:00")  # summer time after the change


async def test_sun_defaults_to_today_and_refuses_without_coordinates(client):
    slug = await _project(client, "Maps six")
    ok = await client.get(f"/v1/projects/{slug}/locations/plaza-uno/sun")
    assert ok.status_code == 200 and ok.json()["date"]
    r = await client.get(f"/v1/projects/{slug}/locations/muelle-dos/sun?date=2026-11-25")
    assert r.status_code == 422
    assert r.json()["code"] == "validation_error"
    bad = await client.get(f"/v1/projects/{slug}/locations/plaza-uno/sun?date=nope")
    assert bad.status_code == 422


async def test_viewer_can_read_and_another_project_is_404(client, make_member):
    slug = await _project(client, "Maps seven")
    viewer = await make_member("viewer")
    r = await client.get(f"/v1/projects/{slug}/locations", headers=viewer)
    assert r.status_code == 200 and len(r.json()) == 2
    r = await client.get(
        f"/v1/projects/{slug}/locations/plaza-uno/sun?date=2026-11-25", headers=viewer
    )
    assert r.status_code == 200
    assert (await client.get("/v1/projects/does-not-exist/locations")).status_code == 404


async def test_coordinates_put_keeps_the_rest_and_reality(client):
    """Resolving coordinates by hand (PUT name+lat+lon only) touches nothing else."""
    slug = await _project(client, "Maps eight")
    await client.put(
        f"/v1/projects/{slug}/locations",
        json=[{"name": "Muelle Dos", "public": False, "notes": "private dock"}],
    )
    r = await client.put(
        f"/v1/projects/{slug}/locations",
        json=[{"name": "Muelle Dos", "lat": 43.7401, "lon": -3.7902}],
    )
    assert r.status_code == 200
    muelle = (await client.get(f"/v1/projects/{slug}/locations/muelle-dos")).json()
    assert (muelle["lat"], muelle["lon"]) == (43.7401, -3.7902)
    assert muelle["public"] is False and muelle["notes"] == "private dock"
    assert muelle["reality"] == "to_check"  # coordinates do not check reality


async def test_a_shot_vocabulary_text_longer_than_its_column_is_refused(client):
    """The columns keep 16 characters: a longer text is a 422 with the field, never a 500."""
    slug = await _project(client, "Vocabulario")
    url = f"/v1/projects/{slug}/shots"
    for field in ("shot_size", "movement", "rig"):
        ok = await client.put(url, json=[{"code": "1.1", field: "x" * 16}])
        assert ok.status_code == 200, ok.text
        bad = await client.put(url, json=[{"code": "1.1", field: "x" * 17}])
        assert bad.status_code == 422, bad.text
        assert field in bad.text
    shots = (await client.get(f"/v1/projects/{slug}")).json()["shots"]
    assert next(s for s in shots if s["code"] == "1.1")["rig"] == "x" * 16
