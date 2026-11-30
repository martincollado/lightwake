# SPDX-License-Identifier: AGPL-3.0-or-later
"""Client delivery (spec §9.4): share links managed by editors, and the public, token-only view.

`/v1/projects/{ref}/shares...` needs a signed-in editor. `/v1/share/{token}...` has no session: the
token is the credential, it is rate limited, it never touches anything outside its own project
(see `services/share.py`), and every answer carries headers that keep it out of caches, search
engines and referrers.
"""

from typing import Annotated
import uuid

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from pydantic import BaseModel, Field

from lightwake_api import ratelimit
from lightwake_api.deps import CurrentActor, Db
from lightwake_domain.db import owner_scope, workspace_scope
from lightwake_domain.errors import NotFoundError
from lightwake_domain.services import share
from lightwake_domain.services.share import ShareScope

router = APIRouter(prefix="/v1", tags=["share"])

IMAGE_MIMES = {"image/png", "image/jpeg", "image/webp", "image/gif", "image/avif"}


# ── Editors ──────────────────────────────────────────────────────────────────


class ShareIn(BaseModel):
    label: str = Field("", max_length=share.MAX_LABEL)
    expires_in_days: int = Field(share.DEFAULT_DAYS, ge=1, le=share.MAX_DAYS)


@router.post("/projects/{ref}/shares", status_code=201)
async def create_share(ref: str, data: ShareIn, actor: CurrentActor, db: Db) -> dict:
    """The clear token is in this answer and nowhere else: it cannot be shown again."""
    row, token = await share.create_share(
        db, actor, ref, label=data.label, expires_in_days=data.expires_in_days
    )
    return {**share.share_out(row), "token": token}


@router.get("/projects/{ref}/shares")
async def list_shares(ref: str, actor: CurrentActor, db: Db) -> list[dict]:
    return await share.list_shares(db, actor, ref)


@router.delete("/projects/{ref}/shares/{share_id}")
async def revoke_share(ref: str, share_id: uuid.UUID, actor: CurrentActor, db: Db) -> dict:
    return share.share_out(await share.revoke_share(db, actor, ref, share_id))


@router.get("/projects/{ref}/shares/{share_id}/feedback")
async def share_feedback(ref: str, share_id: uuid.UUID, actor: CurrentActor, db: Db) -> list[dict]:
    return await share.share_feedback(db, actor, ref, share_id)


# ── The client (no session) ──────────────────────────────────────────────────


def _private_headers(response: Response) -> None:
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Robots-Tag"] = "noindex, nofollow"
    response.headers["X-Content-Type-Options"] = "nosniff"


def _scope_dep(bucket: str):
    async def dep(token: str, request: Request, response: Response) -> ShareScope:
        _private_headers(response)
        ratelimit.hit(bucket, share.token_key(token))
        try:
            async with owner_scope(request.app.state.owner_factory) as session:
                return await share.resolve(session, token)
        except NotFoundError:
            ratelimit.hit("invalid", "-")
            raise

    return dep


ViewScope = Annotated[ShareScope, Depends(_scope_dep("view"))]
FrameScope = Annotated[ShareScope, Depends(_scope_dep("frame"))]
MarkScope = Annotated[ShareScope, Depends(_scope_dep("mark"))]


@router.get("/share/{token}")
async def public_view(token: str, scope: ViewScope, request: Request) -> dict:
    async with workspace_scope(request.app.state.app_factory, scope.workspace_id) as session:
        return await share.public_view(session, scope)


@router.get("/share/{token}/frames/{code}")
async def public_frame(token: str, code: str, scope: FrameScope, request: Request) -> Response:
    async with workspace_scope(request.app.state.app_factory, scope.workspace_id) as session:
        key, mime = await share.public_frame(session, scope, code)
    if mime not in IMAGE_MIMES:
        raise HTTPException(status_code=404, detail="no frame for this shot")
    data = await request.app.state.storage.get(key)
    return Response(
        data,
        media_type=mime,
        headers={
            "Cache-Control": "private, no-store",
            "Referrer-Policy": "no-referrer",
            "X-Robots-Tag": "noindex, nofollow",
            "X-Content-Type-Options": "nosniff",
            "Content-Security-Policy": "default-src 'none'",
        },
    )


class MarkIn(BaseModel):
    favorite: bool | None = None
    comment: str | None = Field(None, max_length=share.MAX_COMMENT + 200)


@router.put("/share/{token}/shots/{code}")
async def public_mark(
    token: str, code: str, data: MarkIn, scope: MarkScope, request: Request
) -> dict:
    async with workspace_scope(request.app.state.app_factory, scope.workspace_id) as session:
        return await share.public_mark(
            session, scope, code, favorite=data.favorite, comment=data.comment
        )
