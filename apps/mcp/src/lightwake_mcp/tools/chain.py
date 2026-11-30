# SPDX-License-Identifier: AGPL-3.0-or-later
"""The guided chain, the guide's shooting progress and the checklist templates (services.chain,
day_plan, settings)."""

from typing import Annotated, Any

from pydantic import Field
from pydantic_core import to_jsonable_python

from lightwake_domain.enums import ChecklistKind, Role
from lightwake_domain.services import chain as chain_svc
from lightwake_domain.services import day_plan as day_plan_svc
from lightwake_domain.services import settings as settings_svc
from lightwake_domain.services.common import get_project
from lightwake_mcp.scopes import READ_ONLY, WRITES
from lightwake_mcp.tools import Ctx


def register(ctx: Ctx) -> None:
    mcp, scoped = ctx.mcp, ctx.scoped

    @mcp.tool(tags=READ_ONLY)
    async def view_chain(project: str) -> dict[str, Any]:
        """The guided chain of a project: which stages apply to its kind, which are done and which
        one is current, computed on read from the rows (never stored). Use it to know what to
        build next."""
        async with scoped() as (s, a):
            return to_jsonable_python(await chain_svc.get_chain(s, a, project))

    @mcp.tool(tags=WRITES)
    async def import_guide_progress(
        project: str, shots: Annotated[list[str], Field(max_length=5000)]
    ) -> dict[str, Any]:
        """Mark shots as shot (codes such as '1.1'), as the crew's «export progress» file would.
        Additive and idempotent: it never moves a shot backwards, leaves discarded shots alone,
        and a repeat changes nothing. Unknown codes refuse the whole call. A snapshot is taken
        first when something changes."""
        async with scoped() as (s, a):
            row = await get_project(s, a, project, Role.EDITOR)
            payload = {
                "format": day_plan_svc.PROGRESS_FORMATS[-1],
                "project": {"slug": row.slug, "id": str(row.id)},
                "shot": shots,
            }
            return to_jsonable_python(await day_plan_svc.import_progress(s, a, project, payload))

    @mcp.tool(tags=WRITES)
    async def apply_checklist_templates(
        project: str, lists: list[ChecklistKind] | None = None
    ) -> dict[str, int]:
        """Add to a project the lines of the workspace's checklist templates (before_leaving,
        sounds, permits) that it does not have yet. `lists` narrows which. Idempotent. Returns how
        many lines were added per list. Editing the templates themselves is an owner setting."""
        async with scoped() as (s, a):
            return await settings_svc.apply_templates(s, a, project, lists)
