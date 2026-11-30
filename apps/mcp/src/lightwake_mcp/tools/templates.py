# SPDX-License-Identifier: AGPL-3.0-or-later
"""Project templates (ADR-043): the gallery, and a new project made from one."""

from typing import Any

from lightwake_domain import project_templates
from lightwake_domain.project_templates import TemplateOptions
from lightwake_domain.services import project_templates as templates_svc
from lightwake_mcp.scopes import READ_ONLY, WRITES
from lightwake_mcp.tools import Ctx


def register(ctx: Ctx) -> None:
    mcp, scoped, dump = ctx.mcp, ctx.scoped, ctx.dump

    @mcp.tool(tags=READ_ONLY)
    async def list_templates(locale: str = "es") -> list[dict[str, Any]]:
        """The project templates: `blank` plus short film, short documentary, brand piece, trip or
        family, music video and photo session. Each has `id`, `kind` (video or photo), `name`,
        `description`, `parts`, `shots` (how many example shots it brings) and `duration_hint_s`
        (null for photo). `locale` (es or en) picks the language of the names, descriptions and
        part names; the example shots are invented, generic and in Spanish."""
        return project_templates.catalogue(locale)

    @mcp.tool(tags=WRITES)
    async def create_project_from_template(
        template_id: str,
        name: str,
        options: TemplateOptions | None = None,
        locale: str = "es",
    ) -> dict[str, Any]:
        """Create a project from a template (ids from `list_templates`). It brings the brief
        skeleton and the director's three questions, the parts with their time ranges, example
        shots marked `is_example` (they turn into normal shots when edited, stay out of the
        shooting guide and the dossier, and `delete_example_shots` removes the rest), director
        criteria, the «before leaving» and sounds lists, and the canvas laid out by parts.
        `options` switches pieces off: `example_shots`, `voice_texts`, `checklists`, `brief`,
        `criteria` (all on by default); `kind` applies only to `blank`. `locale` (es or en) sets the project language and the
        names of its parts."""
        async with scoped() as (s, a):
            project = await templates_svc.create_project_from_template(
                s, a, template_id, name, options, locale
            )
            return await dump(s, project)
