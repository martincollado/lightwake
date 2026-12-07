# SPDX-License-Identifier: AGPL-3.0-or-later
"""Music, mix, search, day plan, frame activation and the admin tools, over the real MCP path."""

import base64
import struct
import uuid
import zlib

from fastmcp.exceptions import ToolError
import pytest

from lightwake_domain.enums import Role
from lightwake_mcp.tools.ai_budget import AUDIO_TAGS_REMOVED

from .conftest import API_KEY
from .test_user_tokens import _token_for


async def call(c, name: str, **args):
    return (await c.call_tool(name, args)).data


def _png(shade: int) -> str:
    def chunk(tag: bytes, data: bytes) -> bytes:
        crc = zlib.crc32(tag + data)
        return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

    raw = b"\x00" + bytes([shade, shade, shade])
    png = (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", 1, 1, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )
    return base64.b64encode(png).decode()


async def _seed(c, kind: str = "video") -> str:
    p = await call(c, "create_project", data={"title": "Harbour", "kind": kind})
    slug = p["slug"]
    await call(c, "upsert_parts", project=slug, parts=[{"order": 1, "name": "One"}])
    await call(
        c,
        "upsert_shots",
        project=slug,
        shots=[
            {
                "code": "1.1",
                "what": "Nets on the old pier",
                "sound": "gulls",
                "start_s": 0,
                "end_s": 8,
            },
            {"code": "1.2", "what": "Hands", "light": "100% overcast", "start_s": 8, "end_s": 20},
        ],
    )
    await call(c, "upsert_locations", project=slug, locations=[{"name": "Old pier"}])
    await call(
        c, "upsert_voice_blocks", project=slug, blocks=[{"code": "V1", "text": "The pier wakes"}]
    )
    return slug


MUSIC = [
    {
        "name": "Theme",
        "source": "https://example.test/theme.mp3",
        "license": "CC-BY 4.0",
        "lufs": -14,
        "segments": [
            {
                "source_start_s": 4,
                "source_end_s": 40,
                "start_s": 10,
                "gain_db": -6,
                "fade_in_s": 2,
                "fade_out_s": 3,
            }
        ],
    }
]


async def test_music_and_mix_are_idempotent_and_read_back(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        first = await call(c, "upsert_music", project=slug, pieces=MUSIC)
        again = await call(c, "upsert_music", project=slug, pieces=MUSIC)
        assert first[0]["id"] == again[0]["id"]
        assert first[0]["segments"][0]["id"] == again[0]["segments"][0]["id"]
        assert (first[0]["source"], first[0]["license"], first[0]["lufs"]) == (
            "https://example.test/theme.mp3",
            "CC-BY 4.0",
            "-14.00",
        )
        mix = {"voice_lufs": -18, "duck_db": -14, "ramp_before_s": 1.5, "ramp_after_s": 2}
        await call(c, "set_mix", project=slug, settings=mix)
        await call(c, "set_mix", project=slug, settings=mix)
        view = await call(c, "view_audio", project=slug)
        assert [p["name"] for p in view["pieces"]] == ["Theme"]
        assert len(view["music"]["segments"]) == 1
        assert view["mix"]["duck_db"] == -14.0 and view["mix"]["voice_lufs"] == -18.0
        assert view["mix"]["ramp_before_s"] == 1.5 and view["mix"]["mix_lufs"] == -16.0


async def test_music_validation_and_photo_projects(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        with pytest.raises(ToolError, match="validation_error"):
            await call(c, "upsert_music", project=slug, pieces=[{"name": "X", "license": "CC0"}])
        with pytest.raises(ToolError, match="less than or equal to 0"):
            await call(c, "set_mix", project=slug, settings={"duck_db": 3})
        photo = await _seed(c, "photo")
        with pytest.raises(ToolError, match="video"):
            await call(c, "upsert_music", project=photo, pieces=MUSIC)


async def test_search_finds_typed_hits(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        out = await call(c, "search", project=slug, text="pier")
        types = {h["type"] for h in out["hits"]}
        assert {"shot", "location", "voice_block"} <= types
        codes = {h["code"] for h in out["hits"] if h["type"] in ("shot", "voice_block")}
        assert codes == {"1.1", "V1"}
        pct = await call(c, "search", project=slug, text="100%")
        assert [h["code"] for h in pct["hits"]] == ["1.2"]
        with pytest.raises(ToolError, match="validation_error"):
            await call(c, "search", project=slug, text="x")


async def test_day_plan_is_honest_without_weather(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        plan = await call(c, "day_plan", project=slug, on="2026-12-01")
        assert plan["date"] == "2026-12-01"
        assert plan["shots"] == [] or all("code" in s for s in plan["shots"])


async def test_activate_frame_switches_versions(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        for shade in (10, 200):
            await call(c, "add_frame", project=slug, code="1.1", image_base64=_png(shade))
        act = await call(c, "activate_frame", project=slug, code="1.1", version=2)
        assert act["version"] == 2 and act["active"] is True
        again = await call(c, "activate_frame", project=slug, code="1.1", version=2)
        assert again["id"] == act["id"] and again["active"] is True
        back = await call(c, "activate_frame", project=slug, code="1.1", version=1)
        assert back["version"] == 1 and back["active"] is True
        with pytest.raises(ToolError, match="not_found"):
            await call(c, "activate_frame", project=slug, code="1.1", version=9)


async def test_activate_take_rejects_unknown_take(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        with pytest.raises(ToolError, match="not_found"):
            await call(c, "activate_take", project=slug, block="V1", take_id=str(uuid.uuid4()))


async def test_admin_tools(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        snap = await call(c, "snapshot", project=slug, label="before")
        await call(c, "upsert_locations", project=slug, locations=[{"name": "Extra"}])
        restored = await call(c, "restore_snapshot", project=slug, snapshot_id=snap["id"])
        assert restored["restored"] == snap["id"] and restored["undo_snapshot"] != snap["id"]
        view = await call(c, "view_project", project=slug)
        assert [x["name"] for x in view["locations"]] == ["Old pier"]
        with pytest.raises(ToolError, match="validation_error"):
            await call(c, "delete_project", project=slug, confirm_title="Wrong")
        await call(c, "delete_project", project=slug, confirm_title="Harbour")
        assert await call(c, "list_projects") == []


async def test_viewer_token_reads_only(connect, engines):
    new = {"upsert_music", "set_mix", "activate_frame", "activate_take"}
    admin = {"restore_snapshot", "delete_project"}
    viewer, _ = await _token_for(engines, Role.VIEWER)
    async with connect(viewer) as c:
        names = {t.name for t in await c.list_tools()}
        assert {"search", "day_plan", "view_audio"} <= names
        assert not (new | admin) & names
        with pytest.raises(ToolError, match="forbidden"):
            await call(c, "upsert_music", project="x", pieces=MUSIC)
        with pytest.raises(ToolError, match="forbidden"):
            await call(c, "set_mix", project="x", settings={})


async def test_editor_token_writes_but_is_not_admin(connect, engines):
    new = {"upsert_music", "set_mix", "activate_frame", "activate_take"}
    admin = {"restore_snapshot", "delete_project"}
    editor, _ = await _token_for(engines, Role.EDITOR)
    async with connect(editor) as c:
        names = {t.name for t in await c.list_tools()}
        assert new <= names and not admin & names
        with pytest.raises(ToolError, match="forbidden"):
            await call(c, "delete_project", project="x", confirm_title="x")


async def test_music_and_sfx_can_be_budgeted_only(connect, engines):
    """README phase 5: the same budget tool, new kinds. Estimate only; no approve or run tool."""
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        await call(
            c, "add_cues", project=slug,
            cues=[{"kind": "effect", "name": "door", "start_s": 1, "end_s": 3, "anchor_shot": "1.1"}],
        )  # fmt: skip
        cue = next(
            x for x in (await call(c, "view_audio", project=slug))["cues"] if x["name"] == "door"
        )
        sfx = await call(
            c, "budget_generation", project=slug, kind="sfx", provider="elevenlabs",
            target={"cue_id": cue["id"]}, params={"text": "wooden door", "duration_seconds": 10},
        )  # fmt: skip
        assert sfx["generation"]["status"] == "budgeted"
        assert sfx["generation"]["estimated_cost"] == pytest.approx(0.08)
        assert "Budgeted only" in sfx["note"]
        music = await call(
            c, "budget_generation", project=slug, kind="music", provider="elevenlabs",
            params={"prompt": "slow strings", "music_length_ms": 60000},
        )  # fmt: skip
        assert music["generation"]["estimated_cost"] == pytest.approx(0.18)
        tagged = {"text": "[warmly] Hola", "voice_id": "v1"}
        v2 = await call(
            c, "budget_generation", project=slug, kind="voice", provider="elevenlabs", params=tagged,
        )  # fmt: skip
        assert v2["warning"] == AUDIO_TAGS_REMOVED
        v4 = await call(
            c, "budget_generation", project=slug, kind="voice", provider="elevenlabs",
            params={**tagged, "model_id": "eleven_v4"},
        )  # fmt: skip
        assert "warning" not in v4
        for bad in (  # Lyria needs Vertex; an effect needs its cue and a duration
            {"kind": "music", "provider": "gemini", "params": {"prompt": "x"}},
            {
                "kind": "sfx",
                "provider": "elevenlabs",
                "params": {"text": "x", "duration_seconds": 1},
            },
            {
                "kind": "sfx",
                "provider": "elevenlabs",
                "target": {"cue_id": cue["id"]},
                "params": {"text": "x"},
            },
        ):
            with pytest.raises(ToolError):
                await call(c, "budget_generation", project=slug, **bad)
        names = {t.name for t in await c.list_tools()}
        assert not {n for n in names if "approve" in n or n.startswith("run_")}
