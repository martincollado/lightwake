# SPDX-License-Identifier: AGPL-3.0-or-later
"""README §5.2 gaps: tides, register_asset, promote_note, prepare_resolve_package, generate_guide
(real export) and list_criteria, over the real MCP path."""

from pathlib import Path
import uuid

from fastmcp.exceptions import ToolError
import pytest
from sqlalchemy import text

from lightwake_domain.storage import LocalStorage

from .conftest import API_KEY


async def call(c, name: str, **args):
    return (await c.call_tool(name, args)).data


async def _project(c, title: str = "Gaps") -> str:
    slug = (await call(c, "create_project", data={"title": title}))["slug"]
    await call(c, "upsert_parts", project=slug, parts=[{"order": 1, "name": "One"}])
    return slug


async def test_tides_never_invents_data(connect):
    async with connect(API_KEY) as c:
        slug = await _project(c)
        await call(
            c, "upsert_locations", project=slug,
            locations=[{"name": "Harbour", "lat": 43.76, "lon": -3.8, "tide_station": "X1"}],
        )  # fmt: skip
        out = await call(
            c, "tides", project=slug, location="harbour", start="2026-11-25", end="2026-11-26"
        )
        assert out["status"] == "unconfigured" and out["check_it"] is True
        assert out["location"] == "Harbour" and out["from"] == "2026-11-25"
        assert "compruébalo" in out["message"] and "Harbour" in out["message"]
        assert not any(k in out for k in ("extremes", "high", "low"))
        en = await call(
            c, "tides", project=slug, location="Harbour", start="2026-11-25",
            end="2026-11-25", locale="en",
        )  # fmt: skip
        assert "check" in en["message"]
        with pytest.raises(ToolError, match="not_found"):
            await call(
                c, "tides", project=slug, location="nowhere", start="2026-11-25", end="2026-11-25"
            )
        with pytest.raises(ToolError, match="validation_error"):
            await call(
                c, "tides", project=slug, location="Harbour", start="2026-11-26", end="2026-11-25"
            )


async def test_list_criteria(connect):
    async with connect(API_KEY) as c:
        es = await call(c, "list_criteria")
        en = await call(c, "list_criteria", locale="en")
    assert es and {"key", "name", "explanation"} <= set(es[0])
    assert [x["key"] for x in es] == [x["key"] for x in en]
    assert es[0]["name"] != en[0]["name"]


async def test_promote_note_is_idempotent(connect):
    async with connect(API_KEY) as c:
        slug = await _project(c)
        placed = await call(
            c, "place_on_canvas", project=slug,
            nodes=[{"kind": "note", "content": {"text": "Fishermen at dawn"}}],
        )  # fmt: skip
        node_id = placed["nodes"][0]["id"]
        shot = await call(c, "promote_note", project=slug, node_id=node_id, part="1")
        assert shot["code"] == "1.1" and shot["what"] == "Fishermen at dawn"
        again = await call(c, "promote_note", project=slug, node_id=node_id, part="1")
        assert again["id"] == shot["id"]
        view = await call(c, "view_project", project=slug)
        assert [s["code"] for s in view["shots"]] == ["1.1"]
        canvas = await call(c, "view_canvas", project=slug)
        assert [n["kind"] for n in canvas["nodes"]] == ["shot"]
        with pytest.raises(ToolError, match="not_found"):
            await call(c, "promote_note", project=slug, node_id=str(uuid.uuid4()), part="1")


async def test_promote_note_strips_markdown_and_defaults_to_the_last_part(connect):
    async with connect(API_KEY) as c:
        slug = await _project(c)
        placed = await call(
            c, "place_on_canvas", project=slug,
            nodes=[{"kind": "note", "content": {"text": "# Alba\n\n- [ ] **dron**"}}],
        )  # fmt: skip
        shot = await call(c, "promote_note", project=slug, node_id=placed["nodes"][0]["id"])
        assert shot["what"] == "Alba\n\ndron"


async def test_promote_note_rejects_missing_part_and_non_notes(connect):
    async with connect(API_KEY) as c:
        slug = await _project(c)
        note = (
            await call(
                c,
                "place_on_canvas",
                project=slug,
                nodes=[{"kind": "note", "content": {"text": "x"}}],
            )
        )["nodes"][0]["id"]
        with pytest.raises(ToolError, match="not_found"):
            await call(c, "promote_note", project=slug, node_id=note, part="9")
        link = (
            await call(
                c,
                "place_on_canvas",
                project=slug,
                nodes=[{"kind": "link", "content": {"url": "u"}}],
            )
        )["nodes"][0]["id"]
        with pytest.raises(ToolError, match="validation_error"):
            await call(c, "promote_note", project=slug, node_id=link, part="1")


async def test_generate_guide_executes_the_real_export(connect, engines):
    async with connect(API_KEY) as c:
        slug = await _project(c)
        dry = await call(c, "generate_guide", project=slug)
        assert dry["dry_run"] is True and dry["bytes"] > 0
        real = await call(c, "generate_guide", project=slug, dry_run=False)
    assert real["dry_run"] is False and real["status"] == "pending"
    async with engines.connect() as conn:
        n = (
            await conn.execute(text("SELECT count(*) FROM jobs WHERE kind = 'generate_guide'"))
        ).scalar_one()
    assert n == 1  # the dry run queued nothing


async def test_prepare_resolve_package_returns_id_and_command_only(connect):
    async with connect(API_KEY) as c:
        slug = await _project(c)
        with pytest.raises(ToolError, match="validation_error"):
            await call(c, "prepare_resolve_package", project=slug)
        await call(
            c, "upsert_shots", project=slug,
            shots=[{"code": "1.1", "what": "Nets", "start_s": 0, "end_s": 4}],
        )  # fmt: skip
        out = await call(c, "prepare_resolve_package", project=slug)
    assert out["shots"] == 1 and out["version"] == 1
    assert out["command"] == f"lightwake-local resolve --package {out['package_id']}"
    assert not any("path" in k for k in out)


async def test_register_asset_by_key_is_idempotent(connect, engines, storage_dir: Path):
    async with connect(API_KEY) as c:
        slug = await _project(c)
        async with engines.connect() as conn:
            ws = (
                await conn.execute(text("SELECT workspace_id FROM projects LIMIT 1"))
            ).scalar_one()
        key, _ = await LocalStorage(storage_dir).put(ws, b"RIFFxxxxWAVE", ".wav")
        args = {"project": slug, "kind": "sfx", "storage_key": key, "mime": "audio/wav"}
        first = await call(c, "register_asset", **args)
        second = await call(c, "register_asset", **args)
        assert first["status"] == "registered"
        assert second["asset"]["id"] == first["asset"]["id"]
        assert first["asset"]["sha256"] == key.rsplit("/", 1)[-1].split(".")[0]
        # another workspace's key, or one that is not in storage, is refused
        other = f"{uuid.uuid4()}/ab/{'ab' * 32}.wav"
        with pytest.raises(ToolError, match="validation_error"):
            await call(c, "register_asset", **{**args, "storage_key": other})
        sneaky = f"{ws}/../{uuid.uuid4()}/ab/{'ab' * 32}.wav"
        with pytest.raises(ToolError, match="validation_error"):
            await call(c, "register_asset", **{**args, "storage_key": sneaky})
        gone = f"{ws}/ab/{'ab' * 32}.wav"
        with pytest.raises(ToolError, match="validation_error"):
            await call(c, "register_asset", **{**args, "storage_key": gone})
        with pytest.raises(ToolError, match="validation_error"):
            await call(c, "register_asset", project=slug, kind="sfx")
        with pytest.raises(ToolError, match="validation_error"):
            await call(c, "register_asset", **{**args, "kind": "guide"})


async def test_register_asset_by_url_queues_once(connect):
    async with connect(API_KEY) as c:
        slug = await _project(c)
        args = {"project": slug, "kind": "stock", "url": "https://cdn.example.test/a.mp4"}
        first = await call(c, "register_asset", **args)
        second = await call(c, "register_asset", **args)
        assert first["status"] == "queued" and second["job_id"] == first["job_id"]
        with pytest.raises(ToolError, match="validation_error"):
            await call(c, "register_asset", project=slug, kind="stock", url="http://x.test/a.mp4")
