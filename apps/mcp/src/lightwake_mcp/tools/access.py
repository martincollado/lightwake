# SPDX-License-Identifier: AGPL-3.0-or-later
"""Teams, project members and invitations (ADR-038 §1). Managing them is the owner's: the tools
that change who sees what are `ADMIN_ONLY`; reading them needs only `lightwake:read`."""

from typing import Any
import uuid

from pydantic_core import to_jsonable_python

from lightwake_domain.enums import Role
from lightwake_domain.services import teams, workspaces
from lightwake_domain.services.common import get_project
from lightwake_mcp.scopes import ADMIN_ONLY, READ_ONLY
from lightwake_mcp.tools import Ctx


def register(ctx: Ctx) -> None:
    mcp, scoped = ctx.mcp, ctx.scoped

    @mcp.tool(tags=READ_ONLY)
    async def list_members() -> list[dict[str, Any]]:
        """The people of the workspace with their workspace role (owner, editor, viewer, client)."""
        async with scoped() as (s, a):
            return [
                {"id": str(m.id), "email": m.email, "name": m.name, "role": m.role}
                for m in await workspaces.list_members(s, a)
            ]

    @mcp.tool(tags=ADMIN_ONLY)
    async def invite_member(
        email: str,
        role: Role = Role.VIEWER,
        team_id: uuid.UUID | None = None,
        project: str | None = None,
        project_role: Role | None = None,
    ) -> dict[str, Any]:
        """Invite someone by email (owner only). Besides joining the workspace with `role`, they can
        land in a team and/or on a project (slug or id) with `project_role` (editor, viewer or
        client; default editor). Without a project or team they see no project. Returns the
        invitation with its token, shown only now, and `email_sent` (true when the instance has SMTP
        configured and the invitation was queued by email too)."""
        async with scoped() as (s, a):
            project_id = None
            if project is not None:
                project_id = (await get_project(s, a, project)).id
            inv, token = await workspaces.invite(
                s, a, email, role, team_id=team_id, project_id=project_id, project_role=project_role
            )
            emailed = await workspaces.deliver_invitation(s, a, inv, token)
            return to_jsonable_python(
                {
                    "id": inv.id,
                    "email_sent": emailed,
                    "email": inv.email,
                    "role": inv.role,
                    "team_id": inv.team_id,
                    "project_id": inv.project_id,
                    "project_role": inv.project_role,
                    "expires_at": inv.expires_at,
                    "token": token,
                }
            )

    @mcp.tool(tags=READ_ONLY)
    async def list_teams() -> list[dict[str, Any]]:
        """The teams with their members. The owner sees all; anyone else only the teams they are in."""
        async with scoped() as (s, a):
            return await teams.list_teams(s, a)

    @mcp.tool(tags=ADMIN_ONLY)
    async def create_team(name: str) -> dict[str, Any]:
        """Create a team (owner only). A team has no role of its own: give it a role per project
        with `set_project_member`."""
        async with scoped() as (s, a):
            return await teams.create_team(s, a, name)

    @mcp.tool(tags=ADMIN_ONLY)
    async def rename_team(team_id: uuid.UUID, name: str) -> dict[str, Any]:
        """Rename a team (owner only)."""
        async with scoped() as (s, a):
            return await teams.rename_team(s, a, team_id, name)

    @mcp.tool(tags=ADMIN_ONLY)
    async def delete_team(team_id: uuid.UUID) -> dict[str, Any]:
        """Delete a team (owner only): its members lose what they saw only through it."""
        async with scoped() as (s, a):
            await teams.delete_team(s, a, team_id)
            return {"deleted": str(team_id)}

    @mcp.tool(tags=ADMIN_ONLY)
    async def add_team_member(team_id: uuid.UUID, member_id: uuid.UUID) -> dict[str, Any]:
        """Put a workspace member in a team (owner only). Idempotent."""
        async with scoped() as (s, a):
            return await teams.add_team_member(s, a, team_id, member_id)

    @mcp.tool(tags=ADMIN_ONLY)
    async def remove_team_member(team_id: uuid.UUID, member_id: uuid.UUID) -> dict[str, Any]:
        """Take a member out of a team (owner only)."""
        async with scoped() as (s, a):
            return await teams.remove_team_member(s, a, team_id, member_id)

    @mcp.tool(tags=READ_ONLY)
    async def list_project_members(project: str) -> dict[str, Any]:
        """Who has the project: `entries` (a person or a team with the role given) and `people`
        (everyone who sees it with their effective role: the workspace role capped by the project
        role; the owner always sees it)."""
        async with scoped() as (s, a):
            return await teams.list_project_members(s, a, project)

    @mcp.tool(tags=ADMIN_ONLY)
    async def set_project_member(
        project: str,
        role: Role,
        member_id: uuid.UUID | None = None,
        team_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        """Give a person (member_id) or a team (team_id) a role in the project (owner only):
        editor, viewer or client. Changes the role if they already have one. A person's effective
        role is the lower of their workspace role and this one."""
        async with scoped() as (s, a):
            return await teams.add_project_member(
                s, a, project, role, member_id=member_id, team_id=team_id
            )

    @mcp.tool(tags=ADMIN_ONLY)
    async def remove_project_member(project: str, entry_id: uuid.UUID) -> dict[str, Any]:
        """Take a person or a team off a project (owner only); `entry_id` comes from
        `list_project_members`. They stop seeing the project at once."""
        async with scoped() as (s, a):
            await teams.remove_project_member(s, a, project, entry_id)
            return {"removed": str(entry_id)}
