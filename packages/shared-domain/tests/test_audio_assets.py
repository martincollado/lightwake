# SPDX-License-Identifier: AGPL-3.0-or-later
"""Uploaded audio files attached to voice takes, music pieces and sound cues (invented example)."""

from decimal import Decimal

import pytest
from sqlalchemy import func, select

from lightwake_domain import exchange
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.models import Asset, MusicPiece, SoundCue, VoiceBlock, VoiceTake
from lightwake_domain.schemas import SoundCueIn
from lightwake_domain.services import audio as svc
from lightwake_domain.services import projects as projects_svc
from lightwake_domain.services.audio import MusicPieceIn, MusicSegmentIn, VoiceTakeIn


def _asset(project, kind: str, mime: str = "audio/mpeg", name: str = "a.mp3") -> Asset:
    return Asset(
        workspace_id=project.workspace_id,
        project_id=project.id,
        kind=kind,
        storage="object",
        key=f"{project.workspace_id}/{kind}/{name}",
        mime=mime,
        bytes=10,
        original_name=name,
    )


async def _project_with(s, owner, example_v0, *assets):
    project = await exchange.import_v0(s, owner, example_v0)
    rows = [_asset(project, *a) for a in assets]
    s.add_all(rows)
    await s.flush()
    return project, rows


async def test_voice_takes_keep_exactly_one_active(scope, owner, example_v0):
    async with scope(owner) as s:
        project, (narrator, pedro, other) = await _project_with(
            s, owner, example_v0, ("voice",), ("voice",), ("voice",)
        )
        first = await svc.add_voice_take(
            s,
            owner,
            project.slug,
            "V1",
            VoiceTakeIn(asset_id=narrator.id, voice="Narrator", duration_s=Decimal("9.5")),
        )
        assert first.active  # the first take of a block is active by itself
        alt = await svc.add_voice_take(
            s,
            owner,
            project.slug,
            "V1",
            VoiceTakeIn(asset_id=pedro.id, voice="Pedro", duration_s=Decimal("8")),
        )
        assert not alt.active  # later takes are alternatives unless asked
        again = await svc.add_voice_take(
            s,
            owner,
            project.slug,
            "V1",
            VoiceTakeIn(asset_id=pedro.id, voice="Voice B", duration_s=Decimal("8.2")),
        )
        assert again.id == alt.id and again.voice == "Voice B"  # idempotent per asset
        switched = await svc.add_voice_take(
            s,
            owner,
            project.slug,
            "V1",
            VoiceTakeIn(asset_id=other.id, voice="Otra", duration_s=Decimal("7"), activate=True),
        )
        await s.refresh(first)
        assert switched.active and not first.active
        view = await svc.timeline(s, owner, project.slug)
        takes = view["voice"][0]["takes"]
        assert len(takes) == 3 and sum(t["active"] for t in takes) == 1
        assert view["voice"][0]["active_take_id"] == str(switched.id)
        by_id = {t["id"]: t["asset_id"] for t in takes}
        assert by_id[str(switched.id)] == str(other.id)  # the browser plays the take's file
        assert view["voice"][0]["placed"] is not None


async def test_only_stored_audio_of_the_right_kind_and_project(scope, owner, example_v0):
    async with scope(owner) as s:
        project, (image, sfx) = await _project_with(
            s, owner, example_v0, ("frame", "image/png", "f.png"), ("sfx",)
        )
        other, (foreign,) = await _project_with(s, owner, example_v0, ("voice",))
        take = VoiceTakeIn(asset_id=image.id, voice="X", duration_s=Decimal(1))
        with pytest.raises(ValidationError):  # not audio
            await svc.add_voice_take(s, owner, project.slug, "V1", take)
        with pytest.raises(ValidationError):  # audio, but an effect, not a voice
            await svc.add_voice_take(
                s, owner, project.slug, "V1", take.model_copy(update={"asset_id": sfx.id})
            )
        with pytest.raises(NotFoundError):  # a file of another project
            await svc.add_voice_take(
                s, owner, project.slug, "V1", take.model_copy(update={"asset_id": foreign.id})
            )
        assert other.id != project.id
        count = await s.scalar(
            select(func.count())
            .select_from(VoiceTake)
            .join(VoiceBlock, VoiceBlock.id == VoiceTake.block_id)
            .where(VoiceBlock.project_id == project.id)
        )
        assert count == 0


async def test_another_workspace_cannot_attach_my_file(scope, owner, stranger, example_v0):
    async with scope(owner) as s:
        _, (mine,) = await _project_with(s, owner, example_v0, ("voice",))
    async with scope(stranger) as s:
        theirs = await exchange.import_v0(s, stranger, example_v0)
        with pytest.raises(NotFoundError):  # RLS: my asset does not exist for them
            await svc.add_voice_take(
                s,
                stranger,
                theirs.slug,
                "V1",
                VoiceTakeIn(asset_id=mine.id, voice="X", duration_s=Decimal(1)),
            )


async def test_music_piece_with_an_uploaded_file_keeps_one_active(scope, owner, example_v0):
    async with scope(owner) as s:
        project, (track, other) = await _project_with(
            s, owner, example_v0, ("music", "audio/wav", "t.wav"), ("music",)
        )
        [(piece, _)] = await svc.upsert_music(
            s,
            owner,
            project.slug,
            [MusicPieceIn(name="Arreglo", asset_id=track.id, license="propia")],
        )
        assert piece.asset_id == track.id and piece.active
        assert track.license == "propia"
        [(second, _)] = await svc.upsert_music(
            s, owner, project.slug, [MusicPieceIn(name="Otra", asset_id=other.id)]
        )
        await s.refresh(piece)
        assert second.active and not piece.active  # one active piece per project
        actives = await s.scalar(
            select(func.count())
            .select_from(MusicPiece)
            .where(MusicPiece.project_id == project.id, MusicPiece.active.is_(True))
        )
        assert actives == 1
        with pytest.raises(ValidationError):  # a link or a file, not both
            await svc.upsert_music(
                s,
                owner,
                project.slug,
                [MusicPieceIn(name="Arreglo", asset_id=track.id, source="https://example.com/a")],
            )


async def test_cues_point_at_uploaded_effects(scope, owner, example_v0):
    async with scope(owner) as s:
        project, (fx, voice) = await _project_with(s, owner, example_v0, ("sfx",), ("voice",))
        cue_in = SoundCueIn(
            kind="effect",
            name="agua-rampa",
            start_s=Decimal(3),
            end_s=Decimal(6),
            anchor_shot="1.1",
            asset_id=fx.id,
        )
        [cue] = await projects_svc.add_cues(s, owner, project.slug, [cue_in])
        assert cue.asset_id == fx.id
        view = await svc.timeline(s, owner, project.slug)
        assert view["cues"][0]["has_asset"] is True
        assert view["cues"][0]["asset_id"] == str(fx.id)
        with pytest.raises(ValidationError):  # a voice file is not an effect
            await projects_svc.add_cues(
                s,
                owner,
                project.slug,
                [cue_in.model_copy(update={"name": "otro", "asset_id": voice.id})],
            )
        cues = select(func.count()).select_from(SoundCue).where(SoundCue.project_id == project.id)
        assert await s.scalar(cues) == 1


async def test_view_exposes_the_files_the_browser_plays(scope, owner, example_v0):
    async with scope(owner) as s:
        project, (track, mix, text) = await _project_with(
            s,
            owner,
            example_v0,
            ("music", "audio/wav", "t.wav"),
            ("mix", "audio/mpeg", "reference.mp3"),
            ("mix", "text/plain", "notes.txt"),
        )
        assert text.id != mix.id
        await svc.upsert_music(
            s,
            owner,
            project.slug,
            [
                MusicPieceIn(
                    name="Arreglo",
                    asset_id=track.id,
                    segments=[
                        MusicSegmentIn(
                            source_start_s=Decimal(0), source_end_s=Decimal(10), start_s=Decimal(0)
                        )
                    ],
                )
            ],
        )
        view = await svc.timeline(s, owner, project.slug)
        assert view["music"]["segments"][0]["asset_id"] == str(track.id)
        assert view["mix_file"]["asset_id"] == str(mix.id)  # only audio files count
        assert all(c["asset_id"] is None for c in view["cues"])
