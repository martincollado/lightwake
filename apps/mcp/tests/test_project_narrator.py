# SPDX-License-Identifier: AGPL-3.0-or-later
"""`set_project_narrator` over the real MCP path: set, see the effective one, clear."""

import uuid

from fastmcp.exceptions import ToolError
import pytest
from sqlalchemy import text

from .conftest import API_KEY
from .test_music_tools import _seed, call


async def test_set_see_and_clear_the_project_narrator(connect, engines):
    narrator = uuid.uuid4()
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        async with engines.begin() as conn:
            await conn.execute(
                text(
                    "INSERT INTO narrators (id, workspace_id, name, kind) "
                    "SELECT :n, workspace_id, 'Invented Voice', 'human' FROM projects "
                    "WHERE slug = :s"
                ),
                {"n": narrator, "s": slug},
            )
        for _ in range(2):  # idempotent
            out = await call(c, "set_project_narrator", project=slug, narrator_id=str(narrator))
            assert out["default_narrator"]["name"] == "Invented Voice"
        for tool, key in (("view_audio", "voice"), ("studio_view", "blocks")):
            view = await call(c, tool, project=slug)
            assert view["default_narrator"]["id"] == str(narrator)
            assert view[key][0]["narrator"] is None
            assert view[key][0]["voice_narrator"]["id"] == str(narrator)
            assert view[key][0]["narrator_source"] == "project"
        cleared = await call(c, "set_project_narrator", project=slug, narrator_id=None)
        assert cleared["default_narrator"] is None
        assert (await call(c, "view_audio", project=slug))["voice"][0]["narrator_source"] is None
        with pytest.raises(ToolError, match="not_found"):
            await call(c, "set_project_narrator", project=slug, narrator_id=str(uuid.uuid4()))
