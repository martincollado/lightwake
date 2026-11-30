# SPDX-License-Identifier: AGPL-3.0-or-later
"""The open-format export tools over the real MCP path: JSON Canvas and OpenTimelineIO."""

from fastmcp.exceptions import ToolError
import pytest

from .conftest import API_KEY
from .test_music_tools import _seed, call


async def test_open_exports_are_reads_over_mcp(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        otio = await call(c, "export_otio", project=slug)
        assert otio["OTIO_SCHEMA"] == "Timeline.1"
        [video] = otio["tracks"]["children"]
        assert [i["name"] for i in video["children"]] == ["1.1", "1.2"]
        assert await call(c, "export_json_canvas", project=slug) == {"nodes": [], "edges": []}
        with pytest.raises(ToolError):
            await call(c, "export_json_canvas", project=slug, canvas="Nope")
        with pytest.raises(ToolError):
            await call(c, "export_otio", project="nope")
