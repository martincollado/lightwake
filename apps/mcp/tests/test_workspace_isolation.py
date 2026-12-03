# SPDX-License-Identifier: AGPL-3.0-or-later
"""Two workspaces on one instance, through the MCP tools (ADR-002 phase B, issue #43).

A per-user token (`rdj_`) is bound to the workspace it was created in (its row carries the
workspace id), so two tokens are two workspaces. What one writes the other neither lists, reads nor
edits; a foreign project is "not found", never "forbidden".
"""

from fastmcp.exceptions import ToolError
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.db import bind_workspace
from lightwake_domain.enums import Role
from lightwake_domain.persistence.models import AuthUser, Member, Workspace
from lightwake_domain.services import mcp_tokens


async def _workspace_token(engines, tag: str) -> str:
    """A workspace with an owner and a personal token; returns the clear token."""
    async with AsyncSession(engines) as s, s.begin():
        ws = Workspace(name=tag)
        s.add(ws)
        s.add(AuthUser(id=f"u-{tag}", email=f"{tag}@example.org", name=tag, emailVerified=True))
        await s.flush()
        s.add(
            Member(
                workspace_id=ws.id, user_id=f"u-{tag}", email=f"{tag}@example.com", role=Role.OWNER
            )
        )
        await s.flush()
        await bind_workspace(s, ws.id)
        actor = Actor(workspace_id=ws.id, user_id=f"u-{tag}", role=Role.OWNER)
        _, token = await mcp_tokens.create(s, actor, "isolation")
        return token


@pytest.fixture
async def two(engines):
    return await _workspace_token(engines, "a"), await _workspace_token(engines, "b")


async def _make(c, title: str) -> str:
    created = (await c.call_tool("create_project", {"data": {"title": title}})).data
    slug = created["slug"]
    await c.call_tool(
        "upsert_shots", {"project": slug, "shots": [{"code": "1.1", "what": f"shot {title}"}]}
    )
    return slug


async def test_each_token_lists_only_its_workspace(connect, two):
    token_a, token_b = two
    async with connect(token_a) as c:
        slug_a = await _make(c, "Alpha")
    async with connect(token_b) as c:
        slug_b = await _make(c, "Beta")
    async with connect(token_a) as c:
        assert [p["slug"] for p in (await c.call_tool("list_projects", {})).data] == [slug_a]
    async with connect(token_b) as c:
        assert [p["slug"] for p in (await c.call_tool("list_projects", {})).data] == [slug_b]


async def test_a_foreign_project_is_not_found_for_reads_and_writes(connect, two):
    token_a, token_b = two
    async with connect(token_a) as c:
        slug_a = await _make(c, "Alpha")
    async with connect(token_b) as c:
        for name, args in (
            ("view_project", {"project": slug_a}),
            ("view_shot", {"project": slug_a, "code": "1.1"}),
            ("pending", {"project": slug_a}),
            ("update_project", {"project": slug_a, "patch": {"title": "Hijacked"}}),
            ("upsert_shots", {"project": slug_a, "shots": [{"code": "9.9", "what": "x"}]}),
            ("upsert_locations", {"project": slug_a, "locations": [{"name": "x"}]}),
        ):
            with pytest.raises(ToolError, match="project not found"):
                await c.call_tool(name, args)
    async with connect(token_a) as c:
        view = (await c.call_tool("view_project", {"project": slug_a})).data
        assert view["project"]["title"] == "Alpha"
        assert [s["code"] for s in view["shots"]] == ["1.1"]


async def test_the_same_slug_in_two_workspaces_resolves_to_each_ones_own(connect, two):
    """Slugs are unique per workspace, not per instance: both get `faro`, and every tool resolves
    the slug inside the caller's workspace, so B editing its `faro` never touches A's."""
    token_a, token_b = two
    async with connect(token_a) as c:
        slug_a = await _make(c, "Faro")
    async with connect(token_b) as c:
        slug_b = await _make(c, "Faro")
        assert slug_a == slug_b == "faro"
        await c.call_tool("update_project", {"project": "faro", "patch": {"title": "Faro B"}})
        await c.call_tool(
            "upsert_shots", {"project": "faro", "shots": [{"code": "2.1", "what": "only in B"}]}
        )
    async with connect(token_a) as c:
        view = (await c.call_tool("view_project", {"project": "faro"})).data
        assert view["project"]["title"] == "Faro"
        assert [s["code"] for s in view["shots"]] == ["1.1"]
    async with connect(token_b) as c:
        view = (await c.call_tool("view_project", {"project": "faro"})).data
        assert view["project"]["title"] == "Faro B"
        assert sorted(s["code"] for s in view["shots"]) == ["1.1", "2.1"]
