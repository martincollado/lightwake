# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Normativa de dron (Aerset)» against real PostgreSQL + RLS with a fake transport: never the
network. Who may spend the studio's allowance, what is stored, and that nothing else leaves."""

from datetime import UTC, date, datetime, timedelta
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest
from sqlalchemy import func, select

from lightwake_domain import drone_briefing as db_
from lightwake_domain.ai.transport import HttpRequest, HttpResponse, ProviderError
from lightwake_domain.byok import BYOK_TERMS_VERSION
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError
from lightwake_domain.persistence.models import DroneBriefing
from lightwake_domain.schemas import LocationIn, ProjectIn
from lightwake_domain.services import drone_briefing as svc
from lightwake_domain.services import integrations, locations
from lightwake_domain.services import projects as projects_svc

ROOT = Path(__file__).resolve().parents[3]
RAW = json.loads((ROOT / "fixtures/aerset/briefing_santander.json").read_text())
SECRET = "instance-secret-for-tests"
KEY = "aek_" + "s" * 43
NOW = datetime(2026, 12, 2, 18, 0, tzinfo=UTC)
SHOOT = date(2026, 12, 3)


class FakeTransport:
    def __init__(self, response: HttpResponse | Exception | None = None):
        self.calls: list[HttpRequest] = []
        self.response = response or HttpResponse.of_json(RAW)

    async def __call__(self, request: HttpRequest) -> HttpResponse:
        self.calls.append(request)
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


def _source(fake: FakeTransport, *, network: bool = True) -> svc.DroneSource:
    return svc.DroneSource(
        transport=fake,
        network_enabled=network,
        base_url="https://aerset.example",
        secrets_key=SECRET,
    )


async def _setup(scope, owner, *, switch_on: bool = True, shoot: date | None = SHOOT):
    async with scope(owner) as s:
        project = await projects_svc.create_project(
            s, owner, ProjectIn(title="Esperanza", shoot_from=shoot)
        )
        await projects_svc.upsert_locations(
            s,
            owner,
            project.slug,
            [
                LocationIn(name="Plaza de la Esperanza", lat=43.469312, lon=-3.765887),
                LocationIn(name="Sin coordenadas"),
            ],
        )
        await integrations.set_credential(
            s, owner, "aerset", KEY, secrets_key=SECRET, accepted_terms_version=BYOK_TERMS_VERSION
        )
        if switch_on:
            await integrations.set_enabled(s, owner, "aerset", True)
        rows = {r["name"]: r["id"] for r in await locations.list_locations(s, owner, project.slug)}
    return project.slug, rows


async def _brief(scope, actor, slug, loc_id, fake, **kw):
    async with scope(actor) as s:
        return await svc.location_briefing(
            s, actor, slug, loc_id, kw.pop("source", None) or _source(fake), now=NOW, **kw
        )


async def test_an_editor_asks_once_then_the_stored_answer_serves(scope, owner):
    slug, locs = await _setup(scope, owner)
    fake = FakeTransport()
    out = await _brief(scope, owner, slug, locs["Plaza de la Esperanza"], fake)
    again = await _brief(scope, owner, slug, locs["Plaza de la Esperanza"], fake)
    assert len(fake.calls) == 1
    assert out["status"] == "ok" and out["date"] == "2026-12-03" and not out["stale"]
    assert out["briefing"]["requirements"] and out["briefing"]["disclaimer"]
    assert out["can_refresh"] is True and out["date_is_today_default"] is False
    assert again["briefing"] == out["briefing"] and again["fetched_at"] == out["fetched_at"]


async def test_only_coordinates_and_the_date_leave_the_instance(scope, owner):
    slug, locs = await _setup(scope, owner)
    fake = FakeTransport()
    await _brief(scope, owner, slug, locs["Plaza de la Esperanza"], fake)
    (req,) = fake.calls
    parts = urlsplit(req.url)
    assert (parts.netloc, parts.path) == ("aerset.example", "/v1/drones/briefing")
    assert parse_qs(parts.query) == {"lat": ["43.4693"], "lon": ["-3.7659"], "date": ["2026-12-03"]}
    assert req.json_body is None and set(req.headers) == {"Authorization", "Accept"}
    sent = req.url + json.dumps(req.headers)
    for private in ("Esperanza", slug, str(owner.workspace_id), owner.user_id):
        assert private not in sent


async def test_refresh_asks_again_even_when_fresh(scope, owner):
    slug, locs = await _setup(scope, owner)
    fake = FakeTransport()
    await _brief(scope, owner, slug, locs["Plaza de la Esperanza"], fake)
    await _brief(scope, owner, slug, locs["Plaza de la Esperanza"], fake, refresh=True)
    assert len(fake.calls) == 2


async def test_after_six_hours_an_editor_asks_again(scope, owner):
    slug, locs = await _setup(scope, owner)
    fake = FakeTransport()
    await _brief(scope, owner, slug, locs["Plaza de la Esperanza"], fake)
    async with scope(owner) as s:
        await svc.location_briefing(
            s,
            owner,
            slug,
            locs["Plaza de la Esperanza"],
            _source(fake),
            now=NOW + timedelta(hours=db_.FRESH_HOURS, minutes=1),
        )
    assert len(fake.calls) == 2


@pytest.mark.parametrize("switch_on,network", [(False, True), (True, False)])
async def test_nothing_leaves_unless_the_switch_and_the_instance_allow_it(
    scope, owner, switch_on, network
):
    slug, locs = await _setup(scope, owner, switch_on=switch_on)
    fake = FakeTransport()
    out = await _brief(
        scope,
        owner,
        slug,
        locs["Plaza de la Esperanza"],
        fake,
        source=_source(fake, network=network),
    )
    assert out["status"] == db_.NOT_ENABLED and out["briefing"] is None and fake.calls == []


async def test_no_coordinates_and_dates_aerset_refuses_never_call(scope, owner):
    slug, locs = await _setup(scope, owner)
    fake = FakeTransport()
    out = await _brief(scope, owner, slug, locs["Sin coordenadas"], fake)
    assert out["status"] == db_.NO_COORDINATES
    past = await _brief(
        scope, owner, slug, locs["Plaza de la Esperanza"], fake, on=date(2026, 11, 1)
    )
    assert past["status"] == db_.PAST_DATE
    far = await _brief(scope, owner, slug, locs["Plaza de la Esperanza"], fake, on=date(2028, 1, 1))
    assert far["status"] == db_.OUT_OF_RANGE
    assert fake.calls == []


async def test_without_a_shoot_date_it_is_today_and_says_so(scope, owner):
    slug, locs = await _setup(scope, owner, shoot=None)
    out = await _brief(scope, owner, slug, locs["Plaza de la Esperanza"], FakeTransport())
    assert out["date"] == "2026-12-02" and out["date_is_today_default"] is True


async def test_a_viewer_never_spends_the_allowance(scope, owner, member_of):
    slug, locs = await _setup(scope, owner)
    viewer = await member_of(owner, Role.VIEWER, "v")
    fake = FakeTransport()
    out = await _brief(scope, viewer, slug, locs["Plaza de la Esperanza"], fake)
    assert out["status"] == db_.NOT_CONSULTED and out["can_refresh"] is False
    assert fake.calls == []
    await _brief(scope, owner, slug, locs["Plaza de la Esperanza"], fake)  # an editor asks
    seen = await _brief(scope, viewer, slug, locs["Plaza de la Esperanza"], fake)
    assert seen["status"] == "ok" and seen["briefing"]["requirements"]
    assert len(fake.calls) == 1


async def test_a_workspace_editor_who_only_views_the_project_never_spends(scope, owner, member_of):
    """ADR-038 §1: the effective role is the lower of the workspace and the project role."""
    slug, locs = await _setup(scope, owner)
    editor = await member_of(owner, Role.EDITOR, "pv", project_role=Role.VIEWER)
    fake = FakeTransport()
    out = await _brief(scope, editor, slug, locs["Plaza de la Esperanza"], fake)
    assert out["status"] == db_.NOT_CONSULTED and out["can_refresh"] is False
    with pytest.raises(ForbiddenError):
        await _brief(scope, editor, slug, locs["Plaza de la Esperanza"], fake, refresh=True)
    assert fake.calls == []


@pytest.mark.parametrize(
    ("response", "reason"),
    [
        (HttpResponse(status=401), db_.KEY_REJECTED),
        (HttpResponse(status=402), db_.QUOTA_EXHAUSTED),
        (HttpResponse(status=429), db_.RATE_LIMITED),
        (HttpResponse(status=503), db_.UNAVAILABLE),
        (HttpResponse(status=200, body=b"not json"), db_.UNAVAILABLE),
        (ProviderError("down"), db_.UNAVAILABLE),
    ],
)
async def test_a_refusal_or_a_failure_is_a_state_and_is_never_stored(
    scope, owner, response, reason
):
    slug, locs = await _setup(scope, owner)
    fake = FakeTransport(response)
    out = await _brief(scope, owner, slug, locs["Plaza de la Esperanza"], fake)
    assert out["status"] == reason and out["briefing"] is None
    async with scope(owner) as s:
        assert (await s.execute(select(func.count()).select_from(DroneBriefing))).scalar_one() == 0


async def test_an_answer_with_nothing_available_is_not_stored(scope, owner):
    raw = json.loads(json.dumps(RAW))
    for name in db_.SECTIONS:
        raw[name] = None
        raw["sections"][name] = {"available": False, "reason": "unavailable"}
    slug, locs = await _setup(scope, owner)
    out = await _brief(
        scope, owner, slug, locs["Plaza de la Esperanza"], FakeTransport(HttpResponse.of_json(raw))
    )
    assert out["status"] == db_.UNAVAILABLE


async def test_a_stored_answer_is_the_workspaces_own(scope, owner, stranger):
    slug, locs = await _setup(scope, owner)
    await _brief(scope, owner, slug, locs["Plaza de la Esperanza"], FakeTransport())
    async with scope(stranger) as s:
        assert (await s.execute(select(func.count()).select_from(DroneBriefing))).scalar_one() == 0
    async with scope(owner) as s:
        (row,) = (await s.execute(select(DroneBriefing))).scalars()
    assert (row.lat_e4, row.lon_e4, row.on_date) == (434693, -37659, SHOOT)
    assert "Esperanza" not in json.dumps(row.payload)
