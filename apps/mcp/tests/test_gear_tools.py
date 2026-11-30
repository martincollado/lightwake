# SPDX-License-Identifier: AGPL-3.0-or-later
"""The gear tools (ADR-031) over the real MCP path: scopes, idempotent upserts, proposals."""

import uuid

from fastmcp.exceptions import ToolError
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.db import bind_workspace
from lightwake_domain.enums import Role
from lightwake_domain.services import proposals

from .conftest import API_KEY
from .test_music_tools import _seed, call
from .test_user_tokens import _token_for

READS = {"list_gear", "view_gear", "gear_alerts", "gear_checklist", "drone_check", "gear_catalog"}
WRITES = {"upsert_gear", "propose_gear"}


async def _accept(engines, slug: str, proposal_id: str) -> None:
    async with AsyncSession(engines) as s, s.begin():
        ws = (
            await s.execute(text("SELECT workspace_id FROM projects WHERE slug = :s"), {"s": slug})
        ).scalar_one()
        await bind_workspace(s, ws)
        actor = Actor(workspace_id=ws, user_id="u", role=Role.OWNER)
        await proposals.accept(s, actor, slug, uuid.UUID(proposal_id))


async def test_tools_are_listed_with_their_scopes(connect):
    async with connect(API_KEY) as c:
        tools = {t.name: t for t in await c.list_tools()}
    assert tools.keys() >= READS | WRITES


async def test_read_token_sees_only_reads_and_cannot_write(connect, engines):
    token, _ = await _token_for(engines, Role.VIEWER)
    async with connect(token) as c:
        names = {t.name for t in await c.list_tools()}
        assert names >= READS
        assert not (WRITES & names)
        with pytest.raises(ToolError):
            await c.call_tool("upsert_gear", {"items": [{"category": "accessory", "name": "x"}]})
        with pytest.raises(ToolError):
            await c.call_tool("propose_gear", {"project": "x", "code": "1.1", "items": ["x"]})
        assert await call(c, "list_gear") == []


async def test_upsert_gear_is_idempotent_and_list_view_work(connect):
    async with connect(API_KEY) as c:
        batch = [
            {"category": "card", "name": "Card one", "serial_number": "CARD-9"},
            {"category": "microphone", "name": "Mic one", "external_key": "mic-1"},
        ]
        first = await call(c, "upsert_gear", items=batch)
        second = await call(c, "upsert_gear", items=batch)
        assert [i["id"] for i in first] == [i["id"] for i in second]
        assert len(await call(c, "list_gear")) == 2
        assert [i["name"] for i in await call(c, "list_gear", category="card")] == ["Card one"]
        view = await call(c, "view_gear", item_id=first[0]["id"])
        assert view["name"] == "Card one" and view["shots"] == [] and "alerts" in view
        assert await call(c, "gear_alerts") is not None
        found = await call(c, "gear_catalog", q="mini 4 pro")
        assert any(m["key"] == "dji-mini-4-pro" for m in found)


async def test_propose_gear_then_accept_applies_it(connect, engines):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        [lens, drone] = await call(
            c,
            "upsert_gear",
            items=[
                {"category": "lens", "name": "Test prime", "serial_number": "SN-SECRET-1"},
                {"category": "drone", "name": "Test drone", "weight_g": 249, "drone_class": "C0"},
            ],
        )
        prop = await call(
            c,
            "propose_gear",
            project=slug,
            code="1.1",
            items=[lens["id"], "test drone"],  # by id and by name, case-insensitive
            why="Pier shot",
        )
        assert prop["origin"] == "mcp" and prop["status"] == "pending"
        assert [ch["op"] for ch in prop["changes"]] == ["assign_gear"]
        assert prop["changes"][0]["data"]["code"] == "1.1"
        before = await call(c, "view_shot", project=slug, code="1.1")
        assert before["gear"] == []  # nothing assigned until accepted

        await _accept(engines, slug, prop["id"])

        after = await call(c, "view_shot", project=slug, code="1.1")
        assert {g["name"] for g in after["gear"]} == {"Test prime", "Test drone"}
        assert after["shot"]["gear"] == after["gear"]
        assert "SN-SECRET-1" not in str(after)  # serials never leave through the exchange doc
        assert drone["id"] in {g["id"] for g in after["gear"]}
        check = await call(c, "drone_check", project=slug, code="1.1")
        assert len(check["drones"]) == 1
        lines = await call(c, "gear_checklist", project=slug)
        assert "1.1" in lines["shots"] and lines["lines"]


async def test_propose_gear_rejects_an_empty_assignment(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        with pytest.raises(ToolError):
            await c.call_tool("propose_gear", {"project": slug, "code": "1.1"})
