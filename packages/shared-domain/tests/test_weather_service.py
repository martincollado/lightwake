# SPDX-License-Identifier: AGPL-3.0-or-later
"""Weather service against real PostgreSQL with a fake transport: never the network."""

from datetime import UTC, date, datetime, timedelta
import json
from pathlib import Path

import pytest
from sqlalchemy import select, update

from lightwake_domain import weather
from lightwake_domain.ai.transport import HttpRequest, HttpResponse
from lightwake_domain.persistence.models import WeatherCache, Workspace
from lightwake_domain.schemas import LocationIn, ProjectIn, ShotIn
from lightwake_domain.services import projects as svc
from lightwake_domain.services import weather as svc_weather

ROOT = Path(__file__).resolve().parents[3]
NOW = datetime(2026, 11, 22, 9, 0, tzinfo=UTC)
BODY = json.loads((ROOT / "fixtures/weather/open_meteo_forecast.json").read_text())


class FakeTransport:
    def __init__(self, response: HttpResponse | None = None):
        self.calls: list[HttpRequest] = []
        self.response = response or HttpResponse.of_json(BODY)

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        self.calls.append(request)
        return self.response


def _source(fake: FakeTransport, *, enabled: bool = True) -> svc_weather.WeatherSource:
    return svc_weather.WeatherSource(
        transport=fake, network_enabled=enabled, provider=weather.OPEN_METEO
    )


async def _project(scope, owner, **kw):
    async with scope(owner) as s:
        project = await svc.create_project(
            s, owner, ProjectIn(title="Lluvia", shoot_from=date(2026, 11, 25), **kw)
        )
        await svc.upsert_locations(
            s,
            owner,
            project.slug,
            [
                LocationIn(name="Faro", lat=43.76, lon=-3.80),
                LocationIn(name="Sin coordenadas"),
            ],
        )
        await svc.upsert_shots(
            s,
            owner,
            project.slug,
            [
                ShotIn(
                    code="1.1",
                    what="Atardecer",
                    locations=["Faro"],
                    window={"light": ["golden_hour_evening"]},
                ),
                ShotIn(code="1.2", what="Detalle", locations=["Faro"]),
            ],
        )
        return project.slug


async def test_first_call_fetches_then_the_cache_answers(scope, owner):
    slug = await _project(scope, owner)
    fake = FakeTransport()
    async with scope(owner) as s:
        out = await svc_weather.project_weather(s, owner, slug, _source(fake), now=NOW)
        again = await svc_weather.project_weather(s, owner, slug, _source(fake), now=NOW)
    assert len(fake.calls) == 1  # second read is a fresh cache hit
    assert "timeformat=unixtime" in fake.calls[0].url and "latitude=43.76" in fake.calls[0].url
    faro = out["days"][0]["locations"][0]
    assert out["status"] == "ok" and out["days"][0]["date"] == "2026-11-25"
    assert faro["status"] == "ok" and faro["confidence"] == "normal" and faro["stale"] is False
    assert (
        faro["provenance"]["source"] == "open-meteo" and faro["provenance"]["model"] == "best_match"
    )
    assert faro["attribution"] == weather.OPEN_METEO.attribution
    keys = {f["title_key"] for f in faro["shots"][0]["windows"][0]["findings"]}
    assert "weather.finding.cloud_low_golden" in keys
    assert faro["shots"][0]["basis"] == "shot_window" and faro["shots"][1]["basis"] == "daylight"
    assert again["days"][0]["locations"][0]["status"] == "ok"
    assert faro["day"]["hours"] is None  # the project view stays small
    async with scope(owner) as s:
        rows = (await s.execute(select(WeatherCache))).scalars().all()
    assert (
        len(rows) == 1
        and rows[0].provider == "open-meteo"
        and (rows[0].lat_e2, rows[0].lon_e2) == (4376, -380)
    )


async def test_no_coordinates_makes_no_call(scope, owner):
    slug = await _project(scope, owner)
    fake = FakeTransport()
    async with scope(owner) as s:
        out = await svc_weather.project_weather(s, owner, slug, _source(fake), now=NOW)
    blocks = {b["location"]["name"]: b for b in out["days"][0]["locations"]}
    assert blocks["Sin coordenadas"]["status"] == "no_coordinates"
    assert len(fake.calls) == 1  # only the located place


async def test_offline_is_honest_and_calls_nothing(scope, owner):
    slug = await _project(scope, owner)
    fake = FakeTransport()
    async with scope(owner) as s:
        out = await svc_weather.project_weather(
            s, owner, slug, _source(fake, enabled=False), now=NOW
        )
    faro = out["days"][0]["locations"][0]
    assert faro["status"] == "offline" and faro["day"] is None and out["network_enabled"] is False
    assert not fake.calls
    # the default source (no wiring at all) is the same honest answer
    async with scope(owner) as s:
        default = await svc_weather.project_weather(
            s, owner, slug, svc_weather.WeatherSource(), now=NOW
        )
    assert default["days"][0]["locations"][0]["status"] == "offline"


async def test_offline_still_shows_an_existing_cache_with_its_age(scope, owner):
    slug = await _project(scope, owner)
    async with scope(owner) as s:
        await svc_weather.project_weather(s, owner, slug, _source(FakeTransport()), now=NOW)
        later = NOW + timedelta(hours=9)
        out = await svc_weather.project_weather(
            s, owner, slug, _source(FakeTransport(), enabled=False), now=later
        )
    faro = out["days"][0]["locations"][0]
    assert faro["status"] == "ok" and faro["stale"] is True and faro["reason"] == "offline"
    assert faro["provenance"]["age_h"] == 9.0


async def test_beyond_horizon_and_past_make_no_call(scope, owner):
    slug = await _project(scope, owner)
    fake = FakeTransport()
    async with scope(owner) as s:
        far = await svc_weather.project_weather(
            s, owner, slug, _source(fake), on=date(2026, 12, 8), now=NOW
        )
        past = await svc_weather.project_weather(
            s, owner, slug, _source(fake), on=date(2026, 11, 20), now=NOW
        )
        low = await svc_weather.project_weather(
            s, owner, slug, _source(fake), on=date(2026, 12, 3), now=NOW
        )
    assert far["days"][0]["locations"][0]["status"] == "no_forecast_yet"
    assert past["days"][0]["locations"][0]["status"] == "past"
    assert low["days"][0]["locations"][0]["confidence"] == "low"
    assert len(fake.calls) == 1  # only the low-confidence day reached the provider


async def test_provider_failure_is_unavailable_not_an_exception(scope, owner):
    slug = await _project(scope, owner)
    for response in (HttpResponse(status=503), HttpResponse(status=200, body=b"{not json")):
        svc_weather._FAILED_UNTIL.clear()  # each answer is asked for, not cut by the backoff
        fake = FakeTransport(response)
        async with scope(owner) as s:
            out = await svc_weather.project_weather(s, owner, slug, _source(fake), now=NOW)
        assert out["days"][0]["locations"][0]["status"] == "unavailable"
        assert len(fake.calls) == 1


async def test_failed_refresh_keeps_serving_the_stale_cache(scope, owner):
    slug = await _project(scope, owner)
    async with scope(owner) as s:
        await svc_weather.project_weather(s, owner, slug, _source(FakeTransport()), now=NOW)
        out = await svc_weather.project_weather(
            s,
            owner,
            slug,
            _source(FakeTransport(HttpResponse(status=500))),
            now=NOW + timedelta(hours=4),
        )
    faro = out["days"][0]["locations"][0]
    assert (
        faro["status"] == "ok"
        and faro["reason"] == "unavailable"
        and faro["provenance"]["age_h"] == 4.0
    )


async def test_location_endpoint_has_hours_and_picks_the_shoot_day(scope, owner):
    slug = await _project(scope, owner)
    async with scope(owner) as s:
        project = await svc_weather.get_project(s, owner, slug)
        from lightwake_domain.persistence.models import Location

        faro = (await s.execute(select(Location).where(Location.name == "Faro"))).scalar_one()
        out = await svc_weather.location_weather(
            s, owner, project.id, faro.id, _source(FakeTransport()), now=NOW
        )
    assert out["date"] == "2026-11-25" and len(out["day"]["hours"]) == 24
    assert out["day"]["sun_check"]["sunrise_gap_min"] == pytest.approx(3.0, abs=0.1)
    assert out["units"]["wind"] == "m/s"


async def test_workspace_thresholds_change_the_findings_not_the_cache(scope, owner):
    slug = await _project(scope, owner)
    async with scope(owner) as s:
        await s.execute(
            update(Workspace)
            .where(Workspace.id == owner.workspace_id)
            .values(settings={"weather_thresholds": {"cloud_low_golden_pct": 95}})
        )
    async with scope(owner) as s:
        out = await svc_weather.project_weather(s, owner, slug, _source(FakeTransport()), now=NOW)
    keys = {
        f["title_key"] for f in out["days"][0]["locations"][0]["shots"][0]["windows"][0]["findings"]
    }
    assert "weather.finding.cloud_low_golden" not in keys


async def test_refresh_fetches_only_due_stale_cells(scope, owner):
    await _project(scope, owner)
    fake = FakeTransport()
    async with scope(owner) as s:
        first = await svc_weather.refresh_forecasts(s, owner, _source(fake), now=NOW)
        second = await svc_weather.refresh_forecasts(
            s, owner, _source(fake), now=NOW + timedelta(hours=1)
        )
        third = await svc_weather.refresh_forecasts(
            s, owner, _source(fake), now=NOW + timedelta(hours=5)
        )
        off = await svc_weather.refresh_forecasts(s, owner, _source(fake, enabled=False), now=NOW)
    assert (first["status"], first["fetched"], first["projects"], first["cells"]) == ("ok", 1, 1, 1)
    assert (second["fetched"], second["fresh"]) == (0, 1)
    assert third["fetched"] == 1
    assert off["status"] == "offline" and len(fake.calls) == 2


async def test_refresh_skips_projects_without_shoot_dates_or_outside_the_horizon(scope, owner):
    async with scope(owner) as s:
        for title, frm in (("Sin fecha", None), ("Lejos", date(2027, 3, 1))):
            p = await svc.create_project(s, owner, ProjectIn(title=title, shoot_from=frm))
            await svc.upsert_locations(s, owner, p.slug, [LocationIn(name="X", lat=40.0, lon=-3.0)])
    fake = FakeTransport()
    async with scope(owner) as s:
        out = await svc_weather.refresh_forecasts(s, owner, _source(fake), now=NOW)
    assert out["projects"] == 0 and not fake.calls


async def test_guide_snapshot_reads_the_cache_only(scope, owner):
    slug = await _project(scope, owner)
    from lightwake_domain.persistence.models import Location

    async with scope(owner) as s:
        locs = (await s.execute(select(Location))).scalars().all()
        empty = await svc_weather.guide_snapshot(
            s, owner, list(locs), [date(2026, 11, 25)], now=NOW
        )
        assert empty == {}  # nothing cached, nothing invented
        await svc_weather.project_weather(s, owner, slug, _source(FakeTransport()), now=NOW)
        snap = await svc_weather.guide_snapshot(
            s,
            owner,
            list(locs),
            [date(2026, 11, 25), date(2026, 12, 8)],
            now=NOW + timedelta(hours=8),
        )
    day = snap["Faro"]["2026-11-25"]
    assert (
        day["status"] == "ok"
        and day["stale"] is True
        and day["fetched_at"].startswith("2026-11-22T09:00")
    )
    assert snap["Faro"]["2026-12-08"] == {"status": "no_forecast_yet"}
    assert "Sin coordenadas" not in snap


async def test_next_only_picks_the_first_shoot_day_not_past(scope, owner):
    async with scope(owner) as s:
        project = await svc.create_project(
            s,
            owner,
            ProjectIn(
                title="Tres dias", shoot_from=date(2026, 11, 25), shoot_to=date(2026, 11, 27)
            ),
        )
        await svc.upsert_locations(
            s, owner, project.slug, [LocationIn(name="Faro", lat=43.76, lon=-3.8)]
        )
        src = _source(FakeTransport())
        every = await svc_weather.project_weather(s, owner, project.slug, src, now=NOW)
        nxt = await svc_weather.project_weather(
            s, owner, project.slug, src, next_only=True, now=NOW
        )
        mid = await svc_weather.project_weather(
            s, owner, project.slug, src, next_only=True, now=NOW + timedelta(days=4)
        )
        over = await svc_weather.project_weather(
            s, owner, project.slug, src, next_only=True, now=NOW + timedelta(days=9)
        )
    assert [d["date"] for d in every["days"]] == ["2026-11-25", "2026-11-26", "2026-11-27"]
    assert [d["date"] for d in nxt["days"]] == ["2026-11-25"] and nxt["next_day"] == "2026-11-25"
    assert (nxt["shoot_from"], nxt["shoot_to"]) == ("2026-11-25", "2026-11-27")
    assert [d["date"] for d in mid["days"]] == ["2026-11-26"]
    assert [d["date"] for d in over["days"]] == ["2026-11-27"]  # all past: the last, status past
    assert over["days"][0]["locations"][0]["status"] == "past"


async def test_project_without_shoot_dates_says_no_dates(scope, owner):
    async with scope(owner) as s:
        project = await svc.create_project(s, owner, ProjectIn(title="Sin fechas"))
        out = await svc_weather.project_weather(
            s, owner, project.slug, _source(FakeTransport()), next_only=True, now=NOW
        )
    assert out["status"] == "no_dates" and out["days"] == [] and out["next_day"] is None


MET_BODY = json.loads((ROOT / "fixtures/weather/met_norway_complete.json").read_text())
MET_NOW = datetime(2026, 12, 4, 11, 0, tzinfo=UTC)


def _met(fake: FakeTransport) -> svc_weather.WeatherSource:
    return svc_weather.configured_source(
        fake,
        network_enabled=True,
        provider="metno",
        base_url=None,
        api_key="om-key-that-must-not-travel",
        user_agent="Studio/1 (+https://studio.example)",
    )


async def test_met_norway_is_asked_named_cached_apart_and_credited(scope, owner):
    slug = await _project(scope, owner)
    fake = FakeTransport(HttpResponse.of_json(MET_BODY))
    async with scope(owner) as s:
        out = await svc_weather.project_weather(
            s, owner, slug, _met(fake), on=date(2026, 12, 7), now=MET_NOW
        )
    (call,) = fake.calls
    assert call.url.startswith("https://api.met.no/weatherapi/locationforecast/2.0/complete?")
    assert call.headers["User-Agent"] == "Studio/1 (+https://studio.example)"
    assert "om-key" not in call.url and "om-key" not in json.dumps(call.headers)
    faro = out["days"][0]["locations"][0]
    assert faro["status"] == "ok"
    assert faro["confidence"] == "low"  # that day comes in 6-hour steps
    assert faro["day"]["summary"]["coarse"] is True
    assert faro["source_name"] == "MET Norway"
    assert faro["attribution"] == weather.MET_NORWAY.attribution
    assert faro["provenance"]["attribution_url"] == weather.MET_NORWAY.attribution_url
    assert out["attribution"] == weather.MET_NORWAY.attribution
    assert out["horizon_days"] == weather.MET_NORWAY.horizon_days
    async with scope(owner) as s:
        rows = (await s.execute(select(WeatherCache))).scalars().all()
    assert [r.provider for r in rows] == ["met-norway"]


async def test_each_provider_reads_only_its_own_cache_and_cache_only_reads_the_freshest(
    scope, owner
):
    slug = await _project(scope, owner)
    om = FakeTransport()
    async with scope(owner) as s:
        await svc_weather.project_weather(s, owner, slug, _source(om), now=NOW)
    met = FakeTransport(HttpResponse.of_json(MET_BODY))
    async with scope(owner) as s:  # an Open-Meteo row is no answer for MET Norway
        await svc_weather.project_weather(
            s, owner, slug, _met(met), on=date(2026, 12, 7), now=MET_NOW
        )
    assert len(met.calls) == 1
    async with scope(owner) as s:  # no provider: cache only, the freshest forecast and its credit
        out = await svc_weather.project_weather(
            s, owner, slug, svc_weather.WeatherSource(), on=date(2026, 12, 7), now=MET_NOW
        )
    faro = out["days"][0]["locations"][0]
    assert faro["status"] == "ok" and faro["provenance"]["source"] == "met-norway"
    assert faro["attribution"] == weather.MET_NORWAY.attribution
    assert out["network_enabled"] is False and out["attribution"] is None


def test_configured_source_sends_the_key_only_to_open_meteo():
    met = svc_weather.configured_source(
        FakeTransport(),
        network_enabled=True,
        provider=None,
        base_url=None,
        api_key=None,
        user_agent="  ",
    )
    assert met.provider is weather.MET_NORWAY and met.user_agent == weather.DEFAULT_USER_AGENT
    named = svc_weather.configured_source(
        FakeTransport(),
        network_enabled=True,
        provider="metno",
        base_url=None,
        api_key="k",
        user_agent=None,
    )
    assert named.provider is weather.MET_NORWAY and named.api_key is None
    kept = svc_weather.configured_source(
        FakeTransport(),
        network_enabled=True,
        provider=None,
        base_url="https://customer-api.open-meteo.com/v1/forecast",
        api_key="k",
        user_agent=None,
    )
    assert kept.provider is weather.OPEN_METEO and kept.api_key == "k"


async def test_met_norway_is_never_asked_again_before_its_floor(scope, owner):
    """Its terms forbid repeating a request before `Expires`: no workspace TTL and no forced
    refresh go under `min_refetch_h`."""
    fake = FakeTransport(HttpResponse.of_json(MET_BODY))
    eager = weather.Thresholds(cache_ttl_h=0.0)
    async with scope(owner) as s:
        for minutes in (0, 20, 59):
            await svc_weather.lookup(
                s, _met(fake), 43.46, -3.80, eager, MET_NOW + timedelta(minutes=minutes), force=True
            )
        assert len(fake.calls) == 1
        await svc_weather.lookup(
            s, _met(fake), 43.46, -3.80, eager, MET_NOW + timedelta(minutes=61), force=True
        )
    assert len(fake.calls) == 2


async def test_a_failed_call_is_not_repeated_for_that_cell_for_a_while(scope, owner):
    """A provider that is down or throttling is not asked again for the same cell by the next
    requests (each with its own memo), not even forced; after the backoff it is."""
    down = FakeTransport(HttpResponse(status=429))
    async with scope(owner) as s:
        first = await svc_weather.lookup(s, _source(down), 43.76, -3.80, weather.Thresholds(), NOW)
        assert first.reason == "unavailable" and len(down.calls) == 1
        for minutes in (1, 9):
            again = await svc_weather.lookup(
                s,
                _source(down),
                43.76,
                -3.80,
                weather.Thresholds(),
                NOW + timedelta(minutes=minutes),
                force=True,
            )
            assert again.reason == "unavailable"
        assert len(down.calls) == 1
        up = FakeTransport()
        later = await svc_weather.lookup(
            s, _source(up), 43.76, -3.80, weather.Thresholds(), NOW + timedelta(minutes=11)
        )
    assert later.reason is None and len(up.calls) == 1


async def test_the_day_plan_credits_the_data_it_shows_and_says_its_horizon(scope, owner):
    """A cache-only source (MCP) asks no provider, yet a cached MET Norway forecast is shown: the
    plan credits MET Norway. The horizon is the one of the provider the instance asks."""
    from lightwake_domain.services.day_plan import day_plan

    slug = await _project(scope, owner)
    fake = FakeTransport(HttpResponse.of_json(MET_BODY))
    async with scope(owner) as s:
        await svc_weather.lookup(s, _met(fake), 43.76, -3.80, weather.Thresholds(), MET_NOW)
        cached = await day_plan(
            s, owner, slug, svc_weather.WeatherSource(), on=date(2026, 12, 5), now=MET_NOW
        )
        asked = await day_plan(s, owner, slug, _met(fake), on=date(2026, 12, 5), now=MET_NOW)
    assert len(fake.calls) == 1  # the second plan read the cache
    assert cached["weather_source_name"] == weather.MET_NORWAY.name
    assert cached["attribution_url"] == weather.MET_NORWAY.attribution_url
    assert cached["horizon_days"] == weather.MAX_HORIZON_DAYS
    assert asked["horizon_days"] == weather.MET_NORWAY.horizon_days == 9
