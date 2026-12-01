# SPDX-License-Identifier: AGPL-3.0-or-later
"""The native app's own routes (ADR-049): the workspace, projects, shots and sites to read, the
notes and sketches of a project to read and write, and the photos of its notes.

Only a mobile token reaches these (`capture_auth.mobile_actor`); the captures the app also uses are
`/v1/captures`. Every route is a thin wrapper over a service, so access is the same one the web has
(per-project roles, RLS). The set of routes is `app_tokens.MOBILE_ROUTES`, which a test keeps equal
to what is declared here."""

import hashlib
from typing import Annotated, Any
import uuid

from fastapi import APIRouter, File, Header, Query, Request, Response, UploadFile
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, ConfigDict, Field
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_api.capture_auth import MobileActor, MobileDb
from lightwake_api.routes import workspace as workspace_routes
from lightwake_domain.auth import Actor
from lightwake_domain.db import owner_scope
from lightwake_domain.errors import TooLargeError
from lightwake_domain.services import idempotency, mobile, notes

#: Bodies are cut at the ASGI layer (413 before the form or JSON is parsed, and before the caller
#: is resolved): small by default, a photo up to its limit plus framing, a sketch up to 2 MiB (the
#: sketch's own limits, 20000 points, are well below).
MAX_JSON_BYTES = 64 * 1024
MAX_SKETCH_BYTES = 2 * 1024 * 1024
MAX_PHOTO_BODY = mobile.MAX_PHOTO_BYTES + 256 * 1024

router = APIRouter(prefix="/v1/mobile", tags=["mobile"], max_body_size=MAX_JSON_BYTES)

# multipart framing on top of the photo
_OVERHEAD = 256 * 1024

#: `Idempotency-Key` of a create (ADR-049 §9): the app generates it when it queues the request and
#: sends the same one on every retry. Optional: without it the route behaves as it always did.
IdempotencyKey = Annotated[str | None, Header(alias="Idempotency-Key")]


async def _create(
    db: AsyncSession,
    actor: Actor,
    response: Response,
    *,
    kind: str,
    key: str | None,
    digest: tuple,
    run,
) -> dict[str, Any]:
    """A create that honours the key: a retry of one whose answer was lost gets that answer again
    (same status and body, `Idempotent-Replayed: true`) instead of a second note or sketch."""
    status, body, replayed = await idempotency.replayed_or_run(
        db,
        actor,
        key=key,
        digest=idempotency.hash_of(kind, *digest),
        status=201,
        run=lambda: _json(run),
    )
    response.status_code = status
    if replayed:
        response.headers["Idempotent-Replayed"] = "true"
    return body


async def _json(run) -> dict[str, Any]:
    return jsonable_encoder(await run())


@router.get("/workspaces")
async def workspaces(request: Request, actor: MobileActor) -> list[dict[str, Any]]:
    """The caller's workspaces. The token belongs to one of them (`connected: true`); to work in
    another the person connects the app again from it."""
    async with owner_scope(request.app.state.owner_factory) as session:
        return await mobile.workspaces(session, actor)


@router.get("/projects")
async def projects(actor: MobileActor, db: MobileDb) -> list[dict[str, Any]]:
    return await mobile.projects(db, actor)


@router.get("/projects/{ref}/shots")
async def shots(ref: str, actor: MobileActor, db: MobileDb) -> list[dict[str, Any]]:
    return await mobile.shots(db, actor, ref)


@router.get("/projects/{ref}/sites")
async def sites(ref: str, actor: MobileActor, db: MobileDb) -> list[dict[str, Any]]:
    return await mobile.sites(db, actor, ref)


# ── Notes ───────────────────────────────────────────────────────────────────


class NoteIn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: Annotated[str, Field(max_length=notes.MAX_NOTE_TEXT)] = ""
    shot_id: uuid.UUID | None = None
    site_id: uuid.UUID | None = None
    photo_asset_id: uuid.UUID | None = None


class NotePatch(BaseModel):
    """Only the fields sent change; `null` clears a link or the photo."""

    model_config = ConfigDict(extra="forbid")

    text: Annotated[str, Field(max_length=notes.MAX_NOTE_TEXT)] | None = None
    shot_id: uuid.UUID | None = None
    site_id: uuid.UUID | None = None
    photo_asset_id: uuid.UUID | None = None


@router.get("/projects/{ref}/notes")
async def list_notes(ref: str, actor: MobileActor, db: MobileDb) -> list[dict[str, Any]]:
    return await notes.list_notes(db, actor, ref)


@router.post("/projects/{ref}/notes", status_code=201)
async def create_note(
    ref: str,
    body: NoteIn,
    response: Response,
    actor: MobileActor,
    db: MobileDb,
    idempotency_key: IdempotencyKey = None,
) -> dict[str, Any]:
    return await _create(
        db,
        actor,
        response,
        kind="note",
        key=idempotency_key,
        digest=(ref, body.model_dump(mode="json")),
        run=lambda: notes.create_note(db, actor, ref, **body.model_dump()),
    )


@router.patch("/projects/{ref}/notes/{node_id}")
async def update_note(
    ref: str, node_id: uuid.UUID, body: NotePatch, actor: MobileActor, db: MobileDb
) -> dict[str, Any]:
    sent = body.model_fields_set
    changes: dict[str, Any] = {k: getattr(body, k) for k in sent}
    if "text" in changes and changes["text"] is None:
        changes["text"] = ""  # an explicit null empties the text (a note with a photo may)
    return await notes.update_note(db, actor, ref, node_id, **changes)


@router.delete("/projects/{ref}/notes/{node_id}", status_code=204)
async def delete_note(ref: str, node_id: uuid.UUID, actor: MobileActor, db: MobileDb) -> None:
    await notes.delete_note(db, actor, ref, node_id)


# ── Photos of notes (and the shots' frames, to show them) ───────────────────


@router.post("/projects/{ref}/photos", status_code=201, max_body_size=MAX_PHOTO_BODY)
async def upload_photo(
    ref: str,
    request: Request,
    response: Response,
    actor: MobileActor,
    db: MobileDb,
    file: Annotated[UploadFile, File()],
    idempotency_key: IdempotencyKey = None,
) -> dict[str, Any]:
    """Uploads a phone photo (JPEG, PNG, WebP or HEIC, up to 25 MiB); the answer's `asset_id` goes
    in a note's `photo_asset_id`. With an `Idempotency-Key` a retry gets the first answer."""
    declared = request.headers.get("content-length")
    if declared and declared.isdigit() and int(declared) > mobile.MAX_PHOTO_BYTES + _OVERHEAD:
        raise TooLargeError("request too large", max_bytes=mobile.MAX_PHOTO_BYTES)
    data = await file.read(mobile.MAX_PHOTO_BYTES + 1)
    return await _create(
        db,
        actor,
        response,
        kind="photo",
        key=idempotency_key,
        digest=(ref, hashlib.sha256(data).hexdigest(), file.filename),
        run=lambda: mobile.upload_photo(
            db, actor, request.app.state.storage, ref, data, file.filename
        ),
    )


@router.get("/projects/{ref}/images/{asset_id}")
async def image(
    ref: str,
    asset_id: uuid.UUID,
    request: Request,
    actor: MobileActor,
    db: MobileDb,
    w: Annotated[int | None, Query(ge=1, le=8000)] = None,
) -> Response:
    """A note's photo or a shot's frame of this project, as the web serves assets (the best
    rendition for `w` and the client's `Accept`). Nothing else of the project is served here."""
    await mobile.image_asset(db, actor, ref, asset_id)
    return await workspace_routes.asset(asset_id, request, actor, db, w, False, None)


# ── Sketches ────────────────────────────────────────────────────────────────


class SketchCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: dict[str, Any] | None = None  # the sketch's strokes (`lightwake_domain.sketch`)


@router.get("/projects/{ref}/sketches")
async def list_sketches(
    ref: str,
    actor: MobileActor,
    db: MobileDb,
    content: bool = True,
) -> list[dict[str, Any]]:
    """The project's sketch nodes with their drawing (`?content=false` for just the list)."""
    return await mobile.list_sketches(db, actor, ref, with_content=content)


@router.get("/projects/{ref}/sketches/{node_id}")
async def get_sketch(ref: str, node_id: uuid.UUID, actor: MobileActor, db: MobileDb) -> dict:
    return await mobile.get_sketch(db, actor, ref, node_id)


@router.post("/projects/{ref}/sketches", status_code=201, max_body_size=MAX_SKETCH_BYTES)
async def create_sketch(
    ref: str,
    body: SketchCreate,
    response: Response,
    actor: MobileActor,
    db: MobileDb,
    idempotency_key: IdempotencyKey = None,
) -> dict[str, Any]:
    return await _create(
        db,
        actor,
        response,
        kind="sketch",
        key=idempotency_key,
        digest=(ref, body.content),
        run=lambda: mobile.create_sketch(db, actor, ref, body.content),
    )


@router.put("/projects/{ref}/sketches/{node_id}", max_body_size=MAX_SKETCH_BYTES)
async def save_sketch(
    ref: str, node_id: uuid.UUID, content: dict[str, Any], actor: MobileActor, db: MobileDb
) -> dict[str, Any]:
    """Saves the whole drawing of a sketch (the body is the sketch's content): last write wins."""
    return await mobile.save_sketch(db, actor, ref, node_id, content)
