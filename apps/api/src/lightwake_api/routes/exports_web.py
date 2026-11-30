# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read endpoints the export screens (E16, E17) need beyond `routes/exports.py`, and the open-format
downloads (JSON Canvas, OpenTimelineIO) that are built on the spot."""

from datetime import date
import json
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import BaseModel

from lightwake_api.deps import CurrentActor, Db
from lightwake_domain.services import guide_export, open_exports, runner_views
from lightwake_domain.services.common import get_project

router = APIRouter(prefix="/v1", tags=["exports"])


@router.get("/projects/{ref}/runner/packages")
async def list_packages(ref: str, actor: CurrentActor, db: Db) -> list[dict]:
    return await runner_views.list_packages(db, actor, ref)


def _download(doc: dict[str, Any], filename: str) -> Response:
    return Response(
        content=json.dumps(doc, ensure_ascii=False, indent=2),
        media_type="application/json",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
            "Cache-Control": "private, no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/projects/{ref}/exports/json-canvas")
async def download_json_canvas(
    ref: str, actor: CurrentActor, db: Db, name: str | None = None
) -> Response:
    """The canvas as a JSON Canvas 1.0 file (`.canvas`, opens in Obsidian)."""
    doc = await open_exports.export_json_canvas(db, actor, ref, name)
    return _download(doc, f"{(await get_project(db, actor, ref)).slug}.canvas")


@router.get("/projects/{ref}/exports/otio")
async def download_otio(ref: str, actor: CurrentActor, db: Db) -> Response:
    """The animatic as an OpenTimelineIO file (`.otio`, for Resolve and other editors)."""
    doc = await open_exports.export_otio(db, actor, ref)
    return _download(doc, f"{(await get_project(db, actor, ref)).slug}.otio")


class GuidePreviewIn(BaseModel):
    dates: list[date] = []
    shots: list[str] = []
    theme: str | None = None


@router.get("/projects/{ref}/exports/guide/themes")
async def guide_themes(ref: str, actor: CurrentActor, db: Db) -> dict[str, Any]:
    """The guide themes on offer (E16): the presets and, first, the project's own palette."""
    return await guide_export.list_themes(db, actor, ref)


@router.post("/projects/{ref}/exports/guide/preview")
async def guide_preview(
    ref: str, data: GuidePreviewIn, request: Request, actor: CurrentActor, db: Db
) -> dict[str, Any]:
    """The guide rendered now with the chosen options, plus what it carries («Qué lleva»)."""
    html, carried = await guide_export.render(
        db,
        actor,
        ref,
        request.app.state.storage,
        dates=data.dates,
        shots=data.shots,
        theme=data.theme,
    )
    return {"html": html, "contents": carried}
