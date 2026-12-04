# SPDX-License-Identifier: AGPL-3.0-or-later
"""Day plan (M6) and the guide's progress import over the API, on its own database
(`lightwake_test_api_dayplan`). The network is off: the weather says so, honestly."""

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from . import conftest

DB = "dayplan"  # lightwake_test_api_dayplan, see lightwake_domain.testing
GOLD = {"light": ["golden_hour_evening"]}


@pytest.fixture(scope="module")
def _db():
    owner, app = conftest.OWNER, conftest.APP
    conftest.OWNER, conftest.APP = conftest.database_urls("api", DB)
    yield
    conftest.OWNER, conftest.APP = owner, app


@pytest.fixture(scope="module")
async def client(_db, client):
    return client


@pytest.fixture(scope="module")
async def viewer(_db, make_member):
    return await make_member("viewer")


@pytest.fixture(scope="module")
async def seeded(client):
    start = (datetime.now(UTC) + timedelta(days=1)).date()
    day, other = start.isoformat(), (start + timedelta(days=1)).isoformat()
    project = (
        await client.post(
            "/v1/projects",
            json={
                "title": "Marea baja",
                "shoot_from": day,
                "shoot_to": other,
            },
        )
    ).json()
    slug = project["slug"]
    await client.put(
        f"/v1/projects/{slug}/locations",
        json=[
            {"name": "Faro", "lat": 43.76, "lon": -3.80},
            {"name": "Muelle", "lat": 43.70, "lon": -3.70},
            {"name": "Sin coordenadas"},
        ],
    )
    await client.put(
        f"/v1/projects/{slug}/permits",
        json=[{"entity": "Renfe", "status": "requested", "kind": "place"}],
    )
    await client.put(
        f"/v1/projects/{slug}/shots",
        json=[
            {
                "code": "1.1",
                "what": "Faro al atardecer",
                "window": {**GOLD, "dates": [day]},
                "locations": ["Faro"],
                "permits": ["Renfe"],
                "reality": {"status": "safe"},
            },
            {
                "code": "1.2",
                "what": "Muelle al atardecer",
                "window": {**GOLD, "dates": [day]},
                "locations": ["Muelle"],
                "reality": {"status": "to_check"},
            },
            {
                "code": "1.3",
                "what": "Faro de día",
                "window": {"light": ["day"], "tide": "high"},
                "locations": ["Faro"],
                "reality": {"status": "safe"},
            },
            {"code": "1.4", "what": "Sin sitio", "reality": {"status": "safe"}},
            {
                "code": "1.5",
                "what": "Solo el segundo día",
                "window": {"dates": [other]},
                "locations": ["Faro"],
                "reality": {"status": "safe"},
            },
            {
                "code": "1.6",
                "what": "Sin coordenadas",
                "locations": ["Sin coordenadas"],
                "reality": {"status": "safe"},
            },
        ],
    )
    return slug, project["id"], day, other


async def test_plan_orders_the_day_and_says_what_is_proposed(client, seeded):
    slug, _, day, _ = seeded
    r = await client.get(f"/v1/projects/{slug}/day-plan", params={"date": day})
    assert r.status_code == 200
    plan = r.json()
    assert plan["status"] == "ok" and plan["rule"]["time"] == "proposed"
    by = {s["code"]: s for s in plan["shots"]}
    assert "1.5" not in by  # dated for the other day
    # daylight (1.3) before the evening golden windows, no-sun shots last
    assert [s["code"] for s in plan["shots"]][:3] == ["1.3", "1.1", "1.2"] or [
        s["code"] for s in plan["shots"]
    ][:3] == ["1.3", "1.2", "1.1"]
    assert [s["code"] for s in plan["shots"]][-2:] == ["1.4", "1.6"]
    assert by["1.1"]["state"] == "proposed" and by["1.1"]["proposed_at"]
    assert by["1.1"]["scope"] == "dated" and by["1.3"]["scope"] == "open"
    assert by["1.3"]["state"] == "daylight" and by["1.3"]["proposed_at"] is None
    assert by["1.4"]["state"] == "no_sun" and by["1.6"]["state"] == "no_sun"
    # the tide is never a figure
    assert by["1.3"]["tide"] == {"status": "check", "condition": "high"}
    assert plan["tide"] == {"status": "check"}
    # the travel order merges consecutive visits to one place
    assert [v["codes"] for v in plan["visits"] if v["location_name"] == "Faro"]
    assert plan["sun"]["sunrise"] and plan["sun"]["sunset"]
    place = next(v for v in plan["locations"].values() if v["name"] == "Faro")
    assert place["sun"]["windows"] and place["weather"]["status"] in {"offline", "no_forecast_yet"}
    assert [d["date"] for d in plan["dates"]][:2] == [day, seeded[3]]
    # the horizon of the provider the instance asks (MET Norway by default) reaches the page
    assert plan["horizon_days"] == 9


async def test_plan_conflicts_cover_window_permit_reality_tide_and_sun(client, seeded):
    slug, _, day, _ = seeded
    plan = (await client.get(f"/v1/projects/{slug}/day-plan", params={"date": day})).json()
    got = {(c["kind"], tuple(c["shots"])) for c in plan["conflicts"]}
    assert ("same_window", ("1.1", "1.2")) in got or ("same_window", ("1.2", "1.1")) in got
    assert ("permit_not_granted", ("1.1",)) in got
    assert ("reality_to_check", ("1.2",)) in got
    assert ("tide_check", ("1.3",)) in got
    assert ("no_location", ("1.4",)) in got and ("no_coordinates", ("1.6",)) in got
    assert plan["permits"][0]["entity"] == "Renfe" and plan["permits"][0]["shots"] == ["1.1"]


async def test_default_date_and_empty_day(client, seeded):
    slug, _, day, other = seeded
    plan = (await client.get(f"/v1/projects/{slug}/day-plan")).json()
    assert plan["date"] == day
    second = (await client.get(f"/v1/projects/{slug}/day-plan", params={"date": other})).json()
    assert "1.5" in {s["code"] for s in second["shots"]}
    assert "1.1" not in {s["code"] for s in second["shots"]}
    far = (await client.get(f"/v1/projects/{slug}/day-plan", params={"date": "2035-01-01"})).json()
    assert far["status"] == "ok"  # open shots are candidates on any day
    assert (await client.get("/v1/projects/nope/day-plan")).status_code == 404


async def test_discarded_and_done_shots(client, seeded):
    slug, pid, day, _ = seeded
    await client.put(
        f"/v1/projects/{slug}/shots", json=[{"code": "1.6", "shoot_status": "discarded"}]
    )
    plan = (await client.get(f"/v1/projects/{slug}/day-plan", params={"date": day})).json()
    assert "1.6" not in {s["code"] for s in plan["shots"]}
    await client.put(
        f"/v1/projects/{slug}/shots", json=[{"code": "1.6", "shoot_status": "pending"}]
    )


def progress(slug, pid, codes, fmt="lightwake-progress/2"):
    return {"format": fmt, "project": {"id": pid, "slug": slug}, "shot": codes}


async def _audit(slug: str) -> list[str]:
    engine = create_async_engine(conftest.OWNER)
    async with engine.connect() as conn:
        rows = (
            await conn.execute(
                text("SELECT action FROM audit_log WHERE target = :t ORDER BY at"), {"t": slug}
            )
        ).all()
    await engine.dispose()
    return [r[0] for r in rows]


async def _snapshots(client, slug) -> int:
    return len((await client.get(f"/v1/projects/{slug}/snapshots")).json())


async def _status(client, slug, code) -> str:
    doc = (await client.get(f"/v1/projects/{slug}")).json()
    return next(s["shoot_status"] for s in doc["shots"] if s["code"] == code)


async def test_import_rejects_wrong_missing_and_unknown_without_touching_anything(client, seeded):
    slug, pid, _, _ = seeded
    url = f"/v1/projects/{slug}/guide-progress"
    before = (await _snapshots(client, slug), await _audit(slug))
    other = (await client.post("/v1/projects", json={"title": "Otro"})).json()
    cases = [
        progress(other["slug"], other["id"], ["1.1"]),  # another project's file
        progress(slug, pid, ["9.9"]),  # a code that does not exist
        progress(slug, pid, ["1.1", "9.9"]),  # all or nothing
        progress(slug, pid, ["1.1"], fmt="lightwake-progress/1"),  # no identity in the old format
        {"format": "lightwake-progress/2", "shot": ["1.1"]},  # no project at all
        progress(slug, "00000000-0000-0000-0000-000000000000", ["1.1"]),  # right slug, wrong id
    ]
    for body in cases:
        r = await client.post(url, json=body)
        assert r.status_code == 422, body
    assert await _status(client, slug, "1.1") == "pending"
    assert (await _snapshots(client, slug), await _audit(slug)) == before


async def test_import_applies_once_snapshots_audits_and_is_idempotent(client, seeded):
    slug, pid, _, _ = seeded
    url = f"/v1/projects/{slug}/guide-progress"
    await client.put(
        f"/v1/projects/{slug}/shots", json=[{"code": "1.5", "shoot_status": "discarded"}]
    )
    snaps = await _snapshots(client, slug)
    r = await client.post(url, json=progress(slug, pid, ["1.1", "1.2", "1.5", "1.1"]))
    assert r.status_code == 200
    body = r.json()
    assert body["applied"] == ["1.1", "1.2"] and body["skipped_discarded"] == ["1.5"]
    assert body["snapshot_id"] and body["unchanged"] == []
    assert await _status(client, slug, "1.1") == "shot"
    assert await _status(client, slug, "1.5") == "discarded"  # never overridden
    assert await _snapshots(client, slug) == snaps + 1
    assert (await _audit(slug)).count("guide.progress_imported") == 1

    # the same file again: nothing changes, nothing is written
    again = (await client.post(url, json=progress(slug, pid, ["1.1", "1.2"]))).json()
    assert again["applied"] == [] and again["unchanged"] == ["1.1", "1.2"]
    assert again["snapshot_id"] is None
    assert await _snapshots(client, slug) == snaps + 1
    assert (await _audit(slug)).count("guide.progress_imported") == 1

    # another phone's file never undoes the first: unlisted shots stay as they are
    other_phone = (await client.post(url, json=progress(slug, pid, ["1.3"]))).json()
    assert other_phone["applied"] == ["1.3"]
    assert await _status(client, slug, "1.1") == "shot"

    # and the day plan now treats the done shots as done, outside the conflicts
    day = (await client.get(f"/v1/projects/{slug}/day-plan")).json()
    done = {s["code"] for s in day["shots"] if s["shoot_status"] == "shot"}
    assert {"1.1", "1.2"} <= done
    assert all("1.1" not in c["shots"] for c in day["conflicts"])


async def test_import_needs_a_writer(client, seeded, viewer):
    slug, pid, _, _ = seeded
    r = await client.post(
        f"/v1/projects/{slug}/guide-progress", json=progress(slug, pid, ["1.4"]), headers=viewer
    )
    assert r.status_code == 403
    assert (await client.get(f"/v1/projects/{slug}/day-plan", headers=viewer)).status_code == 200
