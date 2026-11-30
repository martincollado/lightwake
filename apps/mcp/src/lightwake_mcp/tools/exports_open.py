# SPDX-License-Identifier: AGPL-3.0-or-later
"""Open-format exports (services.open_exports): the canvas as JSON Canvas 1.0 and the animatic as
OpenTimelineIO. Both are built on the spot and returned as the document itself; nothing is stored.
"""

from typing import Any

from lightwake_domain.services import open_exports
from lightwake_mcp.scopes import READ_ONLY
from lightwake_mcp.tools import Ctx


def register(ctx: Ctx) -> None:
    mcp, scoped = ctx.mcp, ctx.scoped

    @mcp.tool(tags=READ_ONLY)
    async def export_json_canvas(project: str, canvas: str | None = None) -> dict[str, Any]:
        """The project's canvas as a JSON Canvas 1.0 document (nodes and edges; opens in Obsidian).
        Layout only: shots become text nodes with code, what and reality, parts become groups,
        images become file nodes with a relative `assets/<id>` path. `canvas` picks a canvas by
        name (default: the first). A project with no canvas yet gives an empty one."""
        async with scoped() as (s, a):
            return await open_exports.export_json_canvas(s, a, project, canvas)

    @mcp.tool(tags=READ_ONLY)
    async def export_otio(project: str) -> dict[str, Any]:
        """The animatic as an OpenTimelineIO (OTIO JSON) timeline at the project frame rate: a
        video track of the shots with times, then voice, music and sound-cue audio tracks when they
        have clips. Needs at least one shot with start and end times."""
        async with scoped() as (s, a):
            return await open_exports.export_otio(s, a, project)
