# SPDX-License-Identifier: AGPL-3.0-or-later
"""Teams and who is on a project (ADR-038 §1). The owner manages; whoever sees a project can read
who else has it."""

from typing import Any
import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field

from lightwake_api.deps import CurrentActor, Db
from lightwake_domain.enums import Role
from lightwake_domain.services import teams

router = APIRouter(prefix="/v1", tags=["access"])


class TeamIn(BaseModel):
    name: str = Field(min_length=1, max_length=120)


@router.get("/teams")
async def list_teams(actor: CurrentActor, db: Db) -> list[dict[str, Any]]:
    return await teams.list_teams(db, actor)


@router.post("/teams", status_code=201)
async def create_team(data: TeamIn, actor: CurrentActor, db: Db) -> dict[str, Any]:
    return await teams.create_team(db, actor, data.name)


@router.patch("/teams/{team_id}")
async def rename_team(
    team_id: uuid.UUID, data: TeamIn, actor: CurrentActor, db: Db
) -> dict[str, Any]:
    return await teams.rename_team(db, actor, team_id, data.name)


@router.delete("/teams/{team_id}", status_code=204)
async def delete_team(team_id: uuid.UUID, actor: CurrentActor, db: Db) -> None:
    await teams.delete_team(db, actor, team_id)


@router.put("/teams/{team_id}/members/{member_id}")
async def add_team_member(
    team_id: uuid.UUID, member_id: uuid.UUID, actor: CurrentActor, db: Db
) -> dict[str, Any]:
    return await teams.add_team_member(db, actor, team_id, member_id)


@router.delete("/teams/{team_id}/members/{member_id}")
async def remove_team_member(
    team_id: uuid.UUID, member_id: uuid.UUID, actor: CurrentActor, db: Db
) -> dict[str, Any]:
    return await teams.remove_team_member(db, actor, team_id, member_id)


class ProjectMemberIn(BaseModel):
    role: Role
    member_id: uuid.UUID | None = None
    team_id: uuid.UUID | None = None


class ProjectMemberPatch(BaseModel):
    role: Role


@router.get("/projects/{ref}/members")
async def list_project_members(ref: str, actor: CurrentActor, db: Db) -> dict[str, Any]:
    return await teams.list_project_members(db, actor, ref)


@router.post("/projects/{ref}/members", status_code=201)
async def add_project_member(
    ref: str, data: ProjectMemberIn, actor: CurrentActor, db: Db
) -> dict[str, Any]:
    return await teams.add_project_member(
        db, actor, ref, data.role, member_id=data.member_id, team_id=data.team_id
    )


@router.patch("/projects/{ref}/members/{entry_id}")
async def set_project_member_role(
    ref: str, entry_id: uuid.UUID, data: ProjectMemberPatch, actor: CurrentActor, db: Db
) -> dict[str, Any]:
    return await teams.set_project_member_role(db, actor, ref, entry_id, data.role)


@router.delete("/projects/{ref}/members/{entry_id}", status_code=204)
async def remove_project_member(ref: str, entry_id: uuid.UUID, actor: CurrentActor, db: Db) -> None:
    await teams.remove_project_member(db, actor, ref, entry_id)
