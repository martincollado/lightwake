# SPDX-License-Identifier: AGPL-3.0-or-later
"""Projects and their content. Every route is a thin call into lightwake_domain services."""

from datetime import date, datetime
from typing import Annotated, Any
import uuid

from fastapi import APIRouter, Body, Query, Request
from fastapi.responses import Response
from pydantic import BaseModel, Field

from lightwake_api.deps import CurrentActor, Db
from lightwake_api.providers import AppSettings
from lightwake_domain import exchange, project_templates
from lightwake_domain.enums import ChecklistKind, PermitStatus, RealityStatus
from lightwake_domain.schemas import (
    DocumentCreate,
    DocumentIn,
    DocumentPatch,
    LocationIn,
    PartIn,
    PermitIn,
    ProjectCoverIn,
    ProjectIn,
    ProjectPatch,
    ProjectSummary,
    ProposalIn,
    RealityIn,
    ShotIn,
    SoundCueIn,
    VoiceBlockIn,
)
from lightwake_domain.services import canvas, guide_export, proposals, snapshots
from lightwake_domain.services import deletes as deletes_svc
from lightwake_domain.services import documents as documents_svc
from lightwake_domain.services import project_templates as templates_svc
from lightwake_domain.services import projects as svc
from lightwake_domain.services import settings as settings_svc
from lightwake_domain.services.common import get_project

router = APIRouter(prefix="/v1", tags=["projects"])


def _summary(p: Any) -> dict:
    return ProjectSummary.model_validate(p).model_dump(mode="json")


@router.get("/projects")
async def list_projects(actor: CurrentActor, db: Db) -> list[dict]:
    projects = await svc.list_projects(db, actor)
    await svc.attach_list_stats(db, projects)
    return [_summary(p) for p in projects]


@router.post("/projects", status_code=201)
async def create_project(data: ProjectIn, actor: CurrentActor, db: Db) -> dict:
    project = await svc.create_project(db, actor, data)
    await settings_svc.apply_templates(db, actor, project.id)
    return _summary(project)


@router.get("/templates")
async def list_templates(
    actor: CurrentActor, locale: Annotated[str, Query(pattern="^(es|en)$")] = "es"
) -> list[dict]:
    """The template gallery (ADR-043): id, kind, name, description, parts, shots, duration hint.
    Names, descriptions and the structure's part names follow `locale`."""
    return project_templates.catalogue(locale)


class FromTemplateIn(BaseModel):
    template_id: str
    locale: str = Field(default="es", pattern="^(es|en)$")
    name: str = Field(min_length=1, max_length=300)
    options: project_templates.TemplateOptions = Field(
        default_factory=project_templates.TemplateOptions
    )


@router.post("/projects/from-template", status_code=201)
async def create_from_template(data: FromTemplateIn, actor: CurrentActor, db: Db) -> dict:
    project = await templates_svc.create_project_from_template(
        db, actor, data.template_id, data.name, data.options, data.locale
    )
    return _summary(project)


@router.post("/import/v0", status_code=201)
async def import_v0(actor: CurrentActor, db: Db, data: dict = Body(...)) -> dict:
    project = await exchange.import_v0(db, actor, data)
    # An imported project opens on a laid-out canvas, never an empty board.
    await canvas.layout_by_parts(db, actor, project.slug)
    return _summary(project)


@router.post("/import/project", status_code=201)
async def import_project(actor: CurrentActor, db: Db, data: dict = Body(...)) -> dict:
    """Imports an exchange document (`lightwake/1` or `/2`, with its comment threads if any)."""
    project = await exchange.import_project(db, actor, data)
    await canvas.layout_by_parts(db, actor, project.slug)
    return _summary(project)


@router.get("/projects/{ref}")
async def get_project_doc(ref: str, actor: CurrentActor, db: Db, comments: bool = False) -> dict:
    return await exchange.export_project(db, actor, ref, include_comments=comments)


@router.get("/projects/{ref}/v0")
async def get_project_v0(ref: str, actor: CurrentActor, db: Db) -> dict:
    return exchange.to_v0(await exchange.export_project(db, actor, ref))


@router.patch("/projects/{ref}")
async def patch_project(ref: str, data: ProjectPatch, actor: CurrentActor, db: Db) -> dict:
    return _summary(await svc.update_project(db, actor, ref, data))


@router.put("/projects/{ref}/cover")
async def put_cover(ref: str, data: ProjectCoverIn, actor: CurrentActor, db: Db) -> dict:
    """Makes an image the project already uses (a frame, a reference or a scouting photo) its cover."""
    project = await get_project(db, actor, ref)
    return _summary(await svc.set_project_cover(db, actor, project, data.asset_id))


@router.delete("/projects/{ref}/cover")
async def delete_cover(ref: str, actor: CurrentActor, db: Db) -> dict:
    project = await get_project(db, actor, ref)
    return _summary(await svc.set_project_cover(db, actor, project, None))


@router.delete("/projects/{ref}", status_code=204)
async def delete_project(ref: str, confirm: str, actor: CurrentActor, db: Db) -> None:
    await svc.delete_project(db, actor, ref, confirm)


@router.put("/projects/{ref}/parts")
async def put_parts(ref: str, items: list[PartIn], actor: CurrentActor, db: Db) -> dict:
    await svc.upsert_parts(db, actor, ref, items)
    return {"count": len(items)}


@router.put("/projects/{ref}/shots")
async def put_shots(ref: str, items: list[ShotIn], actor: CurrentActor, db: Db) -> dict:
    await svc.upsert_shots(db, actor, ref, items)
    return {"count": len(items)}


class OrderIn(BaseModel):
    order: list[str]


@router.post("/projects/{ref}/shots/order")
async def order_shots(ref: str, data: OrderIn, actor: CurrentActor, db: Db) -> dict:
    await svc.move_shots(db, actor, ref, data.order)
    return {"count": len(data.order)}


@router.put("/projects/{ref}/shots/{code}/reality")
async def put_reality(ref: str, code: str, data: RealityIn, actor: CurrentActor, db: Db) -> dict:
    shot = await svc.set_reality(db, actor, ref, code, data)
    return {"code": code, "status": shot.reality_status}


@router.put("/projects/{ref}/locations")
async def put_locations(ref: str, items: list[LocationIn], actor: CurrentActor, db: Db) -> dict:
    await svc.upsert_locations(db, actor, ref, items)
    return {"count": len(items)}


@router.put("/projects/{ref}/permits")
async def put_permits(ref: str, items: list[PermitIn], actor: CurrentActor, db: Db) -> dict:
    await svc.upsert_permits(db, actor, ref, items)
    return {"count": len(items)}


@router.put("/projects/{ref}/documents")
async def put_documents(ref: str, items: list[DocumentIn], actor: CurrentActor, db: Db) -> dict:
    await svc.upsert_documents(db, actor, ref, items)
    return {"count": len(items)}


@router.post("/projects/{ref}/documents", status_code=201)
async def create_document(ref: str, data: DocumentCreate, actor: CurrentActor, db: Db) -> dict:
    """One new document. A title already used by one of the same kind is a 409."""
    return await documents_svc.create_document(db, actor, ref, data)


@router.patch("/projects/{ref}/documents/{document_id}")
async def update_document(
    ref: str, document_id: uuid.UUID, data: DocumentPatch, actor: CurrentActor, db: Db
) -> dict:
    """Patch by id, so a rename keeps the row. A newer row than `expected_updated_at` is a 409
    `stale`."""
    return await documents_svc.update_document(db, actor, ref, document_id, data)


@router.delete("/projects/{ref}/documents/{document_id}")
async def delete_document(
    ref: str,
    document_id: uuid.UUID,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    expected_updated_at: datetime | None = None,
) -> dict:
    """ADR-036: an automatic snapshot first, as the bulk delete."""
    result = await documents_svc.delete_document(
        db,
        actor,
        ref,
        document_id,
        expected_updated_at=expected_updated_at,
        keep_auto=settings.auto_snapshots_keep,
    )
    return result.to_dict()


@router.put("/projects/{ref}/voice-blocks")
async def put_voice(ref: str, items: list[VoiceBlockIn], actor: CurrentActor, db: Db) -> dict:
    await svc.upsert_voice_blocks(db, actor, ref, items)
    return {"count": len(items)}


@router.post("/projects/{ref}/cues", status_code=201)
async def post_cues(ref: str, items: list[SoundCueIn], actor: CurrentActor, db: Db) -> dict:
    await svc.add_cues(db, actor, ref, items)
    return {"count": len(items)}


class ChecklistIn(BaseModel):
    list: ChecklistKind
    texts: list[str]


@router.post("/projects/{ref}/checklists", status_code=201)
async def post_checklist(ref: str, data: ChecklistIn, actor: CurrentActor, db: Db) -> dict:
    await svc.add_checklist_items(db, actor, ref, data.list, data.texts)
    return {"count": len(data.texts)}


@router.get("/projects/{ref}/pending")
async def pending(ref: str, actor: CurrentActor, db: Db) -> dict:
    doc = await exchange.export_project(db, actor, ref)
    coords = {loc["name"] for loc in doc["locations"] if loc["lat"] is not None}
    return {
        "to_check": [
            s["code"] for s in doc["shots"] if s["reality"]["status"] == RealityStatus.TO_CHECK
        ],
        "no_coords": [s["code"] for s in doc["shots"] if not (set(s["locations"]) & coords)],
        "permits_not_requested": [
            p["entity"] for p in doc["permits"] if p["status"] == PermitStatus.NOT_REQUESTED
        ],
        "no_frame": [s["code"] for s in doc["shots"] if not s["frame"]],
        "not_shot": [s["code"] for s in doc["shots"] if s["shoot_status"] == "pending"],
    }


# ── Deletes (ADR-036): automatic snapshot first, then delete, one transaction ──


class DeleteIn(BaseModel):
    """What to delete: shot codes or ids, part numbers or ids, and so on (see the service)."""

    refs: list[str]


class DeletePartsIn(DeleteIn):
    with_shots: bool = False


@router.delete("/projects/{ref}/shots")
async def delete_shots(
    ref: str, data: DeleteIn, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    keep = settings.auto_snapshots_keep
    return (await deletes_svc.delete_shots(db, actor, ref, data.refs, keep_auto=keep)).to_dict()


@router.delete("/projects/{ref}/shots/examples")
async def delete_example_shots(
    ref: str, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    """Deletes the shots still marked as template examples (ADR-043), with an automatic snapshot."""
    result = await deletes_svc.delete_example_shots(
        db, actor, ref, keep_auto=settings.auto_snapshots_keep
    )
    return result.to_dict()


@router.delete("/projects/{ref}/parts")
async def delete_parts(
    ref: str, data: DeletePartsIn, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    result = await deletes_svc.delete_parts(
        db,
        actor,
        ref,
        data.refs,
        with_shots=data.with_shots,
        keep_auto=settings.auto_snapshots_keep,
    )
    return result.to_dict()


@router.delete("/projects/{ref}/locations")
async def delete_locations(
    ref: str, data: DeleteIn, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    keep = settings.auto_snapshots_keep
    return (await deletes_svc.delete_locations(db, actor, ref, data.refs, keep_auto=keep)).to_dict()


@router.delete("/projects/{ref}/permits")
async def delete_permits(
    ref: str, data: DeleteIn, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    keep = settings.auto_snapshots_keep
    return (await deletes_svc.delete_permits(db, actor, ref, data.refs, keep_auto=keep)).to_dict()


@router.delete("/projects/{ref}/people")
async def delete_people(
    ref: str, data: DeleteIn, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    keep = settings.auto_snapshots_keep
    return (await deletes_svc.delete_people(db, actor, ref, data.refs, keep_auto=keep)).to_dict()


@router.delete("/projects/{ref}/documents")
async def delete_documents(
    ref: str, data: DeleteIn, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    keep = settings.auto_snapshots_keep
    return (await deletes_svc.delete_documents(db, actor, ref, data.refs, keep_auto=keep)).to_dict()


# ── Proposals and snapshots ─────────────────────────────────────────────────


def _proposal(p: Any) -> dict:
    return {
        "id": str(p.id),
        "request": p.request,
        "summary": p.summary,
        "criteria": p.criteria,
        "changes": p.changes,
        # card-by-card decisions (index -> applied|discarded) of a board still being reviewed
        "decided": {str(k): v for k, v in proposals.decided_of(p).items()},
        "estimated_cost": float(p.estimated_cost) if p.estimated_cost is not None else None,
        "status": p.status,
        "origin": p.origin,
        "created_at": p.created_at.isoformat() if p.created_at else None,
    }


@router.get("/projects/{ref}/proposals")
async def list_proposals(ref: str, actor: CurrentActor, db: Db) -> list[dict]:
    return [_proposal(p) for p in await proposals.list_pending(db, actor, ref)]


@router.post("/projects/{ref}/proposals", status_code=201)
async def create_proposal(ref: str, data: ProposalIn, actor: CurrentActor, db: Db) -> dict:
    return _proposal(await proposals.propose(db, actor, ref, data, origin=actor.via))


class AcceptIn(BaseModel):
    only: list[int] | None = None


@router.post("/projects/{ref}/proposals/{pid}/accept")
async def accept(ref: str, pid: uuid.UUID, data: AcceptIn, actor: CurrentActor, db: Db) -> dict:
    return _proposal(await proposals.accept(db, actor, ref, pid, data.only))


@router.post("/projects/{ref}/proposals/{pid}/discard")
async def discard(ref: str, pid: uuid.UUID, actor: CurrentActor, db: Db) -> dict:
    return _proposal(await proposals.discard(db, actor, ref, pid))


class SnapshotIn(BaseModel):
    label: str


@router.get("/projects/{ref}/snapshots")
async def list_snapshots(ref: str, actor: CurrentActor, db: Db) -> list[dict]:
    return [
        {
            "id": str(s.id),
            "label": s.label,
            "created_by": s.created_by,
            "created_at": s.created_at.isoformat(),
        }
        for s in await snapshots.list_snapshots(db, actor, ref)
    ]


@router.post("/projects/{ref}/snapshots", status_code=201)
async def take_snapshot(ref: str, data: SnapshotIn, actor: CurrentActor, db: Db) -> dict:
    snap = await snapshots.take(db, actor, ref, data.label, created_by=actor.via)
    return {"id": str(snap.id), "label": snap.label}


@router.post("/projects/{ref}/snapshots/{sid}/restore")
async def restore_snapshot(ref: str, sid: uuid.UUID, actor: CurrentActor, db: Db) -> dict:
    result = await snapshots.restore(db, actor, ref, sid)
    return {
        "restored": str(sid),
        "safety_snapshot": str(result.before.id),
        "report": result.report.to_dict(),
    }


# ── Exports ─────────────────────────────────────────────────────────────────


class GuideIn(BaseModel):
    dates: list[date] = []
    shots: list[str] = []
    theme: str | None = None


@router.post("/projects/{ref}/exports/guide")
async def export_guide(
    ref: str, request: Request, actor: CurrentActor, db: Db, data: GuideIn | None = None
) -> Response:
    """Synchronous render for now; the worker's generate_guide job stores it as an asset."""
    project = await get_project(db, actor, ref)
    data = data or GuideIn()
    html, _ = await guide_export.render(
        db,
        actor,
        ref,
        request.app.state.storage,
        dates=data.dates,
        shots=data.shots,
        theme=data.theme,
    )
    filename = f"{project.slug}-guide.html"
    return Response(
        content=html,
        media_type="text/html; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "X-Content-Type-Options": "nosniff",
        },
    )
