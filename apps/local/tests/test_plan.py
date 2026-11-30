# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest

from lightwake_local import plan as pl


def test_frames_seconds_roundtrip():
    assert pl.seconds_to_frames(2.0, 25) == 50
    assert pl.seconds_to_frames(1.52, 25) == 38
    assert pl.frames_to_seconds(50, 25) == 2.0
    assert pl.marker_frame(10.04, 25) == 251


def test_end_frame_is_exclusive():
    # Measured against Resolve Studio 21.2: startFrame=0, endFrame=49 places 49 frames.
    assert pl.end_frame(0, 50) == 50
    assert pl.end_frame(10, 1) == 11


def test_source_frames_round_up_because_resolve_rounds_down():
    # Resolve: 30 fps source on a 25 fps timeline, 29 frames -> 24, 30 -> 25 (floor, min 1).
    assert pl.source_frames_for(25, 25, 30) == 30
    assert pl.source_frames_for(62, 25, 30) == 75  # 74.4 up; 74 would land on 61 frames
    assert pl.source_frames_for(25, 25, 50) == 50
    assert pl.source_frames_for(25, 25, 25) == 25
    assert pl.source_frames_for(0, 25, 30) == 1
    for tl in range(1, 40):  # the span always lands on `tl` frames when the source is faster
        for src in (30, 50, 60):
            n = pl.source_frames_for(tl, 25, src)
            assert max(1, n * 25 // src) == tl


def _item(track, rec, dur, media=2):
    return pl.AppendItem("/x", media, track, rec, 0, dur, dur)


def test_spread_overlaps_moves_the_later_clip_to_an_extra_track():
    mother = _item(1, 0, 150)
    punch = _item(1, 50, 50)  # inside the mother: Resolve would drop it
    after = _item(1, 150, 20)  # touching is not overlapping
    out, names = pl.spread_overlaps([punch, mother, after])
    assert [i.track_index for i in out] == [6, 1, 1]
    assert names == {"video": {}, "audio": {6: "A6 Extra"}}
    out, _ = pl.spread_overlaps([_item(1, 0, 150), _item(1, 10, 50), _item(1, 20, 50)])
    assert [i.track_index for i in out] == [1, 6, 7]
    out, names = pl.spread_overlaps([_item(2, 0, 100, 1), _item(2, 50, 100, 1)])
    assert [i.track_index for i in out] == [2, 3]
    assert names["video"] == {3: "V3 Extra"}


def test_append_item_semantics():
    it = pl.append_item(
        "/x.mov", media_type=1, track_index=1, record_start_s=4.0, duration_s=2.0, fps=25
    )
    assert (it.record_frame, it.start_frame, it.end_frame, it.duration_frames) == (100, 0, 50, 50)
    it = pl.append_item(
        "/s.mov",
        media_type=1,
        track_index=2,
        record_start_s=0,
        duration_s=1,
        fps=25,
        source_start_s=2,
        color="Orange",
    )
    assert (it.start_frame, it.end_frame, it.color) == (50, 75, "Orange")
    assert it.as_dict()["track_index"] == 2


def test_append_item_minimum_one_frame():
    it = pl.append_item("/a", media_type=2, track_index=1, record_start_s=0, duration_s=0, fps=25)
    assert it.duration_frames == 1
    assert it.end_frame == 1


def test_frame_clip_frames_adds_two_second_tail():
    assert pl.frame_clip_frames(10, 14.5, 25) == round(4.5 * 25) + 50
    assert pl.frame_clip_frames(0, 3, 24) == 72 + 48


def test_zoompan_alternates():
    even = pl.zoompan_filter(0, 100, 25)
    odd = pl.zoompan_filter(1, 100, 25)
    assert "z='1+0.04*on/99'" in even
    assert "z='1.04-0.04*on/99'" in odd
    for f in (even, odd):
        assert "scale=3840:2160" in f
        assert "s=1920x1080" in f
        assert "d=100" in f
        assert f.endswith("format=yuv422p10le")
    assert pl.zoompan_filter(2, 100, 25) == even


def test_zoompan_single_frame_does_not_divide_by_zero():
    assert "on/1'" in pl.zoompan_filter(0, 1, 25)


def test_frame_clip_args():
    args = pl.frame_clip_args("a.png", "b.mov", 0, 100, 25)
    assert args[args.index("-c:v") + 1] == "prores_ks"
    assert args[args.index("-profile:v") + 1] == "0"
    assert args[args.index("-pix_fmt") + 1] == "yuv422p10le"
    assert args[args.index("-frames:v") + 1] == "100"
    assert args[-1] == "b.mov"


def test_hole_and_place_voice():
    assert pl.hole([(5, 8), (8, 12), (3, 4)]) == (3, 12)
    with pytest.raises(ValueError):
        pl.hole([])
    # hole 10..20 (10 s), voice 4 s -> 10 + 6/3
    assert pl.place_voice(10, 20, 4, None) == 12.0
    # voice longer than hole -> starts at hole start
    assert pl.place_voice(10, 20, 15, None) == 10.0
    assert pl.place_voice(10, 20, 4, 0.5) == 9.5
    # lead_s == 0 is falsy: falls back to the slack rule
    assert pl.place_voice(10, 20, 4, 0) == 12.0


def test_cosine_ramp():
    assert pl.cosine_ramp(5, 4, 8, 2, 3) == 1
    assert pl.cosine_ramp(4, 4, 8, 2, 3) == 1
    assert pl.cosine_ramp(3, 4, 8, 2, 3) == pytest.approx(0.5)
    assert pl.cosine_ramp(2, 4, 8, 2, 3) == 0
    assert pl.cosine_ramp(1, 4, 8, 2, 3) == 0
    assert pl.cosine_ramp(9.5, 4, 8, 2, 3) == pytest.approx(0.5)
    assert pl.cosine_ramp(11, 4, 8, 2, 3) == 0
    assert pl.cosine_ramp(3.999, 4, 8, 0, 0) == 0  # zero-length ramp is a step


def test_envelope_ducking_and_silence():
    env = pl.Envelope(
        voices=(pl.DuckVoice(10, 20, -11),),
        no_music=(pl.Span(40, 50),),
        ramp_before_s=2.5,
        ramp_after_s=3,
        out_in_s=2,
        out_out_s=2.5,
    )
    assert env(0) == 1.0
    assert env(15) == pytest.approx(10 ** (-11 / 20))
    # halfway through the pre-ramp: db = -5.5
    assert env(10 - 1.25) == pytest.approx(10 ** (-5.5 / 20))
    assert env(45) == 0.0
    assert env(39) == pytest.approx(0.5)  # halfway into the out-ramp
    assert env(60) == 1.0


def test_envelope_uses_deepest_duck_of_overlapping_voices():
    env = pl.Envelope(voices=(pl.DuckVoice(0, 10, -6), pl.DuckVoice(0, 10, -12)))
    assert env(5) == pytest.approx(10 ** (-12 / 20))


def test_envelope_empty_is_unity():
    assert pl.Envelope()(123.4) == 1.0


def test_sample_envelope_1khz():
    env = pl.Envelope(no_music=(pl.Span(0.5, 1.5),), out_in_s=0, out_out_s=0)
    s = pl.sample_envelope(env, 2.0)
    assert len(s) == 2000
    assert s[0] == 1.0
    assert s[1000] == 0.0
    assert s[1999] == 1.0
    assert len(pl.sample_envelope(env, 1.0, rate_hz=100)) == 100


def test_cue_gain_capped():
    assert pl.cue_gain_db(-36, -50, 12) == 12
    assert pl.cue_gain_db(-36, -40, 12) == 4
    assert pl.cue_gain_db(-36, -30, 12) == -6


def test_assign_ambience_tracks():
    # second overlaps the first -> A5; third starts after A3 ends -> A3 again
    assert pl.assign_ambience_tracks([(0, 10), (5, 15), (12, 20)]) == [3, 5, 3]
    # touching (end == start) fits A3
    assert pl.assign_ambience_tracks([(0, 5), (5, 9)]) == [3, 3]
    # input order is preserved even if unsorted
    assert pl.assign_ambience_tracks([(5, 15), (0, 10)]) == [5, 3]
    assert pl.assign_ambience_tracks([]) == []


def test_cue_filter():
    f = pl.cue_filter(4.5, 10, 1, 2)
    assert f == "volume=4.5dB,afade=t=in:st=0:d=1,afade=t=out:st=8:d=2"
    assert pl.cue_filter(0, 10, 0, 0) == "volume=0dB"
    assert "st=0:d=5" in pl.cue_filter(0, 3, 0, 5)  # fade longer than clip


def test_music_arrangement_graph():
    segs = [
        pl.SegmentSpec(0, 30, 0, -3, 2, 4),
        pl.SegmentSpec(60, 90.5, 120.25, 0, 0, 0),
    ]
    g = pl.music_arrangement_graph(segs, 345)
    assert "[0:a]atrim=start=0:end=30,asetpts=PTS-STARTPTS,volume=-3dB" in g
    assert "afade=t=in:st=0:d=2" in g
    assert "afade=t=out:st=26:d=4" in g
    assert "adelay=0|0" in g
    assert "adelay=120250|120250" in g
    assert g.endswith("[s0][s1]amix=inputs=2:normalize=0:duration=longest,atrim=0:345[out]")
    with pytest.raises(ValueError):
        pl.music_arrangement_graph([], 10)


def test_music_bed_graph():
    g = pl.music_bed_graph(0.89)
    assert "amultiply" in g
    assert "alimiter=limit=0.89" in g
    assert g.endswith("[out]")


def test_fmt():
    assert pl.fmt(1.0) == "1"
    assert pl.fmt(0.04) == "0.04"
    assert pl.fmt(-0.0) == "0"
    assert pl.fmt(-11) == "-11"


def test_record_end_makes_consecutive_clips_gapless():
    # 0.3 s clips at 25 fps: each boundary is rounded, so the lengths follow the rounding.
    a = pl.append_item("/a", media_type=1, track_index=1, record_start_s=0.3, record_end_s=0.62,
                       duration_s=0.32, fps=25)  # fmt: skip
    b = pl.append_item("/b", media_type=1, track_index=1, record_start_s=0.62, record_end_s=0.9,
                       duration_s=0.28, fps=25)  # fmt: skip
    assert a.record_frame + a.duration_frames == b.record_frame
