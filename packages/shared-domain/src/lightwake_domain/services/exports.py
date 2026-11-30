# SPDX-License-Identifier: AGPL-3.0-or-later
"""Asynchronous exports: an `Export` row (pending) plus the worker job that fills it."""

from datetime import date
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import guide, live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import ExportKind, Role
from lightwake_domain.errors import ValidationError
from lightwake_domain.persistence.models import Export, Job
from lightwake_domain.services import jobs
from lightwake_domain.services.common import audit, get_project

# API kind -> (stored export kind, worker job kind)
KINDS: dict[str, tuple[ExportKind, str]] = {
    "guide": (ExportKind.GUIDE_HTML, "generate_guide"),
    "project_json": (ExportKind.PROJECT_JSON, "export_project_json"),
}


async def request_export(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    kind: str,
    dates: list[date] | None = None,
    shots: list[str] | None = None,
    theme: str | None = None,
) -> tuple[Export, Job]:
    """Creates the pending export and enqueues the job the worker expects (payload.export_id)."""
    actor.write()
    if kind not in KINDS:
        raise ValidationError("unknown export kind", kind=kind, allowed=sorted(KINDS))
    if theme is not None and kind == "guide":
        guide.resolve_theme(theme, None)  # raises ValidationError for an unknown id
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    export_kind, job_kind = KINDS[kind]
    # no dates: the project's shoot start, as the live preview does, so both show the same sun
    chosen = list(dates or []) or ([project.shoot_from] if project.shoot_from else [])
    iso = [d.isoformat() for d in chosen] if kind == "guide" else []
    export = Export(
        workspace_id=actor.workspace_id,
        project_id=project.id,
        kind=export_kind,
        params=(
            {"dates": iso, "shots": shots or [], **({"theme": theme} if theme else {})}
            if kind == "guide"
            else {}
        ),
        status="pending",
    )
    session.add(export)
    await session.flush()
    payload: dict[str, Any] = {"project": project.slug, "export_id": str(export.id)}
    if kind == "guide" and iso:
        payload["dates"] = iso
    if kind == "guide" and shots:
        payload["shots"] = shots
    if kind == "guide" and theme:
        payload["theme"] = theme
    job = await jobs.enqueue(session, actor, job_kind, payload)
    audit(session, actor, "export.requested", str(export.id), kind=kind, project=project.slug)
    await live.emit(session, project.id, live.EXPORTS, [export.id], actor)
    return export, job


async def list_exports(session: AsyncSession, actor: Actor, ref: str) -> list[Export]:
    """Exports of the project, newest first (resolve packages included)."""
    project = await get_project(session, actor, ref)
    return list(
        (
            await session.execute(
                select(Export)
                .where(Export.project_id == project.id)
                .order_by(Export.created_at.desc())
            )
        ).scalars()
    )
