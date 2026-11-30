# SPDX-License-Identifier: AGPL-3.0-or-later
"""Music, mix and search services: idempotent upserts and the typed search hits."""

from decimal import Decimal

import pytest
from sqlalchemy import func, select

from lightwake_domain.auth import Actor
from lightwake_domain.enums import DocumentKind, ProjectKind, Role
from lightwake_domain.errors import ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import Asset, MusicPiece, MusicSegment
from lightwake_domain.schemas import (
    DocumentIn,
    LocationIn,
    PartIn,
    ProjectIn,
    ShotIn,
    VoiceBlockIn,
)
from lightwake_domain.services import audio as svc
from lightwake_domain.services import projects as projects_svc
from lightwake_domain.services import search


async def _project(s, owner, kind=ProjectKind.VIDEO):
    return await projects_svc.create_project(s, owner, ProjectIn(title="Harbour", kind=kind))


def _piece(**over):
    seg = svc.MusicSegmentIn(
        source_start_s=Decimal("4.0004"),
        source_end_s=Decimal(40),
        start_s=Decimal(10),
        gain_db=Decimal(-6),
        fade_in_s=Decimal(2),
    )
    data = {"name": "Theme", "segments": [seg], **over}
    return svc.MusicPieceIn(**data)


async def _count(s, model):
    return (await s.execute(select(func.count()).select_from(model))).scalar_one()


async def test_upsert_music_is_idempotent_and_updates_in_place(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        item = _piece(source="https://example.test/theme.mp3", license="CC-BY", lufs=Decimal(-14))
        await svc.upsert_music(s, owner, p.slug, [item])
        await svc.upsert_music(s, owner, p.slug, [item])
        assert await _count(s, MusicPiece) == 1
        assert await _count(s, MusicSegment) == 1
        assert await _count(s, Asset) == 1
        # same start_s (after rounding to ms), new out point: updated in place, not duplicated
        moved = svc.MusicSegmentIn(
            source_start_s=Decimal(4), source_end_s=Decimal(30), start_s=Decimal("10.0001")
        )
        [(piece, [seg])] = await svc.upsert_music(
            s, owner, p.slug, [svc.MusicPieceIn(name="Theme", segments=[moved])]
        )
        assert await _count(s, MusicSegment) == 1
        assert seg.source_end_s == Decimal(30)
        asset = await s.get(Asset, piece.asset_id)
        assert (asset.license, asset.lufs) == ("CC-BY", Decimal("-14.00"))


async def test_upsert_music_rules(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        with pytest.raises(ValidationError):  # licence without a source to hang on
            await svc.upsert_music(s, owner, p.slug, [_piece(license="CC0")])
        bad = svc.MusicSegmentIn(source_start_s=Decimal(5), source_end_s=Decimal(5), start_s=0)
        with pytest.raises(ValidationError):
            await svc.upsert_music(s, owner, p.slug, [svc.MusicPieceIn(name="X", segments=[bad])])
        photo = await _project(s, owner, ProjectKind.PHOTO)
        with pytest.raises(ValidationError):
            await svc.upsert_music(s, owner, photo.slug, [_piece()])
        viewer = Actor(owner.workspace_id, "v", Role.VIEWER)
        with pytest.raises(ForbiddenError):
            await svc.upsert_music(s, viewer, p.slug, [_piece()])


async def test_only_one_piece_is_active(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        await svc.upsert_music(s, owner, p.slug, [svc.MusicPieceIn(name="A")])
        await svc.upsert_music(s, owner, p.slug, [svc.MusicPieceIn(name="B")])
        await svc.upsert_music(s, owner, p.slug, [svc.MusicPieceIn(name="A")])  # no change
        act = {r.name: r.active for r in (await s.execute(select(MusicPiece))).scalars()}
        assert act == {"A": False, "B": True}
        await svc.upsert_music(s, owner, p.slug, [svc.MusicPieceIn(name="A", active=True)])
        act = {r.name: r.active for r in (await s.execute(select(MusicPiece))).scalars()}
        assert act == {"A": True, "B": False}


async def test_set_mix_patches_and_repeats(scope, owner):
    async with scope(owner) as s:
        p = await _project(s, owner)
        patch = svc.MixSettingsIn(voice_lufs=Decimal(-18), duck_db=Decimal(-14))
        for _ in range(2):
            row = await svc.set_mix(s, owner, p.slug, patch)
        assert (row.voice_lufs, row.duck_db, row.mix_lufs) == (-18, -14, -16)
        row = await svc.set_mix(s, owner, p.slug, svc.MixSettingsIn(voice_lufs=None))
        assert row.voice_lufs is None and row.duck_db == -14
        with pytest.raises(ValidationError):
            await svc.set_mix(s, owner, p.slug, svc.MixSettingsIn(duck_db=None))
        view = await svc.timeline(s, owner, p.slug)
        assert view["mix"]["duck_db"] == -14.0


async def test_search_typed_hits_and_escaping(scope, owner, stranger):
    async with scope(owner) as s:
        p = await _project(s, owner)
        await projects_svc.upsert_parts(s, owner, p.slug, [PartIn(order=1, name="One")])
        await projects_svc.upsert_shots(
            s,
            owner,
            p.slug,
            [
                ShotIn(code="1.1", what="Nets drying on the pier", sound="gulls"),
                ShotIn(code="1.2", what="Hands", light="100% overcast"),
            ],
        )
        await projects_svc.upsert_locations(
            s, owner, p.slug, [LocationIn(name="Old pier", notes="Slippery")]
        )
        await projects_svc.upsert_documents(
            s,
            owner,
            p.slug,
            [DocumentIn(kind=DocumentKind.NOTE, title="Notes", body_md="Ask about the pier.")],
        )
        await projects_svc.upsert_voice_blocks(
            s, owner, p.slug, [VoiceBlockIn(code="V1", text="The pier wakes first.")]
        )
        out = await search.search_project(s, owner, p.slug, "PIER")
        got = {(h["type"], h["code"] or h["title"]) for h in out["hits"]}
        assert ("shot", "1.1") in got and ("location", "Old pier") in got
        assert ("voice_block", "V1") in got
        assert any(h["type"] == "document" for h in out["hits"])
        shot = next(h for h in out["hits"] if h["type"] == "shot")
        assert shot["field"] == "what" and "pier" in shot["snippet"]
        # wildcards are literal, not patterns
        pct = await search.search_project(s, owner, p.slug, "100%")
        assert [h["code"] for h in pct["hits"]] == ["1.2"]
        assert (await search.search_project(s, owner, p.slug, "%%"))["hits"] == []
        only = await search.search_project(s, owner, p.slug, "pier", types=["location"])
        assert {h["type"] for h in only["hits"]} == {"location"}
        with pytest.raises(ValidationError):
            await search.search_project(s, owner, p.slug, "p")
        with pytest.raises(ValidationError):
            await search.search_project(s, owner, p.slug, "pier", types=["nope"])
    async with scope(stranger) as s2:  # another workspace sees nothing of it
        with pytest.raises(NotFoundError):
            await search.search_project(s2, stranger, p.slug, "pier")
