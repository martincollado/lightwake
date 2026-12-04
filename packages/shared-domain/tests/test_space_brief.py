# SPDX-License-Identifier: AGPL-3.0-or-later
"""The brief a space key receives is read like the link flow reads it (aersetBrief.ts): an
allow-list, each field typed and clipped, nothing else gets through."""

from datetime import date

from lightwake_domain import space_brief

FULL = {
    "source": "aerset",
    "title": "  Faro   al amanecer ",
    "external_ref": "shoot_1:a",
    "locale": "en",
    "place": {"name": "Cabo Mayor", "lat": 43.49, "lon": -3.79},
    "date": "2026-12-20",
    "is_night": True,
    "window": {"start": "08:00", "end": "10:30"},
    "max_height_m": 120,
    "drones": [{"brand": "DJI", "model": "Mavic 4 Pro"}, None, {"brand": "", "model": ""}],
    "restrictions": [
        {"title": "ZGUAS", "authority": "AESA", "status": "check", "deadline": "2026-12-19"}
    ],
    "checked_at": "2026-12-04T09:00:00Z",
    "disclaimer": "Check the official source.",
    "secret": "x",
}


def test_a_full_brief_is_read_and_cut():
    b = space_brief.parse(FULL)
    assert b is not None
    assert b.title == "Faro al amanecer" and b.locale == "en" and b.date == date(2026, 12, 20)
    assert (b.lat, b.lon, b.place_name) == (43.49, -3.79, "Cabo Mayor")
    assert b.drones == ["DJI Mavic 4 Pro"] and b.window == ("08:00", "10:30")
    text = space_brief.note(b)
    assert text.splitlines()[0] == "According to Aerset (2026-12-04)"
    assert "Night flight" in text and "120 m" in text
    assert "- ZGUAS · AESA · check · 2026-12-19" in text and text.endswith(
        "Check the official source."
    )
    assert "secret" not in text


def test_what_is_not_a_brief_is_none_and_loose_fields_are_dropped():
    for bad in (
        None,
        [],
        {"title": "x"},
        {"source": "other", "title": "x"},
        {"source": "aerset"},
        {"source": "aerset", "title": "x", "external_ref": "a b"},
    ):
        assert space_brief.parse(bad) is None
    b = space_brief.parse(
        {
            "source": "aerset",
            "title": "x",
            "date": "2026-13-45",
            "place": {"lat": 999, "lon": 0},
            "max_height_m": float("nan"),
            "window": {"start": "25:00", "end": "10:00"},
            "restrictions": "no",
            "drones": 7,
        }
    )
    assert b is not None and b.date is None and not b.has_place and b.max_height_m is None
    assert b.window is None and b.restrictions == [] and b.drones == [] and b.locale == "es"


def test_lengths_are_clipped():
    b = space_brief.parse(
        {
            "source": "aerset",
            "title": "t" * 500,
            "disclaimer": "d" * 900,
            "drones": [{"brand": "b"}] * 40,
        }
    )
    assert (
        b is not None and len(b.title) == 300 and len(b.disclaimer) == 600 and len(b.drones) == 12
    )
