# SPDX-License-Identifier: AGPL-3.0-or-later
"""The web timeline (`lightwake_domain.audio`) and the runner (`lightwake_local.plan`) must agree.

Both compute the voice placement, the ducking envelope, the cue gain and the ambience tracks;
these tests feed the same numbers (the invented example project) to both and compare. Once the
runner imports the domain functions this file can shrink to a smoke test.
"""

from decimal import Decimal
import json
from pathlib import Path
import uuid

import pytest

from lightwake_domain import audio as dom
from lightwake_local import plan as pl

ROOT = Path(__file__).resolve().parents[3]
EXAMPLE = json.loads((ROOT / "fixtures/example/planos.json").read_text(encoding="utf-8"))

# take durations (s) per voice block: shorter than, equal to and longer than the hole
DURATIONS = {"V1": 9.0, "V2": 31.0}
LEADS = {"V1": None, "V2": 4.0}


def _blocks() -> dict[str, list[tuple[float, float]]]:
    out: dict[str, list[tuple[float, float]]] = {}
    for p in EXAMPLE["planos"]:
        if p.get("voz"):
            out.setdefault(p["voz"], []).append((p["t"][0], p["t"][1]))
    return out


def _d(x: float) -> Decimal:
    return Decimal(str(x))


@pytest.mark.parametrize("code", ["V1", "V2"])
@pytest.mark.parametrize("lead", [None, 0.0, 4.0])
@pytest.mark.parametrize("duration", [3.0, 9.0, 24.0, 31.0, 40.0])
def test_voice_hole_and_placement_match(code, lead, duration):
    shots = _blocks()[code]
    h_plan = pl.hole(shots)
    h_dom = dom.hole([(_d(a), _d(b)) for a, b in shots])
    assert tuple(float(x) for x in h_dom) == h_plan
    start_plan = pl.place_voice(*h_plan, duration, lead)
    start_dom = dom.place_voice(*h_dom, _d(duration), _d(lead) if lead is not None else None)
    assert float(start_dom) == pytest.approx(start_plan, abs=1e-9)


def test_timeline_view_places_voice_like_the_runner():
    shots = [
        dom.ShotT(
            code=p["id"],
            start_s=_d(p["t"][0]),
            end_s=_d(p["t"][1]),
            voice_order=int(p["voz"][1:]) if p.get("voz") else None,
        )
        for p in EXAMPLE["planos"]
    ]
    blocks = [
        dom.BlockT(
            id=uuid.uuid4(),
            order=int(code[1:]),
            lead_s=_d(LEADS[code]) if LEADS[code] else None,
            takes=(dom.TakeT(uuid.uuid4(), "x", _d(DURATIONS[code]), True),),
        )
        for code in DURATIONS
    ]
    view = dom.build_timeline(dom.TimelineInput(shots=shots, blocks=blocks))
    for row in view["voice"]:
        code = row["code"]
        expect = pl.place_voice(*pl.hole(_blocks()[code]), DURATIONS[code], LEADS[code])
        assert row["placed"]["start_s"] == pytest.approx(expect, abs=5e-4)
        assert row["placed"]["end_s"] == pytest.approx(expect + DURATIONS[code], abs=5e-4)


def test_ducking_envelope_matches_on_a_dense_grid():
    voices_plan = (pl.DuckVoice(15.0, 24.0, -11.0), pl.DuckVoice(51.0, 82.0, -16.0))
    voices_dom = tuple(dom.DuckVoice(v.start_s, v.end_s, v.duck_db) for v in voices_plan)
    spans = ((30.0, 45.0), (100.0, 110.0))
    kw = {"ramp_before_s": 2.5, "ramp_after_s": 3.0, "out_in_s": 2.0, "out_out_s": 2.5}
    env_plan = pl.Envelope(voices_plan, tuple(pl.Span(a, b) for a, b in spans), **kw)
    env_dom = dom.Envelope(voices_dom, tuple(dom.Span(a, b) for a, b in spans), **kw)
    for i in range(0, 125_000, 7):  # 0..125 s every 7 ms, includes every ramp
        t = i / 1000
        assert env_dom(t) == env_plan(t)  # same formula on the same floats: bit for bit


@pytest.mark.parametrize(
    ("target", "measured", "cap"), [(-28, -40, 12), (-28, -40, 6), (-36, -30, 12), (-36, -36, 0)]
)
def test_cue_gain_matches(target, measured, cap):
    assert dom.cue_gain_db(target, measured, cap) == pl.cue_gain_db(target, measured, cap)


def test_ambience_tracks_match():
    spans = [(0.0, 10.0), (5.0, 15.0), (10.0, 20.0), (15.0, 25.0), (3.0, 4.0), (40.0, 50.0)]
    assert dom.assign_ambience_tracks(spans) == pl.assign_ambience_tracks(spans)
    assert (dom.AUDIO_TRACK_REAL_SOUND, dom.AUDIO_TRACK_AMBIENCE_1, dom.AUDIO_TRACK_AMBIENCE_2) == (
        pl.AUDIO_TRACK_REAL_SOUND,
        pl.AUDIO_TRACK_AMBIENCE_1,
        pl.AUDIO_TRACK_AMBIENCE_2,
    )


def test_view_lanes_follow_the_runner_which_skips_cues_without_audio():
    """package.py assigns A3/A5 over the cues that have an asset; the view must give those
    cues the same lanes, whatever the cues without audio do around them."""
    spans = [(0.0, 20.0), (5.0, 15.0), (10.0, 30.0), (25.0, 40.0)]
    has_asset = [True, False, True, True]
    cues = [
        dom.CueT(
            uuid.uuid4(), "ambience", f"c{i}", _d(a), _d(b), _d(-36), _d(12), _d(1), _d(1),
            has_asset=ok,
        )
        for i, ((a, b), ok) in enumerate(zip(spans, has_asset, strict=True))
    ]  # fmt: skip
    runner = pl.assign_ambience_tracks([s for s, ok in zip(spans, has_asset, strict=True) if ok])
    lane = {1: "ambience_1", 2: "ambience_2"}
    expect = [lane[1 if t == pl.AUDIO_TRACK_AMBIENCE_1 else 2] for t in runner]
    got = [c["lane"] for c in dom.cues_view(cues) if c["has_asset"]]
    assert got == expect
