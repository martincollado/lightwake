# SPDX-License-Identifier: AGPL-3.0-or-later
"""Client dossier PDF (spec §9.4): request (worker job), list, download."""

from datetime import date
import uuid

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, Field

from lightwake_api.deps import CurrentActor, Db
from lightwake_api.routes.exports import _export
from lightwake_domain.services import dossier

router = APIRouter(prefix="/v1", tags=["dossier"])


class DossierIn(BaseModel):
    # Library references to include, each marked "reference only" in the document. None by default.
    references: list[uuid.UUID] = Field(default_factory=list, max_length=dossier.MAX_REFERENCES)
    # Shoot dates for the sun windows; the project's own shoot window when empty.
    dates: list[date] = Field(default_factory=list, max_length=dossier.MAX_DATES)


@router.post("/projects/{ref}/dossier", status_code=202)
async def request_dossier(ref: str, data: DossierIn, actor: CurrentActor, db: Db) -> dict:
    export, job = await dossier.request_dossier(
        db, actor, ref, references=data.references, dates=data.dates
    )
    await db.refresh(export)
    return {**_export(export), "job_id": str(job.id)}


@router.get("/projects/{ref}/dossier")
async def list_dossiers(ref: str, actor: CurrentActor, db: Db) -> list[dict]:
    return [_export(e) for e in await dossier.list_dossiers(db, actor, ref)]


@router.get("/projects/{ref}/dossier/{export_id}/download")
async def download_dossier(
    ref: str, export_id: uuid.UUID, request: Request, actor: CurrentActor, db: Db
) -> Response:
    asset = await dossier.get_dossier_asset(db, actor, ref, export_id)
    data = await request.app.state.storage.get(asset.key)
    name = (asset.original_name or "dossier.pdf").replace('"', "")
    return Response(
        data,
        media_type="application/pdf",
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "Cache-Control": "private, no-store",
        },
    )
