# SPDX-License-Identifier: AGPL-3.0-or-later
"""Exports: the shooting guide (ADR-012) and the project JSON."""

from datetime import date
import json
from typing import Any
import uuid

from sqlalchemy import select

from lightwake_domain import exchange, guide, live
from lightwake_domain.persistence.models import Asset, Export
from lightwake_domain.services import briefs, guide_export, tides, weather
from lightwake_domain.services import settings as settings_svc
from lightwake_domain.services.common import get_project
from lightwake_worker.handlers.guide_mix import reference_mix
from lightwake_worker.runner import Context


async def _export_row(ctx: Context, project_id: uuid.UUID, kind: str) -> Export:
    """The row the API created (payload.export_id) or a new one."""
    if ctx.payload.get("export_id"):
        export = (
            await ctx.session.execute(
                select(Export).where(Export.id == uuid.UUID(str(ctx.payload["export_id"])))
            )
        ).scalar_one()
    else:
        export = Export(workspace_id=ctx.actor.workspace_id, project_id=project_id, kind=kind)
        ctx.session.add(export)
    export.status = "running"
    await ctx.session.flush()
    return export


async def _store(
    ctx: Context, project_id: uuid.UUID, kind: str, data: bytes, suffix: str, mime: str, name: str
) -> Asset:
    key, sha = await ctx.storage.put(ctx.actor.workspace_id, data, suffix)
    asset = Asset(
        workspace_id=ctx.actor.workspace_id,
        project_id=project_id,
        kind=kind,
        key=key,
        sha256=sha,
        mime=mime,
        bytes=len(data),
        origin="generated",
        original_name=name,
    )
    ctx.session.add(asset)
    await ctx.session.flush()
    return asset


async def generate_guide(ctx: Context) -> dict[str, Any]:
    """payload: {project, dates?: [ISO dates], shots?: [codes], theme?: preset id, export_id?}"""
    doc = await exchange.export_project(ctx.session, ctx.actor, ctx.payload["project"])
    project = await get_project(ctx.session, ctx.actor, ctx.payload["project"])
    export = await _export_row(ctx, project.id, "guide_html")

    frames = await guide_export.collect_frames(ctx.session, ctx.storage, doc)
    checklists: dict[str, list[str]] = {}
    done: dict[str, list[str]] = {}
    for item in doc["checklists"]:
        checklists.setdefault(item["list"], []).append(item["text"])
        if item["done"]:
            done.setdefault(item["list"], []).append(item["text"])
    dates = [date.fromisoformat(d) for d in ctx.payload.get("dates") or []]

    thresholds = await settings_svc.load_thresholds(ctx.session, ctx.actor.workspace_id)
    # Forecast snapshot from the cache only: the guide never reaches the weather provider.
    forecast = (
        await weather.guide_snapshot_for_project(ctx.session, ctx.actor, project, dates)
        if dates
        else None
    )
    tide_snapshot = (
        await tides.guide_snapshot_for_project(ctx.session, ctx.actor, project, dates)
        if dates
        else None
    )
    mix, mix_status = await reference_mix(ctx, project, doc)
    data = guide.build_guide_data(
        doc,
        audio=mix,
        brief=await briefs.get_brief(ctx.session, ctx.actor, project.slug),
        frames=frames,
        sun_dates=dates,
        checklists=checklists,
        checklist_done=done,
        guide_id=uuid.uuid4().hex,
        shots=ctx.payload.get("shots") or None,
        thresholds=thresholds,
        forecast=forecast,
        tides=tide_snapshot,
        theme=ctx.payload.get("theme") or None,
    )
    html = guide.render_guide(data).encode("utf-8")
    asset = await _store(
        ctx, project.id, "guide", html, ".html", "text/html", f"{project.slug}-guide.html"
    )
    export.asset_id = asset.id
    export.status = "done"
    export.error = None
    await live.emit(ctx.session, project.id, live.EXPORTS, [export.id], ctx.actor)
    return {
        "asset_id": str(asset.id),
        "export_id": str(export.id),
        "bytes": len(html),
        "mix": mix_status,
    }


async def export_project_json(ctx: Context) -> dict[str, Any]:
    """payload: {project, export_id?}. The external copy carries the comment threads."""
    doc = await exchange.export_project(
        ctx.session, ctx.actor, ctx.payload["project"], include_comments=True
    )
    project = await get_project(ctx.session, ctx.actor, ctx.payload["project"])
    export = await _export_row(ctx, project.id, "project_json")
    data = json.dumps(doc, ensure_ascii=False, indent=2).encode("utf-8")
    asset = await _store(
        ctx, project.id, "file", data, ".json", "application/json", f"{project.slug}.json"
    )
    export.asset_id = asset.id
    export.status = "done"
    export.error = None
    await live.emit(ctx.session, project.id, live.EXPORTS, [export.id], ctx.actor)
    return {"asset_id": str(asset.id), "export_id": str(export.id), "bytes": len(data)}
