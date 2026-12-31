# SPDX-License-Identifier: AGPL-3.0-or-later
"""The gear catalogue (ADR-031): pieces, kits, papers, maintenance and the gear of each shot.
Thin over `lightwake_domain.services.gear`; the static `/gear/*` paths come before `/gear/{id}`."""

import datetime as dt
from typing import Any
import uuid

from fastapi import APIRouter, File, Request, Response, UploadFile
from pydantic import BaseModel

from lightwake_api.deps import CurrentActor, Db
from lightwake_api.providers import AppSettings, SpecsResearcherDep
from lightwake_domain import gear as rules
from lightwake_domain.errors import ValidationError
from lightwake_domain.schemas import (
    GearDocumentIn,
    GearEnrichIn,
    GearFromCatalogIn,
    GearImportIn,
    GearItemIn,
    GearItemPatch,
    GearKitIn,
    GearKitPatch,
    GearMaintenanceIn,
    GearModelReviewIn,
    ShotGearIn,
    ShotsGearIn,
    ShotsGearRemoveIn,
)
from lightwake_domain.services import gear as svc
from lightwake_domain.services import gear_models as models_svc
from lightwake_domain.services import gear_photo as photo_svc
from lightwake_domain.services import media

router = APIRouter(prefix="/v1", tags=["gear"])


def _iso(value: dt.date | dt.datetime | None) -> str | None:
    return value.isoformat() if value else None


def _maintenance(m) -> dict[str, Any]:
    return {
        "id": str(m.id),
        "item_id": str(m.item_id),
        "kind": m.kind,
        "done_on": _iso(m.done_on),
        "firmware_version": m.firmware_version,
        "next_due_on": _iso(m.next_due_on),
        "note": m.note,
    }


def _document(d, today: dt.date | None = None) -> dict[str, Any]:
    return {
        "id": str(d.id),
        "kind": d.kind,
        "holder": d.holder,
        "number": d.number,
        "issuer": d.issuer,
        "valid_until": _iso(d.valid_until),
        "item_id": str(d.item_id) if d.item_id else None,
        "notes": d.notes,
        "state": rules.doc_state(d.valid_until, today or dt.date.today()),
    }


async def _out(db, item) -> dict[str, Any]:
    """Refresh first: server-side defaults (updated_at) are expired after a flush."""
    await db.refresh(item)
    return svc.item_out(item)


# ── Pieces: static paths first ───────────────────────────────────────────────


@router.get("/gear")
async def list_gear(
    actor: CurrentActor,
    db: Db,
    category: str | None = None,
    status: str | None = None,
    q: str | None = None,
) -> list[dict]:
    return await svc.list_items(db, actor, category=category, status=status, q=q)


@router.post("/gear", status_code=201)
async def create_gear(data: GearItemIn, actor: CurrentActor, db: Db) -> dict:
    return await _out(db, await svc.create_item(db, actor, data))


@router.post("/gear/from-catalog", status_code=201)
async def create_from_catalog(data: GearFromCatalogIn, actor: CurrentActor, db: Db) -> list[dict]:
    return [await _out(db, i) for i in await svc.create_from_catalog(db, actor, data)]


@router.get("/gear/catalog")
async def gear_catalog(
    actor: CurrentActor, db: Db, q: str = "", category: str | None = None
) -> list[dict]:
    """The seed plus the accepted sheets of this instance (`origin` says which)."""
    return await models_svc.search_catalog(db, actor, q, category)


# ── Spec sheets: the instance catalogue and the AI search (ADR-031 §6 bis) ──


@router.get("/gear/models")
async def list_models(actor: CurrentActor, db: Db, status: str | None = None) -> list[dict]:
    return [models_svc.model_out(m) for m in await models_svc.list_models(db, actor, status)]


@router.get("/gear/models/{model_id}")
async def get_model(model_id: uuid.UUID, actor: CurrentActor, db: Db) -> dict:
    return models_svc.model_out(await models_svc.get_model(db, actor, model_id))


@router.post("/gear/models/{model_id}/review")
async def review_model(
    model_id: uuid.UUID, data: GearModelReviewIn, actor: CurrentActor, db: Db
) -> dict:
    """Accepts a proposed sheet (with corrections). 422 when a regulatory field has no official
    source and `accept_unofficial_regulatory` is not true."""
    m = await models_svc.review(db, actor, model_id, data)
    await db.refresh(m)
    return models_svc.model_out(m)


@router.post("/gear/models/{model_id}/reject")
async def reject_model(model_id: uuid.UUID, actor: CurrentActor, db: Db) -> dict:
    m = await models_svc.reject(db, actor, model_id)
    await db.refresh(m)
    return models_svc.model_out(m)


@router.get("/gear/enrich/availability")
async def enrich_availability(
    actor: CurrentActor, db: Db, settings: AppSettings, category: str | None = None
) -> dict:
    return await models_svc.availability(
        db,
        actor,
        network_enabled=settings.ai_network_enabled,
        category=category,
        managed_providers=settings.managed_providers,
        research_model=settings.research_model,
    )


@router.post("/gear/enrich")
async def enrich(
    data: GearEnrichIn,
    response: Response,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    make_researcher: SpecsResearcherDep,
) -> dict:
    """Looks in the seed and the catalogue first (free): a match comes back as `found` and nothing
    is budgeted. Otherwise budgets a generation (201): it spends nothing until the owner approves."""
    out = await models_svc.request_enrichment(
        db,
        actor,
        data,
        make_researcher=make_researcher,
        network_enabled=settings.ai_network_enabled,
        managed_providers=settings.managed_providers,
        research_model=settings.research_model,
    )
    if out["found"]:
        return {"found": out["found"], "generation": None, "estimate": None, "provider": None}
    response.status_code = 201
    return {
        "found": [],
        "generation": models_svc.generation_out(out["generation"]),
        "estimate": out["estimate"],
        "provider": out["provider"],
    }


@router.get("/gear/enrich/{generation_id}")
async def enrich_status(generation_id: uuid.UUID, actor: CurrentActor, db: Db) -> dict:
    """Polling: the generation (status budgeted/approved/running/completed/failed/discarded) and,
    once done, the proposed sheet."""
    return await models_svc.enrichment_status(db, actor, generation_id)


@router.post("/gear/enrich/{generation_id}/approve")
async def enrich_approve(
    generation_id: uuid.UUID, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    """The explicit yes (cap-checked): approves and queues the `enrich_gear` job."""
    gen = await models_svc.approve_enrichment(
        db, actor, generation_id, managed=settings.managed_providers
    )
    return models_svc.generation_out(gen)


@router.post("/gear/enrich/{generation_id}/discard")
async def enrich_discard(generation_id: uuid.UUID, actor: CurrentActor, db: Db) -> dict:
    return models_svc.generation_out(await models_svc.discard_enrichment(db, actor, generation_id))


class ImportPreviewIn(BaseModel):
    text: str


@router.post("/gear/import/preview")
async def import_preview(data: ImportPreviewIn, actor: CurrentActor) -> list[dict]:
    return svc.import_preview(actor, data.text)


@router.post("/gear/import", status_code=201)
async def import_commit(data: GearImportIn, actor: CurrentActor, db: Db) -> list[dict]:
    return [await _out(db, i) for i in await svc.import_commit(db, actor, data)]


@router.get("/gear/alerts")
async def gear_alerts(actor: CurrentActor, db: Db, date: dt.date | None = None) -> list[dict]:
    return await svc.alerts(db, actor, date or dt.date.today())


# kits


@router.get("/gear/kits")
async def list_kits(actor: CurrentActor, db: Db) -> list[dict]:
    return await svc.list_kits(db, actor)


@router.post("/gear/kits", status_code=201)
async def create_kit(data: GearKitIn, actor: CurrentActor, db: Db) -> dict:
    return await svc.create_kit(db, actor, data)


@router.patch("/gear/kits/{kit_id}")
async def update_kit(kit_id: uuid.UUID, patch: GearKitPatch, actor: CurrentActor, db: Db) -> dict:
    return await svc.update_kit(db, actor, kit_id, patch)


@router.delete("/gear/kits/{kit_id}", status_code=204)
async def delete_kit(kit_id: uuid.UUID, actor: CurrentActor, db: Db) -> Response:
    await svc.delete_kit(db, actor, kit_id)
    return Response(status_code=204)


# papers


@router.get("/gear/documents")
async def list_documents(actor: CurrentActor, db: Db) -> list[dict]:
    return await svc.list_documents(db, actor)


@router.post("/gear/documents", status_code=201)
async def create_document(data: GearDocumentIn, actor: CurrentActor, db: Db) -> dict:
    doc = await svc.create_document(db, actor, data)
    await db.refresh(doc)
    return _document(doc)


@router.patch("/gear/documents/{doc_id}")
async def update_document(
    doc_id: uuid.UUID, data: GearDocumentIn, actor: CurrentActor, db: Db
) -> dict:
    doc = await svc.update_document(db, actor, doc_id, data)
    await db.refresh(doc)
    return _document(doc)


@router.delete("/gear/documents/{doc_id}", status_code=204)
async def delete_document(doc_id: uuid.UUID, actor: CurrentActor, db: Db) -> Response:
    await svc.delete_document(db, actor, doc_id)
    return Response(status_code=204)


# ── One piece ────────────────────────────────────────────────────────────────


@router.get("/gear/{item_id}")
async def get_gear(item_id: uuid.UUID, actor: CurrentActor, db: Db) -> dict:
    return await svc.get_item(db, actor, item_id)


@router.patch("/gear/{item_id}")
async def update_gear(
    item_id: uuid.UUID, patch: GearItemPatch, actor: CurrentActor, db: Db
) -> dict:
    return await _out(db, await svc.update_item(db, actor, item_id, patch))


@router.delete("/gear/{item_id}", status_code=204)
async def delete_gear(item_id: uuid.UUID, actor: CurrentActor, db: Db) -> Response:
    await svc.delete_item(db, actor, item_id)
    return Response(status_code=204)


@router.post("/gear/{item_id}/maintenance", status_code=201)
async def add_maintenance(
    item_id: uuid.UUID, data: GearMaintenanceIn, actor: CurrentActor, db: Db
) -> dict:
    entry = await svc.add_maintenance(db, actor, item_id, data)
    await db.refresh(entry)
    return _maintenance(entry)


@router.post("/gear/{item_id}/photo")
async def set_photo(
    item_id: uuid.UUID,
    request: Request,
    actor: CurrentActor,
    db: Db,
    file: UploadFile = File(...),
) -> dict:
    """The piece's photo: an image only, stored as a workspace-level asset (no project)."""
    actor.write()
    mime = media.normalize_mime(file.content_type)
    if mime not in media.IMAGE_MIMES:
        raise ValidationError("a gear photo must be an image", mime=mime)
    await svc.get_item(db, actor, item_id)  # the piece must exist in this workspace first
    data = await file.read(media.MAX_UPLOAD + 1)
    item = await photo_svc.store_photo(
        db,
        actor,
        request.app.state.storage,
        item_id,
        data,
        mime=mime,
        original_name=file.filename,
    )
    return await _out(db, item)


class PhotoUrlIn(BaseModel):
    url: str


@router.post("/gear/{item_id}/photo/from-url", status_code=202)
async def photo_from_url(
    item_id: uuid.UUID, data: PhotoUrlIn, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    """A pasted link: the worker downloads it, checks it is a real image and stores it as our
    own asset. Answers the job to follow with `GET .../photo/jobs/{job_id}`."""
    job = await photo_svc.request_from_url(
        db, actor, item_id, data.url, network_enabled=settings.gear_photo_network_enabled
    )
    return photo_svc.job_status(job)


@router.get("/gear/{item_id}/photo/jobs/{job_id}")
async def photo_job(item_id: uuid.UUID, job_id: uuid.UUID, actor: CurrentActor, db: Db) -> dict:
    return photo_svc.job_status(await photo_svc.get_job(db, actor, job_id))


@router.delete("/gear/{item_id}/photo")
async def remove_photo(item_id: uuid.UUID, actor: CurrentActor, db: Db) -> dict:
    """Unlinks the photo; the stored original is kept (it is never deleted with a row)."""
    return await _out(db, await svc.remove_photo(db, actor, item_id))


# ── The gear of a shot and of a project ──────────────────────────────────────


@router.put("/projects/{ref}/shots/gear")
async def add_gear_to_shots(ref: str, data: ShotsGearIn, actor: CurrentActor, db: Db) -> dict:
    """Add pieces to many shots, all or nothing (project editor or above)."""
    return await svc.add_gear_to_shots(db, actor, ref, data)


@router.delete("/projects/{ref}/shots/gear")
async def remove_gear_from_shots(
    ref: str, data: ShotsGearRemoveIn, actor: CurrentActor, db: Db
) -> dict:
    """Take exactly these pieces off these shots, all or nothing: undoes a bulk add."""
    return await svc.remove_gear_from_shots(db, actor, ref, data)


@router.get("/projects/{ref}/shots/{code}/gear")
async def shot_gear(ref: str, code: str, actor: CurrentActor, db: Db) -> list[dict]:
    return await svc.shot_gear(db, actor, ref, code)


@router.put("/projects/{ref}/shots/{code}/gear")
async def set_shot_gear(
    ref: str, code: str, data: ShotGearIn, actor: CurrentActor, db: Db
) -> list[dict]:
    return await svc.set_shot_gear(db, actor, ref, code, data)


class KitRefIn(BaseModel):
    kit_id: uuid.UUID


@router.post("/projects/{ref}/shots/{code}/gear/kit")
async def add_kit_to_shot(
    ref: str, code: str, data: KitRefIn, actor: CurrentActor, db: Db
) -> list[dict]:
    return await svc.add_kit_to_shot(db, actor, ref, code, data.kit_id)


@router.get("/projects/{ref}/shots/{code}/drone-check")
async def drone_check(
    ref: str, code: str, actor: CurrentActor, db: Db, date: dt.date | None = None
) -> dict:
    return await svc.drone_check(db, actor, ref, code, date)


@router.get("/projects/{ref}/gear/checklist")
async def gear_checklist(
    ref: str, actor: CurrentActor, db: Db, date: dt.date | None = None
) -> dict:
    return await svc.checklist(db, actor, ref, date)
