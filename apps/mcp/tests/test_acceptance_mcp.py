# SPDX-License-Identifier: AGPL-3.0-or-later
"""Phase 1 acceptance, criteria 2 and 3: Claude builds an invented public project from zero using
ONLY MCP tools (over the real streamable-HTTP path, API key auth, RLS and storage included), the
worker job renders its guide, and the guide has every section, loads nothing from the network and
is laid out for a 390 px phone.

Nothing here touches the network or a paid provider: the generation is only *registered*, the
way Claude does after using its own connectors.
"""

import base64
from collections.abc import AsyncIterator
import json
from pathlib import Path
import re
import struct
import zlib

from fastmcp.exceptions import ToolError
import httpx
import pytest
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from lightwake_domain.storage import LocalStorage
from lightwake_worker.handlers import HANDLERS
from lightwake_worker.runner import process_one

from .conftest import API_KEY, APP_URL, OWNER_URL

pytestmark = pytest.mark.acceptance

# Everything below is invented: the village, the people, the texts and the coordinates (which
# point at open sea and are NOT a real place to scout).
PARTS = [
    {"order": 1, "name": "Before the day", "subtitle": "The harbour still sleeps", "start_s": 0},
    {"order": 2, "name": "The catch", "subtitle": "Hands, nets and ice", "start_s": 60},
]
LOCATIONS = [
    {
        "name": "Old pier",
        "map_query": "Old pier, Villaverde de Mar",
        "lat": 43.5001,
        "lon": -3.7002,
        "timezone": "Europe/Madrid",
        "public": True,
        "access": "Free, from the north breakwater",
        "notes": "Invented place for the acceptance test.",
    },
    {"name": "Fish market", "lat": 43.5012, "lon": -3.6987, "timezone": "Europe/Madrid"},
    {"name": "Lighthouse path", "lat": 43.5100, "lon": -3.7100, "timezone": "Europe/Madrid"},
]
PERMITS = [
    {
        "entity": "Harbour authority (invented)",
        "scope": "Filming on the fish market floor",
        "kind": "place",
        "status": "requested",
        "contact": "harbour@example.test",
        "notes": "Asked on the 3rd, no answer yet.",
    },
    {"entity": "Aviation authority (invented)", "scope": "Drone over the pier", "kind": "drone"},
]
VOICE = [
    {"code": "V1", "text": "The sea has not decided what kind of day it will be.", "author": "Ana"},
    {"code": "V2", "text": "My father said the ice talks before the fish do."},
]
SHOTS = [
    # code, start, end, spoken voice block, location, permit, reality, extra
    ("1.1", 0, 12, "V1", "Old pier", None, ("safe", "Public pier, free at any hour.")),
    ("1.2", 12, 30, None, "Old pier", None, ("safe", "Same pier, behind the boats.")),
    ("1.3", 30, 60, None, "Lighthouse path", None, ("to_check", "Is the path open in winter?")),
    ("2.1", 60, 80, "V2", "Fish market", "Harbour authority (invented)", ("permit", "Ask first.")),
    ("2.2", 80, 100, None, "Fish market", "Harbour authority (invented)", ("to_check", "Hours?")),
    ("2.3", 100, 120, None, "Old pier", "Aviation authority (invented)", ("changed", "Moved.")),
]


def png(r: int, g: int, b: int, w: int = 64, h: int = 36) -> bytes:
    """A small valid synthetic PNG of one flat colour."""

    def chunk(kind: bytes, data: bytes) -> bytes:
        body = kind + data
        return struct.pack(">I", len(data)) + body + struct.pack(">I", zlib.crc32(body))

    raw = b"".join(b"\x00" + bytes([r, g, b]) * w for _ in range(h))
    return (
        b"\x89PNG\r\n\x1a\n"
        + chunk(b"IHDR", struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0))
        + chunk(b"IDAT", zlib.compress(raw))
        + chunk(b"IEND", b"")
    )


def shot_input(spec: tuple) -> dict:
    code, start, end, voice, place, permit, (status, note) = spec
    n = int(code.split(".")[1])
    return {
        "code": code,
        "start_s": start,
        "end_s": end,
        "group": "A" if n == 1 else "B",
        "what": f"Invented action of shot {code}",
        "text": f"Literal text of shot {code}" if voice else None,
        "spoken": bool(voice),
        "voice_block": voice,
        "site": f"{place}, the exact spot of {code}",
        "camera": "Cinema camera, 70-200 at 200 mm, tripod",
        "height": "eye level",
        "light": "blue hour, before the sun",
        "sound": f"water against stone ({code})",
        "when": "calm dawn, low tide",
        "window": {"from": "06:30", "to": "07:30"},
        "reality": {"status": status, "note": note, "checked_on": "2026-11-20"},
        "why": f"Why shot {code} lasts what it lasts",
        "frame_prompt": f"storyboard frame of shot {code}, soft light",
        "shoot_status": "pending",
        "essential": n == 1,
        "shot_size": "wide",
        "movement": "static",
        "rig": "tripod",
        # orientation, takes_target, delivery_target and delivery are photo-only (ADR-007): a
        # video project ignores them, so they are covered by the photo tests, not this round trip
        "locations": [place],
        "permits": [permit] if permit else [],
    }


def assert_round_trip(view: dict, shots: list[dict]) -> None:
    """Everything sent over MCP comes back from view_project: nothing is silently dropped."""
    project = view["project"]
    assert project["angle"] == "A harbour waking up, told through hands and sounds"
    assert project["contrasts"] == ["calm vs. effort"]
    assert project["frame_style"] == "soft 35mm film look"
    assert (project["shoot_from"], project["shoot_to"]) == ("2026-11-25", "2026-11-26")
    assert project["privacy"] == "public" and project["language"] == "en"
    assert [(p["order"], p["name"], p["subtitle"]) for p in view["parts"]] == [
        (p["order"], p["name"], p["subtitle"]) for p in PARTS
    ]
    by_name = {x["name"]: x for x in view["locations"]}
    for sent in LOCATIONS:
        got = by_name[sent["name"]]
        for key, value in sent.items():
            expected = float(value) if key in {"lat", "lon"} else value
            assert got[key] == expected, (sent["name"], key, got[key])
    by_entity = {x["entity"]: x for x in view["permits"]}
    for sent in PERMITS:
        for key, value in sent.items():
            assert by_entity[sent["entity"]][key] == value, (sent["entity"], key)
    by_block = {b["code"]: b for b in view["voice_blocks"]}
    for sent in VOICE:
        for key, value in sent.items():
            assert by_block[sent["code"]][key] == value, (sent["code"], key)
    by_shot = {x["code"]: x for x in view["shots"]}
    for sent in shots:
        got = by_shot[sent["code"]]
        for key, value in sent.items():
            if key in {"start_s", "end_s"}:
                assert float(got[key]) == float(value), (sent["code"], key)
            elif key == "reality":
                assert got["reality"] == value, sent["code"]
            else:
                assert got[key] == value, (sent["code"], key, got.get(key))
    assert {d["kind"] for d in view["documents"]} >= {"vision", "note"}


async def call(c, name: str, **args):
    return (await c.call_tool(name, args)).data


@pytest.fixture
async def worker_factories(engines) -> AsyncIterator[tuple[async_sessionmaker, async_sessionmaker]]:
    """The worker claims with the owner role and runs jobs with the app role, as in production."""
    owner = create_async_engine(OWNER_URL)
    app = create_async_engine(APP_URL)
    yield (
        async_sessionmaker(owner, expire_on_commit=False),
        async_sessionmaker(app, expire_on_commit=False),
    )
    await owner.dispose()
    await app.dispose()


async def test_claude_builds_a_project_from_zero_with_only_mcp_and_gets_its_guide(
    connect, storage_dir: Path, worker_factories
):
    owner_factory, app_factory = worker_factories
    async with connect(API_KEY) as c:
        tools = {t.name for t in await c.list_tools()}
        # no tool in the whole surface needs anything but MCP: spot-check the ones we use
        assert {"add_frame", "upsert_people", "enqueue_export", "list_exports"} <= tools

        # 1. project: public and invented, with an angle (the vision lives in a document)
        project = await call(
            c,
            "create_project",
            data={
                "title": "Low Tide · acceptance short",
                "subtitle": "Invented project for the MCP acceptance test",
                "kind": "video",
                "privacy": "public",
                "target_duration_s": 120,
                "content_end_s": 120,
                "language": "en",
                "angle": "A harbour waking up, told through hands and sounds",
                "contrasts": ["calm vs. effort"],
                "frame_style": "soft 35mm film look",
                "shoot_from": "2026-11-25",
                "shoot_to": "2026-11-26",
            },
        )
        slug = project["slug"]
        assert project["privacy"] == "public"
        await call(
            c,
            "upsert_documents",
            project=slug,
            documents=[
                {"kind": "vision", "title": "Vision", "body_md": "The harbour wakes up."},
                {"kind": "note", "title": "Notes", "body_md": "Invented."},
            ],
        )

        # 2. structure and places
        await call(c, "upsert_parts", project=slug, parts=PARTS)
        await call(c, "upsert_locations", project=slug, locations=LOCATIONS)
        await call(c, "upsert_permits", project=slug, permits=PERMITS)
        await call(c, "upsert_voice_blocks", project=slug, blocks=VOICE)
        shots = [shot_input(s) for s in SHOTS]
        out = await call(c, "upsert_shots", project=slug, shots=shots)
        assert [s["code"] for s in out] == [s[0] for s in SHOTS]

        # reality with a note, set again through its own tool (to_check keeps its question)
        shot = await call(
            c,
            "set_reality",
            project=slug,
            code="1.3",
            reality={
                "status": "to_check",
                "note": "Is the path open in winter?",
                "checked_on": "2026-11-20",
            },
        )
        assert shot["reality_status"] == "to_check"

        # 3. people, sound, moments, checklists
        people = await call(
            c,
            "upsert_people",
            project=slug,
            people=[
                {"name": "Rafa", "role": "character", "contact": "rafa@example.test"},
                {"name": "Marta", "role": "guide", "planned": True, "notes": "Knows the pier"},
            ],
        )
        assert len(people) == 2
        await call(
            c,
            "add_cues",
            project=slug,
            cues=[
                {"kind": "ambience", "name": "harbour at dawn", "start_s": 0, "end_s": 30},
                {
                    "kind": "effect",
                    "name": "boat engine",
                    "start_s": 5,
                    "end_s": 12,
                    "anchor_shot": "1.1",
                    "record_real": True,
                },
            ],
        )
        await call(
            c,
            "upsert_markers",
            project=slug,
            markers=[
                {
                    "time_s": 30,
                    "name": "The first light",
                    "highlighted": True,
                    "long_text": "The light reaches the nets and the film changes mood.",
                }
            ],
        )
        await call(
            c,
            "upsert_mix_spans",
            project=slug,
            spans=[
                {"kind": "no_music", "start_s": 0, "end_s": 12, "name": "pier at dawn"},
                {"kind": "real_sound_only", "start_s": 30, "end_s": 60, "name": "the nets"},
            ],
        )
        music = [
            {
                "name": "Low tide theme (invented)",
                "source": "https://example.test/low-tide-theme.mp3",
                "license": "CC0 (invented)",
                "lufs": -15,
                "segments": [
                    {"source_start_s": 0, "source_end_s": 48, "start_s": 12, "fade_in_s": 3}
                ],
            }
        ]
        for _ in range(2):  # repeating the whole batch changes nothing
            await call(c, "upsert_music", project=slug, pieces=music)
            await call(c, "set_mix", project=slug, settings={"voice_lufs": -18, "duck_db": -12})
        audio = await call(c, "view_audio", project=slug)
        assert len(audio["pieces"]) == 1 and len(audio["music"]["segments"]) == 1
        assert audio["mix"]["duck_db"] == -12.0
        await call(
            c, "add_checklist_items", project=slug, kind="before_leaving", texts=["Batteries"]
        )
        await call(c, "add_checklist_items", project=slug, kind="sounds", texts=["Room tone"])

        # 4. registered frames: upload a synthetic PNG per shot; one also comes from a
        # generation Claude made with its own connectors (registered, never spent here)
        gen = await call(
            c,
            "register_external_generation",
            kind="image",
            provider="gemini",
            cost="0.04",
            external_ids={"note": "made elsewhere"},
            project=slug,
            target={"shot": "1.1"},
        )
        images = {}
        for i, spec in enumerate(SHOTS):
            code = spec[0]
            images[code] = png(30 + i * 30, 90, 160 - i * 20)
            frame = await call(
                c,
                "add_frame",
                project=slug,
                code=code,
                image_base64=base64.b64encode(images[code]).decode(),
                mime="image/png",
                **({"generation_id": gen["id"]} if code == "1.1" else {}),
            )
            assert frame["version"] == 1 and frame["active"] is True
        with pytest.raises(ToolError, match="not_found"):
            await call(
                c,
                "add_frame",
                project=slug,
                code="1.1",
                image_base64=base64.b64encode(images["1.1"]).decode(),
                generation_id="00000000-0000-4000-8000-000000000000",
            )
        # repeating the call adds nothing
        again = await call(
            c,
            "add_frame",
            project=slug,
            code="1.2",
            image_base64=base64.b64encode(images["1.2"]).decode(),
        )
        assert again["version"] == 1
        # and the batch writes are idempotent too
        await call(c, "upsert_people", project=slug, people=[{"name": "rafa"}])
        await call(
            c,
            "add_cues",
            project=slug,
            cues=[{"kind": "ambience", "name": "harbour at dawn", "start_s": 0, "end_s": 30}],
        )
        await call(c, "add_checklist_items", project=slug, kind="sounds", texts=["Room tone"])
        assert len(await call(c, "list_people", project=slug)) == 2

        # 5. snapshot, then read the whole thing back as Claude would
        snap = await call(c, "snapshot", project=slug, label="before the guide")
        assert snap["label"] == "before the guide"
        view = await call(c, "view_project", project=slug)
        assert_round_trip(view, shots)
        assert len(view["parts"]) == 2 and len(view["shots"]) == 6
        assert all(s["frame"] for s in view["shots"])
        assert len(view["voice_blocks"]) == 2 and len(view["sound_cues"]) == 2
        assert len(view["checklists"]) == 2
        assert {x["name"] for x in view["locations"]} == {x["name"] for x in LOCATIONS}
        assert all(x["lat"] is not None for x in view["locations"])
        assert len(view["permits"]) == 2
        pending = await call(c, "pending", project=slug)
        assert sorted(pending["to_check"]) == ["1.3", "2.2"]
        assert pending["without_coordinates"] == [] and pending["without_frame"] == []
        sun = await call(c, "sun", project=slug, location="Old pier", on="2026-11-25")
        assert sun["sunrise"] and sun["sunset"]

        # 6. the guide: queue it through MCP, the worker runs the job in-process
        queued = await call(
            c, "enqueue_export", project=slug, kind="guide", dates=["2026-11-25", "2026-11-26"]
        )
        assert queued["status"] == "pending"
        listed = await call(c, "list_exports", project=slug)
        assert listed[0]["status"] == "pending" and listed[0]["download"] is None

        storage = LocalStorage(storage_dir)
        async with httpx.AsyncClient(
            transport=httpx.MockTransport(lambda r: httpx.Response(500))
        ) as http:
            ran = 0
            while await process_one(owner_factory, app_factory, storage, http, HANDLERS):
                ran += 1
                assert ran < 20  # the guide plus the renditions of the uploaded frames (ADR-028)
        assert ran >= 1

        done = (await call(c, "list_exports", project=slug))[0]
        assert done["status"] == "done", done
        assert done["download"] == f"/v1/assets/{done['asset_id']}"

    # the stored HTML is the artifact: find it by asset id
    html = await _stored_asset(owner_factory, storage, done["asset_id"])
    check_guide(html, view)


async def _stored_asset(owner_factory, storage, asset_id: str) -> str:
    import uuid

    from lightwake_domain.persistence.models import Asset

    async with owner_factory() as s:
        asset = await s.get(Asset, uuid.UUID(asset_id))
        assert asset is not None and asset.mime == "text/html" and asset.kind == "guide"
        return (await storage.get(asset.key)).decode("utf-8")


RESOURCE = re.compile(
    r"""(?:<(?:script|img|iframe|embed|source|video|audio|object)\b[^>]*?\bsrc\s*=\s*["']?|"""
    r"""<link\b[^>]*?\bhref\s*=\s*["']?|url\(\s*["']?|@import\s+["']?)(?P<u>(?:https?:)?//[^\s"')>]+)""",
    re.IGNORECASE,
)


def check_guide(html: str, view: dict) -> None:
    # --- criterion 2a: every section of §9.1 ---------------------------------------------------
    data = embedded_data(html)
    shots = data["shots"]
    assert [s["code"] for s in shots] == [s[0] for s in SHOTS]  # all shots, in order
    assert [p["name"] for p in data["parts"]] == [p["name"] for p in PARTS]  # parts
    assert data["duration"] == 120  # duration
    assert len(data["voice"]) == 2 and data["voice"][0][2].startswith(
        "The sea"
    )  # voice + subtitles
    assert (
        "water against stone (1.1)" in data["sounds"] and "Room tone" in data["sounds"]
    )  # sounds to record
    assert any("Harbour authority" in p for p in data["permits"])  # aggregated permits
    assert data["before"] == ["Batteries"]  # before-leaving list
    assert (
        data["moments"] and data["moments"][0]["name"] == "The first light"
    )  # highlighted moments
    assert data["real"] == [[30, 60]]  # real-sound stretches; no_music ones are not drawn
    assert data["voice_share"]["total"] == "2:00"
    for s in shots:  # every field of the card, per shot
        for key in ("what", "site", "camera", "height", "light", "sound", "when", "why", "map"):
            assert s[key], (s["code"], key)
        assert s["coords"] and s["reality"]["status"] and s["sun"], s["code"]  # sun for both dates
    by_code = {s["code"]: s for s in shots}
    assert by_code["1.3"]["reality"]["status"] == "to_check"
    assert "winter" in by_code["1.3"]["reality"]["note"]  # the to_check question travels
    assert by_code["2.1"]["permit"] == "Harbour authority (invented)"
    # the section headings the template renders (English catalogue)
    for heading in (
        data["t"]["guide.before_leaving"],
        data["t"]["guide.sounds"],
        data["t"]["guide.permits"],
        data["t"]["guide.only_missing"],
        data["t"]["guide.breathes"],
        data["t"]["guide.title_suffix"],
    ):
        assert heading in html, heading

    # --- frames travel inline --------------------------------------------------------------------
    assert all(s["img"] and s["img"].startswith("data:image/png;base64,") for s in shots)
    assert len({s["img"] for s in shots}) == 6  # six different images, none shared by mistake

    # --- criterion 2b: nothing is loaded from the network ----------------------------------------
    assert RESOURCE.findall(html) == []
    assert "<link" not in html and "@import" not in html
    assert not re.search(r"<script[^>]+\bsrc=", html, re.I)
    assert not re.search(r"\b(fetch|XMLHttpRequest|WebSocket|EventSource|sendBeacon)\b", html)
    assert not re.search(r"<(iframe|embed|object)\b", html, re.I)
    # text links to a map are fine (the user taps them); nothing else is absolute
    for url in re.findall(r"https?://[^\s\"'`<>)]+", html):
        assert url.startswith("https://www.google.com/maps/"), url

    # --- criterion 2c: laid out for a 390 px phone -----------------------------------------------
    assert '<meta name="viewport" content="width=device-width, initial-scale=1">' in html
    css = re.search(r"<style>(.*?)</style>", html, re.S).group(1)
    assert "max-width:760px" in css  # a column that shrinks, never a fixed desktop width
    fixed = [int(w) for w in re.findall(r"(?<![-\w])(?:min-)?width:(\d{3,4})px", css)]
    assert all(w <= 390 for w in fixed), fixed  # no fixed width wider than the phone
    assert "overflow-x:auto" in css  # the chip row scrolls instead of widening the page


def embedded_data(html: str) -> dict:
    """The JSON the template embeds for its script (`JSON.parse(<string literal>)`)."""
    m = re.search(r"const D = JSON\.parse\((\".*\")\);", html)
    assert m, "guide payload not found"
    return json.loads(json.loads(m.group(1)))
