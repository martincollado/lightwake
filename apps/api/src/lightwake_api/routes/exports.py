# SPDX-License-Identifier: AGPL-3.0-or-later
"""Asynchronous exports (worker jobs) and the local runner's Resolve packages."""

from datetime import date
from typing import Annotated, Any
import uuid

from fastapi import APIRouter, File, Request, UploadFile
from pydantic import BaseModel

from lightwake_api.deps import CurrentActor, Db
from lightwake_domain.errors import ValidationError
from lightwake_domain.services import exports, media, runner_packages
from lightwake_domain.services.common import get_project

router = APIRouter(prefix="/v1", tags=["exports"])


class ExportIn(BaseModel):
    kind: str
    dates: list[date] = []
    shots: list[str] = []
    theme: str | None = None


def _export(e: Any) -> dict:
    return {
        "id": str(e.id),
        "kind": e.kind,
        "status": e.status,
        "asset_id": str(e.asset_id) if e.asset_id else None,
        "error": e.error,
        "created_at": e.created_at.isoformat() if e.created_at else None,
    }


@router.post("/projects/{ref}/exports", status_code=202)
async def request_export(ref: str, data: ExportIn, actor: CurrentActor, db: Db) -> dict:
    export, job = await exports.request_export(
        db, actor, ref, data.kind, data.dates, data.shots, data.theme
    )
    await db.refresh(export)
    return {**_export(export), "job_id": str(job.id)}


@router.get("/projects/{ref}/exports")
async def list_exports(ref: str, actor: CurrentActor, db: Db) -> list[dict]:
    return [_export(e) for e in await exports.list_exports(db, actor, ref)]


# ── Local runner packages ───────────────────────────────────────────────────


@router.post("/projects/{ref}/runner/packages", status_code=201)
async def create_package(ref: str, actor: CurrentActor, db: Db) -> dict:
    export = await runner_packages.create_package(db, actor, ref)
    await db.refresh(export)
    project = await get_project(db, actor, ref)
    manifest = export.params["manifest"]
    return {
        **_export(export),
        "package_id": str(export.id),
        "project": project.slug,
        "version": manifest["version"],
        "shots": len(manifest["shots"]),
    }


@router.get("/runner/whoami")
async def whoami(actor: CurrentActor) -> dict:
    """What `lightwake-local login` calls to check a token before storing it."""
    return {"role": str(actor.role), "workspace_id": str(actor.workspace_id)}


@router.get("/runner/packages/{package_id}")
async def get_package(package_id: uuid.UUID, actor: CurrentActor, db: Db) -> dict:
    return await runner_packages.get_manifest(db, actor, package_id)


@router.put("/runner/packages/{package_id}/report")
async def put_report(
    package_id: uuid.UUID, report: dict[str, Any], actor: CurrentActor, db: Db
) -> dict:
    export = await runner_packages.store_report(db, actor, package_id, report)
    return {"package_id": str(export.id), "status": export.status}


@router.get("/runner/packages/{package_id}/report")
async def get_report(package_id: uuid.UUID, actor: CurrentActor, db: Db) -> dict | None:
    return await runner_packages.get_report(db, actor, package_id)


@router.put("/runner/packages/{package_id}/mix", status_code=201)
async def put_mix(
    package_id: uuid.UUID,
    request: Request,
    actor: CurrentActor,
    db: Db,
    file: Annotated[UploadFile, File()],
) -> dict:
    """The reference mix the runner built, as an asset of kind `mix` of the package's project."""
    data = await file.read(media.MAX_UPLOAD + 1)
    if len(data) > media.MAX_UPLOAD:
        raise ValidationError("file too large", max_bytes=media.MAX_UPLOAD)
    asset = await runner_packages.store_mix(db, actor, request.app.state.storage, package_id, data)
    return {"package_id": str(package_id), "asset_id": str(asset.id), "bytes": asset.bytes}
