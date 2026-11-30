# SPDX-License-Identifier: AGPL-3.0-or-later
"""Visual reference search and «save to the library / to a shot» (ADR-026)."""

from typing import Annotated

from fastapi import APIRouter, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel

from lightwake_api.deps import CurrentActor, Db
from lightwake_api.providers import AppSettings, TransportDep
from lightwake_domain import references
from lightwake_domain.references.models import RateLimitedError, ReferenceResult

router = APIRouter(prefix="/v1/references/search", tags=["reference-search"])


def _result(r: ReferenceResult) -> dict:
    return {
        "provider": r.provider,
        "id": r.id,
        "title": r.title,
        "thumb_url": r.thumb_url,
        "preview_url": r.preview_url,
        "width": r.width,
        "height": r.height,
        "author": r.author,
        "author_url": r.author_url,
        "license": {"code": r.license.code, "name": r.license.name, "url": r.license.url},
        "source_url": r.source_url,
        "attribution": r.attribution,
        "color": r.color,
        "store_policy": r.store_policy,
        "asset_id": str(r.asset_id) if r.asset_id else None,
        "tags": r.tags,
    }


def rate_limited(exc: RateLimitedError) -> JSONResponse:
    return JSONResponse(
        status_code=429,
        media_type="application/problem+json",
        content={
            "type": f"about:blank#{exc.code}",
            "title": str(exc),
            "status": 429,
            "code": exc.code,
            "context": {k: str(v) for k, v in exc.context.items()},
        },
    )


@router.get("/providers")
async def providers(actor: CurrentActor, db: Db, settings: AppSettings) -> list[dict]:
    rows = await references.providers_status(
        db, actor, network_enabled=settings.references_network_enabled
    )
    return [{"provider": r.provider, "needs_key": r.needs_key, "status": r.status} for r in rows]


@router.get("", response_model=None)
async def search(
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    transport: TransportDep,
    q: Annotated[str, Query(max_length=200)] = "",
    provider: str = "wikimedia",
    page: Annotated[int, Query(ge=1, le=50)] = 1,
    orientation: str | None = None,
    color: str | None = None,
) -> dict | JSONResponse:
    try:
        result = await references.search(
            db,
            actor,
            transport,
            provider=provider,
            q=q,
            page=page,
            orientation=orientation,
            color=color,
            secrets_key=settings.secrets_key,
            network_enabled=settings.references_network_enabled,
            user_agent=settings.references_user_agent,
        )
    except RateLimitedError as exc:
        return rate_limited(exc)
    return {
        "provider": result.provider,
        "status": result.status,
        "page": result.page,
        "has_more": result.has_more,
        "total": result.total,
        "ignored_filters": result.ignored_filters,
        "items": [_result(i) for i in result.items],
    }


class SaveIn(BaseModel):
    provider: str
    id: str
    shot: str | None = None
    project: str | None = None
    tags: list[str] = []


@router.post("/save", status_code=201, response_model=None)
async def save(
    data: SaveIn,
    request: Request,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    transport: TransportDep,
) -> dict | JSONResponse:
    try:
        out = await references.save_result(
            db,
            actor,
            request.app.state.storage,
            transport,
            provider=data.provider,
            result_id=data.id,
            shot=data.shot,
            project=data.project,
            tags=data.tags,
            secrets_key=settings.secrets_key,
            network_enabled=settings.references_network_enabled,
            user_agent=settings.references_user_agent,
        )
    except RateLimitedError as exc:
        return rate_limited(exc)
    return {
        "reference": {
            "id": str(out.reference.id),
            "asset": str(out.asset.id),
            "title": out.reference.title,
            "source": out.reference.source,
            "tags": out.reference.tags,
            "note": out.reference.note,
        },
        "stored": out.stored,
        "created": out.created,
    }
