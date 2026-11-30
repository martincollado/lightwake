# SPDX-License-Identifier: AGPL-3.0-or-later
"""Open-format exports, built on the spot (no `Export` row, no job, nothing stored): the canvas as
JSON Canvas 1.0 and the animatic as OpenTimelineIO.

Both are reads of what a viewer already sees (`view_canvas`, the runner manifest), so they ask for
the same role as the guide download: viewer or above, never a client. A private project is not
extra-restricted here: nothing leaves through a link, the file goes to whoever asked.
"""

import mimetypes
from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import json_canvas, otio
from lightwake_domain.auth import Actor
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.extensions.protocols import ANIMATIC
from lightwake_domain.persistence.models import Asset, Canvas
from lightwake_domain.services import canvas as canvas_svc
from lightwake_domain.services import entitlements, runner_packages
from lightwake_domain.services.common import get_project


async def export_json_canvas(
    session: AsyncSession, actor: Actor, ref: str, name: str | None = None
) -> dict[str, Any]:
    """The project's canvas (the first one, or `name`) as a JSON Canvas 1.0 document. A project
    that never opened its canvas gives an empty one; reading never creates it."""
    project = await get_project(session, actor, ref)
    stmt = select(Canvas).where(Canvas.project_id == project.id).order_by(Canvas.created_at)
    if name:
        stmt = stmt.where(Canvas.name == name)
    if (await session.execute(stmt)).scalars().first() is None:
        if name:
            raise NotFoundError("canvas not found", name=name)
        return {"nodes": [], "edges": []}
    view = await canvas_svc.view_canvas(session, actor, str(project.id), name)
    files: dict[str, str] = {}
    ids = []
    for raw in json_canvas.asset_ids(view):
        try:  # free nodes may carry anything in `content`: only real ids are looked up
            ids.append(uuid.UUID(raw))
        except ValueError:
            continue
    if ids:
        for a in (await session.execute(select(Asset).where(Asset.id.in_(ids)))).scalars():
            ext = mimetypes.guess_extension(a.mime) or ""
            files[str(a.id)] = f"assets/{a.id}{ext}"
    return json_canvas.to_json_canvas(view, language=project.language, asset_files=files)


async def export_otio(session: AsyncSession, actor: Actor, ref: str) -> dict[str, Any]:
    """The animatic as an OpenTimelineIO timeline at the project frame rate (frames only here)."""
    project = await get_project(session, actor, ref)
    await entitlements.require_capability(actor.workspace_id, ANIMATIC)
    manifest = await runner_packages.build_manifest(
        session, actor, str(project.id), package_id=str(project.id)
    )
    if not manifest["shots"]:
        raise ValidationError("no shot has start and end times; there is nothing to export")
    return otio.to_otio(manifest)
