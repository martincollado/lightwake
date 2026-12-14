# SPDX-License-Identifier: AGPL-3.0-or-later
"""The sound panel's backend: the voice trim, the head/tail check and its fixes, deleting takes and
AI voice becoming a take (invented example project, fake providers, real PostgreSQL)."""

from decimal import Decimal
import uuid

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lightwake_domain import audio, exchange, guide_mix, voice_cues
from lightwake_domain.ai.generators import FakeGenerator
from lightwake_domain.db import bind_workspace
from lightwake_domain.enums import Role
from lightwake_domain.errors import (
    ForbiddenError,
    NoMusicToCoverError,
    NothingSoundsError,
)
from lightwake_domain.persistence.models import (
    Asset,
    Generation,
    Job,
    MusicSegment,
    Project,
    VoiceTake,
)
from lightwake_domain.schemas import VoiceBlockIn
from lightwake_domain.services import audio as audio_svc
from lightwake_domain.services import generations as g
from lightwake_domain.services import projects as projects_svc
from lightwake_domain.services import runner_packages, studio
from lightwake_domain.services.audio import MusicPieceIn, MusicSegmentIn
from lightwake_domain.services.studio import RecordedTakeIn
from lightwake_domain.storage import LocalStorage

D = Decimal
TEXT = "Aquí estaba el faro, y la lluvia golpeaba el cristal. Después se hizo el silencio."
SPLIT = TEXT.index("Después")


def _take(**kw) -> voice_cues.TakeP:
    base = {"id": uuid.uuid4(), "voice": "Ana", "duration_s": D("3.7"), "capture": {"preroll_s": 4}}
    return voice_cues.TakeP(**{**base, **kw})


# ── 1. The voice window (pure) ─────────────────────────────────────────────────────────────────


def test_a_take_plays_its_speech_window_plus_a_handle_not_the_preroll():
    take = _take(speech_start_s=D("4.2"), speech_end_s=D("7.9"))
    placed = voice_cues.Placed(D(11), D("15.2"), D("18.9"), "measured")
    w = voice_cues.voice_source_window(placed, take)
    assert (w.src_in_s, w.length_s) == (D("4.12"), D("3.86"))
    assert (w.fade_in_s, w.fade_out_s) == (D("0.01"), D("0.01"))


def test_without_a_measured_window_it_falls_back_to_preroll_plus_duration():
    take = _take()  # preroll 4 s, voice 3.7 s, nothing measured
    placed = voice_cues.place_take(take, (D(12), D(30)), None)
    w = voice_cues.voice_source_window(placed, take)
    assert (w.src_in_s, w.length_s) == (D("3.92"), D("3.86"))


def test_the_window_is_clamped_to_the_file_and_never_starts_before_it():
    take = _take(speech_start_s=D("0.03"), speech_end_s=D("2.0"), file_duration_s=D("2.05"))
    placed = voice_cues.Placed(D(10), D("10.03"), D(12), "rule")
    w = voice_cues.voice_source_window(placed, take)
    assert (w.src_in_s, w.length_s) == (D(0), D("2.05"))


def test_a_punch_in_plays_exactly_its_range():
    child = _take(parent_id=uuid.uuid4(), punch_in_s=D(5), punch_out_s=D(6))
    placed = voice_cues.Placed(D(20), D(21), D(22), "measured")  # file starts 1 s before the range
    w = voice_cues.voice_source_window(placed, child)
    assert (w.src_in_s, w.length_s) == (D(1), D(1))


# ── The mix uses it ────────────────────────────────────────────────────────────────────────────


async def _project(s, actor, example_v0):
    project = await exchange.import_v0(s, actor, example_v0)
    await projects_svc.upsert_voice_blocks(
        s, actor, project.slug, [VoiceBlockIn(code="V1", text=TEXT)]
    )
    return project


def _asset(project, kind="voice", duration=None) -> Asset:
    return Asset(
        workspace_id=project.workspace_id,
        project_id=project.id,
        kind=kind,
        storage="object",
        key=f"{project.workspace_id}/{kind}/{uuid.uuid4()}.wav",
        mime="audio/wav",
        bytes=10,
        original_name="t.wav",
        duration_s=duration,
    )


async def _record(s, actor, project, code, *, offset="-1", **kw) -> VoiceTake:
    asset = _asset(project)
    s.add(asset)
    await s.flush()
    return await studio.add_recorded_take(
        s,
        actor,
        project.slug,
        code,
        RecordedTakeIn(
            asset_id=asset.id,
            voice="Ana",
            duration_s=D(4),
            slot_offset_s=D(offset),
            capture={"hole_duration_s": 18, "preroll_s": 4},
            **kw,
        ),
    )


async def test_the_view_the_mix_and_the_manifest_play_the_same_window(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        take = await _record(s, owner, project, "V1.1")
        take.speech_start_s, take.speech_end_s = D("4.2"), D("7.9")
        await s.flush()
        view = await audio_svc.timeline(s, owner, project.slug)
        [clip] = next(b for b in view["voice"] if b["code"] == "V1")["clips"]
        assert clip["file_start_s"] == 11.0 and clip["start_s"] == 15.2
        assert (clip["src_in_s"], clip["src_length_s"], clip["play_start_s"]) == (4.12, 3.86, 15.12)
        assert (clip["fade_in_s"], clip["fade_out_s"]) == (0.01, 0.01)

        sources = {
            clip["asset_id"]: guide_mix.Source(read_id=clip["asset_id"], sha256="ab", lufs=-16.0)
        }
        plan = guide_mix.build_plan(view, sources, 40.0)
        [event] = plan.lane(guide_mix.LANE_VOICE)
        assert event.start_s == pytest.approx(15.12)
        assert event.src_in_s == pytest.approx(4.12)
        assert event.length_s == pytest.approx(3.86)
        assert (event.fade_in_s, event.fade_out_s) == (0.01, 0.01)
        assert "atrim=start=4.12:end=7.98" in guide_mix.build_graph(plan)[0]
        # the ducking follows the voice window, not the file
        assert plan.voices[0][:2] == pytest.approx((15.2, 18.9))

        manifest = await runner_packages.build_manifest(
            s, owner, project.slug, package_id=str(uuid.uuid4())
        )
        [mc] = next(b for b in manifest["voice_blocks"] if b["code"] == "V1")["clips"]
        assert (mc["src_in_s"], mc["src_length_s"]) == (4.12, 3.86)

        otio = runner_packages_otio(manifest)
        assert otio  # the OTIO export reads the same fields (see below)


def runner_packages_otio(manifest):
    from lightwake_domain import otio

    doc = otio.to_otio(manifest)
    clips = [
        c
        for tr in doc["tracks"]["children"]
        for c in tr["children"]
        if c.get("metadata", {}).get("lightwake", {}).get("kind") == "voice"
    ]
    assert clips
    rng = clips[0]["source_range"]
    assert rng["start_time"]["value"] > 0  # not the whole file from its first sample
    return clips


async def test_a_punched_mother_keeps_her_mutes_relative_to_the_trimmed_start(
    scope, owner, example_v0
):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        mother = await _record(s, owner, project, "V1.1")
        mother.speech_start_s, mother.speech_end_s = D("4.2"), D("7.9")
        await _record(
            s, owner, project, "V1.1", punch_of_take_id=mother.id, punch_in_s=D(5), punch_out_s=D(6)
        )
        await s.flush()
        view = await audio_svc.timeline(s, owner, project.slug)
        clips = next(b for b in view["voice"] if b["code"] == "V1")["clips"]
        sources = {c["asset_id"]: guide_mix.Source(c["asset_id"], "ab") for c in clips}
        plan = guide_mix.build_plan(view, sources, 40.0)
        mom = next(e for e in plan.lane(guide_mix.LANE_VOICE) if not e.label.endswith("*"))
        # the punch is at file seconds 5..6 relative to her file; her event starts at 4.12
        assert mom.src_in_s == pytest.approx(4.12)
        assert mom.mute == (pytest.approx((0.88, 1.88)),)


# ── 2. Head and tail silence ───────────────────────────────────────────────────────────────────


def _view(voice=(), music=(), cues=()):
    return {
        "voice": [
            {
                "code": "V1",
                "alternative_of": None,
                "clips": [{"asset_id": "a", "start_s": a, "end_s": b} for a, b in voice],
            }
        ],
        "music": {
            "segments": [{"id": f"g{i}", "asset_id": "m"} for i, _ in enumerate(music)],
            "audible": [
                {"segment_id": f"g{i}", "start_s": a, "end_s": b} for i, (a, b) in enumerate(music)
            ],
        },
        "cues": [
            {"asset_id": "c" if has else None, "start_s": a, "end_s": b} for a, b, has in cues
        ],
    }


def test_edge_report_measures_head_and_tail_and_warns_from_half_a_second():
    r = audio.edge_report(_view(voice=[(2, 10)], music=[(1.5, 20)]), 25)
    assert (r["first_sound_s"], r["last_sound_s"]) == (1.5, 20.0)
    assert (r["head_silence_s"], r["tail_silence_s"]) == (1.5, 5.0)
    assert [(w["code"], w["seconds"]) for w in r["warnings"]] == [
        ("mix.head_silence", 1.5),
        ("mix.tail_silence", 5.0),
    ]
    quiet = audio.edge_report(_view(voice=[(0.3, 9.8)]), 10)
    assert quiet["warnings"] == []


def test_edge_report_counts_the_voice_through_its_tail_handle():
    view = _view(voice=[(2, 10)])
    view["voice"][0]["clips"][0].update(play_start_s=1.92, src_length_s=8.16)
    r = audio.edge_report(view, 25)
    assert (r["first_sound_s"], r["last_sound_s"]) == (1.92, 10.08)


def test_edge_report_ignores_what_has_no_file_and_what_lies_past_the_end():
    r = audio.edge_report(_view(voice=[(4, 6)], cues=[(0, 3, False), (7, 99, True)]), 10)
    assert (r["first_sound_s"], r["last_sound_s"]) == (4.0, 10.0)
    assert audio.edge_report(_view(cues=[(0, 3, False)]), 10) is None


async def _music(s, actor, project, *, start, src=(0, 20), duration=60):
    asset = _asset(project, "music", D(duration))
    s.add(asset)
    await s.flush()
    await audio_svc.upsert_music(
        s,
        actor,
        project.slug,
        [
            MusicPieceIn(
                name="Theme",
                asset_id=asset.id,
                segments=[
                    MusicSegmentIn(
                        source_start_s=D(src[0]), source_end_s=D(src[1]), start_s=D(start)
                    )
                ],
            )
        ],
    )


async def _segment(s, project):
    return (await s.execute(select(MusicSegment))).scalars().one()


async def test_the_timeline_reports_head_and_tail_silence(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        project.content_end_s = D(40)
        await _music(s, owner, project, start=3, src=(0, 20))
        check = (await audio_svc.timeline(s, owner, project.slug))["mix_check"]
        assert (check["head_silence_s"], check["tail_silence_s"]) == (3.0, 17.0)
        assert {w["code"] for w in check["warnings"]} == {"mix.head_silence", "mix.tail_silence"}


async def test_cover_with_music_grows_the_ends_and_is_idempotent(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        project.content_end_s = D(40)
        await _music(s, owner, project, start=3, src=(10, 30))
        out = await audio_svc.cover_with_music(s, owner, project.slug)
        seg = await _segment(s, project)
        # head: 3 s more of the source before it, same audio at the same time; tail: 17 s more
        assert (seg.start_s, seg.source_start_s, seg.source_end_s) == (D(0), D(7), D(47))
        assert seg.fade_in_s >= 1 and seg.fade_out_s >= 2
        assert out["mix_check"]["warnings"] == []
        again = await audio_svc.cover_with_music(s, owner, project.slug)
        assert again["changed"] == {}


async def test_cover_with_music_starts_at_zero_when_the_file_has_nothing_before(
    scope, owner, example_v0
):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        project.content_end_s = D(30)
        await _music(s, owner, project, start=5, src=(0, 20), duration=25)
        await audio_svc.cover_with_music(s, owner, project.slug, tail=False)
        seg = await _segment(s, project)
        assert (seg.start_s, seg.source_start_s, seg.source_end_s) == (D(0), D(0), D(25))  # capped


async def test_cover_with_music_shrinks_the_fades_of_a_short_segment(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        project.content_end_s = D(40)
        await _music(s, owner, project, start=3, src=(0, 1), duration=Decimal("1.2"))
        await audio_svc.cover_with_music(s, owner, project.slug)  # 3 s of fades on 1.2 s: no error
        seg = await _segment(s, project)
        assert seg.fade_in_s + seg.fade_out_s <= seg.source_end_s - seg.source_start_s
        assert seg.fade_in_s > 0 and seg.fade_out_s > 0


async def test_cover_with_music_refuses_without_music(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        with pytest.raises(NoMusicToCoverError):
            await audio_svc.cover_with_music(s, owner, project.slug)


async def test_trim_to_content_sets_the_guide_duration_to_the_last_audible_second(
    scope, owner, example_v0
):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        project.content_end_s = D(40)
        await _music(s, owner, project, start=2, src=(0, 20))
        out = await audio_svc.trim_to_content(s, owner, project.slug)
        assert out["duration_s"] == 22.0 and out["previous_duration_s"] == 40.0
        assert out["head_silence_s"] == 2.0  # reported, nothing shifted
        assert (await s.get(Project, project.id)).content_end_s == D(22)
        assert (await audio_svc.trim_to_content(s, owner, project.slug))["duration_s"] == 22.0


async def test_trim_to_content_needs_something_that_sounds(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        with pytest.raises(NothingSoundsError):
            await audio_svc.trim_to_content(s, owner, project.slug)


async def test_mix_fixes_need_the_editor_role(scope, owner, example_v0, engines):
    from lightwake_domain.testing import add_member

    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        viewer = await add_member(
            engines[0], owner.workspace_id, "u-viewer-mix", Role.VIEWER, projects=[project.id]
        )
    async with scope(viewer) as s:
        with pytest.raises(ForbiddenError):
            await audio_svc.cover_with_music(s, viewer, project.slug)
        with pytest.raises(ForbiddenError):
            await audio_svc.trim_to_content(s, viewer, project.slug)


# ── 3. Deleting takes ──────────────────────────────────────────────────────────────────────────


async def test_deleting_the_chosen_take_promotes_the_latest_remaining(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        t1, t2, t3 = [await _record(s, owner, project, "V1.1") for _ in range(3)]
        assert (t1.active, t2.active, t3.active) == (True, False, False)
        out = await studio.delete_voice_takes(s, owner, project.slug, [t1.id])
        assert out["deleted"] == [str(t1.id)] and out["missing"] == []
        assert out["promoted"][0]["take_id"] == str(t3.id)
        view = await studio.studio_view(s, owner, project.slug)
        cue = next(b for b in view["blocks"] if b["code"] == "V1")["cues"][0]
        assert [(t["number"], t["active"]) for t in cue["takes"]] == [(2, False), (3, True)]


async def test_deleting_a_take_that_is_not_chosen_changes_nothing_else(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        t1, t2 = [await _record(s, owner, project, "V1.1") for _ in range(2)]
        out = await studio.delete_voice_takes(s, owner, project.slug, [t2.id])
        assert out["promoted"] == []
        assert (await s.get(VoiceTake, t1.id)).active is True


async def test_deleting_the_last_take_leaves_the_cue_not_recorded(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        t1 = await _record(s, owner, project, "V1.1")
        asset_id = t1.asset_id
        await studio.delete_voice_takes(s, owner, project.slug, [t1.id])
        view = await studio.studio_view(s, owner, project.slug)
        cue = next(b for b in view["blocks"] if b["code"] == "V1")["cues"][0]
        assert cue["state"] == "empty" and cue["takes"] == []
        assert await s.get(Asset, asset_id) is not None  # the file stays


async def test_deleting_a_take_takes_its_punch_ins_and_is_idempotent(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        mother = await _record(s, owner, project, "V1.1")
        punch = await _record(
            s, owner, project, "V1.1", punch_of_take_id=mother.id, punch_in_s=D(5), punch_out_s=D(6)
        )
        out = await studio.delete_voice_takes(s, owner, project.slug, [mother.id])
        assert out["cascade"] == {"punch_ins": 1}
        assert await s.scalar(select(VoiceTake).where(VoiceTake.id == punch.id)) is None
        ghost = uuid.uuid4()
        again = await studio.delete_voice_takes(s, owner, project.slug, [mother.id, ghost])
        assert again["deleted"] == [] and again["missing"] == [str(mother.id), str(ghost)]


async def test_deleting_block_takes_promotes_within_the_block(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        a1, a2 = [_asset(project), _asset(project)]
        s.add_all([a1, a2])
        await s.flush()
        b1 = await audio_svc.add_voice_take(
            s,
            owner,
            project.slug,
            "V2",
            audio_svc.VoiceTakeIn(asset_id=a1.id, voice="Ana", duration_s=D(3)),
        )
        b2 = await audio_svc.add_voice_take(
            s,
            owner,
            project.slug,
            "V2",
            audio_svc.VoiceTakeIn(asset_id=a2.id, voice="Ana", duration_s=D(3)),
        )
        assert b1.active and not b2.active
        out = await studio.delete_voice_takes(s, owner, project.slug, [b1.id])
        assert out["promoted"][0]["take_id"] == str(b2.id)


async def test_deleting_takes_needs_the_editor_role_and_keeps_workspaces_apart(
    scope, owner, stranger, example_v0, engines
):
    from lightwake_domain.testing import add_member

    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        t1 = await _record(s, owner, project, "V1.1")
        viewer = await add_member(
            engines[0], owner.workspace_id, "u-viewer-del", Role.VIEWER, projects=[project.id]
        )
    async with scope(viewer) as s:
        with pytest.raises(ForbiddenError):
            await studio.delete_voice_takes(s, viewer, project.slug, [t1.id])
    async with scope(stranger) as s:
        with pytest.raises(Exception) as err:  # not found: the project is invisible to them
            await studio.delete_voice_takes(s, stranger, project.slug, [t1.id])
        assert "not_found" in getattr(err.value, "code", "not_found")
    async with scope(owner) as s:
        assert await s.get(VoiceTake, t1.id) is not None


# ── 4. An AI voice becomes a take ──────────────────────────────────────────────────────────────

VOICE = FakeGenerator("voice", provider="elevenlabs")


async def _run_voice(engines, owner, scope, slug, target, tmp_path):
    async with scope(owner) as s:
        gen = await g.budget(
            s,
            owner,
            "voice",
            target,
            {"text": "Hola", "voice_id": "abc123"},
            VOICE,
            project_ref=slug,
        )
        await g.approve(s, owner, gen.id, managed=())
        gid = gen.id
    _, app = engines
    factory = async_sessionmaker(app, expire_on_commit=False)

    async def make(_gen):
        return VOICE

    async with AsyncSession(app, expire_on_commit=False) as s, s.begin():
        await bind_workspace(s, owner.workspace_id)
        return await g.execute(s, owner, LocalStorage(tmp_path), gid, make, factory)


async def test_a_finished_voice_generation_becomes_a_take_of_its_cue(
    scope, owner, engines, example_v0, tmp_path
):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        await studio.split_cue(s, owner, project.slug, "V1", SPLIT)
        view = await studio.studio_view(s, owner, project.slug)
        cue = next(b for b in view["blocks"] if b["code"] == "V1")["cues"][1]
        slug, cue_id = project.slug, cue["id"]
    gen, asset = await _run_voice(
        engines, owner, scope, slug, {"cue_id": cue_id, "voice": "Narrador"}, tmp_path
    )
    async with scope(owner) as s:
        take = (
            await s.execute(select(VoiceTake).where(VoiceTake.generation_id == gen.id))
        ).scalar_one()
        assert (take.source, take.placement, take.take_number) == ("generated", "rule", 1)
        assert (take.voice, take.active, str(take.cue_id)) == ("Narrador", True, cue_id)
        assert take.asset_id == asset.id
        jobs = (
            (await s.execute(select(Job).where(Job.kind == "measure_voice_take"))).scalars().all()
        )
        assert [j.payload["take_id"] for j in jobs] == [str(take.id)]
        # the studio lists it with where it came from, and it lands on the cue's TC
        view = await studio.studio_view(s, owner, slug)
        [t] = next(b for b in view["blocks"] if b["code"] == "V1")["cues"][1]["takes"]
        assert (t["source"], t["generation_id"]) == ("generated", str(gen.id))
        assert t["placed"]["start_s"] == view["blocks"][0]["cues"][1]["tc_in_s"]
        # a second generation for the same cue does not steal the chosen one
        # (and the link is idempotent per generation)
        again = await audio_svc.link_generated(s, owner, await s.get(Generation, gen.id), asset)
        assert again["take_id"] == str(take.id)
        assert (
            await s.scalar(select(VoiceTake).where(VoiceTake.generation_id == gen.id).limit(1))
        ) is not None
    gen2, _ = await _run_voice(engines, owner, scope, slug, {"cue_id": cue_id}, tmp_path)
    async with scope(owner) as s:
        second = (
            await s.execute(select(VoiceTake).where(VoiceTake.generation_id == gen2.id))
        ).scalar_one()
        assert (second.take_number, second.active) == (2, False)
        n = len((await s.execute(select(VoiceTake))).scalars().all())
        assert n == 2


async def test_a_deleted_generated_take_is_not_linked_again(
    scope, owner, engines, example_v0, tmp_path
):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        view = await studio.studio_view(s, owner, project.slug)
        cue = next(b for b in view["blocks"] if b["code"] == "V1")["cues"][0]
        slug, cue_id = project.slug, cue["id"]
    gen, asset = await _run_voice(engines, owner, scope, slug, {"cue_id": cue_id}, tmp_path)
    async with scope(owner) as s:
        take = (
            await s.execute(select(VoiceTake).where(VoiceTake.generation_id == gen.id))
        ).scalar_one()
        await studio.delete_voice_takes(s, owner, slug, [take.id])
        again = await audio_svc.link_generated(s, owner, await s.get(Generation, gen.id), asset)
        assert again == {}
        assert (
            await s.scalar(select(VoiceTake).where(VoiceTake.generation_id == gen.id).limit(1))
        ) is None


async def test_a_voice_generation_aimed_at_a_block_makes_a_block_take(
    scope, owner, engines, example_v0, tmp_path
):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        slug = project.slug
    gen, _ = await _run_voice(engines, owner, scope, slug, {"block": "V1"}, tmp_path)
    async with scope(owner) as s:
        take = (
            await s.execute(select(VoiceTake).where(VoiceTake.generation_id == gen.id))
        ).scalar_one()
        assert take.cue_id is None and take.active and take.source == "generated"


async def test_a_voice_generation_without_a_target_makes_no_take(
    scope, owner, engines, example_v0, tmp_path
):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        slug = project.slug
    await _run_voice(engines, owner, scope, slug, {}, tmp_path)
    async with scope(owner) as s:
        assert (await s.execute(select(VoiceTake))).first() is None
