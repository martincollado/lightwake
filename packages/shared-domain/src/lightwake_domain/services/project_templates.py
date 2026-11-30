# SPDX-License-Identifier: AGPL-3.0-or-later
"""Create a project from a template (ADR-043).

The engine is `exchange.import_project`: the template is an exchange document, so the project, its
parts, example shots, documents and lists arrive by the path every import uses, as the caller (the
APP role inside the workspace scope: RLS applies). On top of it: the brief skeleton, the
workspace's own checklist templates (as `POST /projects` does) and the canvas laid out by parts.
"""

from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import exchange, project_templates
from lightwake_domain.auth import Actor
from lightwake_domain.enums import ProjectKind
from lightwake_domain.persistence.models import Project
from lightwake_domain.project_templates import BLANK, TemplateOptions
from lightwake_domain.schemas import BriefIn, ProjectIn
from lightwake_domain.services import briefs, canvas, settings
from lightwake_domain.services import projects as svc
from lightwake_domain.services.common import audit


async def create_project_from_template(
    session: AsyncSession,
    actor: Actor,
    template_id: str,
    name: str,
    options: TemplateOptions | None = None,
    locale: str | None = None,
) -> Project:
    actor.write()
    options = options or TemplateOptions()
    if template_id == BLANK:
        project = await svc.create_project(
            session,
            actor,
            ProjectIn(
                title=name,
                kind=options.kind or ProjectKind.VIDEO,
                language=project_templates.resolve_locale(locale),
            ),
        )
    else:
        doc = project_templates.build_document(template_id, name, options, locale)
        project = await exchange.import_project(session, actor, doc)
        if doc["brief"]:
            await briefs.upsert_brief(session, actor, str(project.id), BriefIn(**doc["brief"]))
        await canvas.layout_by_parts(session, actor, project.slug)
    await settings.apply_templates(session, actor, project.id)
    audit(session, actor, "project.from_template", project.slug, template=template_id)
    return project
