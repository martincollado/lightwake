# SPDX-License-Identifier: AGPL-3.0-or-later
"""The project brief (services.briefs): read it and write it. The assistant that orders a pasted
brief lives in the web app (it spends); through MCP, Claude reads the text and writes the fields
itself with `set_project_brief`."""

from typing import Any

from lightwake_domain.schemas import BriefIn
from lightwake_domain.services import briefs as briefs_svc
from lightwake_mcp.scopes import READ_ONLY, WRITES
from lightwake_mcp.tools import Ctx


def register(ctx: Ctx) -> None:
    mcp, scoped = ctx.mcp, ctx.scoped

    @mcp.tool(tags=READ_ONLY)
    async def get_project_brief(project: str) -> dict[str, Any]:
        """The brief of a project: client (or `self_initiated`), product, piece type, due and
        launch dates, budget, objective, key points, audience, tone, linked references,
        constraints, deliverables and the raw pasted text. A brief nobody wrote answers
        `exists: false` with empty fields: empty means «to be written», never a made-up value.
        `written` lists the blocks that have something, out of `total_fields`."""
        async with scoped() as (s, a):
            return await briefs_svc.get_brief(s, a, project)

    @mcp.tool(tags=WRITES)
    async def set_project_brief(project: str, brief: BriefIn) -> dict[str, Any]:
        """Writes the brief of a project. Only the fields you send change (`null` clears a
        nullable one), so repeating the same call leaves the same brief. Write only what the
        client's text states: leave out what it does not say. A budget needs `budget_currency`;
        `reference_ids` are ids of library references; naming a client clears `self_initiated`;
        `self_initiated: true` hides the client name without deleting it. Send `expected_updated_at` (from a read) to
        refuse the write when someone changed the brief meanwhile."""
        async with scoped() as (s, a):
            return await briefs_svc.upsert_brief(s, a, project, brief)
