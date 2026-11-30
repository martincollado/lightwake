# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tide service against real PostgreSQL with a fake transport: never the network."""

from datetime import UTC, date, datetime
import json
from pathlib import Path
from urllib.parse import parse_qs, urlparse

import pytest
from sqlalchemy import select, update

from lightwake_domain import tides
from lightwake_domain.ai.transport import HttpRequest, HttpResponse, ProviderError
from lightwake_domain.persistence.models import TideCache, Workspace
from lightwake_domain.schemas import LocationIn, ProjectIn, ShotIn
from lightwake_domain.services import projects as svc
from lightwake_domain.services import tides as svc_tides
from lightwake_domain.services.common import get_project
from lightwake_domain.services.day_plan import day_plan
from lightwake_domain.services.weather import WeatherSource

FIX = Path(__file__).resolve().parents[3] / "fixtures/tides"
NOW = datetime(2026, 10, 20, 9, 0, tzinfo=UTC)


class FakeTransport:
    """Answers like the IHM service: the recorded days, «No existen datos» for the rest."""

    def __init__(self, *, fail: bool = False):
        self.calls: list[HttpRequest] = []
        self.fail = fail

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        self.calls.append(request)
        if self.fail:
            raise ProviderError("provider unreachable")
        q = parse_qs(urlparse(request.url).query)
        if q["request"] == ["getlist"]:
            return HttpResponse(200, (FIX / "ihm_getlist.json").read_bytes())
        path = FIX / f"ihm_port3_{q['date'][0]}.json"
        if q["id"] == ["3"] and path.exists():
            return HttpResponse(200, path.read_bytes())
        return HttpResponse(200, b"No existen datos para esa fecha\n#####")


def _source(fake: FakeTransport, *, enabled: bool = True) -> svc_tides.TideSource:
    return svc_tides.TideSource(transport=fake, network_enabled=enabled, user_agent="lw-test")


async def _project(scope, owner, **loc):
    async with scope(owner) as s:
        project = await svc.create_project(
            s, owner, ProjectIn(title="Marea", shoot_from=date(2026, 10, 25))
        )
        await svc.upsert_locations(
            s,
            owner,
            project.slug,
            [
                LocationIn(name="Faro", lat=43.76, lon=-3.80, **loc),
                LocationIn(name="Sin nada"),
            ],
        )
        await svc.upsert_shots(
            s,
            owner,
            project.slug,
            [
                ShotIn(
                    code="1.1",
                    what="Pleamar",
                    locations=["Faro"],
                    window={"light": ["golden_hour_evening"], "tide": "high"},
                )
            ],
        )
        return project.slug


async def test_clock_change_day_fetches_two_utc_days_then_the_cache_answers(scope, owner):
    slug = await _project(scope, owner)
    fake = FakeTransport()
    async with scope(owner) as s:
        out = await svc_tides.tides(
            s,
            owner,
            slug,
            "Faro",
            date(2026, 10, 25),
            date(2026, 10, 25),
            source=_source(fake),
            now=NOW,
        )
        again = await svc_tides.tides(
            s,
            owner,
            slug,
            "Faro",
            date(2026, 10, 25),
            date(2026, 10, 25),
            source=_source(fake),
            now=NOW,
        )
    # one port list + the 24th and the 25th (the local day spans both): never a third day
    assert [parse_qs(urlparse(c.url).query)["request"][0] for c in fake.calls] == [
        "getlist",
        "gettide",
        "gettide",
    ]
    assert fake.calls[0].headers["User-Agent"] == "lw-test"
    assert out == {**out, "status": "ok", "check_it": False, "is_prediction": True}
    day = out["days"][0]
    assert day["status"] == "ok" and len(day["extremes"]) == 4
    assert [e["time"] for e in day["extremes"]] == ["03:25", "09:30", "15:42", "21:48"]
    assert all(e["at"].endswith("+01:00") for e in day["extremes"])  # after the change
    assert out["station"] == {
        "id": "3",
        "name": "Puerto Norte",
        "match": "nearest",
        "distance_km": out["station"]["distance_km"],
    }
    assert out["source"]["kind"] == "prediction" and out["source"]["official"] is True
    assert "IHM" in out["message"] and "no una medición" in out["message"]
    assert again["days"] == out["days"]
    async with scope(owner) as s:
        rows = (await s.execute(select(TideCache))).scalars().all()
    assert {(r.station, r.day.isoformat()) for r in rows} == {
        ("*", "2000-01-01"),
        ("3", "2026-10-24"),
        ("3", "2026-10-25"),
    }


async def test_network_off_is_check_it_with_no_figure(scope, owner):
    slug = await _project(scope, owner)
    fake = FakeTransport()
    async with scope(owner) as s:
        out = await svc_tides.tides(
            s, owner, slug, "Faro", date(2026, 10, 25), date(2026, 10, 25),
            source=_source(fake, enabled=False), now=NOW,
        )  # fmt: skip
        default = await svc_tides.tides(
            s, owner, slug, "Faro", date(2026, 10, 25), date(2026, 10, 25)
        )
    assert fake.calls == []
    for answer in (out, default):
        assert answer["status"] == "unconfigured" and answer["check_it"] is True
        assert "extremes" not in answer and "days" not in answer and "Faro" in answer["message"]


async def test_provider_error_is_unavailable_not_an_exception(scope, owner):
    slug = await _project(scope, owner)
    fake = FakeTransport(fail=True)
    async with scope(owner) as s:
        out = await svc_tides.tides(
            s, owner, slug, "Faro", date(2026, 10, 25), date(2026, 10, 25),
            source=_source(fake), now=NOW, locale="en",
        )  # fmt: skip
    assert out["status"] == "unavailable" and out["check_it"] is True
    assert "not answering" in out["message"] and len(fake.calls) == 1  # no retry storm


async def test_a_day_outside_the_tables_is_no_data_and_a_hole_is_not_filled(scope, owner):
    slug = await _project(scope, owner)
    fake = FakeTransport()
    async with scope(owner) as s:
        out = await svc_tides.tides(
            s, owner, slug, "Faro", date(2026, 10, 25), date(2026, 10, 27),
            source=_source(fake), now=NOW,
        )  # fmt: skip
    by_date = {d["date"]: d for d in out["days"]}
    assert out["status"] == "ok"
    assert by_date["2026-10-25"]["status"] == "ok"
    assert by_date["2026-10-26"]["status"] == "ok"  # CET: UTC days 25 and 26, both recorded
    assert by_date["2026-10-27"]["status"] == "no_data"  # needs the 27th UTC: no table
    assert by_date["2026-10-27"]["extremes"] == []


async def test_assigned_station_and_unknown_station(scope, owner):
    slug = await _project(scope, owner, tide_station="Puerto Sur")
    async with scope(owner) as s:
        out = await svc_tides.tides(
            s, owner, slug, "Faro", date(2026, 10, 25), date(2026, 10, 25),
            source=_source(FakeTransport()), now=NOW,
        )  # fmt: skip
    # Puerto Sur exists in the port list but the fake has no table for it: no figure, no guess
    assert out["status"] == "no_data" and out["check_it"] is True
    slug2 = await _project(scope, owner, tide_station="Atlantis")
    async with scope(owner) as s:
        out = await svc_tides.tides(
            s, owner, slug2, "Faro", date(2026, 10, 25), date(2026, 10, 25),
            source=_source(FakeTransport()), now=NOW,
        )  # fmt: skip
    assert out["status"] == "unknown_station" and "Atlantis" not in out.get("source", "")


async def test_no_port_nearby_and_no_coordinates(scope, owner):
    slug = await _project(scope, owner)
    async with scope(owner) as s:
        out = await svc_tides.tides(
            s, owner, slug, "Sin nada", date(2026, 10, 25), date(2026, 10, 25),
            source=_source(FakeTransport()), now=NOW,
        )  # fmt: skip
    assert out["status"] == "no_coordinates" and out["check_it"] is True


async def test_workspace_provider_switch(scope, owner):
    slug = await _project(scope, owner)
    async with scope(owner) as s:
        await s.execute(
            update(Workspace)
            .where(Workspace.id == owner.workspace_id)
            .values(settings={"tide_source": {"provider": "noaa"}})
        )
    fake = FakeTransport()
    async with scope(owner) as s:
        out = await svc_tides.tides(
            s, owner, slug, "Faro", date(2026, 10, 25), date(2026, 10, 25),
            source=_source(fake), now=NOW,
        )  # fmt: skip
    assert out["status"] == "unconfigured" and fake.calls == []
    async with scope(owner) as s:
        await s.execute(
            update(Workspace)
            .where(Workspace.id == owner.workspace_id)
            .values(settings={"tide_source": {"provider": "ihm"}})
        )
        out = await svc_tides.tides(
            s, owner, slug, "Faro", date(2026, 10, 25), date(2026, 10, 25),
            source=_source(fake), now=NOW,
        )  # fmt: skip
    assert out["status"] == "ok"


async def test_day_plan_shows_the_state_at_the_shot_time(scope, owner):
    slug = await _project(scope, owner)
    fake = FakeTransport()
    async with scope(owner) as s:
        plan = await day_plan(
            s,
            owner,
            slug,
            WeatherSource(),
            on=date(2026, 10, 25),
            now=NOW,
            tide_source=_source(fake),
        )
    shot = plan["shots"][0]
    assert shot["tide"]["condition"] == "high"  # what the shot asks for is untouched
    tf = shot["tide_forecast"]
    assert shot["proposed_at"] == "2026-10-25T17:37:00+01:00"
    assert tf["status"] == "ok" and tf["approximate"] is True and tf["state"] == "falling"
    assert tf["previous"]["time"] == "15:42" and tf["next"]["time"] == "21:48"
    assert 0.65 < tf["height_m"] < 4.41 and tf["source"]["kind"] == "prediction"
    assert plan["tides"] and plan["tides_attribution"] == tides.ATTRIBUTION


async def test_day_plan_without_a_source_keeps_check_it(scope, owner):
    slug = await _project(scope, owner)
    async with scope(owner) as s:
        plan = await day_plan(s, owner, slug, WeatherSource(), on=date(2026, 10, 25), now=NOW)
    tf = plan["shots"][0]["tide_forecast"]
    assert tf["status"] == "unconfigured" and "height_m" not in tf
    assert plan["shots"][0]["tide"]["status"] == "check"


async def test_guide_snapshot_reads_only_the_cache(scope, owner):
    slug = await _project(scope, owner)
    fake = FakeTransport()
    async with scope(owner) as s:
        project = await get_project(s, owner, slug)
        cold = await svc_tides.guide_snapshot_for_project(s, owner, project, [date(2026, 10, 25)])
        assert cold == {} and fake.calls == []  # nothing cached, nothing fetched
        await svc_tides.tides(
            s,
            owner,
            slug,
            "Faro",
            date(2026, 10, 25),
            date(2026, 10, 25),
            source=_source(fake),
            now=NOW,
        )
        warm = await svc_tides.guide_snapshot_for_project(s, owner, project, [date(2026, 10, 25)])
    entry = warm["Faro"]["2026-10-25"]
    assert [e["time"] for e in entry["extremes"]] == ["03:25", "09:30", "15:42", "21:48"]
    assert entry["station"]["name"] == "Puerto Norte" and "prediction" in entry["source"]


async def test_refresh_warms_the_cache_and_is_offline_without_network(scope, owner):
    slug = await _project(scope, owner)
    off = FakeTransport()
    async with scope(owner) as s:
        res = await svc_tides.refresh_tides(s, owner, _source(off, enabled=False), now=NOW)
    assert res["status"] == "offline" and off.calls == []
    fake = FakeTransport()
    async with scope(owner) as s:
        res = await svc_tides.refresh_tides(s, owner, _source(fake), project_ref=slug, now=NOW)
    assert res["status"] == "ok" and res["locations"] == 1 and res["days"] == 2
    async with scope(owner) as s:
        out = await svc_tides.tides(
            s, owner, slug, "Faro", date(2026, 10, 25), date(2026, 10, 25), now=NOW
        )  # cache only, no source
    assert out["status"] == "ok"


@pytest.mark.parametrize("bad", [b"<html>500</html>", b'{"mareas": 3}'])
async def test_garbage_from_the_provider_is_unavailable(scope, owner, bad):
    slug = await _project(scope, owner)

    async def transport(request: HttpRequest) -> HttpResponse:
        q = parse_qs(urlparse(request.url).query)
        if q["request"] == ["getlist"]:
            return HttpResponse(200, (FIX / "ihm_getlist.json").read_bytes())
        return HttpResponse(200, bad)

    async with scope(owner) as s:
        out = await svc_tides.tides(
            s, owner, slug, "Faro", date(2026, 10, 25), date(2026, 10, 25),
            source=svc_tides.TideSource(transport=transport, network_enabled=True), now=NOW,
        )  # fmt: skip
    assert out["status"] == "unavailable" and "days" not in out


def test_fixtures_are_what_the_service_answered():
    body = json.loads((FIX / "ihm_port3_20261025.json").read_text())
    assert body["mareas"]["puerto"] == "Puerto Norte" and body["mareas"]["fecha"] == "2026-10-25"
