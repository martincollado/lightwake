# SPDX-License-Identifier: AGPL-3.0-or-later
"""Voice studio maths (docs/estudio-de-voz.md §3, §7.4), pure. Invented text, no database."""

from decimal import Decimal
import uuid

import pytest

from lightwake_domain import audio, voice_cues
from lightwake_domain.voice_cues import CueP, TakeP

D = Decimal
HOLE = (D(10), D(30))  # a 20 s hole

# Invented narration (not from any real project): two intentions joined by a «[…]».
TEXT = (
    "Aquí estaba el faro, y la lluvia golpeaba el cristal sin descanso, "
    "como si el mar pidiera entrar en la casa y quedarse a vivir entre los libros mojados. […] "
    "Después se hizo el silencio. Nadie volvió a encender la luz, y el muelle quedó vacío "
    "durante todo aquel invierno largo, mientras las barcas dormían boca abajo en la arena."
)


def _t(**kw) -> TakeP:
    base = {"id": uuid.uuid4(), "voice": "Ana", "duration_s": D(8)}
    return TakeP(**{**base, **kw})


def _c(order: int, start: int, end: int, **kw) -> CueP:
    return CueP(id=uuid.uuid4(), order=order, text_start=start, text_end=end, **kw)


# ── Lines and splitting ─────────────────────────────────────────────────────────────────


def test_count_lines_boundaries():
    assert voice_cues.count_lines("") == 0
    assert voice_cues.count_lines("a" * 60) == 1  # exactly one line
    assert voice_cues.count_lines("a" * 30 + " " + "b" * 30) == 2  # 61 with the space
    assert voice_cues.count_lines("a" * 59 + " b") == 2  # a lone word on the last line counts
    assert voice_cues.count_lines("a" * 130) == 3  # a word longer than a line breaks hard
    assert voice_cues.count_lines("uno\ndos") == 2  # explicit breaks start a line


def test_propose_split_none_when_it_fits():
    assert voice_cues.propose_split("Una frase corta.") == []


def test_propose_split_cuts_at_the_ellipsis_marker_never_mid_word():
    text = TEXT
    assert voice_cues.count_lines(text) > voice_cues.MAX_LINES
    cuts = voice_cues.propose_split(text)
    assert cuts
    pieces = [text[a:b] for a, b in zip([0, *cuts], [*cuts, len(text)], strict=True)]
    assert all(voice_cues.count_lines(p) <= voice_cues.MAX_LINES for p in pieces)
    for c in cuts:
        assert voice_cues.is_word_boundary(text, c)
    assert pieces[0].rstrip().endswith("[…]")  # the cut is the marker, not the 5th line


def test_propose_split_falls_back_to_word_boundaries():
    text = " ".join(["palabra"] * 80)  # no sentence ends at all
    cuts = voice_cues.propose_split(text)
    assert cuts and all(voice_cues.is_word_boundary(text, c) for c in cuts)
    assert all(
        voice_cues.count_lines(text[a:b]) <= 5
        for a, b in zip([0, *cuts], [*cuts, len(text)], strict=True)
    )


def test_propose_split_honours_a_marked_long_pause():
    text = " ".join(["palabra"] * 80)
    pos = text.index("palabra", 200)
    cuts = voice_cues.propose_split(text, long_pauses=[pos])
    assert pos in cuts


def test_word_boundary_and_cut_cover():
    assert voice_cues.is_word_boundary("ab cd", 3) and voice_cues.is_word_boundary("ab cd", 2)
    assert not voice_cues.is_word_boundary("ab cd", 1)
    assert not voice_cues.is_word_boundary("ab cd", 0) and not voice_cues.is_word_boundary("ab", 2)
    assert voice_cues.cuts_cover(10, [(0, 4), (4, 10)])
    assert not voice_cues.cuts_cover(10, [(0, 4), (5, 10)])
    assert voice_cues.text_changed(12, [(0, 4), (4, 10)])  # the block text grew
    assert not voice_cues.text_changed(0, [])


def test_codes():
    assert voice_cues.cue_code(7, 2) == "V7.2"
    assert voice_cues.parse_cue_code("V7.2") == (7, 2)
    assert voice_cues.parse_cue_code("7.12") == (7, 12)
    with pytest.raises(ValueError):
        voice_cues.parse_cue_code("V7")


# ── Estimates ────────────────────────────────────────────────────────────────────────────


def test_estimate_splits_by_letters_with_a_gap():
    est = voice_cues.estimate_cue_windows(D(10), D(30), None, [100, 300], D(10))
    # voice 10 s, thirds rule: 10 + (20-10)/3; 0.6 s gap; 9.4 s of speech split 1:3
    start = D(10) + D(10) / 3
    assert est[0][0] == voice_cues.q(start)
    assert est[0][1] - est[0][0] == voice_cues.q(D("9.4") * D(1) / D(4))
    assert est[1][0] == voice_cues.q(est[0][1] + D("0.6"))
    assert est[1][1] == voice_cues.q(start + D(10))


def test_estimate_with_a_j_cut_enters_before_the_hole():
    est = voice_cues.estimate_cue_windows(D(10), D(30), D(2), [50, 50], D(6))
    assert est[0][0] == D(8)


def test_cue_windows_fixed_tc_wins_and_flags_the_estimate():
    a = _c(1, 0, 100, tc_in_s=D(1), tc_out_s=D(5))
    b = _c(2, 100, 200)
    (a_in, a_out, a_est), (_, _, b_est) = voice_cues.cue_windows(HOLE, None, [a, b], D(8))
    assert (a_in, a_out, a_est) == (D(11), D(15), False)  # relative TCs, shown absolute
    assert b_est is True


# ── Placement precedence ────────────────────────────────────────────────────────────────────


def test_rule_placement_unchanged_for_a_plain_block_take():
    t = _t(duration_s=D(8))
    p = voice_cues.place_take(t, HOLE, None)
    assert p.start_s == audio.place_voice(HOLE[0], HOLE[1], D(8), None) == D(10) + D(12) / 3
    assert (p.file_start_s, p.end_s, p.basis) == (p.start_s, p.start_s + 8, "rule")
    j = voice_cues.place_take(t, HOLE, D(3))
    assert j.start_s == D(7)


def test_measured_window_goes_where_it_was_said():
    t = _t(
        cue_id=uuid.uuid4(),
        slot_offset_s=D("-1.5"),
        speech_start_s=D("4.2"),
        speech_end_s=D("11.2"),
        duration_s=D(7),
    )
    p = voice_cues.place_take(t, HOLE, None, (D(15), D(20), False))
    assert p.file_start_s == D("8.5")  # hole + offset
    assert (p.start_s, p.end_s) == (D("12.7"), D("19.7"))  # + speech window
    assert p.basis == "measured"


def test_measured_without_a_window_falls_back_to_preroll_and_duration():
    t = _t(slot_offset_s=D(-2), duration_s=D(6), capture={"preroll_s": 5})
    p = voice_cues.place_take(t, HOLE, None)
    assert (p.file_start_s, p.start_s, p.end_s) == (D(8), D(13), D(19))


def test_rule_placement_puts_the_voice_not_the_file_at_the_rule():
    # a take of the whole block placed by the rule: the VOICE lands on the thirds entry
    t = _t(placement="rule", slot_offset_s=D(-1), speech_start_s=D(4), speech_end_s=D(10))
    p = voice_cues.place_take(t, HOLE, None)
    assert p.start_s == D(10) + (D(20) - D(6)) / 3  # the rule for a 6 s voice
    assert p.file_start_s == p.start_s - 4 and p.basis == "rule"


def test_rule_placement_of_a_cue_take_follows_the_cue_not_the_block_entry():
    cue = _c(1, 0, 100)
    t = _t(cue_id=cue.id, placement="rule", slot_offset_s=D(-1), duration_s=D(6), active=True)
    plan = voice_cues.plan_block(1, "x" * 100, None, HOLE, [cue], [t])
    thirds = voice_cues.q(audio.place_voice(HOLE[0], HOLE[1], D(6), None))  # estimates are in ms
    assert plan.clips[0].placed.start_s == thirds
    # two cues re-placed by the rule must not stack on the block entry
    c1, c2 = _c(1, 0, 50), _c(2, 50, 100)
    a = _t(cue_id=c1.id, placement="rule", active=True, duration_s=D(5))
    b = _t(cue_id=c2.id, placement="rule", active=True, duration_s=D(5))
    plan = voice_cues.plan_block(1, "x" * 100, None, HOLE, [c1, c2], [a, b])
    first, second = plan.clips
    assert second.placed.start_s >= first.placed.end_s + D("0.6")
    assert (first.placed.basis, second.placed.basis) == ("rule", "rule")


def test_cue_tc_then_estimate_for_cue_takes_without_offset():
    t = _t(cue_id=uuid.uuid4(), duration_s=D(5))
    fixed = voice_cues.place_take(t, HOLE, None, (D(12), D(17), False))
    assert (fixed.start_s, fixed.end_s, fixed.basis) == (D(12), D(17), "cue_tc")
    est = voice_cues.place_take(t, HOLE, None, (D(14), D(19), True))
    assert est.basis == "estimate" and est.start_s == D(14)


def test_punch_child_lands_over_its_parent_range():
    parent = D("9.5")
    child = _t(
        parent_id=uuid.uuid4(),
        punch_in_s=D(4),
        punch_out_s=D(6),
        duration_s=D(2),
        capture={"preroll_s": 1},
    )
    p = voice_cues.place_take(child, HOLE, None, parent_file_start_s=parent)
    assert p.file_start_s == parent + 4 - 1
    assert (p.start_s, p.end_s) == (parent + 4, parent + 6)  # only the punched range sounds


def test_punch_child_moves_with_its_mother_when_she_is_relocated():
    child = _t(
        parent_id=uuid.uuid4(),
        punch_in_s=D(4),
        punch_out_s=D(6),
        duration_s=D(2),
        slot_offset_s=D("2.5"),
        capture={"preroll_s": 1, "parent_offset_s": "2.9"},
    )
    measured = voice_cues.place_take(child, HOLE, None, parent_file_start_s=D("9.5"))
    moved = voice_cues.place_take(child, HOLE, None, parent_file_start_s=D("13.5"))
    assert measured.file_start_s == D("12.4") and moved.file_start_s == D("16.4")
    assert moved.start_s - measured.start_s == D(4)  # her slot moved 4 s, the child follows


# ── Resolution and states ─────────────────────────────────────────────────────────────────


def test_resolution_cues_block_partial_none():
    c1, c2 = _c(1, 0, 10), _c(2, 10, 20)
    t1, t2, tb = _t(cue_id=c1.id, active=True), _t(cue_id=c2.id, active=True), _t(active=True)
    assert voice_cues.resolve_block([c1, c2], {c1.id: t1, c2.id: t2}, tb).kind == "cues"
    assert voice_cues.resolve_block([c1, c2], {c1.id: t1}, tb).kind == "block"
    partial = voice_cues.resolve_block([c1, c2], {c1.id: t1}, None)
    assert partial.kind == "partial" and partial.missing == (c2.id,)
    assert voice_cues.resolve_block([c1, c2], {}, None).kind == "none"
    assert voice_cues.resolve_block([c1], {}, tb).kind == "block"  # today's case


def test_cue_state_priority():
    f = voice_cues.cue_state
    assert f(retake_request="again", chosen=True, has_takes=True, has_block_take=True) == "retake"
    assert f(retake_request=None, chosen=True, has_takes=True, has_block_take=True) == "chosen"
    assert f(retake_request=None, chosen=False, has_takes=True, has_block_take=True) == "recorded"
    assert f(retake_request=None, chosen=False, has_takes=False, has_block_take=True) == (
        "block_take"
    )
    assert f(retake_request=None, chosen=False, has_takes=False, has_block_take=False) == "empty"


def test_needs_review_tolerance_is_one_frame():
    t = _t(slot_offset_s=D(-1), capture={"hole_duration_s": 20})
    assert not voice_cues.needs_review(t, D(20), 25)
    assert not voice_cues.needs_review(t, D("20.039"), 25)  # inside 40 ms
    assert voice_cues.needs_review(t, D("21.2"), 25)  # longer
    assert voice_cues.needs_review(t, D("18.8"), 25)  # shorter
    assert not voice_cues.needs_review(_t(capture={"hole_duration_s": 20}), D(30), 25)  # no offset
    assert not voice_cues.needs_review(
        _t(placement="rule", slot_offset_s=D(-1), capture={"hole_duration_s": 20}), D(30), 25
    )
    assert not voice_cues.needs_review(_t(slot_offset_s=D(-1)), D(30), 25)  # nothing saved


# ── Plan of a block ───────────────────────────────────────────────────────────────────────


def test_plan_block_one_cue_block_take_is_todays_behaviour():
    cue = _c(1, 0, 40)
    take = _t(active=True, duration_s=D(8))
    plan = voice_cues.plan_block(7, "x" * 40, None, HOLE, [cue], [take])
    assert plan.resolution.kind == "block"
    (clip,) = plan.clips
    assert clip.placed.start_s == audio.place_voice(HOLE[0], HOLE[1], D(8), None)
    assert plan.states[cue.id] == "block_take"
    assert plan.warnings == ()


def test_plan_block_partial_warns_per_cue_without_filling_the_gap():
    c1, c2 = _c(1, 0, 20), _c(2, 20, 40)
    t1 = _t(cue_id=c1.id, active=True, slot_offset_s=D(0), duration_s=D(4))
    plan = voice_cues.plan_block(7, "x" * 40, None, HOLE, [c1, c2], [t1])
    assert plan.resolution.kind == "partial"
    assert len(plan.clips) == 1 and "V7.2 has no take" in plan.warnings


def test_plan_block_flags_a_text_change_and_review():
    c = _c(1, 0, 10)
    c2 = _c(2, 10, 20)
    t1 = _t(
        cue_id=c.id,
        active=True,
        slot_offset_s=D(0),
        duration_s=D(3),
        number=4,
        capture={"hole_duration_s": 10},
    )
    t2 = _t(cue_id=c2.id, active=True, slot_offset_s=D(5), duration_s=D(3), number=1)
    plan = voice_cues.plan_block(7, "x" * 30, None, HOLE, [c, c2], [t1, t2])
    assert any("text changed" in w for w in plan.warnings)
    assert any("V7.1 take 4" in w for w in plan.warnings)  # hole 20 s now, 10 s when recorded


def test_plan_block_punch_child_follows_its_parent():
    c = _c(1, 0, 40)
    parent = _t(cue_id=c.id, active=True, slot_offset_s=D(-1), number=2, duration_s=D(8))
    child = _t(
        cue_id=c.id,
        parent_id=parent.id,
        punch_in_s=D(3),
        punch_out_s=D(4),
        duration_s=D(1),
        placement="rule",
    )
    plan = voice_cues.plan_block(7, "x" * 40, None, HOLE, [c], [parent, child])
    assert [x.take.id for x in plan.clips] == [parent.id, child.id]
    assert plan.states[c.id] == "chosen"  # a child never counts as a take of its own


# ── Ducking and beeps ────────────────────────────────────────────────────────────────────────


def test_ducking_merges_gaps_shorter_than_the_ramp():
    ramp = D(3)
    close = voice_cues.merge_voice_windows([(D(10), D(15)), (D("16.2"), D(20))], ramp)
    assert close == [(D(10), D(20))]  # 1.2 s gap: one duck
    far = voice_cues.merge_voice_windows([(D(10), D(15)), (D(18), D(20))], ramp)
    assert far == [(D(10), D(15)), (D(18), D(20))]  # 3 s gap: two ducks
    assert voice_cues.merge_voice_windows([(D(1), D(9)), (D(2), D(3))], ramp) == [(D(1), D(9))]


def test_timeline_view_ducks_once_between_two_close_cues():
    mix = audio.MixT()
    shots = [audio.ShotT("1.1", D(10), D(30), voice_order=7)]
    c1, c2 = _c(1, 0, 20), _c(2, 20, 40)

    def block(gap: str) -> audio.BlockT:
        a = _t(cue_id=c1.id, active=True, slot_offset_s=D(0), duration_s=D(5), number=1)
        b = _t(
            cue_id=c2.id,
            active=True,
            slot_offset_s=D(5) + D(gap),
            duration_s=D(5),
            number=1,
        )
        return audio.BlockT(id=uuid.uuid4(), order=7, text="x" * 40, takes=(a, b), cues=(c1, c2))

    _, ducks = audio.voice_blocks_view([block("1.2")], shots, mix)
    assert len(ducks) == 1 and ducks[0]["start_s"] == 10.0 and ducks[0]["end_s"] == 21.2
    _, ducks = audio.voice_blocks_view([block("3.5")], shots, mix)
    assert len(ducks) == 2


def test_beeps_and_preroll():
    assert voice_cues.beep_times(100.0) == [97.0, 98.0, 99.0]  # voice enters on the 4th beat
    assert voice_cues.beep_times(10.0, count=2, spacing_s=0.5) == [9.0, 9.5]
    assert voice_cues.preroll_start(100.0) == 95.0
