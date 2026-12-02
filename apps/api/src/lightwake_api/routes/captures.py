# SPDX-License-Identifier: AGPL-3.0-or-later
"""The capture contract (ADR-044): one endpoint for the clipper and the mobile share sheet."""

from datetime import datetime
from typing import Annotated
import uuid

from fastapi import APIRouter, File, Form, Header, Request, Response, UploadFile

from lightwake_api import ratelimit
from lightwake_api.capture_auth import CaptureActor, CaptureDb
from lightwake_domain.auth import Actor
from lightwake_domain.errors import TooLargeError, ValidationError
from lightwake_domain.services import captures

router = APIRouter(prefix="/v1/captures", tags=["captures"])

# multipart framing and the text fields on top of the image
_OVERHEAD = 256 * 1024


def _limit(actor: Actor, bucket: str) -> None:
    """Per person, not per address (see `ratelimit`)."""
    ratelimit.hit(bucket, f"{actor.workspace_id}:{actor.user_id}")


@router.get("/targets")
async def targets(actor: CaptureActor, db: CaptureDb, project: uuid.UUID | None = None) -> dict:
    """Projects the caller can write to (and with `?project=<id>` that project's shots, by id),
    for the pickers. The inbox is always there."""
    _limit(actor, "capture_targets")
    return await captures.targets(db, actor, project)


@router.get("/me")
async def me(actor: CaptureActor, db: CaptureDb) -> dict:
    """The caller's display name, for the clipper's account button."""
    _limit(actor, "capture_targets")
    return await captures.whoami(db, actor)


@router.delete("/{reference_id}", status_code=204)
async def undo(reference_id: uuid.UUID, actor: CaptureActor, db: CaptureDb) -> None:
    """Undo a capture the caller has just made (see `captures.undo`)."""
    _limit(actor, "capture")
    await captures.undo(db, actor, reference_id)


@router.post("", status_code=201)
async def capture(
    request: Request,
    response: Response,
    actor: CaptureActor,
    db: CaptureDb,
    client: Annotated[str, Form()] = "other",
    url: Annotated[str | None, Form()] = None,
    title: Annotated[str, Form()] = "",
    selection: Annotated[str, Form()] = "",
    note: Annotated[str, Form()] = "",
    text: Annotated[str, Form()] = "",
    tags: Annotated[str, Form(description="comma separated")] = "",
    project_id: Annotated[uuid.UUID | None, Form()] = None,
    shot_id: Annotated[uuid.UUID | None, Form()] = None,
    on_target_missing: Annotated[str, Form()] = "fail",
    captured_at: Annotated[datetime | None, Form()] = None,
    lat: Annotated[float | None, Form()] = None,
    lon: Annotated[float | None, Form()] = None,
    heading_deg: Annotated[float | None, Form()] = None,
    accuracy_m: Annotated[float | None, Form()] = None,
    file: Annotated[UploadFile | None, File()] = None,
    idempotency_key: Annotated[str | None, Header(alias="Idempotency-Key")] = None,
) -> dict:
    _limit(actor, "capture")
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > captures.MAX_IMAGE_BYTES + _OVERHEAD:
        raise TooLargeError("request too large", max_bytes=captures.MAX_IMAGE_BYTES)
    if (lat is None) != (lon is None):
        raise ValidationError("send lat and lon together")
    data = await file.read(captures.MAX_IMAGE_BYTES + 1) if file is not None else None
    if file is not None and not file.filename and not data:
        data = None  # an empty file field, as a browser form sends when nothing was chosen
    out = await captures.capture(
        db,
        actor,
        request.app.state.storage,
        captures.CaptureIn(
            client=client,
            url=url,
            title=title,
            selection=selection,
            note=note,
            text=text,
            tags=[t for t in tags.split(",") if t.strip()],
            image=data,
            image_name=file.filename if file is not None else None,
            project_id=project_id,
            shot_id=shot_id,
            on_target_missing=on_target_missing,
            captured_at=captured_at,
            location=captures.Location(lat, lon, heading_deg, accuracy_m)
            if lat is not None and lon is not None
            else None,
            idempotency_key=idempotency_key,
        ),
    )
    if out.outcome != "created":
        response.status_code = 200
    ref, asset = out.reference, out.asset
    return {
        "outcome": out.outcome,
        "rerouted": out.rerouted,
        "destination": out.destination,
        "reference": {
            "id": str(ref.id),
            "asset": str(asset.id),
            "title": ref.title,
            "source": ref.source,
            "tags": ref.tags,
            "note": ref.note,
            "mime": asset.mime,
            "license": asset.license,
        },
        # never guessed: the person fills them in from the library
        "needs_review": ["author"] if asset.license else ["license", "author"],
    }
