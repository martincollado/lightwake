# SPDX-License-Identifier: AGPL-3.0-or-later
"""The guided chain: pure rules over facts, plus the fixture through a real database."""

from dataclasses import replace
from decimal import Decimal

from lightwake_domain import exchange
from lightwake_domain.enums import ProjectKind, RealityStatus, ShootStatus, Stage
from lightwake_domain.services import chain as svc
from lightwake_domain.services.chain import (
    ChainFacts,
    ItemKey,
    LocationFact,
    PartFact,
    PermitFact,
    ShotFact,
    StageStatus,
    VoiceBlockFact,
    compute_chain,
)

D = Decimal


def stage(chain: svc.Chain, s: Stage) -> svc.StageState:
    return next(x for x in chain.stages if x.stage == s)


def keys(chain: svc.Chain, s: Stage, *, blocking_only: bool = True) -> list[ItemKey]:
    return [i.key for i in stage(chain, s).items if i.blocking or not blocking_only]


def shot(code: str, **kw) -> ShotFact:
    part, _ = code.split(".")
    base = {"what": "algo", "start_s": D(0), "end_s": D(5), "reality": RealityStatus.SAFE}
    return ShotFact(code=code, part_order=int(part), **{**base, **kw})


def full_video() -> ChainFacts:
    """Everything done except the shoot itself."""
    return ChainFacts(
        title="T",
        kind=ProjectKind.VIDEO,
        angle="a",
        contrasts=("x",),
        frame_style="style",
        target_duration_s=D(10),
        has_visual_bible=True,
        parts=(PartFact(1, D(0)), PartFact(2, D(5))),
        shots=(shot("1.1", has_frame=True), shot("2.1", start_s=D(5), end_s=D(10), has_frame=True)),
        voice_blocks=(VoiceBlockFact("V1", "texto", "autor", True),),
        locations=(LocationFact("Sitio", True),),
        sound_cue_count=2,
        package_statuses=("done",),
        guide_statuses=("done",),
    )


def test_empty_project_is_not_started_everywhere_and_starts_at_vision():
    c = compute_chain(ChainFacts(title="T", kind=ProjectKind.VIDEO))
    assert c.total == 11
    assert [s.status for s in c.stages] == [StageStatus.NOT_STARTED] * 11
    assert c.current == Stage.VISION
    assert c.done_count == 0
    # "every shot has X" must not be vacuously true
    for s in (Stage.REALITY, Stage.FRAMES, Stage.SHOOT):
        assert stage(c, s).status == StageStatus.NOT_STARTED


def test_video_with_everything_but_the_shoot():
    c = compute_chain(full_video())
    assert c.current == Stage.SHOOT
    assert c.done_count == c.total - 1
    assert stage(c, Stage.SHOOT).missing_count == 2


def test_all_done_has_no_current_stage():
    shots = tuple(replace(s, shoot_status=ShootStatus.SHOT) for s in full_video().shots)
    c = compute_chain(replace(full_video(), shots=shots))
    assert c.current is None
    assert c.done_count == c.total


def test_vision_needs_the_idea_and_contrasts_are_only_advice():
    f = replace(full_video(), angle=None, contrasts=())
    c = compute_chain(f)
    assert keys(c, Stage.VISION) == [ItemKey.VISION_NO_ANGLE]  # blocking ones only
    assert stage(c, Stage.VISION).status == StageStatus.NOT_STARTED
    assert [i.link for i in stage(c, Stage.VISION).items] == ["textos#idea", ""]
    c = compute_chain(replace(f, angle="a"))
    assert stage(c, Stage.VISION).status == StageStatus.DONE
    assert [(i.key, i.blocking) for i in stage(c, Stage.VISION).items] == [
        (ItemKey.VISION_NO_CONTRASTS, False)
    ]


def test_style_bible_is_advice_not_a_blocker():
    c = compute_chain(replace(full_video(), has_visual_bible=False))
    assert stage(c, Stage.STYLE).status == StageStatus.DONE
    assert keys(c, Stage.STYLE, blocking_only=False) == [ItemKey.STYLE_NO_VISUAL_BIBLE]
    assert stage(c, Stage.STYLE).missing_count == 0


def test_texts_need_text_in_every_block():
    blocks = (VoiceBlockFact("V1", " ", "a"), VoiceBlockFact("V2", "t", "a"))
    c = compute_chain(replace(full_video(), voice_blocks=blocks))
    assert keys(c, Stage.TEXTS) == [ItemKey.TEXTS_VOICE_BLOCK_INCOMPLETE]
    assert stage(c, Stage.TEXTS).items[0].params == {"code": "V1"}
    assert stage(c, Stage.TEXTS).status == StageStatus.IN_PROGRESS


def test_a_missing_author_is_advice_not_a_blocker():
    blocks = (VoiceBlockFact("V1", "t", None), VoiceBlockFact("V2", "t", "a"))
    c = compute_chain(replace(full_video(), voice_blocks=blocks))
    assert stage(c, Stage.TEXTS).status == StageStatus.DONE
    assert stage(c, Stage.TEXTS).missing_count == 0
    assert keys(c, Stage.TEXTS, blocking_only=False) == [ItemKey.TEXTS_VOICE_BLOCK_WITHOUT_AUTHOR]


def test_parts_timings_and_target_duration():
    f = replace(full_video(), parts=(PartFact(1, None), PartFact(2, D(5))), target_duration_s=None)
    assert keys(compute_chain(f), Stage.PARTS) == [
        ItemKey.PARTS_PART_WITHOUT_START,
        ItemKey.PARTS_NO_TARGET_DURATION,
    ]
    over = compute_chain(replace(full_video(), target_duration_s=D(8)))
    assert keys(over, Stage.PARTS) == [ItemKey.PARTS_OVER_TARGET]
    within = compute_chain(replace(full_video(), target_duration_s=D("9.8")))
    assert stage(within, Stage.PARTS).status == StageStatus.DONE  # inside the tolerance


def test_shots_need_what_times_and_every_part_covered():
    f = replace(
        full_video(),
        parts=(PartFact(1, D(0)), PartFact(2, D(5)), PartFact(3, D(9))),
        shots=(shot("1.1", what=" "), shot("2.1", end_s=None)),
    )
    c = compute_chain(f)
    assert keys(c, Stage.SHOTS) == [
        ItemKey.SHOTS_PART_WITHOUT_SHOTS,
        ItemKey.SHOTS_SHOT_WITHOUT_WHAT,
        ItemKey.SHOTS_SHOT_WITHOUT_TIMES,
    ]
    assert stage(c, Stage.SHOTS).items[0].params == {"part": 3}


def test_reality_blocks_on_to_check_but_coordinates_are_advice():
    f = replace(
        full_video(),
        shots=(
            shot("1.1", reality=RealityStatus.TO_CHECK),
            shot("2.1", reality=RealityStatus.CHANGED),
        ),
        locations=(LocationFact("Sitio", False), LocationFact("Piso", False, interior=True)),
        permits=(PermitFact("Ayto", True),),
    )
    r = stage(compute_chain(f), Stage.REALITY)
    assert (r.status, r.missing_count) == (StageStatus.IN_PROGRESS, 1)
    assert [i.key for i in r.items if not i.blocking] == [
        ItemKey.REALITY_LOCATION_WITHOUT_COORDS,
        ItemKey.REALITY_PERMIT_NOT_REQUESTED,
    ]
    assert {s.key.value: s.value for s in r.stats}["reality_to_check"] == 1
    # the indoor one is neither an item above nor part of the count
    assert [s.total for s in r.stats if s.key.value == "locations_with_coords"] == [1]
    safe = tuple(replace(s, reality=RealityStatus.SAFE) for s in f.shots)
    assert stage(compute_chain(replace(f, shots=safe)), Stage.REALITY).status == StageStatus.DONE


def test_fresh_shots_are_to_check_so_reality_is_not_started():
    f = ChainFacts(
        title="T", kind=ProjectKind.VIDEO, shots=(shot("1.1", reality=RealityStatus.TO_CHECK),)
    )
    assert stage(compute_chain(f), Stage.REALITY).status == StageStatus.NOT_STARTED


def test_frames_sound_animatic_and_guide():
    f = replace(
        full_video(),
        shots=(shot("1.1", has_frame=True), shot("2.1")),
        voice_blocks=(VoiceBlockFact("V1", "t", "a", False), VoiceBlockFact("V2", "t", "a", True)),
        sound_cue_count=0,
        package_statuses=("pending",),
        guide_statuses=(),
    )
    c = compute_chain(f)
    assert keys(c, Stage.FRAMES) == [ItemKey.FRAMES_SHOT_WITHOUT_FRAME]
    assert stage(c, Stage.FRAMES).status == StageStatus.IN_PROGRESS
    assert keys(c, Stage.SOUND) == [ItemKey.SOUND_VOICE_BLOCK_WITHOUT_TAKE, ItemKey.SOUND_NO_CUES]
    assert keys(c, Stage.ANIMATIC) == [ItemKey.ANIMATIC_PACKAGE_PENDING]
    assert stage(c, Stage.ANIMATIC).status == StageStatus.IN_PROGRESS
    assert keys(c, Stage.GUIDE) == [ItemKey.GUIDE_NO_EXPORT]
    assert stage(c, Stage.GUIDE).status == StageStatus.NOT_STARTED


def test_a_failed_export_is_not_in_progress():
    c = compute_chain(
        replace(full_video(), guide_statuses=("failed",), package_statuses=("running",))
    )
    assert keys(c, Stage.GUIDE) == [ItemKey.GUIDE_NO_EXPORT]
    assert keys(c, Stage.ANIMATIC) == [ItemKey.ANIMATIC_PACKAGE_PENDING]


def test_photo_skips_video_only_stages_and_timings():
    f = ChainFacts(
        title="T",
        kind=ProjectKind.PHOTO,
        angle="a",
        contrasts=("x",),
        frame_style="s",
        parts=(PartFact(1),),
        shots=(ShotFact("1.1", 1, what="foto", reality=RealityStatus.SAFE, has_frame=True),),
        guide_statuses=("done",),
    )
    c = compute_chain(f)
    assert [s.stage for s in c.stages] == [
        Stage.VISION,
        Stage.STYLE,
        Stage.PARTS,
        Stage.SHOTS,
        Stage.REALITY,
        Stage.FRAMES,
        Stage.GUIDE,
        Stage.SHOOT,
    ]
    assert c.total == 8
    assert c.current == Stage.SHOOT
    assert c.stages[-1].number == 11  # numbers keep the spec's order


def test_prompt_carries_title_count_and_first_codes():
    shots = tuple(shot(f"1.{n}", reality=RealityStatus.TO_CHECK) for n in range(1, 9))
    c = compute_chain(replace(full_video(), shots=shots))
    p = stage(c, Stage.REALITY).prompt
    assert p.key == "prompt_reality"
    assert p.params == {"title": "T", "n": 8, "codes": "1.1, 1.2, 1.3, 1.4, 1.5, 1.6…"}


def test_every_stage_has_a_rule():
    assert set(svc.RULES) == set(Stage)


# ── Through the database ────────────────────────────────────────────────────


async def test_fixture_through_the_database(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        c = await svc.get_chain(s, owner, project.slug)
    assert c.total == 11
    # imported shots carry text, times and reality, but no angle: the chain starts at vision
    assert c.current == Stage.VISION
    assert stage(c, Stage.STYLE).status == StageStatus.DONE
    assert stage(c, Stage.PARTS).status == StageStatus.DONE
    assert stage(c, Stage.SHOTS).status == StageStatus.DONE
    reality = stage(c, Stage.REALITY)
    assert reality.status == StageStatus.IN_PROGRESS
    assert [i.params["code"] for i in reality.items if i.blocking] == ["1.3"]
    assert stage(c, Stage.FRAMES).missing_count == 5
    assert stage(c, Stage.SHOOT).status == StageStatus.NOT_STARTED
    # blocks exist but no author was recorded
    assert stage(c, Stage.TEXTS).status == StageStatus.IN_PROGRESS
