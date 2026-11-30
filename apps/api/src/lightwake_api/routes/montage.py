# SPDX-License-Identifier: AGPL-3.0-or-later
"""Takes (rushes) and the montage: the runner's upload, rating and ordering, the conform package."""

import json
from typing import Annotated
import uuid

from fastapi import APIRouter, File, Form, Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field
from pydantic import ValidationError as PydanticError

from lightwake_api.deps import CurrentActor, Db
from lightwake_domain.errors import ValidationError
from lightwake_domain.services import media, takes

router = APIRouter(prefix="/v1", tags=["montage"])


@router.put("/runner/rushes/{ref}")
async def put_rushes(
    ref: str,
    request: Request,
    actor: CurrentActor,
    db: Db,
    report: Annotated[str, Form()],
    stills: Annotated[list[UploadFile] | None, File()] = None,
) -> dict:
    """The runner's report: JSON `report` (`{"takes": [...]}`) plus one image file per take."""
    try:
        parsed = takes.RushReport.model_validate(json.loads(report))
    except (json.JSONDecodeError, PydanticError) as exc:
        raise ValidationError("the rushes report is not valid") from exc
    files: dict[str, tuple[bytes, str]] = {}
    for f in stills or []:
        data = await f.read(media.MAX_UPLOAD + 1)
        if len(data) > media.MAX_UPLOAD:
            raise ValidationError("a still is too large", max_bytes=media.MAX_UPLOAD)
        files[f.filename or ""] = (data, media.normalize_mime(f.content_type))
    return await takes.upsert_report(db, actor, request.app.state.storage, ref, parsed, files)


@router.get("/projects/{ref}/takes")
async def list_takes(
    ref: str, actor: CurrentActor, db: Db, shot: str | None = None, best: bool | None = None
) -> list[dict]:
    return await takes.list_takes(db, actor, ref, shot=shot, best=best)


class TakePatch(BaseModel):
    model_config = ConfigDict(extra="forbid")
    rating: int | None = Field(default=None, ge=0, le=5)
    best: bool | None = None
    note: str | None = Field(default=None, max_length=2000)
    metaphor: str | None = Field(default=None, max_length=500)
    shot: str | None = Field(default=None, max_length=16)


@router.patch("/projects/{ref}/takes/{take_id}")
async def patch_take(
    ref: str, take_id: uuid.UUID, data: TakePatch, actor: CurrentActor, db: Db
) -> dict:
    changes = {k: getattr(data, k) for k in data.model_fields_set}
    return await takes.update_take(db, actor, ref, take_id, **changes)


class MontageIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    take_ids: list[uuid.UUID] = Field(max_length=500)


@router.get("/projects/{ref}/montage")
async def get_montage(ref: str, actor: CurrentActor, db: Db) -> list[dict]:
    return await takes.get_montage(db, actor, ref)


@router.put("/projects/{ref}/montage")
async def put_montage(ref: str, data: MontageIn, actor: CurrentActor, db: Db) -> list[dict]:
    return await takes.set_montage(db, actor, ref, data.take_ids)


@router.post("/projects/{ref}/montage/conform", status_code=201)
async def create_conform(ref: str, actor: CurrentActor, db: Db) -> dict:
    export = await takes.create_conform_package(db, actor, ref)
    manifest = export.params["manifest"]
    return {
        "package_id": str(export.id),
        "project": manifest["project"],
        "items": len(manifest["items"]),
    }


@router.get("/runner/conform/{package_id}")
async def get_conform(package_id: uuid.UUID, actor: CurrentActor, db: Db) -> dict:
    return await takes.get_conform_manifest(db, actor, package_id)
