# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Instagram reference tools over the real MCP path: batch, idempotent, no network."""

from fastmcp.exceptions import ToolError
import pytest

from lightwake_domain.references import instagram_service as svc

from .conftest import API_KEY
from .test_music_tools import _seed, call

POSTS = (
    '{"saved_saved_media": [{"title": "mcp.maker", "string_map_data": {"Saved on": '
    '{"href": "https://www.instagram.com/p/MC1MC1MC1/", "timestamp": 1700000000}}}]}'
)
COLLECTIONS = (
    '{"saved_saved_collections": ['
    '{"title": "Collection", "string_map_data": {"Name": {"value": "Mood"}}},'
    '{"title": "mcp.maker", "string_map_data": {"Name": {"href": '
    '"https://www.instagram.com/p/MC1MC1MC1/"}}}]}'
)


async def test_save_instagram_references_is_a_batch_and_idempotent(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        items = [
            {"url": "https://www.instagram.com/Some.One/reel/MC2MC2MC2/", "notes": "grade"},
            {"url": "https://www.instagram.com/p/MC3MC3MC3/", "collections": ["Trips"]},
            {"url": "https://example.com/p/MC2MC2MC2/"},
        ]
        first = await call(c, "save_instagram_references", items=items, shot="1.1", project=slug)
        assert (first["created"], first["existing"]) == (2, 0)
        assert first["invalid"] == [
            {"url": "https://example.com/p/MC2MC2MC2/", "code": "invalid_instagram_url"}
        ]
        one = first["references"][0]
        assert one["source"] == "https://www.instagram.com/reel/MC2MC2MC2/"
        assert one["instagram"]["author"] == "some.one"
        assert one["tags"] == ["instagram", "author:some.one", "shot:1.1", f"project:{slug}"]
        again = await call(c, "save_instagram_references", items=items, shot="1.1", project=slug)
        assert (again["created"], again["existing"]) == (0, 2)
        assert [r["id"] for r in again["references"]] == [r["id"] for r in first["references"]]
        listed = await call(c, "list_references", tag="instagram")
        assert {r["id"] for r in listed} >= {r["id"] for r in first["references"]}
        with pytest.raises(ToolError):
            await call(c, "save_instagram_references", items=[{"url": "x"}] * (svc.MAX_BATCH + 1))


async def test_import_instagram_export_tool(connect):
    async with connect(API_KEY) as c:
        dry = await call(
            c,
            "import_instagram_export",
            saved_posts_json=POSTS,
            saved_collections_json=COLLECTIONS,
            dry_run=True,
        )
        assert dry["dry_run"] and dry["created"] == 1
        for expected in ((1, 0), (0, 1)):
            out = await call(
                c,
                "import_instagram_export",
                saved_posts_json=POSTS,
                saved_collections_json=COLLECTIONS,
            )
            assert (out["created"], out["existing"]) == expected
        assert out["collections"] == ["Mood"]
        tagged = await call(c, "list_references", tag="collection:mood")
        assert [r["source"] for r in tagged] == ["https://www.instagram.com/p/MC1MC1MC1/"]
        with pytest.raises(ToolError, match="validation_error"):
            await call(c, "import_instagram_export")
        with pytest.raises(ToolError):
            await call(c, "import_instagram_export", saved_posts_json="{broken")
