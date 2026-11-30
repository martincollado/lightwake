# SPDX-License-Identifier: AGPL-3.0-or-later
"""`set_project_cover` over the real MCP path: set, read back, clear, and the refusals."""

from fastmcp.exceptions import ToolError
import pytest

from .conftest import API_KEY
from .test_music_tools import _png, _seed, call


async def test_set_and_clear_the_project_cover(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        frame = await call(c, "add_frame", project=slug, code="1.1", image_base64=_png(7))
        asset = frame["asset_id"]
        for _ in range(2):  # idempotent
            out = await call(c, "set_project_cover", project=slug, asset_id=asset)
            assert out["cover_asset_id"] == asset
            assert out["cover"]["w640"] == f"/v1/assets/{asset}?w=640"
        listed = [p for p in await call(c, "list_projects") if p["slug"] == slug]
        assert listed[0]["cover"]["asset_id"] == asset
        assert (await call(c, "view_project", project=slug))["project"]["cover_asset_id"] == asset
        cleared = await call(c, "set_project_cover", project=slug, asset_id=None)
        assert cleared["cover"] is None and cleared["cover_asset_id"] is None


async def test_an_asset_the_project_does_not_use_is_refused(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        other = await call(c, "create_project", data={"title": "Elsewhere"})
        await call(c, "upsert_parts", project=other["slug"], parts=[{"order": 1, "name": "A"}])
        await call(c, "upsert_shots", project=other["slug"], shots=[{"code": "1.1", "what": "x"}])
        frame = await call(c, "add_frame", project=other["slug"], code="1.1", image_base64=_png(9))
        with pytest.raises(ToolError, match="validation_error"):
            await call(c, "set_project_cover", project=slug, asset_id=frame["asset_id"])
