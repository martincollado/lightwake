# SPDX-License-Identifier: AGPL-3.0-or-later
"""Instagram links as references and the one-time import of the saved posts (issue #10).

No Instagram API and no network: the link is stored as a link, the import reads the files the
person downloads from Instagram. Editors and owners only (readers and clients get 403).
"""

from typing import Annotated
import uuid

from fastapi import APIRouter, File, Query, Request, Response, UploadFile
from fastapi.responses import JSONResponse
from pydantic import BaseModel, Field

from lightwake_api.deps import CurrentActor, Db
from lightwake_domain.references import instagram as ig
from lightwake_domain.references import instagram_service as svc
from lightwake_domain.services import media

router = APIRouter(prefix="/v1/references", tags=["instagram-references"])


def _out(row: svc.Saved) -> dict:
    ref = row.reference
    return {
        "reference": {
            "id": str(ref.id),
            "asset": str(ref.asset_id),
            "title": ref.title,
            "source": ref.source,
            "tags": ref.tags,
            "note": ref.note,
            "instagram": svc.describe(ref),
        },
        "created": row.created,
        "has_screenshot": row.asset.mime != svc.LINK_MIME,
    }


def _problem(status: int, code: str, title: str, context: dict | None = None) -> JSONResponse:
    return JSONResponse(
        status_code=status,
        media_type="application/problem+json",
        content={
            "type": f"about:blank#{code}",
            "title": title,
            "status": status,
            "code": code,
            "context": {k: str(v) for k, v in (context or {}).items()},
        },
    )


class InstagramIn(BaseModel):
    url: str = Field(max_length=2000)
    author: str | None = Field(default=None, max_length=100)
    title: str | None = Field(default=None, max_length=300)
    notes: str | None = Field(default=None, max_length=svc.MAX_NOTES)
    shot: str | None = None
    project: str | None = None
    tags: list[str] = Field(default_factory=list, max_length=50)


@router.post("/instagram", response_model=None)
async def save_instagram(
    data: InstagramIn, actor: CurrentActor, db: Db, response: Response
) -> dict:
    """Keeps a post, reel or IGTV link. 201 when new, 200 (`created` false) when the post was
    already in the library: its tags are added and nothing is duplicated."""
    row = await svc.save_link(
        db,
        actor,
        None,
        url=data.url,
        author=data.author,
        notes=data.notes,
        title=data.title,
        shot=data.shot,
        project=data.project,
        tags=data.tags,
    )
    response.status_code = 201 if row.created else 200
    return _out(row)


@router.post("/instagram/import", response_model=None)
async def import_saved(
    actor: CurrentActor,
    db: Db,
    files: Annotated[list[UploadFile], File()],
    dry_run: Annotated[bool, Query()] = False,
) -> dict | JSONResponse:
    """`saved_posts.json` and/or `saved_collections.json` (or one zip holding them), as multipart
    `files`. Re-importing adds nothing twice. `dry_run=true` only counts."""
    if len(files) > 4:
        return _problem(
            422, "invalid_instagram_export", "send the two JSON files, or one zip with them"
        )
    uploads: list[tuple[str, bytes]] = []
    try:
        for f in files:
            data = await f.read(ig.MAX_UPLOAD_BYTES + 1)
            if len(data) > ig.MAX_UPLOAD_BYTES:
                raise ig.ExportTooLargeError("upload too large", max_bytes=ig.MAX_UPLOAD_BYTES)
            uploads.append((f.filename or "", data))
        report = await svc.import_export(db, actor, uploads, dry_run=dry_run)
    except ig.ExportTooLargeError as exc:
        return _problem(413, exc.code, str(exc), exc.context)
    return {
        "total": report.total,
        "created": report.created,
        "existing": report.existing,
        "skipped": report.skipped,
        "collections": report.collections,
        "files": report.files,
        "dry_run": report.dry_run,
        "problems": report.problems,
    }


@router.post("/{reference_id}/screenshot", response_model=None)
async def attach_screenshot(
    reference_id: uuid.UUID,
    request: Request,
    actor: CurrentActor,
    db: Db,
    file: Annotated[UploadFile, File()],
) -> dict:
    """A stable image (PNG, JPEG or WebP) for an Instagram reference, for the offline guide and
    the canvas. Replaces a previous one."""
    data = await file.read(media.MAX_UPLOAD + 1)
    row = await svc.set_screenshot(
        db, actor, request.app.state.storage, reference_id, data, file.content_type
    )
    return _out(row)
