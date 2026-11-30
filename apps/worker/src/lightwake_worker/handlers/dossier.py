# SPDX-License-Identifier: AGPL-3.0-or-later
"""`generate_dossier`: the client dossier PDF (spec §9.4). Never calls a paid provider."""

from datetime import UTC, date, datetime
from typing import Any
import uuid

from lightwake_domain import dossier, live
from lightwake_domain.persistence.models import Asset
from lightwake_domain.services import dossier as dossier_svc
from lightwake_domain.services import settings as settings_svc
from lightwake_domain.services.common import get_project
from lightwake_worker import pdf
from lightwake_worker.handlers.guide import _export_row, _store
from lightwake_worker.runner import Context


async def _image(ctx: Context, asset_id: str) -> tuple[bytes, str] | None:
    asset = await ctx.session.get(Asset, uuid.UUID(asset_id))
    if asset is None or asset.storage != "object":
        return None
    return pdf.shrink_image(await ctx.storage.get(asset.key), asset.mime)


async def generate_dossier(ctx: Context) -> dict[str, Any]:
    """payload: {project, export_id?, references?: [uuid], dates?: [ISO dates]}"""
    project = await get_project(ctx.session, ctx.actor, ctx.payload["project"])
    export = await _export_row(ctx, project.id, "dossier_pdf")
    dates = [date.fromisoformat(d) for d in ctx.payload.get("dates") or []]
    reference_ids = [uuid.UUID(str(r)) for r in ctx.payload.get("references") or []]
    doc = await dossier_svc.collect(
        ctx.session, ctx.actor, ctx.payload["project"], reference_ids=reference_ids, dates=dates
    )

    frames: dict[str, tuple[bytes, str]] = {}
    for shot in doc["shots"]:
        if shot["frame_asset"] and (img := await _image(ctx, shot["frame_asset"])):
            frames[shot["code"]] = img
    refs: dict[str, tuple[bytes, str]] = {}
    for ref in doc["references"]:
        if ref["asset"] and (img := await _image(ctx, ref["asset"])):
            refs[ref["asset"]] = img

    cover = await _image(ctx, doc["cover_asset"]) if doc.get("cover_asset") else None

    thresholds = await settings_svc.load_thresholds(ctx.session, ctx.actor.workspace_id)
    data = dossier.build_dossier_data(
        doc,
        frames=frames,
        reference_images=refs,
        cover_image=cover,
        today=datetime.now(UTC).date(),
        thresholds=thresholds,
    )
    document = await pdf.render_pdf(dossier.render_dossier(data))
    asset = await _store(
        ctx,
        project.id,
        "file",
        document,
        ".pdf",
        "application/pdf",
        f"{project.slug}-dossier.pdf",
    )
    export.asset_id = asset.id
    export.status = "done"
    export.error = None
    await live.emit(ctx.session, project.id, live.EXPORTS, [export.id], ctx.actor)
    return {"asset_id": str(asset.id), "export_id": str(export.id), "bytes": len(document)}
