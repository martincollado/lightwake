# SPDX-License-Identifier: AGPL-3.0-or-later
"""Uploads, frame versions, the reference library and people."""

import uuid

from fastapi import APIRouter, File, Form, Request, UploadFile
from pydantic import BaseModel

from lightwake_api.deps import CurrentActor, Db
from lightwake_domain.enums import AssetKind
from lightwake_domain.references import instagram_service
from lightwake_domain.schemas import PersonBulkIn, PersonIn, PersonPatch
from lightwake_domain.services import media
from lightwake_domain.services import preparation as preparation_svc
from lightwake_domain.services import projects as svc
from lightwake_domain.services.common import get_project

router = APIRouter(prefix="/v1", tags=["media"])


def _asset(a) -> dict:
    return {
        "id": str(a.id),
        "kind": a.kind,
        "mime": a.mime,
        "bytes": a.bytes,
        "name": a.original_name,
        "sha256": a.sha256,
    }


@router.post("/projects/{ref}/assets", status_code=201)
async def upload(
    ref: str,
    request: Request,
    actor: CurrentActor,
    db: Db,
    file: UploadFile = File(...),
    kind: AssetKind = Form(AssetKind.FILE),
) -> dict:
    project = await get_project(db, actor, ref)
    data = await file.read(media.MAX_UPLOAD + 1)
    asset = await media.store_asset(
        db,
        actor,
        request.app.state.storage,
        data,
        kind=kind,
        mime=file.content_type or "application/octet-stream",
        project=project,
        original_name=file.filename,
    )
    return _asset(asset)


class FrameIn(BaseModel):
    asset_id: uuid.UUID
    activate: bool | None = None


def _frame(f, origin: str) -> dict:
    return {
        "version": f.version,
        "asset": str(f.asset_id),
        "active": f.active,
        "prompt": f.shot_prompt,  # kept for existing clients: the shot's own prompt
        "shot_prompt": f.shot_prompt,
        "style_prompt": f.style_prompt,
        "origin": origin,
        "generation_id": str(f.generation_id) if f.generation_id else None,
        "note": f.note,
        "created_at": f.created_at.isoformat() if f.created_at else None,
    }


async def _frame_out(db, actor, frame) -> dict:
    return _frame(frame, (await media.frame_origins(db, actor, [frame]))[frame.id])


@router.get("/projects/{ref}/shots/{code}/frames")
async def frames(ref: str, code: str, actor: CurrentActor, db: Db) -> list[dict]:
    found = await media.list_frames(db, actor, ref, code)
    origins = await media.frame_origins(db, actor, found)
    return [_frame(f, origins[f.id]) for f in found]


@router.post("/projects/{ref}/shots/{code}/frames", status_code=201)
async def add_frame(ref: str, code: str, data: FrameIn, actor: CurrentActor, db: Db) -> dict:
    frame = await media.add_frame(db, actor, ref, code, data.asset_id, activate=data.activate)
    await db.flush()
    await db.refresh(frame)
    return await _frame_out(db, actor, frame)


@router.post("/projects/{ref}/shots/{code}/frames/{version}/activate")
async def activate(ref: str, code: str, version: int, actor: CurrentActor, db: Db) -> dict:
    frame = await media.activate_frame(db, actor, ref, code, version)
    await db.flush()
    await db.refresh(frame)
    return await _frame_out(db, actor, frame)


class ReferenceIn(BaseModel):
    asset_id: uuid.UUID
    title: str = ""
    source: str | None = None
    tags: list[str] = []
    note: str | None = None


def _reference(r, license: str | None = None, instagram: dict | None = None) -> dict:
    return {
        "id": str(r.id),
        "asset": str(r.asset_id),
        "title": r.title,
        "source": r.source,
        "tags": r.tags,
        "note": r.note,
        "license": license,
        # set for an Instagram link (url, shortcode, kind, author, collections, has_screenshot)
        "instagram": instagram,
    }


@router.get("/references")
async def references(actor: CurrentActor, db: Db, tag: str | None = None) -> list[dict]:
    rows = await media.list_references(db, actor, tag)
    licenses = await media.reference_licenses(db, rows)
    ig = await instagram_service.describe_many(db, rows)
    return [_reference(r, licenses.get(r.id), ig.get(r.id)) for r in rows]


@router.post("/references", status_code=201)
async def add_reference(data: ReferenceIn, actor: CurrentActor, db: Db) -> dict:
    return _reference(
        await media.add_reference(
            db,
            actor,
            data.asset_id,
            title=data.title,
            source=data.source,
            tags=data.tags,
            note=data.note,
        )
    )


@router.delete("/references/{reference_id}", status_code=204)
async def remove_reference(reference_id: uuid.UUID, actor: CurrentActor, db: Db) -> None:
    await media.remove_reference(db, actor, reference_id)


@router.post("/references/upload", status_code=201)
async def upload_reference(
    request: Request,
    actor: CurrentActor,
    db: Db,
    file: UploadFile = File(...),
    title: str = Form(""),
    tags: str = Form(""),
) -> dict:
    data = await file.read(media.MAX_UPLOAD + 1)
    asset = await media.store_asset(
        db,
        actor,
        request.app.state.storage,
        data,
        kind=AssetKind.REFERENCE,
        mime=file.content_type or "application/octet-stream",
        original_name=file.filename,
    )
    ref = await media.add_reference(
        db, actor, asset.id, title=title, tags=[t for t in tags.split(",") if t]
    )
    return _reference(ref)


@router.get("/projects/{ref}/people")
async def people(ref: str, actor: CurrentActor, db: Db) -> list[dict]:
    return await preparation_svc.list_people(db, actor, ref)


@router.post("/projects/{ref}/people", status_code=201)
async def add_people(ref: str, items: list[PersonIn], actor: CurrentActor, db: Db) -> list[dict]:
    added = await svc.add_people(db, actor, ref, items)
    project = await get_project(db, actor, ref)
    return await preparation_svc.people_json(db, project, added)


@router.patch("/projects/{ref}/people")
async def update_people(ref: str, data: PersonBulkIn, actor: CurrentActor, db: Db) -> list[dict]:
    """Atomic bulk edit of image releases (and its undo)."""
    return await preparation_svc.update_people(db, actor, ref, data.items)


@router.patch("/projects/{ref}/people/{person_id}")
async def update_person(
    ref: str, person_id: uuid.UUID, data: PersonPatch, actor: CurrentActor, db: Db
) -> dict:
    """A workspace contact, or another project's person, is a 404."""
    return await preparation_svc.update_person(db, actor, ref, person_id, data)
