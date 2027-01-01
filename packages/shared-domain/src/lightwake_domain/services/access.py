# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who sees which project (ADR-038 §1): the single choke point every project read goes through.

- The workspace owner sees every project.
- Anyone else sees a project only if they are a member of it, directly (`project_members.member_id`)
  or through a team (`project_members.team_id` + `team_members`). Nobody else: a project that is
  not visible does not exist (`NotFoundError`, never `ForbiddenError`), so a private project does
  not leak by existence.
- The effective role in a project is `min(workspace role, project role)`. A viewer of the
  workspace who is `editor` of a project is a viewer there; an editor who is `viewer` there is a
  viewer there.
- Membership is resolved per call from the database, never from the `Actor`, which the API and
  the MCP cache for a few seconds: taking a person off a project works on their next request.

This module only reads (no import of `common`, which imports it). Managing teams and members is in
`services/teams.py`.
"""

from typing import Any
import uuid

from sqlalchemy import ColumnElement, Select, and_, or_, select, true
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import InstrumentedAttribute

from lightwake_domain.auth import Actor, min_role, rank
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError, NotFoundError
from lightwake_domain.persistence.models import (
    AuditEntry,
    Generation,
    Member,
    Project,
    ProjectMember,
    TeamMember,
)

#: roles a project member can have (the workspace `owner` is never a project role)
PROJECT_ROLES = (Role.EDITOR, Role.VIEWER, Role.CLIENT)


def sees_everything(actor: Actor) -> bool:
    """The workspace owner (also the system actor and the MCP API key) sees every project, even
    when a token with fewer scopes lowers their role for the call (`Actor.owner` stays)."""
    return bool(actor.owner)


def _me(actor: Actor) -> Select:
    return select(Member.id).where(
        Member.workspace_id == actor.workspace_id, Member.user_id == actor.user_id
    )


async def member_id(session: AsyncSession, actor: Actor) -> uuid.UUID | None:
    """The actor's own membership; None for actors that are not a person (system, instance key)."""
    return (await session.execute(_me(actor))).scalar_one_or_none()


def _mine(actor: Actor) -> ColumnElement[bool]:
    """A `project_members` row that is the actor's: theirs, or their team's."""
    my_teams = select(TeamMember.team_id).where(
        TeamMember.workspace_id == actor.workspace_id, TeamMember.member_id.in_(_me(actor))
    )
    return or_(ProjectMember.member_id.in_(_me(actor)), ProjectMember.team_id.in_(my_teams))


def _roles_reaching(actor: Actor, need: Role) -> list[str]:
    """Project roles whose effective role (capped by the workspace role) is at least `need`."""
    return [r.value for r in PROJECT_ROLES if rank(min_role(actor.role, r)) >= rank(need)]


def visible_project_ids(actor: Actor, need: Role = Role.VIEWER) -> Select | None:
    """Subquery of project ids the actor reaches with at least `need`; `None` for the owner (no
    filter at all). Use `project_filter` in a WHERE."""
    if sees_everything(actor):
        return None
    return select(ProjectMember.project_id).where(
        ProjectMember.workspace_id == actor.workspace_id,
        ProjectMember.role.in_(_roles_reaching(actor, need)),
        _mine(actor),
    )


def project_filter(
    actor: Actor,
    column: ColumnElement[Any] | InstrumentedAttribute[Any],
    need: Role = Role.VIEWER,
    *,
    workspace_level: bool = False,
) -> ColumnElement[bool]:
    """`column` (a `project_id`) restricted to the projects the actor sees. `workspace_level` also
    lets through rows with no project (a nullable `project_id`: a library asset, a gear generation),
    which belong to the whole workspace."""
    sub = visible_project_ids(actor, need)
    if sub is None:
        return true()
    cond = column.in_(sub)
    return or_(column.is_(None), cond) if workspace_level else and_(column.is_not(None), cond)


def generation_filter(actor: Actor, need: Role = Role.VIEWER) -> ColumnElement[bool]:
    """The generations the actor sees: those of their projects and the workspace's own (a gear
    sheet). What a deleted project spent has no project either, and is the owner's alone."""
    if sees_everything(actor):
        return true()
    return and_(
        project_filter(actor, Generation.project_id, need, workspace_level=True),
        Generation.deleted_project_title.is_(None),
    )


async def project_role(session: AsyncSession, actor: Actor, project_id: uuid.UUID) -> Role | None:
    """The actor's effective role in the project, or `None` when they do not see it."""
    if sees_everything(actor):
        return actor.role  # the owner's role may be lowered by the scopes of the connection
    rows = (
        await session.execute(
            select(ProjectMember.role).where(
                ProjectMember.workspace_id == actor.workspace_id,
                ProjectMember.project_id == project_id,
                _mine(actor),
            )
        )
    ).scalars()
    best: Role | None = None
    for raw in rows:
        role = Role(raw)
        if best is None or rank(role) > rank(best):
            best = role
    return None if best is None else min_role(actor.role, best)


async def require_project(
    session: AsyncSession,
    actor: Actor,
    project_id: uuid.UUID,
    need: Role = Role.VIEWER,
    *,
    what: str = "project",
) -> Role:
    """The effective role, or `NotFoundError` (not a member: it does not exist for them) or
    `ForbiddenError` (a member whose role is below `need`)."""
    actor.read()
    role = await project_role(session, actor, project_id)
    if role is None:
        raise NotFoundError(f"{what} not found")
    if rank(role) < rank(need):
        raise ForbiddenError(f"role {role} cannot do what needs {need}")
    return role


async def require_row(
    session: AsyncSession,
    actor: Actor,
    project_id: uuid.UUID | None,
    need: Role = Role.VIEWER,
    *,
    what: str,
) -> None:
    """For a row found by its own id that carries a nullable `project_id`: a row with no project
    belongs to the workspace (any reader), one with a project follows that project's access."""
    actor.read()
    if project_id is None:
        if rank(actor.role) < rank(need):
            raise ForbiddenError(f"role {actor.role} cannot do what needs {need}")
        return
    await require_project(session, actor, project_id, need, what=what)


async def require_generation(
    session: AsyncSession, actor: Actor, gen: Generation, need: Role = Role.VIEWER
) -> None:
    """`require_row` for a generation; one left by a deleted project exists only for the owner."""
    if gen.deleted_project_title is not None and not sees_everything(actor):
        raise NotFoundError("generation not found")
    await require_row(session, actor, gen.project_id, need, what="generation")


async def can_see(session: AsyncSession, actor: Actor, project_id: uuid.UUID | None) -> bool:
    """Boolean form of `require_row` for filters that drop what the actor cannot see."""
    if project_id is None:
        return True
    return await project_role(session, actor, project_id) is not None


async def hidden_project_tags(session: AsyncSession, actor: Actor) -> list[str]:
    """`project:<slug>` for every project the actor does not see (empty for the owner). A library
    reference is workspace-level, but the tag a shot link adds names a project: a reference tagged
    for a project the actor cannot see is left out of what they list or search."""
    sub = visible_project_ids(actor)
    if sub is None:
        return []
    slugs = (
        await session.execute(
            select(Project.slug).where(
                Project.workspace_id == actor.workspace_id, Project.id.not_in(sub)
            )
        )
    ).scalars()
    return [f"project:{slug}" for slug in slugs]


async def member_of(session: AsyncSession, actor: Actor) -> Member | None:
    """The actor's `members` row, or `None` when they have none (the system actor, the MCP API key
    and the dev bypass act on behalf of nobody in particular). Anything that belongs to a PERSON
    (a comment, a notification) goes through this."""
    return (
        await session.execute(
            select(Member).where(
                Member.workspace_id == actor.workspace_id, Member.user_id == actor.user_id
            )
        )
    ).scalar_one_or_none()


async def people_with_access(
    session: AsyncSession, workspace_id: uuid.UUID, project_id: uuid.UUID, need: Role = Role.VIEWER
) -> dict[uuid.UUID, Role]:
    """Who reaches the project with at least `need`, as `member id -> effective role`: the owners
    (they see everything) and every member of the project, directly or through a team, with the
    workspace role capping the project role. A `client` is below `viewer`, so never in here."""
    members = {
        m.id: m
        for m in (
            await session.execute(select(Member).where(Member.workspace_id == workspace_id))
        ).scalars()
    }
    out: dict[uuid.UUID, Role] = {m.id: Role.OWNER for m in members.values() if m.role == "owner"}
    rows = list(
        (
            await session.execute(
                select(ProjectMember).where(
                    ProjectMember.workspace_id == workspace_id,
                    ProjectMember.project_id == project_id,
                )
            )
        ).scalars()
    )
    team_ids = [r.team_id for r in rows if r.team_id]
    in_team: dict[uuid.UUID, list[uuid.UUID]] = {}
    if team_ids:
        for team_id, member_id in (
            await session.execute(
                select(TeamMember.team_id, TeamMember.member_id).where(
                    TeamMember.team_id.in_(team_ids)
                )
            )
        ).all():
            in_team.setdefault(team_id, []).append(member_id)
    for r in rows:
        who = [r.member_id] if r.member_id else in_team.get(r.team_id, [])
        for member_id in who:
            member = members.get(member_id) if member_id else None
            if member is None or member.role == "owner":
                continue
            eff = min_role(Role(member.role), Role(r.role))
            if member.id not in out or rank(eff) > rank(out[member.id]):
                out[member.id] = eff
    return {m: r for m, r in out.items() if rank(r) >= rank(need)}


def project_target(slug: str) -> ColumnElement[bool]:
    """Audit targets of one project: exactly `slug` or `slug/...`, never another slug that merely
    starts with it (`a` must not match `abc/1.1`). LIKE wildcards in the slug are escaped."""
    escaped = slug.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return or_(AuditEntry.target == slug, AuditEntry.target.like(f"{escaped}/%", escape="\\"))


async def grant_creator(session: AsyncSession, actor: Actor, project_id: uuid.UUID) -> None:
    """Whoever creates a project (an editor, not the owner who sees everything) is its editor, or
    they would lose what they just made. A no-op for the owner and for an actor with no member row
    (the dev bypass, the MCP key)."""
    if sees_everything(actor):
        return
    member_id = (await session.execute(_me(actor))).scalar_one_or_none()
    if member_id is None:
        return
    session.add(
        ProjectMember(
            workspace_id=actor.workspace_id,
            project_id=project_id,
            member_id=member_id,
            role=Role.EDITOR.value,
        )
    )
    await session.flush()


# ── Observability for the live lane ─────────────────────────────────────────


async def access_changed(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    member_id: uuid.UUID | None,
    project_id: uuid.UUID | None,
) -> None:
    """Called after anyone's access changed: `member_id` is the person (None when a whole team
    changed), `project_id` the project whose access changed (None: the workspace-level access, a
    team or the member itself). It notifies the live hub at commit (ADR-038 §1): every affected
    live socket is closed with a «reconnect» code and, on reconnecting, `get_project` decides again,
    so a person taken off a project loses it at once and a role change is picked up. `member_id`
    None means everyone in the project (a whole team changed)."""
    from lightwake_domain import live  # live imports services lazily; avoid a cycle at import
    from lightwake_domain.auth import system_actor

    await live.emit_access_revoked(
        session,
        system_actor(workspace_id),
        member_id if member_id is not None else live.EVERYONE,
        project_id,
    )
