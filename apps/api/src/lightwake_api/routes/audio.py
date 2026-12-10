# SPDX-License-Identifier: AGPL-3.0-or-later
"""E15 audio timeline: the view and its edits (thin layer over `services.audio`)."""

import uuid

from fastapi import APIRouter
from pydantic import BaseModel, ConfigDict

from lightwake_api.deps import CurrentActor, Db
from lightwake_domain.services import audio
from lightwake_domain.services.audio import (
    CuePatch,
    MusicPieceIn,
    SegmentIn,
    SegmentPatch,
    VoiceTakeIn,
)

router = APIRouter(prefix="/v1/projects/{ref}/audio", tags=["audio"])


class CoverIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    head: bool = True
    tail: bool = True


class ActiveTake(BaseModel):
    take_id: uuid.UUID


class BlockNarrator(BaseModel):
    narrator_id: uuid.UUID | None


@router.get("")
async def view(ref: str, actor: CurrentActor, db: Db) -> dict:
    return await audio.timeline(db, actor, ref)


@router.put("/blocks/{code}/active-take")
async def active_take(ref: str, code: str, body: ActiveTake, actor: CurrentActor, db: Db) -> dict:
    await audio.set_active_take(db, actor, ref, code, body.take_id)
    return await audio.timeline(db, actor, ref)


@router.put("/blocks/{code}/narrator")
async def block_narrator(
    ref: str, code: str, body: BlockNarrator, actor: CurrentActor, db: Db
) -> dict:
    """The block's narrator (a live one of the workspace), or null to unlink."""
    await audio.set_block_narrator(db, actor, ref, code, body.narrator_id)
    return await audio.timeline(db, actor, ref)


@router.post("/blocks/{code}/takes", status_code=201)
async def add_take(ref: str, code: str, body: VoiceTakeIn, actor: CurrentActor, db: Db) -> dict:
    """An uploaded recording (asset kind voice) as a take of the block; the first is active."""
    await audio.add_voice_take(db, actor, ref, code, body)
    return await audio.timeline(db, actor, ref)


class CueAsset(BaseModel):
    asset_id: uuid.UUID


@router.put("/cues/{cue_id}/asset")
async def put_cue_asset(
    ref: str, cue_id: uuid.UUID, body: CueAsset, actor: CurrentActor, db: Db
) -> dict:
    """Use this sound file for the cue (e.g. a generated effect): the explicit yes."""
    await audio.set_cue_asset(db, actor, ref, cue_id, body.asset_id)
    return await audio.timeline(db, actor, ref)


@router.put("/music")
async def put_music(ref: str, items: list[MusicPieceIn], actor: CurrentActor, db: Db) -> dict:
    """Music pieces keyed by name, with an uploaded file (`asset_id`) or a `source` link."""
    await audio.upsert_music(db, actor, ref, items)
    return await audio.timeline(db, actor, ref)


@router.patch("/cues/{cue_id}")
async def patch_cue(
    ref: str, cue_id: uuid.UUID, body: CuePatch, actor: CurrentActor, db: Db
) -> dict:
    await audio.update_cue(db, actor, ref, cue_id, body)
    return await audio.timeline(db, actor, ref)


@router.post("/segments", status_code=201)
async def add_segment(ref: str, body: SegmentIn, actor: CurrentActor, db: Db) -> dict:
    await audio.add_segment(db, actor, ref, body)
    return await audio.timeline(db, actor, ref)


@router.patch("/segments/{segment_id}")
async def patch_segment(
    ref: str, segment_id: uuid.UUID, body: SegmentPatch, actor: CurrentActor, db: Db
) -> dict:
    await audio.update_segment(db, actor, ref, segment_id, body)
    return await audio.timeline(db, actor, ref)


@router.delete("/segments/{segment_id}")
async def delete_segment(ref: str, segment_id: uuid.UUID, actor: CurrentActor, db: Db) -> dict:
    await audio.delete_segment(db, actor, ref, segment_id)
    return await audio.timeline(db, actor, ref)


@router.post("/mix/cover-with-music")
async def cover_with_music(ref: str, body: CoverIn, actor: CurrentActor, db: Db) -> dict:
    """Silent head or tail: the first music segment starts at 0 and/or the last ends at the
    guide's duration. 422 `mix_no_music` when there is no music with a file."""
    await audio.cover_with_music(db, actor, ref, head=body.head, tail=body.tail)
    return await audio.timeline(db, actor, ref)


@router.post("/mix/trim-to-content")
async def trim_to_content(ref: str, actor: CurrentActor, db: Db) -> dict:
    """Silent tail: the guide's duration becomes the last audible second. 422
    `mix_nothing_sounds` when nothing sounds."""
    await audio.trim_to_content(db, actor, ref)
    return await audio.timeline(db, actor, ref)
