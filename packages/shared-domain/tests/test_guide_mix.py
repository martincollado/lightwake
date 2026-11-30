# SPDX-License-Identifier: AGPL-3.0-or-later
"""The guide's reference mix plan: what plays when, with which gain (pure, no ffmpeg)."""

import pytest

from lightwake_domain import audio, guide
from lightwake_domain import guide_mix as gm

SRC = {
    "v1": gm.Source("v1r", "sha-v1", lufs=-16.0, duration_s=5.0, rendition=True),
    "v2": gm.Source("v2", "sha-v2", lufs=-24.0, duration_s=4.0),
    "m1": gm.Source("m1", "sha-m1", lufs=-20.0, duration_s=60.0),
    "c1": gm.Source("c1", "sha-c1", lufs=-30.0, duration_s=2.0),
}


def _view(voice_lufs=None):
    def clip(take, asset, cue, fs, s, e, punch=None):
        return {
            "take_id": take,
            "asset_id": asset,
            "cue": cue,
            "file_start_s": fs,
            "start_s": s,
            "end_s": e,
            "punch_of": punch,
        }

    return {
        "mix": {
            "ramp_before_s": 2.5,
            "ramp_after_s": 3.0,
            "out_ramp_in_s": 2.0,
            "out_ramp_out_s": 2.5,
            "limiter": 0.89,
            "voice_lufs": voice_lufs,
            "mix_lufs": -16.0,
            "true_peak_db": -1.5,
        },
        "voice": [
            {
                "code": "V1",
                "alternative_of": None,
                "clips": [clip("t1", "v1", None, 3.0, 3.5, 7.0)],
            },
            {
                "code": "V2",
                "alternative_of": None,
                "clips": [
                    clip("t2", "v2", "V2.1", 20.0, 20.5, 24.0),
                    clip("t3", "v2", "V2.1", 21.0, 22.0, 23.0, punch="t2"),
                ],
            },
            {
                "code": "V3",
                "alternative_of": "V2",
                "clips": [clip("t4", "v2", None, 30.0, 31.0, 33.0)],
            },
        ],
        "ducks": [{"start_s": 3.5, "end_s": 7.0, "duck_db": -11.0}],
        "music": {
            "segments": [
                {
                    "piece": "Tema",
                    "asset_id": "m1",
                    "source_start_s": 10.0,
                    "source_end_s": 40.0,
                    "start_s": 0.0,
                    "gain_db": -3.0,
                    "fade_in_s": 1.0,
                    "fade_out_s": 2.0,
                },
                {
                    "piece": "Tema",
                    "asset_id": "m1",
                    "source_start_s": 0.0,
                    "source_end_s": 30.0,
                    "start_s": 50.0,
                    "gain_db": 0.0,
                    "fade_in_s": 0.0,
                    "fade_out_s": 0.0,
                },
            ]
        },
        "cues": [
            {
                "code": "C1",
                "asset_id": "c1",
                "start_s": 12.0,
                "end_s": 18.0,
                "gain_db": 6.0,
                "fade_in_s": 0.5,
                "fade_out_s": 0.5,
            },
            {
                "code": "C2",
                "asset_id": None,
                "start_s": 1.0,
                "end_s": 2.0,
                "gain_db": None,
                "fade_in_s": 0,
                "fade_out_s": 0,
            },
        ],
        "spans": [
            {"kind": "no_music", "start_s": 40.0, "end_s": 50.0},
            {"kind": "silence", "start_s": 1.0, "end_s": 2.0},
        ],
    }


def test_golden_timeline_what_plays_when_with_gains():
    plan = gm.build_plan(_view(), SRC, 60.0)
    assert plan is not None
    assert gm.timeline(plan) == [
        {
            "lane": "music",
            "label": "Tema",
            "from_s": 0.0,
            "to_s": 30.0,
            "gain_db": -3.0,
            "fade": [1.0, 2.0],
            "src_in_s": 10.0,
            "loop": False,
        },
        {
            "lane": "voice",
            "label": "V1",
            "from_s": 3.0,
            "to_s": None,
            "gain_db": 0.0,
            "fade": [0.0, 0.0],
            "src_in_s": 0.0,
            "loop": False,
        },
        {
            "lane": "cue",
            "label": "C1",
            "from_s": 12.0,
            "to_s": 18.0,
            "gain_db": 6.0,
            "fade": [0.5, 0.5],
            "src_in_s": 0.0,
            "loop": True,
        },
        {
            "lane": "voice",
            "label": "V2.1",
            "from_s": 20.0,
            "to_s": None,
            "gain_db": 8.0,
            "fade": [0.0, 0.0],
            "src_in_s": 0.0,
            "loop": False,
        },
        {
            "lane": "voice",
            "label": "V2.1*",
            "from_s": 22.0,
            "to_s": 23.0,
            "gain_db": 8.0,
            "fade": [0.01, 0.01],
            "src_in_s": 1.0,
            "loop": False,
        },
        {
            "lane": "music",
            "label": "Tema",
            "from_s": 50.0,
            "to_s": 60.0,
            "gain_db": 0.0,
            "fade": [0.0, 0.0],
            "src_in_s": 0.0,
            "loop": False,
        },
    ]


def test_the_alternative_reading_never_plays_and_a_punched_mother_is_silent_under_her_child():
    plan = gm.build_plan(_view(), SRC, 60.0)
    assert plan is not None
    assert "V3" not in [e.label for e in plan.events]
    mother = next(e for e in plan.events if e.label == "V2.1")
    assert mother.mute == ((2.0, 3.0),)  # child 22-23 s, mother's file starts at 20 s


def test_voice_level_follows_voice_lufs_and_the_rendition():
    plan = gm.build_plan(_view(voice_lufs=-18.0), SRC, 60.0)
    assert plan is not None
    v = {e.label: e.gain_db for e in plan.events if e.lane == "voice"}
    assert v["V1"] == -2.0  # rendition sits at -16 LUFS, target -18
    assert v["V2.1"] == -18.0 - -24.0  # original, measured -24


def test_the_mix_is_exactly_as_long_as_the_guide_and_drops_what_starts_after_it():
    plan = gm.build_plan(_view(), SRC, 45.0)
    assert plan is not None
    assert plan.duration_s == 45.0
    assert all(e.start_s < 45.0 for e in plan.events)
    assert not [e for e in plan.events if e.start_s == 50.0]
    first = plan.events[0]
    assert first.length_s == 30.0
    short = gm.build_plan(_view(), SRC, 20.0)
    assert short is not None
    assert next(e for e in short.events if e.label == "C1").length_s == 6.0


def test_cache_key_changes_only_with_the_inputs():
    a = gm.cache_key(gm.build_plan(_view(), SRC, 60.0))
    assert a == gm.cache_key(gm.build_plan(_view(), SRC, 60.0))
    # the same bytes under another asset id still hit
    moved = {**SRC, "m1": gm.Source("other-id", "sha-m1", -20.0, 60.0)}
    assert a == gm.cache_key(gm.build_plan(_view(), moved, 60.0))
    # other bytes, other duration, a changed gain or a changed ducking: a new mix
    changed = {**SRC, "m1": gm.Source("m1", "sha-NEW", -20.0, 60.0)}
    assert a != gm.cache_key(gm.build_plan(_view(), changed, 60.0))
    assert a != gm.cache_key(gm.build_plan(_view(), SRC, 61.0))
    v = _view()
    v["cues"][0]["gain_db"] = 5.0
    assert a != gm.cache_key(gm.build_plan(v, SRC, 60.0))
    v = _view()
    v["ducks"][0]["duck_db"] = -9.0
    assert a != gm.cache_key(gm.build_plan(v, SRC, 60.0))


def test_no_audio_no_plan():
    view = _view()
    assert gm.build_plan(view, {}, 60.0) is None


def test_envelope_is_the_tested_ducking_envelope_sampled_at_1khz():
    plan = gm.build_plan(_view(), SRC, 60.0)
    assert plan is not None
    env = gm.sample_envelope(plan)
    ref = audio.Envelope(
        voices=(audio.DuckVoice(3.5, 7.0, -11.0),),
        no_music=(audio.Span(40.0, 50.0),),
    )
    assert len(env) == 60_000
    for t in (0.0, 1.5, 3.5, 5.0, 8.0, 10.1, 41.0, 45.0, 59.999):
        assert abs(env[round(t * 1000)] - ref(round(t * 1000) / 1000)) < 1e-6
    assert abs(env[5000] - 10 ** (-11 / 20)) < 1e-6  # under the voice
    assert env[45_000] == 0.0  # inside the NO_MUSIC span


def test_bitrate_ladder_and_cap():
    assert gm.bitrate_for(360) == 64
    assert gm.estimate_bytes(360, 64) == 2_880_000
    assert gm.bitrate_for(600) == 48  # 64 k would be 4.8 MB
    assert gm.bitrate_for(1000) == 32
    assert gm.bitrate_for(2000) is None


def test_graph_golden():
    plan = gm.build_plan(_view(), SRC, 60.0)
    assert plan is not None
    graph, env_index = gm.build_graph(plan)
    assert env_index == len(plan.events) == 6
    assert "[1:a]atrim=start=0,asetpts" not in graph  # no trim for a whole voice file
    assert "adelay=144000S:all=1" in graph  # voice V1 at 3.0 s
    assert "[0:a]atrim=start=10:end=40,asetpts=PTS-STARTPTS" in graph
    assert "volume=-3dB,afade=t=in:st=0:d=1,afade=t=out:st=28:d=2" in graph
    assert "volume=0:enable='between(t,2,3)'" in graph
    assert graph.count("amix=") == 2 and "amultiply" in graph and "alimiter=limit=0.89" in graph
    assert graph.endswith("apad=whole_dur=60,atrim=0:60,asetpts=PTS-STARTPTS[out]")
    assert gm.inputs_for(plan)[2] == ("-stream_loop", "-1")  # the looped cue


def test_guide_duration_matches_the_clock():
    doc = {"project": {"content_end_s": 345, "target_duration_s": 360}, "shots": []}
    assert guide.guide_duration(doc) == 345


def test_the_plan_reads_what_build_timeline_really_emits():
    """From domain rows (a block take, a cue with a take and a punch-in child, a measured cue, a
    music segment) through `audio.build_timeline` to the plan: no hand-written view."""
    from decimal import Decimal
    import uuid

    D = Decimal

    from lightwake_domain import voice_cues

    t1, t2, t3, cue_id, piece, seg, c1 = (uuid.uuid4() for _ in range(7))
    a_t1, a_t2, a_t3, a_music, a_cue = (uuid.uuid4() for _ in range(5))
    shots = [
        audio.ShotT("1.1", D(10), D(20), voice_order=1),
        audio.ShotT("1.2", D(20), D(40), voice_order=2),
    ]
    cue = voice_cues.CueP(
        id=cue_id, order=1, text_start=0, text_end=3, tc_in_s=D(5), tc_out_s=D(15)
    )
    mother = audio.TakeT(
        t2, "Narrator", D(8), True, cue_id=cue_id, number=1, asset_id=a_t2, file_duration_s=D(10)
    )
    punch = audio.TakeT(
        t3,
        "Narrator",
        D(2),
        False,
        cue_id=cue_id,
        number=2,
        asset_id=a_t3,
        parent_id=t2,
        punch_in_s=D(3),
        punch_out_s=D(5),
        file_duration_s=D(3),
    )
    view = audio.build_timeline(
        audio.TimelineInput(
            shots=shots,
            blocks=[
                audio.BlockT(
                    uuid.uuid4(),
                    1,
                    "uno",
                    takes=(audio.TakeT(t1, "Narrator", D(4), True, asset_id=a_t1),),
                ),
                audio.BlockT(uuid.uuid4(), 2, "dos", takes=(mother, punch), cues=(cue,)),
            ],
            cues=[
                audio.CueT(
                    c1,
                    "effect",
                    "ola",
                    D(12),
                    D(14),
                    D(-24),
                    D(12),
                    D("0.5"),
                    D("0.5"),
                    has_asset=True,
                    measured_lufs=D(-30),
                    asset_id=a_cue,
                )
            ],
            segments=[
                audio.SegmentT(seg, piece, "Tema", D(0), D(30), D(0), D(-2), asset_id=a_music)
            ],
            content_end_s=D(40),
        )
    )
    sources = {
        str(a): gm.Source(str(a), f"sha-{n}", -20.0, 30.0)
        for n, a in enumerate((a_t1, a_t2, a_t3, a_music, a_cue))
    }
    plan = gm.build_plan(view, sources, 40.0)
    assert plan is not None
    by_label = {e.label: e for e in plan.events}
    assert {"V1", "V2.1", "V2.1*", "Tema", "C1"} <= set(by_label)
    assert by_label["C1"].gain_db == 6.0  # -24 target from -30 measured
    assert by_label["Tema"].gain_db == -2.0
    child, mum = by_label["V2.1*"], by_label["V2.1"]
    assert child.length_s == 2.0 and mum.mute  # the punch plays only its range
    assert (mum.mute[0][1] - mum.mute[0][0]) == pytest.approx(2.0)
    assert child.start_s == mum.start_s + 3  # the punch follows its mother
    assert plan.voices  # the ducking windows came from the same placement
