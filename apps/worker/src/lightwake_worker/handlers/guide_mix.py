# SPDX-License-Identifier: AGPL-3.0-or-later
"""The guide's reference mix as an Asset (kind `guide_mix`), cached by the hash of its inputs."""

import asyncio
import os
from pathlib import Path
import tempfile
from typing import Any
import uuid

from sqlalchemy import select
import structlog

from lightwake_domain import derivatives, guide, guide_mix
from lightwake_domain.persistence.models import Asset, Project
from lightwake_domain.services import audio as audio_svc
from lightwake_domain.services import derivatives as derivatives_svc
from lightwake_worker import media_mix
from lightwake_worker.runner import Context

log = structlog.get_logger()
KIND = "guide_mix"


async def _sources(ctx: Context, view: dict[str, Any]) -> dict[str, guide_mix.Source]:
    """The decodable file behind each asset the timeline uses (voice: its listening rendition)."""
    voice_ids: set[str] = set()
    ids: set[str] = set()
    for block in view["voice"]:
        for c in block["clips"]:
            if c["asset_id"]:
                voice_ids.add(c["asset_id"])
    ids |= voice_ids
    ids |= {s["asset_id"] for s in view["music"]["segments"] if s["asset_id"]}
    ids |= {c["asset_id"] for c in view["cues"] if c["asset_id"]}
    out: dict[str, guide_mix.Source] = {}
    for asset_id in sorted(ids):
        asset = await ctx.session.get(Asset, uuid.UUID(asset_id))
        if asset is None or asset.storage != "object" or not asset.sha256:
            continue
        used, rendition = asset, False
        if asset_id in voice_ids:
            small = await derivatives_svc.listening(ctx.session, asset, "opus")
            if small is not None and small.storage == "object" and small.sha256:
                used, rendition = small, True
        lufs = derivatives.LISTEN_LUFS if rendition else (float(asset.lufs) if asset.lufs else None)
        out[asset_id] = guide_mix.Source(
            read_id=str(used.id),
            sha256=used.sha256 or "",
            lufs=lufs,
            duration_s=float(asset.duration_s) if asset.duration_s else None,
            rendition=rendition,
        )
    return out


async def reference_mix(
    ctx: Context, project: Project, doc: dict[str, Any]
) -> tuple[tuple[bytes, str] | None, str]:
    """((bytes, mime) | None, status). Status: `rendered`, `cached`, `none` (photo project or no
    audio at all), `too_long` (over the byte cap) or `failed`: the guide builds without sound in
    the last three, and the job result says which."""
    if project.kind != "video":
        return None, "none"
    try:
        view = await audio_svc.timeline(ctx.session, ctx.actor, project.slug)
        duration = float(guide.guide_duration(doc))
        plan = guide_mix.build_plan(view, await _sources(ctx, view), duration) if duration else None
        if plan is None:
            return None, "none"
        key = guide_mix.cache_key(plan)
        cached = (
            await ctx.session.execute(
                select(Asset)
                .where(
                    Asset.project_id == project.id,
                    Asset.kind == KIND,
                    Asset.exif["guide_mix"]["key"].astext == key,
                )
                .limit(1)
            )
        ).scalar_one_or_none()
        if cached is not None and await ctx.storage.exists(cached.key):
            return (await ctx.storage.get(cached.key), cached.mime), "cached"
        rendered = await _render(ctx, plan)
        if rendered is None:
            log.warning("guide_mix.too_long", project=project.slug, duration_s=duration)
            return None, "too_long"
        key_s, sha = await ctx.storage.put(ctx.actor.workspace_id, rendered.data, ".m4a")
        ctx.session.add(
            Asset(
                workspace_id=ctx.actor.workspace_id,
                project_id=project.id,
                kind=KIND,
                key=key_s,
                sha256=sha,
                mime=rendered.mime,
                bytes=len(rendered.data),
                duration_s=round(rendered.duration_s, 3),
                origin="derived",
                original_name=f"{project.slug}-guide-mix.m4a",
                exif={
                    "guide_mix": {
                        "key": key,
                        "version": guide_mix.VERSION,
                        "bitrate_k": rendered.bitrate_k,
                        "lufs": rendered.lufs,
                        "true_peak_db": rendered.true_peak_db,
                        "events": len(plan.events),
                    }
                },
            )
        )
        await ctx.session.flush()
        return (rendered.data, rendered.mime), "rendered"
    except Exception:  # the guide must build without sound rather than not at all
        log.exception("guide_mix.failed", project=project.slug)
        return None, "failed"


async def _render(ctx: Context, plan: guide_mix.MixPlan) -> guide_mix.Rendered | None:
    with tempfile.TemporaryDirectory(prefix="guide-src-") as tmp:
        paths: dict[str, str] = {}
        for event in plan.events:
            if event.source in paths:
                continue
            asset = await ctx.session.get(Asset, uuid.UUID(event.source))
            assert asset is not None
            path = os.path.join(tmp, event.source)
            data = await ctx.storage.get(asset.key)  # one file at a time, then dropped
            await asyncio.to_thread(Path(path).write_bytes, data)
            del data
            paths[event.source] = path
        return await asyncio.to_thread(media_mix.render, plan, paths)
