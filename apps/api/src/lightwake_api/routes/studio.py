# SPDX-License-Identifier: AGPL-3.0-or-later
"""The voice studio (ADR-029): the view and its edits (thin layer over `services.studio`).

Every mutating route answers with the fresh `studio_view`, so the screens redraw from one payload.
"""

import uuid

from fastapi import APIRouter, Query
from pydantic import BaseModel, ConfigDict, Field

from lightwake_api.deps import CurrentActor, Db
from lightwake_domain.services import studio
from lightwake_domain.services.studio import CuePatchIn, RecordedTakeIn, TakePatchIn

router = APIRouter(prefix="/v1/projects/{ref}/studio", tags=["studio"])


class SplitIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    position: int = Field(ge=0)


class RetakeIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    take_id: uuid.UUID
    text: str


class ChosenIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    take_id: uuid.UUID


class DeleteTakesIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    take_ids: list[uuid.UUID] = Field(min_length=1, max_length=studio.MAX_DELETE_TAKES)


class VisionIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    body_md: str


@router.get("")
async def view(ref: str, actor: CurrentActor, db: Db) -> dict:
    return await studio.studio_view(db, actor, ref)


@router.get("/history")
async def history(
    ref: str, actor: CurrentActor, db: Db, limit: int = Query(20, ge=1, le=200)
) -> list[dict]:
    return await studio.history(db, actor, ref, limit)


@router.post("/blocks/{code}/split")
async def split(ref: str, code: str, body: SplitIn, actor: CurrentActor, db: Db) -> dict:
    await studio.split_cue(db, actor, ref, code, body.position)
    return await studio.studio_view(db, actor, ref)


@router.post("/cues/{cue}/merge-next")
async def merge_next(ref: str, cue: str, actor: CurrentActor, db: Db) -> dict:
    await studio.merge_cue_with_next(db, actor, ref, cue)
    return await studio.studio_view(db, actor, ref)


@router.patch("/cues/{cue}")
async def patch_cue(ref: str, cue: str, body: CuePatchIn, actor: CurrentActor, db: Db) -> dict:
    await studio.update_cue(db, actor, ref, cue, body)
    return await studio.studio_view(db, actor, ref)


@router.post("/cues/{cue}/retake")
async def retake(ref: str, cue: str, body: RetakeIn, actor: CurrentActor, db: Db) -> dict:
    await studio.request_retake(db, actor, ref, cue, body.take_id, body.text)
    return await studio.studio_view(db, actor, ref)


@router.post("/cues/{cue}/takes", status_code=201)
async def add_take(ref: str, cue: str, body: RecordedTakeIn, actor: CurrentActor, db: Db) -> dict:
    """A recording uploaded first as an asset of kind voice; the worker measures it."""
    await studio.add_recorded_take(db, actor, ref, cue, body)
    return await studio.studio_view(db, actor, ref)


@router.put("/cues/{cue}/chosen")
async def choose(ref: str, cue: str, body: ChosenIn, actor: CurrentActor, db: Db) -> dict:
    await studio.choose_take(db, actor, ref, cue, body.take_id)
    return await studio.studio_view(db, actor, ref)


@router.patch("/takes/{take_id}")
async def patch_take(
    ref: str, take_id: uuid.UUID, body: TakePatchIn, actor: CurrentActor, db: Db
) -> dict:
    await studio.update_take(db, actor, ref, take_id, body)
    return await studio.studio_view(db, actor, ref)


@router.post("/takes/{take_id}/keep-here")
async def keep_here(ref: str, take_id: uuid.UUID, actor: CurrentActor, db: Db) -> dict:
    await studio.keep_here(db, actor, ref, take_id)
    return await studio.studio_view(db, actor, ref)


@router.put("/vision")
async def vision(ref: str, body: VisionIn, actor: CurrentActor, db: Db) -> dict:
    await studio.set_vision(db, actor, ref, body.body_md)
    return await studio.studio_view(db, actor, ref)


@router.delete("/takes/{take_id}")
async def delete_take(ref: str, take_id: uuid.UUID, actor: CurrentActor, db: Db) -> dict:
    """Deletes one take (and its punch-ins). Idempotent. The fresh studio view comes back with
    `delete_result` {deleted, missing, promoted, cascade}; the file and the spend record stay."""
    result = await studio.delete_voice_takes(db, actor, ref, [take_id])
    return {**await studio.studio_view(db, actor, ref), "delete_result": result}


@router.post("/takes/delete")
async def delete_takes(ref: str, body: DeleteTakesIn, actor: CurrentActor, db: Db) -> dict:
    """The batch variant of the delete above (same answer)."""
    result = await studio.delete_voice_takes(db, actor, ref, body.take_ids)
    return {**await studio.studio_view(db, actor, ref), "delete_result": result}
