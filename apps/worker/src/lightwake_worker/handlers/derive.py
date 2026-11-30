# SPDX-License-Identifier: AGPL-3.0-or-later
"""`derive_asset`: renditions of an original (ADR-028), made here and never in a request.

The original is read and left untouched. Each missing profile is produced by the processor of its
media family (CPU-bound, run in a thread), stored as its own asset with origin `derived` and
recorded with the quality the search reached. Idempotent: profiles already made are skipped.
"""

import asyncio
from collections.abc import Callable, Sequence
from pathlib import PurePath
from typing import Any
import uuid

from lightwake_domain import derivatives
from lightwake_domain.persistence.models import Asset
from lightwake_domain.services import derivatives as svc
from lightwake_worker import media_audio, media_image
from lightwake_worker.runner import Context

# A rendition the processor made: the profile, its bytes, width/height and the measured metrics.
Rendition = tuple[derivatives.Profile, bytes, int | None, int | None, dict[str, Any]]
# family -> fn(original bytes, profiles to make) -> renditions, one per media family.
PROCESSORS: dict[str, Callable[[bytes, Sequence[derivatives.Profile]], list[Rendition]]] = {
    "image": media_image.render_isolated,
    "audio": media_audio.render,
}


def family(mime: str) -> str:
    return mime.split("/", 1)[0]


async def derive_asset(ctx: Context) -> dict[str, Any]:
    """payload: {asset_id}"""
    original = await ctx.session.get(Asset, uuid.UUID(str(ctx.payload["asset_id"])))
    if original is None:
        return {"skipped": "asset not found"}
    profiles = derivatives.profiles_for(original.kind, original.mime or "", original.origin or "")
    have = await svc.existing(ctx.session, original.id)
    todo = [p for p in profiles if p.name not in have]
    if not todo:
        return {"made": 0, "existing": len(have)}
    process = PROCESSORS.get(family(original.mime or ""))
    if process is None:
        return {"skipped": f"no processor for {family(original.mime or '')}"}
    data = await ctx.storage.get(original.key)
    try:
        renditions = await asyncio.to_thread(process, data, todo)
    except (media_image.UnreadableImageError, media_audio.UnreadableAudioError) as exc:
        return {"skipped": "unreadable original", "detail": str(exc)[:200]}
    stem = PurePath(original.original_name or "asset").stem
    made = []
    for profile, out, width, height, metrics in renditions:
        key, sha = await ctx.storage.put(ctx.actor.workspace_id, out, profile.suffix)
        derived = Asset(
            workspace_id=ctx.actor.workspace_id,
            project_id=original.project_id,
            kind=original.kind,
            key=key,
            sha256=sha,
            mime=profile.mime,
            bytes=len(out),
            width=width,
            height=height,
            origin="derived",
            original_name=f"{stem}.{profile.name}{profile.suffix}"[:300],
        )
        ctx.session.add(derived)
        await ctx.session.flush()
        await svc.record(ctx.session, ctx.actor, original, profile, derived, metrics)
        made.append(profile.name)
    return {"made": len(made), "profiles": made, "original_bytes": len(data)}
