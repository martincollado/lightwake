# SPDX-License-Identifier: AGPL-3.0-or-later
"""`update_location`: the MCP way to rename a place (upsert_locations is keyed by name)."""

from fastmcp.exceptions import ToolError
import pytest
from sqlalchemy import text

from lightwake_domain.enums import Role

from .conftest import API_KEY
from .test_coverage_tools import _member_token
from .test_music_tools import call


async def _project_with_places(c) -> str:
    slug = (await call(c, "create_project", data={"title": "Rename"}))["slug"]
    await call(
        c, "upsert_locations", project=slug,
        locations=[{"name": "Old pier", "lat": 43.76, "lon": -3.8}, {"name": "Lighthouse"}],
    )  # fmt: skip
    return slug


async def _place(c, slug: str, name: str) -> dict:
    view = await call(c, "view_project", project=slug)
    return next(x for x in view["locations"] if x["name"] == name)


async def test_rename_by_name_slug_or_id_keeps_the_row_and_follows_the_slug(connect):
    async with connect(API_KEY) as c:
        slug = await _project_with_places(c)
        before = await _place(c, slug, "Old pier")
        out = await call(
            c, "update_location", project=slug, location="old pier", patch={"name": "New pier"}
        )
        assert out["id"] == before["id"] and out["name"] == "New pier"
        assert out["slug"] != "old-pier"
        assert float(out["lat"]) == pytest.approx(43.76)  # untouched fields stay
        view = await call(c, "view_project", project=slug)
        assert sorted(x["name"] for x in view["locations"]) == ["Lighthouse", "New pier"]
        # by slug and by id, with another field
        await call(c, "update_location", project=slug, location=out["slug"], patch={"notes": "n"})
        again = await call(
            c, "update_location", project=slug, location=out["id"], patch={"name": "Pier"}
        )
        assert again["name"] == "Pier" and again["notes"] == "n"


async def test_a_name_in_use_is_a_conflict_and_a_missing_place_is_not_found(connect):
    async with connect(API_KEY) as c:
        slug = await _project_with_places(c)
        with pytest.raises(ToolError, match="conflict"):
            await call(
                c, "update_location", project=slug, location="Old pier",
                patch={"name": "Lighthouse"},
            )  # fmt: skip
        with pytest.raises(ToolError, match="not_found"):
            await call(c, "update_location", project=slug, location="nowhere", patch={"name": "X"})
        with pytest.raises(ToolError, match="validation_error"):
            await call(
                c, "update_location", project=slug, location="Old pier", patch={"name": None}
            )


async def test_a_stale_updated_at_is_refused_and_a_fresh_one_goes_through(connect):
    async with connect(API_KEY) as c:
        slug = await _project_with_places(c)
        read = await _place(c, slug, "Old pier")
        await call(c, "update_location", project=slug, location=read["id"], patch={"notes": "x"})
        with pytest.raises(ToolError, match="stale"):
            await call(
                c, "update_location", project=slug, location=read["id"],
                patch={"name": "Quay", "expected_updated_at": read["updated_at"]},
            )  # fmt: skip
        assert (await _place(c, slug, "Old pier"))["id"] == read["id"]  # nothing was renamed
        fresh = (await _place(c, slug, "Old pier"))["updated_at"]
        ok = await call(
            c, "update_location", project=slug, location=read["id"],
            patch={"name": "Quay", "expected_updated_at": fresh},
        )  # fmt: skip
        assert ok["name"] == "Quay"


async def test_a_viewer_cannot_rename(connect, engines):
    async with connect(API_KEY) as c:
        slug = await _project_with_places(c)
    async with engines.connect() as conn:
        ws = (
            await conn.execute(
                text("SELECT workspace_id FROM projects WHERE slug = :s"), {"s": slug}
            )
        ).scalar_one()
    token, _ = await _member_token(engines, Role.VIEWER, ws)
    async with connect(token) as c:
        assert "update_location" not in {t.name for t in await c.list_tools()}
        with pytest.raises(ToolError):
            await call(c, "update_location", project=slug, location="Old pier", patch={"name": "X"})
    async with connect(API_KEY) as c:
        assert (await _place(c, slug, "Old pier"))["name"] == "Old pier"


async def test_setting_is_written_by_both_tools_and_no_answer_names_a_private_place(connect):
    async with connect(API_KEY) as c:
        slug = await _project_with_places(c)
        out = await call(
            c, "upsert_locations", project=slug,
            locations=[{"name": "Lighthouse", "setting": "exterior"}],
        )  # fmt: skip
        assert "place_id" not in str(out)
        assert (await _place(c, slug, "Lighthouse"))["setting"] == "exterior"
        changed = await call(
            c, "update_location", project=slug, location="Old pier", patch={"setting": "interior"}
        )
        assert changed["setting"] == "interior" and changed["place_linked"] is False
