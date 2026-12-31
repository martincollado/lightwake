# SPDX-License-Identifier: AGPL-3.0-or-later
from datetime import UTC, datetime, timedelta

from fastmcp.exceptions import ToolError
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.persistence.models import AuthSession, AuthUser

from .conftest import API_KEY

EXPECTED_TOOLS = {
    "list_projects", "view_project", "view_shot", "pending", "sun", "create_project",
    "update_project", "set_project_cover", "upsert_documents", "upsert_parts", "upsert_shots", "move_shots",
    "upsert_locations", "upsert_permits", "set_reality", "upsert_voice_blocks", "add_cues",
    "add_checklist_items", "place_on_canvas", "layout_canvas", "view_canvas", "propose",
    "accept_proposal", "discard_proposal", "list_proposals", "snapshot", "list_snapshots",
    "import_v0", "generate_guide", "evaluate_criteria", "register_external_generation",
    "enqueue_export", "list_exports", "upsert_people", "list_people", "add_frame",
    "upsert_markers", "upsert_mix_spans", "tides", "list_criteria", "register_asset",
    "promote_note", "prepare_resolve_package", "set_checklist_done",
}  # fmt: skip


async def test_api_key_lists_tools(connect):
    async with connect(API_KEY) as c:
        names = {t.name for t in await c.list_tools()}
    assert names >= EXPECTED_TOOLS


async def test_bad_token_is_rejected(connect):
    with pytest.raises(Exception):  # noqa: B017  (transport-level 401)
        async with connect("nope") as c:
            await c.list_tools()


async def test_missing_token_is_rejected(connect):
    with pytest.raises(Exception):  # noqa: B017
        async with connect("") as c:
            await c.list_tools()


async def test_session_token_resolves_member(connect, engines):
    async with AsyncSession(engines) as s, s.begin():
        s.add(AuthUser(id="u1", email="a@b.c", name="A", emailVerified=True))
        await s.flush()
        s.add(
            AuthSession(
                id="s1", token="sess-token", userId="u1",
                expiresAt=datetime.now(UTC) + timedelta(days=1),
            )
        )  # fmt: skip
    async with connect("sess-token") as c:
        r = await c.call_tool("list_projects", {})
    assert r.data == []


async def test_expired_session_is_rejected(connect, engines):
    async with AsyncSession(engines) as s, s.begin():
        s.add(AuthUser(id="u2", email="x@y.z", name="X", emailVerified=True))
        await s.flush()
        s.add(
            AuthSession(
                id="s2", token="old", userId="u2",
                expiresAt=datetime.now(UTC) - timedelta(days=1),
            )
        )  # fmt: skip
    with pytest.raises(Exception):  # noqa: B017
        async with connect("old") as c:
            await c.list_tools()


async def test_scenario_create_shots_propose_accept(connect):
    async with connect(API_KEY) as c:
        r = await c.call_tool("create_project", {"data": {"title": "Coast Test"}})
        slug = r.data["slug"]
        await c.call_tool(
            "upsert_parts", {"project": slug, "parts": [{"order": 1, "name": "Dawn"}]}
        )
        await c.call_tool(
            "upsert_shots",
            {"project": slug, "shots": [{"code": "1.1", "what": "Wide of the cliff"}]},
        )
        view = (await c.call_tool("view_project", {"project": slug})).data
        assert [s["code"] for s in view["shots"]] == ["1.1"]

        pend = (await c.call_tool("pending", {"project": slug})).data
        assert pend["to_check"] == ["1.1"]
        assert pend["no_site"] == ["1.1"] and pend["without_coordinates"] == []
        await c.call_tool("upsert_locations", {"project": slug, "locations": [{"name": "Cliff"}]})
        await c.call_tool(
            "upsert_shots", {"project": slug, "shots": [{"code": "1.1", "locations": ["Cliff"]}]}
        )
        pend = (await c.call_tool("pending", {"project": slug})).data
        assert pend["no_site"] == [] and pend["without_coordinates"] == ["1.1"]

        prop = (
            await c.call_tool(
                "propose",
                {
                    "project": slug,
                    "proposal": {
                        "request": "add a closer shot",
                        "changes": [
                            {"op": "upsert_shot", "data": {"code": "1.2", "what": "Close on waves"}}
                        ],
                    },
                },
            )
        ).data
        assert prop["origin"] == "mcp"
        # nothing is written until accepted
        view = (await c.call_tool("view_project", {"project": slug})).data
        assert len(view["shots"]) == 1
        pending = (await c.call_tool("list_proposals", {"project": slug})).data
        assert len(pending) == 1

        await c.call_tool("accept_proposal", {"project": slug, "proposal_id": prop["id"]})
        view = (await c.call_tool("view_project", {"project": slug})).data
        assert [s["code"] for s in view["shots"]] == ["1.1", "1.2"]
        snaps = (await c.call_tool("list_snapshots", {"project": slug})).data
        assert len(snaps) == 1


async def test_domain_error_is_clear(connect):
    async with connect(API_KEY) as c:
        with pytest.raises(ToolError, match="not_found"):
            await c.call_tool("view_project", {"project": "missing"})


async def test_sun_and_guide(connect):
    async with connect(API_KEY) as c:
        slug = (await c.call_tool("create_project", {"data": {"title": "Sun"}})).data["slug"]
        await c.call_tool(
            "upsert_locations",
            {
                "project": slug,
                "locations": [{"name": "Beach", "lat": 43.76, "lon": -3.8}],
            },
        )
        day = (
            await c.call_tool("sun", {"project": slug, "location": "beach", "on": "2026-06-21"})
        ).data
        assert day["sunrise"] and day["sunset"]
        g = (await c.call_tool("generate_guide", {"project": slug})).data
        assert g["bytes"] > 0


async def test_evaluate_criteria(connect):
    async with connect(API_KEY) as c:
        slug = (await c.call_tool("create_project", {"data": {"title": "Crit"}})).data["slug"]
        await c.call_tool(
            "upsert_shots", {"project": slug, "shots": [{"code": "1.1", "what": "A"}]}
        )
        out = (await c.call_tool("evaluate_criteria", {"project": slug, "locale": "en"})).data
    assert out["locale"] == "en"
    assert out["criteria"] and isinstance(out["findings"], list)


async def test_register_external_generation_counts_and_is_listed(connect, engines):
    async with connect(API_KEY) as c:
        slug = (await c.call_tool("create_project", {"data": {"title": "Ext"}})).data["slug"]
        gen = (
            await c.call_tool(
                "register_external_generation",
                {
                    "kind": "image",
                    "provider": "gemini",
                    "cost": "0.04",
                    "external_ids": {"url": "https://example.org/x.png"},
                    "project": slug,
                    "target": {"shot": "1.1"},
                },
            )
        ).data
        assert gen["status"] == "completed"
        assert gen["provider"] == "gemini"
        with pytest.raises(ToolError, match="not_found"):
            await c.call_tool(
                "register_external_generation",
                {"kind": "image", "provider": "x", "external_ids": {}, "project": "missing"},
            )


async def test_enqueue_export_creates_job_and_export(connect, engines):
    async with connect(API_KEY) as c:
        slug = (await c.call_tool("create_project", {"data": {"title": "Q"}})).data["slug"]
        out = (
            await c.call_tool(
                "enqueue_export", {"project": slug, "kind": "guide", "dates": ["2026-11-25"]}
            )
        ).data
        assert out["status"] == "pending" and out["kind"] == "guide_html"
        with pytest.raises(ToolError, match="validation_error"):
            await c.call_tool("enqueue_export", {"project": slug, "kind": "pdf"})
    async with engines.connect() as conn:
        row = (
            await conn.execute(
                text("SELECT kind, payload FROM jobs WHERE id = :i"), {"i": out["job_id"]}
            )
        ).one()
    assert row.kind == "generate_guide"
    assert row.payload["export_id"] == out["export_id"]
    assert row.payload["dates"] == ["2026-11-25"]


async def test_add_frame_rejects_bad_input_and_repeats_are_noops(connect):
    import base64

    png = b"\x89PNG\r\n\x1a\n" + b"0" * 32
    async with connect(API_KEY) as c:
        slug = (await c.call_tool("create_project", {"data": {"title": "Fr"}})).data["slug"]
        await c.call_tool("upsert_shots", {"project": slug, "shots": [{"code": "1.1"}]})
        args = {"project": slug, "code": "1.1", "image_base64": base64.b64encode(png).decode()}
        first = (await c.call_tool("add_frame", args)).data
        again = (await c.call_tool("add_frame", args)).data
        assert first["version"] == again["version"] == 1 and first["active"]
        with pytest.raises(ToolError, match="validation_error"):
            await c.call_tool("add_frame", {**args, "image_base64": "not base64!!"})
        with pytest.raises(ToolError, match="validation_error"):
            await c.call_tool("add_frame", {**args, "mime": "audio/wav"})
        with pytest.raises(ToolError, match="not_found"):
            await c.call_tool("add_frame", {**args, "code": "9.9"})


async def test_upsert_shots_takes_the_photo_fields(connect):
    photo = {
        "orientation": "portrait",
        "takes_target": 6,
        "delivery_target": "instagram_feed",
        "delivery": "4:5",
    }
    async with connect(API_KEY) as c:
        slug = (
            await c.call_tool("create_project", {"data": {"title": "Fotos", "kind": "photo"}})
        ).data["slug"]
        out = (
            await c.call_tool(
                "upsert_shots", {"project": slug, "shots": [{"code": "1.1", "what": "A", **photo}]}
            )
        ).data
        assert {k: out[0][k] for k in photo} == photo
        with pytest.raises(ToolError):
            await c.call_tool(
                "upsert_shots", {"project": slug, "shots": [{"code": "1.1", "takes_target": 0}]}
            )
        shot = (await c.call_tool("view_shot", {"project": slug, "code": "1.1"})).data["shot"]
        assert {k: shot[k] for k in photo} == photo
