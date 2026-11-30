# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-038 §1: the workspace OWNER is never locked out through the MCP's other entry paths:
`MCP_API_KEY`, a Better Auth session token and a personal `rdj_` token (the OAuth path with narrow
scopes is in `test_oauth.py`). The suite runs under the real access rule (this package's database
has no legacy trigger).

The world: `orphan` (no member on it) and `theirs` (made by an editor, who is its only member). A
plain workspace invitation, with no project or team, lands with ZERO projects visible.
"""

from datetime import UTC, datetime, timedelta

from fastmcp.exceptions import ToolError
import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.db import bind_workspace
from lightwake_domain.enums import Role
from lightwake_domain.persistence.models import AuthSession, Member, Workspace
from lightwake_domain.services import mcp_tokens, teams
from lightwake_domain.testing import add_member

from .conftest import API_KEY

SHOT = {"code": "1.1", "what": "Written by the owner"}


async def _session(engines, uid: str) -> str:
    token = f"tok-{uid}"
    async with AsyncSession(engines) as s, s.begin():
        s.add(
            AuthSession(
                id=f"s-{uid}",
                token=token,
                userId=uid,
                expiresAt=datetime.now(UTC) + timedelta(days=1),
            )
        )
    return token


async def _workspace(connect, engines) -> dict:
    """The api key makes `orphan` (and the workspace); an editor makes `theirs`."""
    async with connect(API_KEY) as c:
        orphan = (await c.call_tool("create_project", {"data": {"title": "Orphan"}})).data["slug"]
    async with AsyncSession(engines) as s:
        ws = (await s.execute(select(Workspace.id))).scalar_one()
    await add_member(engines, ws, "u-owner-2", Role.OWNER)
    await add_member(engines, ws, "u-editor", Role.EDITOR, projects=[])
    await add_member(engines, ws, "u-plain", Role.EDITOR, projects=[])
    editor = await _session(engines, "u-editor")
    async with connect(editor) as c:
        theirs = (await c.call_tool("create_project", {"data": {"title": "Theirs"}})).data["slug"]
    return {
        "ws": ws,
        "orphan": orphan,
        "theirs": theirs,
        "editor": editor,
        "plain": await _session(engines, "u-plain"),
        "owner": await _session(engines, "u-owner-2"),
    }


async def _owner_token(engines, ws) -> str:
    async with AsyncSession(engines) as s, s.begin():
        await bind_workspace(s, ws)
        _, token = await mcp_tokens.create(
            s, Actor(workspace_id=ws, user_id="u-owner-2", role=Role.OWNER), "Mac"
        )
    return token


async def _owner_can_do_everything(c, world) -> None:
    seen = {p["slug"] for p in (await c.call_tool("list_projects", {})).data}
    assert {world["orphan"], world["theirs"]} <= seen
    for slug in (world["orphan"], world["theirs"]):
        await c.call_tool("upsert_shots", {"project": slug, "shots": [SHOT]})
        assert await c.call_tool("view_project", {"project": slug}) is not None


async def test_the_api_key_session_and_personal_token_see_and_write_every_project(connect, engines):
    world = await _workspace(connect, engines)
    for token in (API_KEY, world["owner"], await _owner_token(engines, world["ws"])):
        async with connect(token) as c:
            await _owner_can_do_everything(c, world)


async def test_the_controls_do_not(connect, engines):
    """Not vacuous: an editor sees only their own project, and a member with none sees nothing."""
    world = await _workspace(connect, engines)
    async with connect(world["editor"]) as c:
        assert {p["slug"] for p in (await c.call_tool("list_projects", {})).data} == {
            world["theirs"]
        }
        with pytest.raises(ToolError, match=r"not_found|not found"):
            await c.call_tool("upsert_shots", {"project": world["orphan"], "shots": [SHOT]})
    async with connect(world["plain"]) as c:
        assert (await c.call_tool("list_projects", {})).data == []
        for slug in (world["orphan"], world["theirs"]):
            with pytest.raises(ToolError, match=r"not_found|not found"):
                await c.call_tool("view_project", {"project": slug})


async def test_a_plain_invitation_sees_no_project_until_the_owner_adds_them(connect, engines):
    world = await _workspace(connect, engines)
    async with connect(world["plain"]) as c:
        assert (await c.call_tool("list_projects", {})).data == []
    async with AsyncSession(engines) as s, s.begin():
        await bind_workspace(s, world["ws"])
        owner = Actor(workspace_id=world["ws"], user_id="u-owner-2", role=Role.OWNER)
        member = (
            await s.execute(select(Member.id).where(Member.user_id == "u-plain"))
        ).scalar_one()
        await teams.add_project_member(s, owner, world["orphan"], Role.EDITOR, member_id=member)
    async with connect(world["plain"]) as c:
        assert [p["slug"] for p in (await c.call_tool("list_projects", {})).data] == [
            world["orphan"]
        ]
