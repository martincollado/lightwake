# SPDX-License-Identifier: AGPL-3.0-or-later
"""Music and sound-effect generations through the same budget -> approval -> run -> register flow
as images and voice (invented example project, fake providers, real PostgreSQL)."""

from decimal import Decimal

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lightwake_domain import exchange
from lightwake_domain.ai.generators import FakeGenerator
from lightwake_domain.db import bind_workspace
from lightwake_domain.enums import Role
from lightwake_domain.errors import (
    BudgetError,
    ForbiddenError,
    NotFoundError,
    ValidationError,
)
from lightwake_domain.persistence.models import Asset, Job, MusicPiece, MusicSegment, Workspace
from lightwake_domain.schemas import SoundCueIn
from lightwake_domain.services import audio as audio_svc
from lightwake_domain.services import generations as g
from lightwake_domain.services import projects as projects_svc
from lightwake_domain.storage import LocalStorage

SFX = FakeGenerator("sfx", provider="elevenlabs")
MUSIC = FakeGenerator("music", provider="gemini")
EL_MUSIC = FakeGenerator("music", provider="elevenlabs")


async def _execute(engines, owner, gid, provider, tmp_path):
    _, app = engines
    factory = async_sessionmaker(app, expire_on_commit=False)

    async def make(_gen):
        return provider

    async with AsyncSession(app, expire_on_commit=False) as s, s.begin():
        await bind_workspace(s, owner.workspace_id)
        return await g.execute(s, owner, LocalStorage(tmp_path), gid, make, factory)


async def _setup(scope, owner, example_v0):
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)
        [cue] = await projects_svc.add_cues(
            s,
            owner,
            project.slug,
            [
                SoundCueIn(
                    kind="effect",
                    name="door",
                    start_s=Decimal(3),
                    end_s=Decimal(6),
                    anchor_shot="1.1",
                )
            ],
        )
        return project.slug, cue.id


async def _approved(scope, owner, slug, kind, target, params, provider):
    async with scope(owner) as s:
        gen = await g.budget(s, owner, kind, target, params, provider, project_ref=slug)
        await g.approve(s, owner, gen.id, managed=())
        return gen.id


async def test_music_runs_and_becomes_a_new_piece_with_one_segment(
    scope, owner, engines, example_v0, tmp_path
):
    slug, _ = await _setup(scope, owner, example_v0)
    params = {"prompt": "calm piano", "duration_seconds": 30}
    gid = await _approved(scope, owner, slug, "music", {"name": "Intro"}, params, MUSIC)
    gen, asset = await _execute(engines, owner, gid, MUSIC, tmp_path)
    assert gen.status == "completed" and gen.kind == "music" and asset is not None
    assert asset.kind == "music" and asset.origin == "generated" and asset.generation_id == gid
    async with scope(owner) as s:
        view = await audio_svc.timeline(s, owner, slug)
        [version] = view["music_versions"]
        assert version["name"] == "Intro" and version["active"] and version["playable"]
        assert version["asset_id"] == str(asset.id) and version["generation_id"] == str(gid)
        [seg] = view["music"]["segments"]  # the first piece is active, so it is on the lane
        assert Decimal(str(seg["source_end_s"])) == Decimal(30)

    # a second generation is a NEW version that does not replace the active one
    gid2 = await _approved(scope, owner, slug, "music", {"name": "Intro"}, params, EL_MUSIC)
    await _execute(engines, owner, gid2, EL_MUSIC, tmp_path)
    async with scope(owner) as s:
        view = await audio_svc.timeline(s, owner, slug)
        names = {v["name"]: v for v in view["music_versions"]}
        assert set(names) == {"Intro", "Intro (2)"}
        assert names["Intro"]["active"] and not names["Intro (2)"]["active"]
        assert len([x for x in view["music_versions"] if x["active"]]) == 1
        # activating the new one (the existing music upsert) leaves exactly one active, with sound
        await audio_svc.upsert_music(
            s, owner, slug, [audio_svc.MusicPieceIn(name="Intro (2)", active=True)]
        )
        pieces = (await s.execute(select(MusicPiece))).scalars().all()
        assert [p.name for p in pieces if p.active] == ["Intro (2)"]
        seg2 = (
            (
                await s.execute(
                    select(MusicSegment).where(
                        MusicSegment.piece_id == next(p.id for p in pieces if p.active)
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(seg2) == 1


async def test_sfx_never_overwrites_the_cue_file(scope, owner, engines, example_v0, tmp_path):
    slug, cue_id = await _setup(scope, owner, example_v0)
    params = {"text": "wooden door", "duration_seconds": 2}
    gid = await _approved(scope, owner, slug, "sfx", {"cue_id": str(cue_id)}, params, SFX)
    gen, asset = await _execute(engines, owner, gid, SFX, tmp_path)
    assert gen.status == "completed" and asset is not None and asset.kind == "sfx"
    async with scope(owner) as s:  # the file is queued to be measured (a cue's gain needs its LUFS)
        measure = [j for j in (await s.execute(select(Job))).scalars() if j.kind == "measure_audio"]
        assert [j.payload["asset_id"] for j in measure] == [str(asset.id)]
    async with scope(owner) as s:
        view = await audio_svc.timeline(s, owner, slug)
        cue = next(c for c in view["cues"] if c["id"] == str(cue_id))
        assert cue["asset_id"] is None and cue["has_asset"] is False  # not applied by itself
        [cand] = view["cue_versions"][str(cue_id)]
        assert cand["asset_id"] == str(asset.id) and cand["active"] is False
        await audio_svc.set_cue_asset(s, owner, slug, cue_id, asset.id)
        view = await audio_svc.timeline(s, owner, slug)
        assert view["cue_versions"][str(cue_id)][0]["active"] is True
        assert next(c for c in view["cues"] if c["id"] == str(cue_id))["asset_id"] == str(asset.id)


async def test_set_cue_asset_accepts_only_effects_of_the_project(scope, owner, example_v0):
    slug, cue_id = await _setup(scope, owner, example_v0)
    async with scope(owner) as s:
        project = await exchange.import_v0(s, owner, example_v0)  # a second project's file
        other = Asset(
            workspace_id=owner.workspace_id,
            project_id=project.id,
            kind="sfx",
            storage="object",
            key="k/x.mp3",
            mime="audio/mpeg",
            bytes=3,
        )
        s.add(other)
        await s.flush()
        with pytest.raises(NotFoundError):
            await audio_svc.set_cue_asset(s, owner, slug, cue_id, other.id)
        with pytest.raises(NotFoundError):
            await audio_svc.set_cue_asset(s, owner, slug, cue_id, cue_id)


async def test_sfx_needs_its_cue_before_anything_is_recorded(scope, owner, example_v0):
    slug, _ = await _setup(scope, owner, example_v0)
    params = {"text": "door", "duration_seconds": 2}
    async with scope(owner) as s:
        for target in (
            {},
            {"cue_id": "not-a-uuid"},
            {"cue_id": "00000000-0000-0000-0000-000000000001"},
        ):
            with pytest.raises(ValidationError):
                await g.budget(s, owner, "sfx", target, params, SFX, project_ref=slug)
        assert await g.list_generations(s, owner) == []


async def test_estimate_failure_budgets_nothing(scope, owner, example_v0):
    from lightwake_domain.ai.generators import ElevenLabsSfx
    from lightwake_domain.ai.transport import no_network

    slug, cue_id = await _setup(scope, owner, example_v0)
    async with scope(owner) as s:
        with pytest.raises(ValidationError):  # no duration: the estimate cannot be exact
            await g.budget(
                s,
                owner,
                "sfx",
                {"cue_id": str(cue_id)},
                {"text": "x"},
                ElevenLabsSfx("", no_network),
                project_ref=slug,
            )
        gen = await g.budget(
            s,
            owner,
            "sfx",
            {"cue_id": str(cue_id)},
            {"text": "x", "duration_seconds": 10},
            ElevenLabsSfx("", no_network),
            project_ref=slug,
        )
        assert gen.estimated_cost == Decimal("0.0800") and gen.cost_unit == "USD"


async def test_failed_music_spends_and_registers_nothing(
    scope, owner, engines, example_v0, tmp_path
):
    slug, _ = await _setup(scope, owner, example_v0)
    bad = FakeGenerator("music", provider="gemini", fail=True)
    gid = await _approved(scope, owner, slug, "music", {}, {"prompt": "x"}, bad)
    gen, asset = await _execute(engines, owner, gid, bad, tmp_path)
    assert gen.status == "failed" and asset is None
    async with scope(owner) as s:
        assert (await s.execute(select(MusicPiece))).scalars().all() == []


async def test_spend_policy_and_cap_apply_to_music_and_sfx(scope, owner, member_of, example_v0):
    slug, cue_id = await _setup(scope, owner, example_v0)
    editor = await member_of(owner, Role.EDITOR, "ed")
    async with scope(owner) as s:
        ws = await s.get(Workspace, owner.workspace_id)
        ws.settings = {"spend_policy": {"policy": "owner_only"}, "monthly_cap_usd": 0.5}
        await s.flush()
    sfx = FakeGenerator("sfx", provider="elevenlabs", cost_per_unit=Decimal("0.3"))
    async with scope(editor) as s:  # an editor may budget but not approve under owner_only
        gen = await g.budget(
            s,
            editor,
            "sfx",
            {"cue_id": str(cue_id)},
            {"text": "x", "duration_seconds": 2},
            sfx,
            project_ref=slug,
        )
        with pytest.raises(ForbiddenError):
            await g.approve(s, editor, gen.id, managed=())
    async with scope(owner) as s:
        await g.approve(s, owner, gen.id, managed=())
        second = await g.budget(
            s,
            owner,
            "music",
            {},
            {"prompt": "x"},
            FakeGenerator("music", provider="gemini", cost_per_unit=Decimal("0.3")),
            project_ref=slug,
        )
        with pytest.raises(BudgetError):  # 0.3 + 0.3 passes the 0.5 monthly cap
            await g.approve(s, owner, second.id, managed=())


async def test_music_in_a_photo_project_is_refused(scope, owner):
    from lightwake_domain.enums import ProjectKind
    from lightwake_domain.schemas import ProjectIn

    async with scope(owner) as s:
        project = await projects_svc.create_project(
            s, owner, ProjectIn(title="Stills", kind=ProjectKind.PHOTO)
        )
        with pytest.raises(ValidationError):
            await g.budget(s, owner, "music", {}, {"prompt": "x"}, MUSIC, project_ref=project.slug)
