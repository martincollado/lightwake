# SPDX-License-Identifier: AGPL-3.0-or-later
"""Findings are deterministic, sourced and need no AI key. First on the example project, then on
synthetic documents for what the example does not carry (coordinates, dates, overlaps)."""

from datetime import date
from decimal import Decimal

import pytest

from lightwake_domain import exchange
from lightwake_domain.assistant import messages
from lightwake_domain.assistant.findings import Extras, Finding, compute, counts
from lightwake_domain.assistant.profiles import (
    SCREENS,
    SPECIALISTS,
    specialist_for_screen,
)
from lightwake_domain.enums import Stage
from lightwake_domain.errors import ValidationError


@pytest.fixture
async def doc(scope, owner, example_v0):
    async with scope(owner) as s:
        p = await exchange.import_v0(s, owner, example_v0)
        return await exchange.export_project(s, owner, p.slug)


def ids(found: list[Finding]) -> set[str]:
    return {f.id for f in found}


def test_a_finding_without_a_source_cannot_exist():
    with pytest.raises(ValueError):
        Finding("x", "note", "finding.no_angle", {}, None, None, "  ", {"kind": "project"})
    with pytest.raises(ValueError):
        Finding("x", "note", "finding.no_angle", {}, None, None, "", {"kind": "project"})
    with pytest.raises(ValueError):
        Finding("x", "loud", "finding.no_angle", {}, None, None, "reality", {"kind": "project"})


async def test_every_specialist_runs_on_the_example_and_every_finding_is_sourced(doc):
    for sid in SPECIALISTS:
        found = compute(sid, doc)
        for f in found:
            d = f.as_dict("es")
            assert f.source and d["source_label"] and d["title"]
            assert f.entity["kind"]
        # the same input gives the same output
        assert [f.id for f in found] == [f.id for f in compute(sid, doc)]


async def test_director_uses_the_criteria(doc):
    found = compute("director", doc)
    assert {"director.criteria.light_with_time", "director.criteria.contrast"} <= ids(found)
    light = next(f for f in found if f.id.endswith("light_with_time"))
    assert light.severity == "warning" and light.source == "criteria" and light.figure == 5
    assert next(f for f in found if f.id.endswith("contrast")).severity == "note"
    only = compute("director", doc, Extras(criteria_keys=["contrast"]))
    assert ids(only) == {"director.criteria.contrast"}


async def test_location_scout_finds_pending_reality_missing_coordinates_and_permits(doc):
    found = compute("location_scout", doc)
    got = ids(found)
    assert any(i.startswith("location_scout.no_coords.") for i in got)
    assert any(i.startswith("location_scout.reality_to_check.") for i in got)
    assert any(i.startswith("location_scout.permit_not_requested.") for i in got)
    assert "location_scout.no_shoot_dates" in got
    assert not any("sun_day" in i for i in got)  # no coordinates, no dates: nothing invented
    permit = next(f for f in found if "permit_not_requested" in f.id)
    assert permit.entity["kind"] == "permit" and permit.source == "permits.status"


async def test_art_director_and_first_ad_and_writer_on_the_example(doc):
    art = {f.id: f for f in compute("art_director", doc)}
    assert art["art_director.no_frame"].figure == 5
    assert art["art_director.no_frame"].entity["kind"] == "shots"
    ad = {f.id: f for f in compute("first_ad", doc)}
    assert ad["first_ad.no_before_leaving"].severity == "warning"
    assert "first_ad.no_shoot_dates" in ad
    writer = ids(compute("writer", doc))
    assert {"writer.no_angle", "writer.no_documents"} <= writer


def test_sun_findings_with_coordinates_and_dates():
    doc = _doc(
        locations=[{"name": "Muelle", "lat": 43.76, "lon": -3.8, "timezone": "Europe/Madrid"}],
    )
    x = Extras(shoot_dates=[date(2026, 12, 21), date(2026, 12, 22)])
    scout = [f for f in compute("location_scout", doc, x) if "sun_day" in f.id]
    first = [f for f in compute("first_ad", doc, x) if "sun_day" in f.id]
    assert len(scout) == len(first) == 2
    f = scout[0]
    assert f.source == "sun.solar_day" and f.unit == "h" and 8 < f.figure < 10  # a winter day
    assert f.entity == {"kind": "location", "name": "Muelle"}
    assert f.params["sunrise"] > "07:00" and f.params["sunset"] > "17:00"
    assert f.params["date"] == "2026-12-21"  # ISO in params, formatted per locale on display
    assert "21 dic" in f.as_dict("es")["title"] and "Dec 21" in f.as_dict("en")["title"]
    assert "no_shoot_dates" not in " ".join(ids(compute("location_scout", doc, x)))


def test_sun_behind_camera_computed_and_cannot_compute():
    shot = {
        "code": "1.1",
        "locations": ["Muelle"],
        "window": {"sun_behind_camera": True, "camera_heading_deg": 270},
        "reality": {"status": "safe"},
    }
    doc = _doc(
        shots=[shot, {**shot, "code": "1.2", "window": {"sun_behind_camera": True}}],
        locations=[{"name": "Muelle", "lat": 43.76, "lon": -3.8, "timezone": "Europe/Madrid"}],
    )
    found = {
        f.id: f for f in compute("location_scout", doc, Extras(shoot_dates=[date(2026, 6, 21)]))
    }
    ok = found["location_scout.sun_behind_camera.1.1"]
    assert ok.source == "sun.sun_behind_camera" and ok.unit == "min" and ok.figure > 0
    assert ok.entity == {"kind": "shot", "code": "1.1"}
    # facing west, the sun is behind the camera in the morning: the span starts before noon
    assert ok.params["spans"].startswith(("05", "06", "07"))
    miss = found["location_scout.sun_cannot_compute.1.2"]
    assert miss.params["missing"] == "camera_heading" and miss.figure is None
    assert "rumbo de la cámara" in miss.as_dict("es")["title"]
    assert "camera heading" in miss.as_dict("en")["title"]
    # without dates it names the dates too, and never guesses
    none = {f.id: f for f in compute("location_scout", doc)}
    assert "dates" in none["location_scout.sun_cannot_compute.1.1"].params["missing"]


def test_voice_overlaps_cues_and_duration_for_the_sound_editor():
    doc = _doc(
        target=100,
        shots=[
            _shot("1.1", 0, 10, spoken=True, voice_block="V1"),
            _shot("1.2", 8, 20, spoken=True, voice_block="V1"),
            _shot("1.3", 20, 60),
        ],
        voice_blocks=[{"code": "V1", "text": "a"}, {"code": "V2", "text": "b"}],
        sound_cues=[{"kind": "effect", "name": "Gulls", "start_s": 50, "end_s": 120}],
    )
    got = {f.id: f for f in compute("sound_editor", doc)}
    ov = got["sound_editor.voice_overlap.1.1-1.2"]
    assert ov.figure == 2.0 and ov.unit == "s" and ov.source == "timeline.voice"
    assert got["sound_editor.cue_beyond_end.Gulls"].figure == 20.0
    assert got["sound_editor.voice_unused.V2"].severity == "note"
    dur = got["sound_editor.duration_vs_target"]  # 60 s of timeline against a 100 s target
    assert dur.figure == -40.0 and dur.severity == "warning"
    assert "director.duration_vs_target" in ids(compute("director", doc))


def test_permits_denied_and_spend_and_essential():
    doc = _doc(
        shots=[
            _shot("1.1", 0, 5, permits=["Port"], essential=True, reality={"status": "to_check"}),
        ],
        permits=[
            {"entity": "Port", "status": "denied"},
            {"entity": "Idle", "status": "not_requested"},
        ],
    )
    scout = {f.id: f for f in compute("location_scout", doc)}
    assert "location_scout.permit_denied.Port" in scout
    assert "location_scout.permit_not_requested.Idle" not in scout  # nobody uses it
    ad = {f.id for f in compute("first_ad", doc)}
    assert "first_ad.essential_unchecked" in ad
    x = Extras(month_spend=Decimal("9.00"), month_cap=Decimal("10"))
    spend = next(f for f in compute("art_director", doc, x) if f.id.endswith("spend_month"))
    assert spend.severity == "warning" and spend.figure == 9.0 and spend.unit == "USD"
    quiet = next(
        f for f in compute("art_director", doc, Extras(month_spend=Decimal(1))) if "spend" in f.id
    )
    assert quiet.severity == "note" and quiet.title_key == "finding.spend_month_open"


def test_counts_and_ordering():
    found = compute("director", _doc())
    assert [f.severity for f in found] == sorted(
        (f.severity for f in found), key=lambda s: s != "warning"
    )
    assert counts(found)["warning"] + counts(found)["note"] == len(found)


def test_every_title_key_exists_in_both_locales():
    for key in messages.ES:
        assert key in messages.EN, key
    for key in messages.EN:
        assert key in messages.ES, key


# ── profiles ────────────────────────────────────────────────────────────────


def test_every_stage_and_screen_maps_to_a_specialist():
    for stage in Stage:
        assert specialist_for_screen(stage).id.value in SPECIALISTS
        assert specialist_for_screen(stage.value).id.value in SPECIALISTS
    for screen in SCREENS:
        assert specialist_for_screen(screen)
    assert specialist_for_screen("shots").id == "director"
    assert specialist_for_screen("reality").id == "location_scout"
    assert specialist_for_screen("texts").id == "writer"
    assert specialist_for_screen("sound").id == "sound_editor"
    assert specialist_for_screen("spend").id == "art_director"
    assert specialist_for_screen("export").id == "first_ad"
    assert specialist_for_screen(None).id == "director"
    with pytest.raises(ValidationError):
        specialist_for_screen("nowhere")


def test_whitelists_are_inside_the_proposal_vocabulary_and_never_paid():
    from typing import get_args

    from lightwake_domain.schemas import OpName

    for spec in SPECIALISTS.values():
        assert set(spec.ops) <= set(get_args(OpName)) - {"add_edge"}
        assert spec.reads and spec.system_prompt
    assert "set_reality" not in SPECIALISTS["director"].ops
    assert "upsert_shot" not in SPECIALISTS["sound_editor"].ops


def test_context_builder_carries_only_the_specialists_slice():
    doc = _doc(shots=[_shot("1.1", 0, 5, frame_prompt="p", permits=["x"])])
    art = SPECIALISTS["art_director"].build_context(doc)
    assert "frame_prompt" in art["shots"][0] and "permits" not in art["shots"][0]
    assert "voice_blocks" not in art and "locations" not in art


# ── helpers ─────────────────────────────────────────────────────────────────


def _shot(code, start, end, **kw):
    return {
        "code": code,
        "start_s": start,
        "end_s": end,
        "spoken": False,
        "voice_block": None,
        "locations": [],
        "permits": [],
        "reality": {"status": "safe"},
        "frame": {"version": 1},
        **kw,
    }


def _doc(shots=None, target=None, **extra):
    return {
        "project": {
            "kind": "video",
            "target_duration_s": target,
            "language": "en",
            "frame_style": "x",
            "angle": "a",
            "contrasts": ["c"],
        },
        "shots": shots or [],
        "parts": [],
        "locations": [],
        "permits": [],
        "voice_blocks": [],
        "sound_cues": [],
        "documents": [{"kind": "note", "title": "t", "body_md": "b"}],
        "checklists": [{"list": "before_leaving", "text": "batteries"}],
        **extra,
    }
