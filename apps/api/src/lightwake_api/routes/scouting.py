# SPDX-License-Identifier: AGPL-3.0-or-later
"""Scouting photos (E12): upload several, read them with their EXIF and sun. Thin over the service."""

import uuid

from fastapi import APIRouter, File, Form, Request, UploadFile
from pydantic import BaseModel

from lightwake_api.deps import CurrentActor, Db
from lightwake_domain.services import media
from lightwake_domain.services import scouting as svc

router = APIRouter(prefix="/v1", tags=["scouting"])


@router.post("/projects/{ref}/scouting", status_code=201)
async def upload(
    ref: str,
    request: Request,
    actor: CurrentActor,
    db: Db,
    files: list[UploadFile] = File(...),
    x: float | None = Form(None),
    y: float | None = Form(None),
) -> dict:
    """Per-file results: a refused file (HEIC, not an image, unreadable) carries its error and
    does not stop the rest. `x`/`y` place the proposed site on the canvas (E26 drop)."""
    payload = [
        (
            f.filename,
            f.content_type or "application/octet-stream",
            await f.read(media.MAX_UPLOAD + 1),
        )
        for f in files
    ]
    results = await svc.upload(
        db,
        actor,
        request.app.state.storage,
        ref,
        payload,
        canvas_at=(x, y) if x is not None and y is not None else None,
    )
    views = {p["id"]: p for p in await svc.list_photos(db, actor, ref)}
    return {
        "items": [
            {
                "name": r.name,
                "error": r.error,
                "duplicate": r.duplicate,
                "photo": views.get(str(r.asset.id)) if r.asset else None,
            }
            for r in results
        ]
    }


@router.get("/projects/{ref}/scouting")
async def list_photos(ref: str, actor: CurrentActor, db: Db) -> list[dict]:
    return await svc.list_photos(db, actor, ref)


class PhotoPatch(BaseModel):
    location_id: uuid.UUID | None = None
    clear_location: bool = False
    timezone: str | None = None


@router.patch("/projects/{ref}/scouting/{asset_id}")
async def patch_photo(
    ref: str, asset_id: uuid.UUID, data: PhotoPatch, actor: CurrentActor, db: Db
) -> dict:
    """The user's call on a photo: attach it to a location, or say which zone its clock was in."""
    await svc.set_photo(
        db,
        actor,
        ref,
        asset_id,
        location_id=data.location_id,
        timezone=data.timezone,
        clear_location=data.clear_location,
    )
    return next(p for p in await svc.list_photos(db, actor, ref) if p["id"] == str(asset_id))


@router.get("/locations/{location_id}/scouting")
async def location_photos(location_id: uuid.UUID, actor: CurrentActor, db: Db) -> list[dict]:
    return await svc.location_photos(db, actor, location_id)
