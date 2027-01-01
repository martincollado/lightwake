# SPDX-License-Identifier: AGPL-3.0-or-later
"""Removes the files of a deleted project (docs/project-deletion.md)."""

from typing import Any

from lightwake_domain.services import project_deletion
from lightwake_worker.runner import Context


async def purge_project_files(ctx: Context) -> dict[str, Any]:
    """payload: {keys}. An object another file of the workspace has is left where it is. Safe to
    run twice: a key already gone is not an error."""
    own = f"{ctx.actor.workspace_id}/"
    removed = kept = 0
    for key in ctx.payload["keys"]:
        if not key.startswith(own):
            raise ValueError("a key of another workspace")
        if await project_deletion.unused_key(ctx.session, key):
            await ctx.storage.delete(key)
            removed += 1
        else:
            kept += 1
    return {"removed": removed, "kept": kept}
