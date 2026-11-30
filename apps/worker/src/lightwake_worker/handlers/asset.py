# SPDX-License-Identifier: AGPL-3.0-or-later
"""Downloads a URL registered with `register_asset` and stores it as an asset of the project.

Same SSRF guards as generation downloads; the allowed hosts are the `asset` entry of
DOWNLOAD_ALLOWED_HOSTS (empty by default: nothing is fetched until the owner lists hosts).
It only fetches a URL, so it can never spend (ADR-013).
"""

import mimetypes
from typing import Any
import uuid

from lightwake_domain.persistence.models import Asset, Project
from lightwake_worker.handlers.generation import _fetch
from lightwake_worker.runner import Context

PROVIDER = "asset"


async def download_asset(ctx: Context) -> dict[str, Any]:
    """payload: {project, kind, url, name?}."""
    project = await ctx.session.get(Project, uuid.UUID(str(ctx.payload["project"])))
    if project is None:
        raise LookupError("project not found")
    data, mime = await _fetch(ctx, ctx.payload["url"], ctx.download_hosts.get(PROVIDER, ()))
    key, sha = await ctx.storage.put(
        ctx.actor.workspace_id, data, mimetypes.guess_extension(mime) or ""
    )
    asset = Asset(
        workspace_id=ctx.actor.workspace_id,
        project_id=project.id,
        kind=ctx.payload["kind"],
        key=key,
        sha256=sha,
        mime=mime,
        bytes=len(data),
        origin="uploaded",
        original_name=ctx.payload.get("name"),
    )
    ctx.session.add(asset)
    await ctx.session.flush()
    return {"asset_id": str(asset.id), "bytes": len(data), "sha256": sha}
