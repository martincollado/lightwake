# SPDX-License-Identifier: AGPL-3.0-or-later
"""Read model of the runner packages of a project, for the export screen (E17).

`runner_packages` owns writing; this only lists. The runner's report carries no timestamp, so the
time of the last report is the export row's `updated_at`, which only moves when a report is stored.
"""

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.enums import ExportKind
from lightwake_domain.persistence.models import Export
from lightwake_domain.services.common import get_project


def package_summary(export: Export) -> dict[str, Any]:
    manifest = export.params.get("manifest") or {}
    report = export.params.get("report")
    return {
        "package_id": str(export.id),
        "status": export.status,
        "created_at": export.created_at.isoformat() if export.created_at else None,
        "version": manifest.get("version"),
        "project_name": manifest.get("project_name"),
        "fps": manifest.get("fps"),
        "content_end_s": manifest.get("content_end_s"),
        "counts": {
            "shots": len(manifest.get("shots", [])),
            "voice_blocks": len(manifest.get("voice_blocks", [])),
            "cues": len(manifest.get("cues", [])),
            "music_segments": len(manifest.get("music_segments", [])),
            "stock_uses": len(manifest.get("stock_uses", [])),
        },
        "report": report,
        "reported_at": export.updated_at.isoformat() if report and export.updated_at else None,
    }


async def list_packages(session: AsyncSession, actor: Actor, ref: str) -> list[dict[str, Any]]:
    """Packages of the project, newest first, each with its summary and last report."""
    actor.read()
    project = await get_project(session, actor, ref)
    rows = (
        await session.execute(
            select(Export)
            .where(Export.project_id == project.id, Export.kind == ExportKind.RESOLVE_PACKAGE)
            .order_by(Export.created_at.desc())
        )
    ).scalars()
    return [package_summary(e) for e in rows]
