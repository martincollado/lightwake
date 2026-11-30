# SPDX-License-Identifier: AGPL-3.0-or-later
"""The MCP answers what the edition refuses (ADR-046) as a clear tool error that carries the stable
code: no MCP on the plan, the project limit, the animatic. The edition is a fake one."""

from fastmcp.exceptions import ToolError
import pytest

from lightwake_domain.extensions import get_extensions
from lightwake_domain.extensions.protocols import ANIMATIC, MCP
from lightwake_domain.testing_entitlements import LimitedEntitlements

from .conftest import API_KEY
from .test_music_tools import _seed, call


async def test_a_plan_without_mcp_refuses_every_tool_with_a_clear_error(connect):
    get_extensions().entitlements = LimitedEntitlements(denied=frozenset({MCP}))
    async with connect(API_KEY) as c:
        with pytest.raises(ToolError, match="feature_unavailable") as exc:
            await call(c, "list_projects")
        assert "mcp" in str(exc.value) and "higher plan lifts this" in str(exc.value)
        with pytest.raises(ToolError, match="feature_unavailable"):
            await call(c, "create_project", data={"title": "Nope"})
        # connecting and listing tools stay open: the client can read the reason
        assert await c.list_tools()


async def test_the_mcp_works_again_once_the_plan_allows_it(connect):
    get_extensions().entitlements = LimitedEntitlements(denied=frozenset({MCP}))
    async with connect(API_KEY) as c:
        with pytest.raises(ToolError):
            await call(c, "list_projects")
        get_extensions().entitlements = LimitedEntitlements()
        assert await call(c, "list_projects") == []


async def test_the_project_limit_reaches_the_mcp_as_a_tool_error(connect):
    get_extensions().entitlements = LimitedEntitlements(projects=1, upgradable=False)
    async with connect(API_KEY) as c:
        await call(c, "create_project", data={"title": "One"})
        with pytest.raises(ToolError, match="project_limit") as exc:
            await call(c, "create_project", data={"title": "Two"})
        assert "no plan lifts this" in str(exc.value)
        assert len(await call(c, "list_projects")) == 1


async def test_the_animatic_export_needs_its_capability_over_mcp(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        get_extensions().entitlements = LimitedEntitlements(denied=frozenset({ANIMATIC}))
        with pytest.raises(ToolError, match="feature_unavailable"):
            await call(c, "export_otio", project=slug)
        with pytest.raises(ToolError, match="feature_unavailable"):
            await call(c, "prepare_resolve_package", project=slug)
        # everything else about the project still works
        assert (await call(c, "view_project", project=slug))["shots"]
