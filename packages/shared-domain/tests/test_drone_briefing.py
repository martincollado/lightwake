# SPDX-License-Identifier: AGPL-3.0-or-later
"""Aerset's drone briefing (ADR-047): the request, the reading of the answer and the states.

Pure: no database, no network. The fixture is a real answer of Aerset's briefing for Santander
(its contract, `docs/api/briefing-de-dron.md` in Aerset's repository); variants are made by
mutating it, never by hand.
"""

import copy
from datetime import date
import json
from pathlib import Path
from urllib.parse import parse_qs, urlsplit

import pytest

from lightwake_domain import drone_briefing as db_
from lightwake_domain.ai.transport import HttpResponse

ROOT = Path(__file__).resolve().parents[3]
RAW = json.loads((ROOT / "fixtures/aerset/briefing_santander.json").read_text())
KEY = "aek_" + "k" * 43


def test_the_request_carries_only_coordinates_and_a_date():
    req = db_.build_request("https://aerset.example/", KEY, 43.469312, -3.765887, date(2026, 12, 3))
    parts = urlsplit(req.url)
    assert req.method == "GET" and req.json_body is None
    assert (parts.scheme, parts.netloc, parts.path) == ("https", "aerset.example", db_.PATH)
    query = parse_qs(parts.query)
    # exactly these three: no height, no environment, no project, place name or person
    assert query == {"lat": ["43.4693"], "lon": ["-3.7659"], "date": ["2026-12-03"]}
    assert set(req.headers) == {"Authorization", "Accept"}
    assert req.headers["Authorization"] == f"Bearer {KEY}"
    assert KEY not in req.url  # the key never travels in a URL
    assert req.redacted()["headers"]["Authorization"] == "***"


@pytest.mark.parametrize(
    ("status", "reason"),
    [
        (401, db_.KEY_REJECTED),
        (403, db_.KEY_REJECTED),
        (402, db_.QUOTA_EXHAUSTED),
        (429, db_.RATE_LIMITED),
        (422, db_.OUT_OF_RANGE),
        (500, db_.UNAVAILABLE),
        (503, db_.UNAVAILABLE),
        (404, db_.UNAVAILABLE),
    ],
)
def test_refusals_map_to_stable_states(status, reason):
    assert db_.refusal_reason(HttpResponse(status=status)) == reason


def test_dates_aerset_refuses_are_known_before_asking():
    today = date(2026, 12, 2)
    assert db_.date_reason(date(2026, 12, 1), today) is None  # yesterday is accepted
    assert db_.date_reason(date(2026, 11, 30), today) == db_.PAST_DATE
    assert db_.date_reason(date(2027, 12, 2), today) is None
    assert db_.date_reason(date(2027, 12, 3), today) == db_.OUT_OF_RANGE


def test_the_view_keeps_what_the_sheet_shows_with_its_sources():
    v = db_.view(RAW)
    assert v["date"] == "2026-12-05" and v["height_m"] == 120
    assert v["environment"] == "URBAN" and v["environment_assumed"] is True
    assert all(s["available"] for s in v["sections"].values())
    codes = [r["code"] for r in v["requirements"]]
    assert len(codes) == 7
    # those with a deadline first, soonest first; a passed deadline is marked late
    deadlines = [r["deadline"] for r in v["requirements"]]
    dated = [d for d in deadlines if d]
    assert deadlines[: len(dated)] == sorted(dated) and all(
        d is None for d in deadlines[len(dated) :]
    )
    ctr = next(r for r in v["requirements"] if r["code"] == "CTR_COORDINATION")
    assert ctr["deadline"] == "2026-11-05" and ctr["late"] is True and ctr["lead_time_days"] == 30
    standing = next(r for r in v["requirements"] if r["code"] == "AESA_OPERATOR")
    assert standing["deadline"] is None and standing["late"] is False
    assert "CTR SANTANDER" in v["zones"] and len(v["zones"]) == 4
    assert v["airspace"]["notams"] == 7
    assert v["airspace"]["frequencies"][0] == {
        "service": "TWR",
        "value": "118.105",
        "name": "CTR SANTANDER",
    }
    assert v["weather"]["worst"] == "CAUTION" and "Visibilidad" in v["weather"]["concerns"][0]
    assert v["sources"] and v["disclaimer"] and v["checked_at"].startswith("2026-12-02")
    assert v["viewer_url"] == "https://drones.enaire.es/"
    assert v["quota"] == {"used": 1, "limit": 50}
    # the real answer of Aerset stg (2026-12-02) carries the nearest airfield
    assert v["aerodrome"]["name"].startswith("Seve Ballesteros")


def test_a_section_that_failed_is_none_and_marked_unavailable():
    raw = copy.deepcopy(RAW)
    raw["airspace"] = None
    raw["sections"]["airspace"] = {"available": False, "reason": "unavailable"}
    v = db_.view(raw)
    assert v["airspace"] is None
    assert v["sections"]["airspace"] == {"available": False, "reason": "unavailable"}
    assert v["zones"]  # the requirements block still names the zones it judged against
    assert db_.any_available(v)


def test_beyond_the_horizon_is_an_answer_not_a_fault():
    raw = copy.deepcopy(RAW)
    raw["weather"]["days"], raw["weather"]["hours"] = [], []
    raw["weather"]["window"] = None
    raw["sections"]["weather"] = {"available": False, "reason": "beyond_forecast_horizon"}
    v = db_.view(raw)
    assert v["sections"]["weather"] == {"available": False, "reason": "beyond_forecast_horizon"}
    assert v["weather"] == {"worst": None, "concerns": []}


def test_zones_unavailable_arrives_with_requirements_available():
    raw = copy.deepcopy(RAW)
    raw["sections"]["requirements"] = {"available": True, "reason": "zones_unavailable"}
    assert db_.view(raw)["sections"]["requirements"] == {
        "available": True,
        "reason": "zones_unavailable",
    }


def test_nothing_available_is_not_an_answer():
    raw = copy.deepcopy(RAW)
    for name in db_.SECTIONS:
        raw[name] = None
        raw["sections"][name] = {"available": False, "reason": "unavailable"}
    assert not db_.any_available(db_.view(raw))


def test_unknown_or_malformed_fields_are_ignored():
    v = db_.view({"sections": "nope", "requirements": [1, 2], "sources": [None, 3, "ENAIRE"]})
    assert v["requirements"] is None and v["sources"] == ["ENAIRE"]
    assert not db_.any_available(v)
