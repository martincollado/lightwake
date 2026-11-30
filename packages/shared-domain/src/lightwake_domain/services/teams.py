# SPDX-License-Identifier: AGPL-3.0-or-later
"""Teams and per-project membership (ADR-038 §1): who is in which team and who sees which project.

Only the workspace owner manages them in v1 (teams, who is on a project, with which role): that
keeps "who can see this" decidable by one person, and a project editor cannot hand a project to a
stranger. Everyone with access to a project can read who else has it, with their effective roles.
Every change calls `access.access_changed` so the live lane can close the connections of whoever
lost access.
"""

from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor, min_role, rank
from lightwake_domain.enums import Role
from lightwake_domain.errors import ConflictError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import Member, ProjectMember, Team, TeamMember
from lightwake_domain.services import access, notifications
from lightwake_domain.services.common import audit, get_project

MAX_TEAM_NAME = 120


def project_role_of(value: str | Role) -> Role:
    """A role a person or team can have in a project. The owner is not one: they see everything."""
    try:
        role = Role(value)
    except ValueError as exc:
        raise ValidationError("unknown role", role=str(value)) from exc
    if role not in access.PROJECT_ROLES:
        raise ValidationError(
            "a project role is editor, viewer or client (the owner sees every project)",
            role=str(value),
        )
    return role


def _clean_name(name: str) -> str:
    clean = " ".join(name.split())
    if not clean or len(clean) > MAX_TEAM_NAME:
        raise ValidationError("a team name is 1 to 120 characters")
    return clean


async def _member(session: AsyncSession, actor: Actor, member_id: uuid.UUID) -> Member:
    member = await session.get(Member, member_id)
    if member is None or member.workspace_id != actor.workspace_id:
        raise NotFoundError("member not found", id=str(member_id))
    return member


async def _team(session: AsyncSession, actor: Actor, team_id: uuid.UUID) -> Team:
    team = await session.get(Team, team_id)
    if team is None or team.workspace_id != actor.workspace_id:
        raise NotFoundError("team not found", id=str(team_id))
    return team


# ── Teams ───────────────────────────────────────────────────────────────────


def _team_out(team: Team, members: list[Member]) -> dict[str, Any]:
    return {
        "id": str(team.id),
        "name": team.name,
        "members": [
            {"id": str(m.id), "email": m.email, "name": m.name, "role": m.role} for m in members
        ],
    }


async def _team_members(session: AsyncSession, team_ids: list[uuid.UUID]) -> dict[uuid.UUID, list]:
    out: dict[uuid.UUID, list[Member]] = {t: [] for t in team_ids}
    if not team_ids:
        return out
    rows = await session.execute(
        select(TeamMember.team_id, Member)
        .join(Member, Member.id == TeamMember.member_id)
        .where(TeamMember.team_id.in_(team_ids))
        .order_by(Member.email)
    )
    for team_id, member in rows.all():
        out[team_id].append(member)
    return out


async def list_teams(session: AsyncSession, actor: Actor) -> list[dict[str, Any]]:
    """The owner sees every team; anyone else only the teams they belong to."""
    actor.read()
    stmt = select(Team).where(Team.workspace_id == actor.workspace_id).order_by(Team.name)
    if not access.sees_everything(actor):
        mine = select(TeamMember.team_id).where(TeamMember.member_id.in_(access._me(actor)))
        stmt = stmt.where(Team.id.in_(mine))
    teams = list((await session.execute(stmt)).scalars())
    members = await _team_members(session, [t.id for t in teams])
    return [_team_out(t, members[t.id]) for t in teams]


async def create_team(session: AsyncSession, actor: Actor, name: str) -> dict[str, Any]:
    actor.admin()
    clean = _clean_name(name)
    taken = (
        await session.execute(
            select(Team.id).where(Team.workspace_id == actor.workspace_id, Team.name == clean)
        )
    ).first()
    if taken:
        raise ConflictError("a team with this name already exists", name=clean)
    team = Team(workspace_id=actor.workspace_id, name=clean)
    session.add(team)
    await session.flush()
    audit(session, actor, "team.created", clean)
    return _team_out(team, [])


async def rename_team(
    session: AsyncSession, actor: Actor, team_id: uuid.UUID, name: str
) -> dict[str, Any]:
    actor.admin()
    team = await _team(session, actor, team_id)
    clean = _clean_name(name)
    clash = (
        await session.execute(
            select(Team.id).where(
                Team.workspace_id == actor.workspace_id, Team.name == clean, Team.id != team.id
            )
        )
    ).first()
    if clash:
        raise ConflictError("a team with this name already exists", name=clean)
    team.name = clean
    await session.flush()
    audit(session, actor, "team.renamed", clean)
    members = (await _team_members(session, [team.id]))[team.id]
    return _team_out(team, members)


async def delete_team(session: AsyncSession, actor: Actor, team_id: uuid.UUID) -> None:
    """Deletes the team: its members lose what they saw only through it."""
    actor.admin()
    team = await _team(session, actor, team_id)
    members = (await _team_members(session, [team.id]))[team.id]
    projects = list(
        (
            await session.execute(
                select(ProjectMember.project_id).where(ProjectMember.team_id == team.id)
            )
        ).scalars()
    )
    audit(session, actor, "team.deleted", team.name)
    await session.delete(team)
    await session.flush()
    for member in members:
        await access.access_changed(session, actor.workspace_id, member.id, None)
    for project_id in projects:
        await access.access_changed(session, actor.workspace_id, None, project_id)


async def add_team_member(
    session: AsyncSession, actor: Actor, team_id: uuid.UUID, member_id: uuid.UUID
) -> dict[str, Any]:
    actor.admin()
    team = await _team(session, actor, team_id)
    member = await _member(session, actor, member_id)
    present = (
        await session.execute(
            select(TeamMember.id).where(
                TeamMember.team_id == team.id, TeamMember.member_id == member.id
            )
        )
    ).first()
    if not present:
        session.add(
            TeamMember(workspace_id=actor.workspace_id, team_id=team.id, member_id=member.id)
        )
        await session.flush()
        audit(session, actor, "team.member_added", team.name, member=member.email)
        await access.access_changed(session, actor.workspace_id, member.id, None)
    members = (await _team_members(session, [team.id]))[team.id]
    return _team_out(team, members)


async def remove_team_member(
    session: AsyncSession, actor: Actor, team_id: uuid.UUID, member_id: uuid.UUID
) -> dict[str, Any]:
    actor.admin()
    team = await _team(session, actor, team_id)
    member = await _member(session, actor, member_id)
    row = (
        await session.execute(
            select(TeamMember).where(
                TeamMember.team_id == team.id, TeamMember.member_id == member.id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("that member is not in the team")
    await session.delete(row)
    await session.flush()
    audit(session, actor, "team.member_removed", team.name, member=member.email)
    await access.access_changed(session, actor.workspace_id, member.id, None)
    members = (await _team_members(session, [team.id]))[team.id]
    return _team_out(team, members)


# ── Who is on a project ─────────────────────────────────────────────────────


def _entry_out(
    row: ProjectMember, member: Member | None, team: Team | None, team_members: list[Member]
) -> dict[str, Any]:
    out: dict[str, Any] = {
        "id": str(row.id),
        "role": row.role,
        "kind": "member" if row.member_id else "team",
    }
    if member is not None:
        out.update(
            member_id=str(member.id),
            email=member.email,
            name=member.name,
            effective_role=min_role(Role(member.role), Role(row.role)).value,
        )
    if team is not None:
        out.update(
            team_id=str(team.id),
            team=team.name,
            members=[
                {
                    "id": str(m.id),
                    "email": m.email,
                    "name": m.name,
                    "effective_role": min_role(Role(m.role), Role(row.role)).value,
                }
                for m in team_members
            ],
        )
    return out


async def list_project_members(session: AsyncSession, actor: Actor, ref: str) -> dict[str, Any]:
    """Who has the project: the entries (a person or a team, with the role given) and `people`, the
    flat list of everyone who sees it with their effective role (workspace role capped by the
    project role, the best of their entries; the owner is always there). Anyone who sees the
    project can read this."""
    project = await get_project(session, actor, ref)
    rows = list(
        (
            await session.execute(
                select(ProjectMember)
                .where(ProjectMember.project_id == project.id)
                .order_by(ProjectMember.created_at, ProjectMember.id)
            )
        ).scalars()
    )
    members = {
        m.id: m
        for m in (
            await session.execute(select(Member).where(Member.workspace_id == actor.workspace_id))
        ).scalars()
    }
    teams = {
        t.id: t
        for t in (
            await session.execute(select(Team).where(Team.workspace_id == actor.workspace_id))
        ).scalars()
    }
    in_team = await _team_members(session, [r.team_id for r in rows if r.team_id])
    entries = [
        _entry_out(
            r,
            members.get(r.member_id) if r.member_id else None,
            teams.get(r.team_id) if r.team_id else None,
            in_team.get(r.team_id, []) if r.team_id else [],
        )
        for r in rows
    ]
    best: dict[uuid.UUID, Role] = {}
    for r in rows:
        who = [r.member_id] if r.member_id else [m.id for m in in_team.get(r.team_id, [])]
        for member_id in who:
            member = members.get(member_id) if member_id else None
            if member is None or member.role == Role.OWNER:
                continue
            eff = min_role(Role(member.role), Role(r.role))
            if member.id not in best or rank(eff) > rank(best[member.id]):
                best[member.id] = eff
    people = [
        {"member_id": str(m.id), "email": m.email, "name": m.name, "role": Role.OWNER.value}
        for m in members.values()
        if m.role == Role.OWNER
    ] + [
        {
            "member_id": str(mid),
            "email": members[mid].email,
            "name": members[mid].name,
            "role": role.value,
        }
        for mid, role in best.items()
    ]
    return {"project": project.slug, "entries": entries, "people": people}


async def add_project_member(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    role: Role | str,
    *,
    member_id: uuid.UUID | None = None,
    team_id: uuid.UUID | None = None,
) -> dict[str, Any]:
    """Gives a person or a team a role in the project (changes it when they already have one).
    Owner only."""
    actor.admin()
    if (member_id is None) == (team_id is None):
        raise ValidationError("give a member or a team, not both and not neither")
    project_role = project_role_of(role)
    project = await get_project(session, actor, ref)
    member = await _member(session, actor, member_id) if member_id else None
    team = await _team(session, actor, team_id) if team_id else None
    if member is not None and member.role == Role.OWNER:
        raise ValidationError("the owner already sees every project")
    stmt = select(ProjectMember).where(ProjectMember.project_id == project.id)
    if member is not None:
        stmt = stmt.where(ProjectMember.member_id == member.id)
        who = member.email
    else:
        assert team is not None  # exactly one of the two was given
        stmt = stmt.where(ProjectMember.team_id == team.id)
        who = f"team:{team.name}"
    row = (await session.execute(stmt)).scalar_one_or_none()
    if row is None:
        row = ProjectMember(
            workspace_id=actor.workspace_id,
            project_id=project.id,
            member_id=member.id if member else None,
            team_id=team.id if team else None,
            role=project_role.value,
        )
        session.add(row)
    else:
        row.role = project_role.value
    try:
        await session.flush()
    except IntegrityError as exc:  # two concurrent adds of the same person
        raise ConflictError("already on this project") from exc
    audit(session, actor, "project.member_set", project.slug, who=who, role=project_role.value)
    await access.access_changed(
        session, actor.workspace_id, member.id if member else None, project.id
    )
    if member is not None:
        await notifications.access_granted(session, actor, [member.id], project, project_role.value)
    elif team is not None:
        in_team = await _team_members(session, [team.id])
        await notifications.access_granted(
            session, actor, [m.id for m in in_team.get(team.id, [])], project, project_role.value
        )
    return {"id": str(row.id), "role": row.role}


async def _entry(
    session: AsyncSession, actor: Actor, project_id: uuid.UUID, entry_id: uuid.UUID
) -> ProjectMember:
    row = await session.get(ProjectMember, entry_id)
    if row is None or row.workspace_id != actor.workspace_id or row.project_id != project_id:
        raise NotFoundError("project member not found", id=str(entry_id))
    return row


async def set_project_member_role(
    session: AsyncSession, actor: Actor, ref: str, entry_id: uuid.UUID, role: Role | str
) -> dict[str, Any]:
    actor.admin()
    project_role = project_role_of(role)
    project = await get_project(session, actor, ref)
    row = await _entry(session, actor, project.id, entry_id)
    row.role = project_role.value
    await session.flush()
    audit(session, actor, "project.member_role", project.slug, entry=entry_id, role=row.role)
    await access.access_changed(session, actor.workspace_id, row.member_id, project.id)
    return {"id": str(row.id), "role": row.role}


async def remove_project_member(
    session: AsyncSession, actor: Actor, ref: str, entry_id: uuid.UUID
) -> None:
    actor.admin()
    project = await get_project(session, actor, ref)
    row = await _entry(session, actor, project.id, entry_id)
    member_id = row.member_id
    await session.delete(row)
    await session.flush()
    audit(session, actor, "project.member_removed", project.slug, entry=entry_id)
    await access.access_changed(session, actor.workspace_id, member_id, project.id)
