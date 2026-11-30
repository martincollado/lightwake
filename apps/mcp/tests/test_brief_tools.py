# SPDX-License-Identifier: AGPL-3.0-or-later
"""The brief tools and the essential flag over the real MCP path."""

from fastmcp.exceptions import ToolError
import pytest

from .conftest import API_KEY
from .test_music_tools import _seed, call


async def test_get_and_set_the_brief_idempotently(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        empty = await call(c, "get_project_brief", project=slug)
        assert empty["exists"] is False and empty["written"] == []
        brief = {
            "client": "Harbour Tours",
            "objective": "Make them want to sail",
            "key_points": ["Quiet mornings", "Family run"],
            "constraints": {"max_duration_s": 45, "formats": ["9:16"], "mandatory": ["logo"]},
            "deliverables": [{"name": "Main", "duration_s": 45, "orientation": "portrait"}],
        }
        first = await call(c, "set_project_brief", project=slug, brief=brief)
        second = await call(c, "set_project_brief", project=slug, brief=brief)
        assert second["updated_at"] == first["updated_at"]
        got = await call(c, "get_project_brief", project=slug)
        assert got["exists"] is True and got["client"] == "Harbour Tours"
        assert got["constraints"]["formats"] == ["9:16"]
        assert got["written"] == [
            "client",
            "objective",
            "key_points",
            "constraints",
            "deliverables",
        ]
        # a PATCH leaves the rest alone
        part = await call(c, "set_project_brief", project=slug, brief={"tone": "calm"})
        assert part["tone"] == "calm" and part["objective"] == "Make them want to sail"


async def test_the_brief_refuses_invented_references_and_a_budget_without_currency(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        with pytest.raises(ToolError, match="validation_error"):
            await call(
                c,
                "set_project_brief",
                project=slug,
                brief={"reference_ids": ["00000000-0000-4000-8000-000000000000"]},
            )
        with pytest.raises(ToolError, match="validation_error"):
            await call(c, "set_project_brief", project=slug, brief={"budget_amount": 100})


async def test_essential_is_read_and_set_and_the_day_plan_counts_it(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        await call(
            c,
            "upsert_shots",
            project=slug,
            shots=[
                {"code": "1.1", "what": "Nets on the old pier", "essential": True},
                {"code": "1.2", "what": "Hands", "essential": True, "shoot_status": "shot"},
            ],
        )
        view = await call(c, "view_project", project=slug)
        assert {s["code"]: s["essential"] for s in view["shots"]} == {"1.1": True, "1.2": True}
        plan = await call(c, "day_plan", project=slug, on="2026-12-01")
        assert plan["essentials"] == {"total": 2, "shot": 1, "pending": ["1.1"]}
        assert {s["code"]: s["essential"] for s in plan["shots"]} == {"1.1": True, "1.2": True}
        # clearing the flag is a write too
        await call(c, "upsert_shots", project=slug, shots=[{"code": "1.1", "essential": False}])
        plan = await call(c, "day_plan", project=slug, on="2026-12-01")
        assert plan["essentials"]["total"] == 1
