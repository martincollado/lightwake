# SPDX-License-Identifier: AGPL-3.0-or-later
"""The template tools over the real MCP path (ADR-043): the gallery, creating a project from a
template with options, the example flag, and the bulk delete."""

from fastmcp.exceptions import ToolError
import pytest

from .conftest import API_KEY
from .test_music_tools import call


async def create(c, template_id: str, name: str, **extra):
    args = {"template_id": template_id, "name": name, **extra}
    return (await c.call_tool("create_project_from_template", args)).data


async def test_list_templates_and_create_from_one(connect):
    async with connect(API_KEY) as c:
        items = await call(c, "list_templates")
        assert items[0]["id"] == "blank"
        assert {i["id"]: i["shots"] for i in items[1:]}["videoclip"] == 30
        project = await create(c, "pieza-de-marca", "Marca MCP")
        slug = project["slug"]
        doc = await call(c, "view_project", project=slug)
        assert len(doc["shots"]) == 12 and all(s["is_example"] for s in doc["shots"])
        await call(c, "upsert_shots", project=slug, shots=[{"code": "1.1", "what": "Mío"}])
        out = await call(c, "delete_example_shots", project=slug)
        assert len(out["deleted"]) == 11 and out["snapshot_id"]
        left = (await call(c, "view_project", project=slug))["shots"]
        assert [s["what"] for s in left] == ["Mío"] and left[0]["is_example"] is False
        again = await call(c, "delete_example_shots", project=slug)
        assert again["deleted"] == [] and again["snapshot_id"] is None


async def test_options_and_errors(connect):
    async with connect(API_KEY) as c:
        project = await create(c, "sesion-de-foto", "Foto MCP", options={"example_shots": False})
        doc = await call(c, "view_project", project=project["slug"])
        assert doc["shots"] == [] and len(doc["parts"]) == 3
        with pytest.raises(ToolError):
            await create(c, "nope", "X")
