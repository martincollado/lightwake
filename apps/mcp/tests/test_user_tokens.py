# SPDX-License-Identifier: AGPL-3.0-or-later
"""Per-user MCP tokens as an alternative to the instance MCP_API_KEY."""

from fastmcp.exceptions import ToolError
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.db import bind_workspace
from lightwake_domain.enums import Role
from lightwake_domain.persistence.models import AuthUser, Member, Workspace
from lightwake_domain.services import mcp_tokens, space_keys


async def _token_for(engines, role: Role) -> tuple[str, str]:
    """A workspace with a member of `role`; returns (clear token, token id)."""
    async with AsyncSession(engines) as s, s.begin():
        ws = Workspace(name="W")
        s.add(ws)
        s.add(AuthUser(id="u-tok", email="t@example.org", name="T", emailVerified=True))
        await s.flush()
        s.add(Member(workspace_id=ws.id, user_id="u-tok", email="t@example.org", role=role))
        await s.flush()
        actor = Actor(workspace_id=ws.id, user_id="u-tok", role=role)
        await bind_workspace(s, ws.id)
        row, token = await mcp_tokens.create(s, actor, "test")
        return token, str(row.id)


async def test_user_token_works_and_acts_as_that_user(connect, engines):
    token, _ = await _token_for(engines, Role.VIEWER)
    async with connect(token) as c:
        assert {t.name for t in await c.list_tools()}
        assert await c.call_tool("list_projects", {}) is not None
        with pytest.raises(ToolError):  # a viewer cannot write
            await c.call_tool("create_project", {"data": {"title": "No"}})
    async with AsyncSession(engines) as s, s.begin():
        used = (await s.execute(text("select last_used_at from mcp_tokens"))).scalar_one()
        assert used is not None


async def test_editor_token_can_write(connect, engines):
    token, _ = await _token_for(engines, Role.EDITOR)
    async with connect(token) as c:
        created = await c.call_tool("create_project", {"data": {"title": "Yes"}})
        assert created is not None


async def test_revoked_and_tampered_tokens_get_401_at_once(connect, engines):
    token, token_id = await _token_for(engines, Role.EDITOR)
    async with connect(token) as c:
        assert await c.list_tools()
    async with AsyncSession(engines) as s, s.begin():
        await s.execute(
            text("update mcp_tokens set revoked_at = now() where id = :i"), {"i": token_id}
        )
    with pytest.raises(Exception):  # noqa: B017  (transport-level 401)
        async with connect(token) as c:
            await c.list_tools()
    with pytest.raises(Exception):  # noqa: B017
        async with connect(token + "x") as c:
            await c.list_tools()


async def test_a_space_key_is_not_an_mcp_token(connect, engines):
    """F5b: a space key (`lws_`) only creates projects through `/v1/external`; the MCP refuses it."""
    async with AsyncSession(engines) as s, s.begin():
        ws = Workspace(name="W")
        s.add(ws)
        s.add(AuthUser(id="u-key", email="k@example.org", name="K", emailVerified=True))
        await s.flush()
        s.add(Member(workspace_id=ws.id, user_id="u-key", email="k@example.org", role=Role.OWNER))
        await s.flush()
        actor = Actor(workspace_id=ws.id, user_id="u-key", role=Role.OWNER)
        await bind_workspace(s, ws.id)
        _, key = await space_keys.create(s, actor, "Aerset")
    with pytest.raises(Exception):  # noqa: B017  (transport-level 401)
        async with connect(key) as c:
            await c.list_tools()
