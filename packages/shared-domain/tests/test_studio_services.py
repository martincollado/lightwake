# SPDX-License-Identifier: AGPL-3.0-or-later
"""Voice studio services over PostgreSQL with row-level security (ADR-029), invented example."""

from decimal import Decimal
import uuid

import pytest
from sqlalchemy import select

from lightwake_domain import exchange
from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import Asset, Job, Shot, VoiceBlock, VoiceCue, VoiceTake
from lightwake_domain.schemas import VoiceBlockIn
from lightwake_domain.services import audio as audio_svc
from lightwake_domain.services import chain, runner_packages, snapshots, studio
from lightwake_domain.services import projects as projects_svc
from lightwake_domain.services.audio import VoiceTakeIn
from lightwake_domain.services.concurrency import StaleError
from lightwake_domain.services.studio import (
    CueMarkIn,
    CuePatchIn,
    RecordedTakeIn,
    TakePatchIn,
)

D = Decimal
TEXT = (
    "Aquí estaba el faro, y la lluvia golpeaba el cristal sin descanso. […] "
    "Después se hizo el silencio. Nadie volvió a encender la luz."
)
SPLIT = TEXT.index("Después")  # a word boundary: the second intention


async def _project(s, actor, example_v0):
    project = await exchange.import_v0(s, actor, example_v0)
    await projects_svc.upsert_voice_blocks(
        s, actor, project.slug, [VoiceBlockIn(code="V1", text=TEXT)]
    )
    return project


def _asset(project, name: str = "t.wav") -> Asset:
    return Asset(
        workspace_id=project.workspace_id,
        project_id=project.id,
        kind="voice",
        storage="object",
        key=f"{project.workspace_id}/voice/{uuid.uuid4()}-{name}",
        mime="audio/wav",
        bytes=10,
        original_name=name,
    )


async def _record(s, actor, project, code, *, offset="-1", dur="4", **kw) -> VoiceTake:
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
            duration_s=D(dur),
            slot_offset_s=D(offset),
            capture={"hole_duration_s": 18, "preroll_s": 1, "latency_method": "loopback"},
            **kw,
        ),
    )


def _block(view, code="V1"):
    return next(b for b in view["blocks"] if b["code"] == code)


async def _viewer(engines, actor: Actor) -> Actor:
    from lightwake_domain.testing import add_member

    return await add_member(engines[0], actor.workspace_id, "u-viewer", Role.VIEWER, projects=[])


# ── Migration shape: one cue per block ─────────────────────────────────────────────────────


async def test_every_block_starts_with_one_cue_over_its_text(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        view = await studio.studio_view(s, owner, project.slug)
        v1 = _block(view)
        assert [c["code"] for c in v1["cues"]] == ["V1.1"]
        cue = v1["cues"][0]
        assert (cue["text_start"], cue["text_end"]) == (0, len(TEXT))
        assert cue["state"] == "empty" and cue["tc_estimated"] is True
        assert v1["hole"] == {"start_s": 12.0, "end_s": 30.0}
        assert view["summary"]["cues"] == len(view["blocks"]) == view["summary"]["empty"]
        # editing the text of a one-cue block keeps the cue over it
        await projects_svc.upsert_voice_blocks(
            s, owner, project.slug, [VoiceBlockIn(code="V1", text="Corto.")]
        )
        assert _block(await studio.studio_view(s, owner, project.slug))["cues"][0]["text_end"] == 6


# ── Cutting ───────────────────────────────────────────────────────────────────────────────────


async def test_split_validates_position(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        for bad in (0, len(TEXT), 7):  # ends and the middle of a word
            with pytest.raises(ValidationError):
                await studio.split_cue(s, owner, project.slug, "V1", bad)
        await studio.split_cue(s, owner, project.slug, "V1", SPLIT)
        assert [
            c["code"] for c in _block(await studio.studio_view(s, owner, project.slug))["cues"]
        ] == [
            "V1.1",
            "V1.2",
        ]
        with pytest.raises(NotFoundError):
            await studio.split_cue(s, owner, project.slug, "V9", 3)


async def test_split_whole_block_cue_turns_its_takes_into_block_takes(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        t1 = await _record(s, owner, project, "V1.1")
        t2 = await _record(s, owner, project, "V1.1")
        assert t1.active and not t2.active and (t1.take_number, t2.take_number) == (1, 2)
        await studio.split_cue(s, owner, project.slug, "V1", SPLIT)
        v1 = _block(await studio.studio_view(s, owner, project.slug))
        assert [t["number"] for t in v1["block_takes"]] == [1, 2]
        assert next(t for t in v1["block_takes"] if t["id"] == str(t1.id))["active"]
        assert all(c["takes"] == [] for c in v1["cues"])
        # the chosen take keeps sounding by the block rule until both new cues have one
        assert v1["resolution"] == "block"
        assert [c["state"] for c in v1["cues"]] == ["block_take", "block_take"]


async def test_split_partial_cue_keeps_takes_in_first_piece_without_choice(
    scope, owner, example_v0
):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        await studio.split_cue(s, owner, project.slug, "V1", SPLIT)
        t = await _record(s, owner, project, "V1.2")
        assert t.active
        second = _block(await studio.studio_view(s, owner, project.slug))["cues"][1]
        cut = second["text"].index("silencio")
        await studio.split_cue(s, owner, project.slug, "V1", SPLIT + cut)
        v1 = _block(await studio.studio_view(s, owner, project.slug))
        assert [c["code"] for c in v1["cues"]] == ["V1.1", "V1.2", "V1.3"]
        assert [len(c["takes"]) for c in v1["cues"]] == [0, 1, 0]
        kept = v1["cues"][1]["takes"][0]
        assert not kept["active"] and kept["stale"] == "recorded_before_split"
        assert v1["cues"][1]["state"] == "recorded"


async def test_merge_moves_takes_unchosen_and_renumbers(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        await studio.split_cue(s, owner, project.slug, "V1", SPLIT)
        a = await _record(s, owner, project, "V1.1")
        b1 = await _record(s, owner, project, "V1.2")
        b2 = await _record(s, owner, project, "V1.2")
        with pytest.raises(ValidationError):
            await studio.merge_cue_with_next(s, owner, project.slug, "V1.2")  # nothing after it
        await studio.merge_cue_with_next(s, owner, project.slug, "V1.1")
        v1 = _block(await studio.studio_view(s, owner, project.slug))
        (cue,) = v1["cues"]
        assert (cue["text_start"], cue["text_end"]) == (0, len(TEXT))
        assert [t["number"] for t in cue["takes"]] == [1, 2, 3]
        assert not any(t["active"] for t in cue["takes"])
        assert {t["stale"] for t in cue["takes"]} == {"recorded_before_merge"}
        assert {t["id"] for t in cue["takes"]} == {str(a.id), str(b1.id), str(b2.id)}
        assert cue["state"] == "recorded"


# ── Recording, choosing, directing ──────────────────────────────────────────────────────────────


async def test_recorded_take_flow_retake_choose_and_job(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        await studio.split_cue(s, owner, project.slug, "V1", SPLIT)
        t1 = await _record(s, owner, project, "V1.1")
        assert t1.active and t1.take_number == 1 and t1.source == "recorded"
        jobs = list(
            (await s.execute(select(Job).where(Job.kind == "measure_voice_take"))).scalars()
        )
        assert [j.payload for j in jobs] == [{"take_id": str(t1.id)}]

        await studio.request_retake(s, owner, project.slug, "V1.1", t1.id, "Más lento")
        v = _block(await studio.studio_view(s, owner, project.slug))["cues"][0]
        assert v["state"] == "retake" and v["retake_request"] == "Más lento"
        assert v["takes"][0]["director_note"] == "Más lento"

        t2 = await _record(s, owner, project, "V1.1")
        assert t2.direction_given == "Más lento" and not t2.active
        v = _block(await studio.studio_view(s, owner, project.slug))["cues"][0]
        assert v["retake_request"] is None and v["state"] == "chosen"  # t1 still chosen

        await studio.choose_take(s, owner, project.slug, "V1.1", t2.id)
        takes = _block(await studio.studio_view(s, owner, project.slug))["cues"][0]["takes"]
        assert [t["active"] for t in takes] == [False, True]  # exactly one

        with pytest.raises(NotFoundError):  # a take of another cue
            other = await _record(s, owner, project, "V1.2")
            await studio.choose_take(s, owner, project.slug, "V1.1", other.id)
        with pytest.raises(ValidationError):
            await studio.request_retake(s, owner, project.slug, "V1.1", t2.id, "  ")


async def test_recorded_take_is_idempotent_per_cue_and_asset(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        asset = _asset(project)
        s.add(asset)
        await s.flush()
        item = RecordedTakeIn(asset_id=asset.id, voice="Ana", duration_s=D(4), slot_offset_s=D(-1))
        a = await studio.add_recorded_take(s, owner, project.slug, "V1.1", item)
        b = await studio.add_recorded_take(
            s, owner, project.slug, "V1.1", item.model_copy(update={"voice": "Beto"})
        )
        assert a.id == b.id and b.voice == "Beto"
        assert (
            len((await s.execute(select(Job).where(Job.kind == "measure_voice_take"))).all()) == 1
        )


async def test_punch_in_child_nests_and_can_never_be_chosen(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        parent = await _record(s, owner, project, "V1.1", dur="8")
        child = await _record(
            s,
            owner,
            project,
            "V1.1",
            dur="1",
            offset="2",
            punch_of_take_id=parent.id,
            punch_in_s=D(3),
            punch_out_s=D(4),
        )
        assert child.take_number is None and not child.active
        takes = _block(await studio.studio_view(s, owner, project.slug))["cues"][0]["takes"]
        assert len(takes) == 1 and [c["id"] for c in takes[0]["children"]] == [str(child.id)]
        with pytest.raises(NotFoundError):
            await studio.choose_take(s, owner, project.slug, "V1.1", child.id)
        with pytest.raises(ValidationError):  # the three punch fields go together
            await studio.add_recorded_take(
                s,
                owner,
                project.slug,
                "V1.1",
                RecordedTakeIn(
                    asset_id=(await _asset_saved(s, project)).id,
                    voice="Ana",
                    duration_s=D(1),
                    punch_of_take_id=parent.id,
                ),
            )


async def test_punch_in_range_is_checked_and_keeps_the_directors_request(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        mother = await _record(s, owner, project, "V1.1", offset="-1", dur="8")
        await studio.request_retake(s, owner, project.slug, "V1.1", mother.id, "Más bajo.")
        child = await _record(
            s, owner, project, "V1.1", dur="1", offset="2",
            punch_of_take_id=mother.id, punch_in_s=D(3), punch_out_s=D(4),
        )  # fmt: skip
        assert child.direction_given is None
        assert child.capture["parent_offset_s"] == 3.0  # 2 − (−1): her offset is measured
        view = await studio.studio_view(s, owner, project.slug)
        assert _block(view)["cues"][0]["retake_request"] == "Más bajo."  # still pending
        for p_in, p_out in ((D("3.5"), D(5)), (D(-1), D(1)), (D(6), D(6))):
            with pytest.raises(ValidationError):
                await _record(
                    s, owner, project, "V1.1", dur="1", offset="2",
                    punch_of_take_id=mother.id, punch_in_s=p_in, punch_out_s=p_out,
                )  # fmt: skip
        await _record(
            s, owner, project, "V1.1", dur="1", offset="2",
            punch_of_take_id=mother.id, punch_in_s=D(4), punch_out_s=D(5),
        )  # fmt: skip  # touching the first range, not overlapping it


async def _asset_saved(s, project) -> Asset:
    asset = _asset(project)
    s.add(asset)
    await s.flush()
    return asset


async def test_cue_patch_tc_marks_speaker_and_reset(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        await studio.update_cue(
            s,
            owner,
            project.slug,
            "V1.1",
            CuePatchIn(
                tc_in_s=D(14),
                tc_out_s=D(20),
                speaker="Martin",
                direction="Sin subir",
                marks=[CueMarkIn(pos=10, kind="long_pause")],
            ),
        )
        c = _block(await studio.studio_view(s, owner, project.slug))["cues"][0]
        assert (c["tc_in_s"], c["tc_out_s"], c["tc_estimated"]) == (14.0, 20.0, False)
        assert c["speaker"] == "Martin" and c["marks"] == [{"pos": 10, "kind": "long_pause"}]
        row = (await s.execute(select(VoiceCue))).scalars().first()
        assert row.tc_in_s == D(2)  # stored relative to the hole start (12 s)
        with pytest.raises(ValidationError):
            await studio.update_cue(s, owner, project.slug, "V1.1", CuePatchIn(tc_out_s=D(13)))
        with pytest.raises(ValidationError):
            await studio.update_cue(
                s,
                owner,
                project.slug,
                "V1.1",
                CuePatchIn(marks=[CueMarkIn(pos=9999, kind="pause")]),
            )
        await studio.update_cue(
            s, owner, project.slug, "V1.1", CuePatchIn(tc_in_s=None, tc_out_s=None)
        )
        c = _block(await studio.studio_view(s, owner, project.slug))["cues"][0]
        assert c["tc_estimated"] is True and c["speaker"] == "Martin"  # only what was sent changed


# ── Placement, needs_review, keep here ──────────────────────────────────────────────────────────


async def test_measured_take_placed_where_said_and_needs_review_until_kept(
    scope, owner, example_v0
):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        t = await _record(s, owner, project, "V1.1", offset="-1", dur="4")
        t.speech_start_s, t.speech_end_s = D("1.2"), D("5.2")
        await s.flush()
        take = _block(await studio.studio_view(s, owner, project.slug))["cues"][0]["takes"][0]
        assert take["file_start_s"] == 11.0  # hole 12 + offset -1
        assert take["placed"] == {"start_s": 12.2, "end_s": 16.2}
        assert not take["needs_review"] and not take["lossy"] and not take["latency_estimated"]

        shot = (await s.execute(select(Shot).where(Shot.start_s == D(12)))).scalar_one()
        shot.end_s = D("31.2")  # the hole grows 1.2 s
        await s.flush()
        v1 = _block(await studio.studio_view(s, owner, project.slug))
        assert v1["cues"][0]["takes"][0]["needs_review"]
        assert any("hole changed" in w for w in v1["warnings"])
        # not moved by itself
        assert v1["cues"][0]["takes"][0]["file_start_s"] == 11.0

        await studio.keep_here(s, owner, project.slug, t.id)
        v1 = _block(await studio.studio_view(s, owner, project.slug))
        assert not v1["cues"][0]["takes"][0]["needs_review"] and v1["warnings"] == []

        await studio.update_take(
            s, owner, project.slug, t.id, TakePatchIn(placement="rule", note=" ok ")
        )
        take = _block(await studio.studio_view(s, owner, project.slug))["cues"][0]["takes"][0]
        assert take["placement"] == "rule" and take["note"] == "ok"
        assert take["placed"]["start_s"] == pytest.approx(12 + (19.2 - 4) / 3, abs=0.001)


# ── Existing audio services and consumers ───────────────────────────────────────────────────────


async def test_audio_services_act_on_block_takes_and_timeline_follows_resolution(
    scope, owner, example_v0
):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        block_asset = _asset(project, "block.wav")
        s.add(block_asset)
        await s.flush()
        bt = await audio_svc.add_voice_take(
            s,
            owner,
            project.slug,
            "V1",
            VoiceTakeIn(asset_id=block_asset.id, voice="Narrator", duration_s=D(9)),
        )
        assert bt.active and bt.take_number == 1 and bt.cue_id is None
        await studio.split_cue(s, owner, project.slug, "V1", SPLIT)
        c1 = await _record(s, owner, project, "V1.1")
        with pytest.raises(NotFoundError):  # a cue take is not a block take
            await audio_svc.set_active_take(s, owner, project.slug, "V1", c1.id)
        row = next(
            r
            for r in (await audio_svc.timeline(s, owner, project.slug))["voice"]
            if r["code"] == "V1"
        )
        assert row["resolution"] == "block" and row["active_take_id"] == str(bt.id)
        assert [t["id"] for t in row["takes"]] == [str(bt.id)]
        c2 = await _record(s, owner, project, "V1.2")
        row = next(
            r
            for r in (await audio_svc.timeline(s, owner, project.slug))["voice"]
            if r["code"] == "V1"
        )
        assert row["resolution"] == "cues"
        assert [c["take_id"] for c in row["clips"]] == [str(c1.id), str(c2.id)]
        assert row["warnings"] == []
        # the block take stays active underneath
        assert row["active_take_id"] == str(bt.id)


async def test_chain_counts_a_block_with_voice_by_the_resolution_rule(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)

        async def with_take() -> int:
            facts = await chain.load_facts(s, owner, project.slug)
            return sum(b.has_active_take for b in facts.voice_blocks if b.code == "V1")

        assert await with_take() == 0
        await studio.split_cue(s, owner, project.slug, "V1", SPLIT)
        await _record(s, owner, project, "V1.1")
        assert await with_take() == 0  # one of two cues: partial is not voice yet
        await _record(s, owner, project, "V1.2")
        assert await with_take() == 1


async def test_snapshot_restores_the_cuts(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        await studio.split_cue(s, owner, project.slug, "V1", SPLIT)
        await studio.update_cue(s, owner, project.slug, "V1.2", CuePatchIn(speaker="Beto"))
        snap = await snapshots.take(s, owner, project.slug, "cut")
        assert {c["block"] for c in snap.data["voice_cues"]} >= {"V1"}
        await studio.merge_cue_with_next(s, owner, project.slug, "V1.1")
        await snapshots.restore(s, owner, project.slug, snap.id)
        cues = _block(await studio.studio_view(s, owner, project.slug))["cues"]
        assert [c["code"] for c in cues] == ["V1.1", "V1.2"]
        assert cues[1]["speaker"] == "Beto" and cues[1]["text_start"] == SPLIT


async def test_manifest_carries_clips_and_warnings(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        await studio.split_cue(s, owner, project.slug, "V1", SPLIT)
        t1 = await _record(s, owner, project, "V1.1", offset="-1", dur="4")
        t1.speech_start_s, t1.speech_end_s = D(1), D(5)
        manifest = await runner_packages.build_manifest(s, owner, project.slug, package_id="p")
        v1 = next(b for b in manifest["voice_blocks"] if b["code"] == "V1")
        assert v1["warnings"] == ["V1.2 has no take"]
        (clip,) = v1["clips"]
        assert clip["cue"] == "V1.1" and clip["take_number"] == 1
        assert clip["file_start_s"] == 11.0
        assert (clip["speech_start_s"], clip["speech_end_s"]) == (1.0, 5.0)
        assert clip["placement"] == "measured" and clip["punch_of"] is None
        assert clip["needs_review"] is False and clip["lossy"] is False
        assert clip["asset"] and clip["duration_s"] == 5.0
        child = await _record(
            s, owner, project, "V1.1", dur="1", offset="0", punch_of_take_id=t1.id,
            punch_in_s=D(2), punch_out_s=D(3),
        )  # fmt: skip
        manifest = await runner_packages.build_manifest(s, owner, project.slug, package_id="p")
        clips = next(b for b in manifest["voice_blocks"] if b["code"] == "V1")["clips"]
        assert [c["punch_of"] for c in clips] == [None, 1]
        assert clips[1]["file_start_s"] == 12.0 and child.take_number is None
        assert (clips[0]["trim_in_s"], clips[0]["trim_out_s"]) == (None, None)
        # mother file at 11, child file at 12: the child sounds over 13..14, its seconds 1..2
        assert (clips[1]["trim_in_s"], clips[1]["trim_out_s"]) == (1.0, 2.0)


async def test_legacy_block_take_manifest_is_the_thirds_rule(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        asset = _asset(project)
        s.add(asset)
        await s.flush()
        await audio_svc.add_voice_take(
            s, owner, project.slug, "V1", VoiceTakeIn(asset_id=asset.id, voice="R", duration_s=D(9))
        )
        manifest = await runner_packages.build_manifest(s, owner, project.slug, package_id="p")
        v1 = next(b for b in manifest["voice_blocks"] if b["code"] == "V1")
        assert v1["take"]["duration_s"] == 9.0
        (clip,) = v1["clips"]
        assert clip["cue"] is None and clip["file_start_s"] == 12 + (18 - 9) / 3
        assert clip["speech_start_s"] is None and v1["warnings"] == []


# ── Direction: vision, history, permissions, isolation ─────────────────────────────────────────


async def test_vision_history_and_permissions(scope, owner, example_v0, engines):
    viewer = await _viewer(engines, owner)
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        assert (await studio.studio_view(s, owner, project.slug))["vision"] is None
        await studio.set_vision(s, owner, project.slug, "Íntimo, sin prisa.")
        await studio.set_vision(s, owner, project.slug, "Íntimo, sin prisa. Cálido.")
        view = await studio.studio_view(s, owner, project.slug)
        assert view["vision"]["body_md"].endswith("Cálido.")
        t = await _record(s, owner, project, "V1.1")
        await studio.request_retake(s, owner, project.slug, "V1.1", t.id, "Otra")
        hist = await studio.history(s, owner, project.slug, limit=10)
        # one transaction here, so the entries share a timestamp: compare as a set
        assert len(hist) == 4 and len(await studio.history(s, owner, project.slug, limit=2)) == 2
        assert {h["action"] for h in hist} == {
            "studio.retake_requested",
            "studio.take_added",
            "studio.vision_set",
        }
        retake = next(h for h in hist if h["action"] == "studio.retake_requested")
        assert retake["target"] == f"{project.slug}/V1.1"
        assert retake["detail"]["text"] == "Otra" and retake["actor"].endswith(owner.user_id)
        from lightwake_domain.testing import grant_project

        await grant_project(s, owner, project.slug, viewer)
        assert (await studio.studio_view(s, viewer, project.slug))["summary"]["cues"]
        assert await studio.history(s, viewer, project.slug)
        for call in (
            studio.split_cue(s, viewer, project.slug, "V1", SPLIT),
            studio.merge_cue_with_next(s, viewer, project.slug, "V1.1"),
            studio.update_cue(s, viewer, project.slug, "V1.1", CuePatchIn(speaker="x")),
            studio.request_retake(s, viewer, project.slug, "V1.1", t.id, "x"),
            studio.choose_take(s, viewer, project.slug, "V1.1", t.id),
            studio.update_take(s, viewer, project.slug, t.id, TakePatchIn(note="x")),
            studio.keep_here(s, viewer, project.slug, t.id),
            studio.set_vision(s, viewer, project.slug, "x"),
            studio.add_recorded_take(
                s,
                viewer,
                project.slug,
                "V1.1",
                RecordedTakeIn(asset_id=uuid.uuid4(), voice="x", duration_s=D(1)),
            ),
        ):
            with pytest.raises(ForbiddenError):
                await call


async def test_another_workspace_sees_nothing(scope, owner, stranger, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        t = await _record(s, owner, project, "V1.1")
        slug = project.slug
    async with scope(stranger) as s:
        with pytest.raises(NotFoundError):
            await studio.studio_view(s, stranger, slug)
        with pytest.raises(NotFoundError):
            await studio.choose_take(s, stranger, slug, "V1.1", t.id)
        assert (await s.execute(select(VoiceCue))).all() == []  # row level security
        assert (await s.execute(select(VoiceTake))).all() == []
        assert (await s.execute(select(VoiceBlock))).all() == []


async def test_manifest_validates_against_the_runner_models(scope, owner, example_v0):
    """The producer and `lightwake_local.package` (lane E) agree on every clip field."""
    package = pytest.importorskip("lightwake_local.package")
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        block_asset = await _asset_saved(s, project)
        await audio_svc.add_voice_take(
            s,
            owner,
            project.slug,
            "V1",
            VoiceTakeIn(asset_id=block_asset.id, voice="R", duration_s=D(9)),
        )
        legacy = package.PackageManifest.model_validate(
            await runner_packages.build_manifest(s, owner, project.slug, package_id="p")
        )
        (clip,) = next(b for b in legacy.voice_blocks if b.code == "V1").clips
        assert clip.placement == "rule" and clip.take_number == 1  # placed by the rule

        await studio.split_cue(s, owner, project.slug, "V1", SPLIT)
        t1 = await _record(s, owner, project, "V1.1", offset="-1", dur="4")
        await _record(
            s, owner, project, "V1.1", dur="1", offset="2",
            punch_of_take_id=t1.id, punch_in_s=D(3), punch_out_s=D(4),
        )  # fmt: skip
        await _record(s, owner, project, "V1.2", offset="6", dur="4")
        manifest = package.PackageManifest.model_validate(
            await runner_packages.build_manifest(s, owner, project.slug, package_id="p")
        )
        v1 = next(b for b in manifest.voice_blocks if b.code == "V1")
        assert [(c.cue, c.take_number, c.punch_of) for c in v1.clips] == [
            ("V1.1", 1, None),
            ("V1.1", None, 1),
            ("V1.2", 1, None),
        ]
        assert all(c.placement == "measured" for c in v1.clips) and v1.warnings == []


async def test_view_carries_shots_duration_and_tolerates_a_block_without_cue_rows(
    scope, owner, example_v0
):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        view = await studio.studio_view(s, owner, project.slug)
        assert view["project"]["duration_s"] >= 120.0
        assert view["music"] == [] and view["ambience"] == []
        v1 = _block(view)
        assert [sh["code"] for sh in v1["shots"]] == ["1.2"]
        assert v1["shots"][0]["start_s"] == 12.0 and v1["shots"][0]["frame_asset_id"] is None
        assert v1["shots"][0]["place"]  # the shot's site text
        # a block made outside the services has no cue row yet: still shown with V2.1,
        # and its first write creates exactly that cue
        extra = VoiceBlock(
            workspace_id=owner.workspace_id, project_id=project.id, order=9, text="Hola mundo"
        )
        s.add(extra)
        await s.flush()
        v9 = _block(await studio.studio_view(s, owner, project.slug), "V9")
        assert [c["code"] for c in v9["cues"]] == ["V9.1"] and v9["cues"][0]["text_end"] == 10
        await studio.update_cue(s, owner, project.slug, "V9.1", CuePatchIn(speaker="Ana"))
        assert (
            len((await s.execute(select(VoiceCue).where(VoiceCue.block_id == extra.id))).all()) == 1
        )
        # a stale end on a lone cue does not raise a "text changed" warning
        extra.text = "Hola mundo, y más"
        await s.flush()
        v9 = _block(await studio.studio_view(s, owner, project.slug), "V9")
        assert v9["warnings"] == [] and v9["cues"][0]["text"] == "Hola mundo, y más"


# ── «Paste the script»: the web writes only code, text and the revision read ──────────────

SCRIPT = "The lamp was lit early.\nNobody came up the stairs."


def _write(code: str, text: str, updated_at=None) -> VoiceBlockIn:
    """The exact keys the web sends."""
    extra = {"expected_updated_at": updated_at} if updated_at else {}
    return VoiceBlockIn.model_validate({"code": code, "text": text, **extra})


async def test_pasted_text_keeps_takes_and_block_settings(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        [block] = await projects_svc.upsert_voice_blocks(
            s,
            owner,
            project.slug,
            [
                VoiceBlockIn(
                    code="V2", text="", author="Ana", note="slow", lead_s=D("0.5"), duck_db=D(-9)
                )
            ],
        )
        await _record(s, owner, project, "V2.1")
    async with scope(owner) as s:
        before = _block(await studio.studio_view(s, owner, project.slug), "V2")
        read_at = (await s.get_one(VoiceBlock, block.id)).updated_at

    async with scope(owner) as s:
        await projects_svc.upsert_voice_blocks(
            s, owner, project.slug, [_write("V2", SCRIPT, read_at)]
        )
    async with scope(owner) as s:
        after = _block(await studio.studio_view(s, owner, project.slug), "V2")
        block = await s.get_one(VoiceBlock, block.id)

    assert block.text == SCRIPT
    assert (block.author, block.note) == ("Ana", "slow")
    assert (block.lead_s, block.duck_db) == (D("0.5"), D(-9))
    assert before["hole"] and after["hole"] == before["hole"], "V2 must cover shots"
    [cue] = after["cues"]
    assert (cue["text_start"], cue["text_end"]) == (0, len(SCRIPT))
    [old] = before["cues"]
    assert old["takes"], "without a take this proves nothing"
    for key in ("tc_in_s", "tc_out_s", "takes"):
        assert cue[key] == old[key], key


async def test_one_stale_block_writes_nothing(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await _project(s, owner, example_v0)
        first, second = await projects_svc.upsert_voice_blocks(
            s, owner, project.slug, [VoiceBlockIn(code="V2"), VoiceBlockIn(code="V3")]
        )
    async with scope(owner) as s:
        read = {}
        for block in (first, second):
            row = await s.get_one(VoiceBlock, block.id)
            read[row.id] = row.updated_at
    async with scope(owner) as s:
        await projects_svc.upsert_voice_blocks(
            s, owner, project.slug, [VoiceBlockIn(code="V3", text="Someone else")]
        )

    with pytest.raises(StaleError):
        async with scope(owner) as s:
            await projects_svc.upsert_voice_blocks(
                s,
                owner,
                project.slug,
                [_write("V2", "mine", read[first.id]), _write("V3", "mine", read[second.id])],
            )

    async with scope(owner) as s:
        assert (await s.get_one(VoiceBlock, first.id)).text == ""
        assert (await s.get_one(VoiceBlock, second.id)).text == "Someone else"
