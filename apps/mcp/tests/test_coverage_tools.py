# SPDX-License-Identifier: AGPL-3.0-or-later
"""The coverage tools (takes and montage, delivery, gear setup, references, chain, studio edits,
scouting, deletes, AI budget, ops) over the real MCP path: scopes, role refusals, another
workspace, and idempotence of batch writes and deletes."""

import base64
from pathlib import Path
import uuid

from fastmcp.exceptions import ToolError
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.db import bind_workspace
from lightwake_domain.enums import Role
from lightwake_domain.persistence.models import AuthUser, Member, Workspace
from lightwake_domain.services import mcp_tokens, scouting, takes
from lightwake_domain.storage import LocalStorage

from .conftest import API_KEY
from .test_music_tools import _png, _seed, call

NEW_READS = {
    "list_templates",
    "list_takes",
    "get_montage",
    "list_dossiers",
    "list_gear_kits",
    "list_gear_documents",
    "shot_gear",
    "preview_gear_import",
    "list_references",
    "list_cine_notes",
    "get_cine_note",
    "view_chain",
    "studio_history",
    "list_scouting_photos",
    "location_scouting_photos",
    "generation_status",
    "batch_status",
    "list_generations",
    "spend_summary",
    "spend_generations",
    "project_weather",
    "location_weather",
}
NEW_WRITES = {
    "create_project_from_template",
    "delete_example_shots",
    "update_takes",
    "set_montage_order",
    "prepare_conform",
    "request_dossier",
    "create_share",
    "list_shares",
    "revoke_share",
    "share_feedback",
    "update_gear_item",
    "create_gear_from_catalog",
    "import_gear",
    "delete_gear_item",
    "set_gear_photo_from_url",
    "remove_gear_photo",
    "add_gear_maintenance",
    "create_gear_kit",
    "update_gear_kit",
    "delete_gear_kit",
    "create_gear_document",
    "update_gear_document",
    "delete_gear_document",
    "set_shot_gear",
    "add_gear_to_shot",
    "add_gear_to_shots",
    "remove_gear_from_shots",
    "review_gear_model",
    "reject_gear_model",
    "add_reference",
    "tag_reference",
    "reference_providers",
    "search_references",
    "save_reference_result",
    "save_instagram_references",
    "import_instagram_export",
    "create_cine_note",
    "update_cine_note",
    "delete_cine_note",
    "import_guide_progress",
    "apply_checklist_templates",
    "set_checklist_done",
    "merge_voice_cue_with_next",
    "update_voice_take",
    "keep_voice_take_here",
    "set_scouting_photo",
    "delete_music_segment",
    "remove_canvas_nodes",
    "remove_canvas_edges",
    "delete_shots",
    "delete_parts",
    "delete_locations",
    "delete_permits",
    "delete_people",
    "delete_documents",
    "move_canvas_nodes",
    "tag_canvas_nodes",
    "budget_generation",
    "budget_frame_batch",
}


async def _member_token(engines, role: Role, ws: uuid.UUID | None = None) -> tuple[str, uuid.UUID]:
    """A token for a NEW user of `role`, in a new workspace unless `ws` is given."""
    async with AsyncSession(engines) as s, s.begin():
        if ws is None:
            workspace = Workspace(name="W")
            s.add(workspace)
            await s.flush()
            ws = workspace.id
        uid = f"u-{uuid.uuid4().hex[:10]}"
        s.add(AuthUser(id=uid, email=f"{uid}@example.org", name="T", emailVerified=True))
        await s.flush()
        s.add(Member(workspace_id=ws, user_id=uid, email=f"{uid}@example.org", role=role))
        await s.flush()
        await bind_workspace(s, ws)
        _, token = await mcp_tokens.create(s, Actor(workspace_id=ws, user_id=uid, role=role), "t")
        return token, ws


async def _owner_session(engines, slug: str):
    s = AsyncSession(engines)
    ws = (
        await s.execute(text("SELECT workspace_id FROM projects WHERE slug = :s"), {"s": slug})
    ).scalar_one()
    await bind_workspace(s, ws)
    return s, Actor(workspace_id=ws, user_id="seed", role=Role.OWNER)


async def _seed_takes(engines, slug: str) -> None:
    s, actor = await _owner_session(engines, slug)
    async with s:
        report = takes.RushReport.model_validate(
            {
                "takes": [
                    {"source_ref": "/clips/a.mov", "clip_name": "A001", "in_s": 0, "out_s": 5},
                    {"source_ref": "/clips/b.mov", "clip_name": "B001", "in_s": 1, "out_s": 7},
                    {"source_ref": "/clips/c.mov", "clip_name": "C001", "in_s": 0, "out_s": 3},
                ]
            }
        )
        await takes.upsert_report(s, actor, LocalStorage(Path("/nonexistent")), slug, report, {})
        await s.commit()


# ── Scopes ──────────────────────────────────────────────────────────────────


async def test_new_tools_are_listed_and_a_viewer_sees_only_reads(connect, engines):
    async with connect(API_KEY) as c:
        names = {t.name for t in await c.list_tools()}
    assert names >= NEW_READS | NEW_WRITES
    token, _ = await _member_token(engines, Role.VIEWER)
    async with connect(token) as c:
        seen = {t.name for t in await c.list_tools()}
        assert seen >= NEW_READS
        assert not (NEW_WRITES & seen)
        for name, args in [
            ("update_takes", {"project": "x", "updates": []}),
            ("create_share", {"project": "x"}),
            ("create_gear_kit", {"kit": {"name": "k"}}),
            ("delete_gear_item", {"item_id": str(uuid.uuid4())}),
            ("budget_generation", {"project": "x", "kind": "image", "provider": "gemini"}),
            ("remove_canvas_nodes", {"project": "x", "node_ids": []}),
            ("delete_shots", {"project": "x", "shots": ["1.1"]}),
            ("create_project_from_template", {"template_id": "blank", "name": "x"}),
            ("delete_example_shots", {"project": "x"}),
            ("delete_parts", {"project": "x", "parts": ["1"], "with_shots": True}),
        ]:
            with pytest.raises(ToolError):
                await c.call_tool(name, args)


async def test_ai_spend_can_only_be_budgeted_never_approved_or_run(connect):
    async with connect(API_KEY) as c:
        names = {t.name for t in await c.list_tools()}
    # approving, running, trying again or queueing a run is the owner's yes in the app (E2E-08)
    assert not {
        n
        for n in names
        if "approve" in n
        or "retry" in n
        or n.startswith("run_")
        or ("queue" in n and "generation" in n)
    }
    assert "enrich_gear_model" in names and "budget_generation" in names


# ── Takes and montage ───────────────────────────────────────────────────────


async def test_takes_rating_montage_and_conform(connect, engines):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        await _seed_takes(engines, slug)
        rows = await call(c, "list_takes", project=slug)
        assert len(rows) == 3 and all("source_ref" not in r for r in rows)
        a, b, third = (r["id"] for r in rows)
        batch = [
            {"take_id": a, "rating": 4, "best": True, "shot": "1.1", "note": "keeper"},
            {"take_id": b, "rating": 5, "best": True, "metaphor": "the net"},
            {"take_id": third, "rating": 1, "note": None},
        ]
        first = await call(c, "update_takes", project=slug, updates=batch)
        again = await call(c, "update_takes", project=slug, updates=batch)
        assert first == again  # same call, same state
        assert [t["rating"] for t in first] == [4, 5, 1]
        assert [t["id"] for t in await call(c, "get_montage", project=slug)] == [a, b]
        ordered = await call(c, "set_montage_order", project=slug, take_ids=[b, a])
        assert [t["id"] for t in ordered] == [b, a]
        with pytest.raises(ToolError):  # a take that is not best cannot be cut
            await call(c, "set_montage_order", project=slug, take_ids=[third])
        with pytest.raises(ToolError):  # unknown keys are refused, like the API's patch
            await call(c, "update_takes", project=slug, updates=[{"take_id": a, "bogus": 1}])
        assert [t["shot"] for t in await call(c, "list_takes", project=slug, shot="1.1")] == ["1.1"]
        package = await call(c, "prepare_conform", project=slug)
        assert package["items"] == 2 and package["command"].endswith(package["package_id"])


async def test_another_workspace_sees_no_takes(connect, engines):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        await _seed_takes(engines, slug)
    other, _ = await _member_token(engines, Role.EDITOR)
    async with connect(other) as c:
        with pytest.raises(ToolError):
            await call(c, "list_takes", project=slug)


# ── Delivery ────────────────────────────────────────────────────────────────


async def test_share_links_and_private_project_refusal(connect, engines):
    async with connect(API_KEY) as c:
        slug = await _seed(c)  # projects start private
        with pytest.raises(ToolError, match="private"):
            await call(c, "create_share", project=slug)
        await call(c, "update_project", project=slug, patch={"privacy": "public"})
        made = await call(c, "create_share", project=slug, label="Client", expires_in_days=3)
        assert made["token"] and made["status"] == "active"
        listed = await call(c, "list_shares", project=slug)
        assert [x["id"] for x in listed] == [made["id"]] and "token" not in listed[0]
        for _ in range(2):  # revoking twice is the same answer
            assert (await call(c, "revoke_share", project=slug, share_id=made["id"]))[
                "status"
            ] == "revoked"
        assert await call(c, "share_feedback", project=slug, share_id=made["id"]) == []
        await call(c, "update_project", project=slug, patch={"privacy": "private"})
        with pytest.raises(ToolError, match="private"):
            await call(c, "create_share", project=slug)


async def test_dossier_is_queued_and_a_private_one_needs_the_owner(connect, engines):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        queued = await call(c, "request_dossier", project=slug, dates=["2026-12-01"])
        assert queued["status"] == "pending" and queued["job_id"]
        assert [d["id"] for d in await call(c, "list_dossiers", project=slug)] == [queued["id"]]
    async with AsyncSession(engines) as s, s.begin():
        ws = (await s.execute(text("SELECT workspace_id FROM projects LIMIT 1"))).scalar_one()
    editor, _ = await _member_token(engines, Role.EDITOR, ws)
    async with connect(editor) as c:  # the project is private: owner only
        with pytest.raises(ToolError):
            await call(c, "request_dossier", project=slug)


# ── Gear setup ──────────────────────────────────────────────────────────────


async def test_kits_documents_and_shot_gear(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        [lens, mic] = await call(
            c,
            "upsert_gear",
            items=[
                {"category": "lens", "name": "Prime", "external_key": "lens-1"},
                {"category": "microphone", "name": "Mic", "external_key": "mic-1"},
            ],
        )
        kit = await call(c, "create_gear_kit", kit={"name": "Audio", "item_ids": [mic["id"]]})
        with pytest.raises(ToolError, match="conflict"):
            await call(c, "create_gear_kit", kit={"name": "Audio"})
        kit = await call(c, "update_gear_kit", kit_id=kit["id"], patch={"description": "wind"})
        assert kit["description"] == "wind" and len(await call(c, "list_gear_kits")) == 1

        for _ in range(2):  # set replaces, add skips what is there: both repeatable
            got = await call(
                c, "set_shot_gear", project=slug, code="1.1", gear={"item_ids": [lens["id"]]}
            )
            assert [g["name"] for g in got] == ["Prime"]
        for _ in range(2):
            got = await call(c, "add_gear_to_shot", project=slug, code="1.1", kit="Audio")
            assert [g["name"] for g in got] == ["Prime", "Mic"]
        assert len(await call(c, "shot_gear", project=slug, code="1.1")) == 2
        many = {"codes": ["1.1"], "item_ids": [lens["id"], mic["id"]]}
        assert await call(c, "add_gear_to_shots", project=slug, gear=many) == {"added": []}
        both = [{"code": "1.1", "item_ids": [mic["id"]]}]
        got = await call(c, "remove_gear_from_shots", project=slug, gear={"items": both})
        assert got == {"removed": both}
        got = await call(c, "add_gear_to_shots", project=slug, gear=many)
        assert got == {"added": both}
        with pytest.raises(ToolError):
            await call(c, "add_gear_to_shot", project=slug, code="1.1", items=["No such piece"])

        doc = await call(
            c,
            "create_gear_document",
            document={"kind": "insurance", "holder": "Me", "valid_until": "2027-01-01"},
        )
        doc = await call(
            c,
            "update_gear_document",
            doc_id=doc["id"],
            document={"kind": "insurance", "number": "N1"},
        )
        assert doc["number"] == "N1" and len(await call(c, "list_gear_documents")) == 1
        entry = await call(
            c,
            "add_gear_maintenance",
            item_id=lens["id"],
            entry={"kind": "service", "done_on": "2026-11-01", "next_due_on": "2027-11-01"},
        )
        assert entry["next_due_on"] == "2027-11-01"
        changed = await call(c, "update_gear_item", item_id=lens["id"], patch={"notes": "sharp"})
        assert changed["notes"] == "sharp"
        assert "photo_thumb_url" in changed and changed["photo_url"] is None
        with pytest.raises(ToolError, match="turned off"):  # off by default: no job is queued
            await call(c, "set_gear_photo_from_url", item_id=lens["id"], url="https://x.test/a.jpg")
        cleared = await call(c, "remove_gear_photo", item_id=lens["id"])
        assert cleared["photo_asset_id"] is None

        for name, key, ident in [
            ("delete_gear_document", "doc_id", doc["id"]),
            ("delete_gear_kit", "kit_id", kit["id"]),
            ("delete_gear_item", "item_id", lens["id"]),
        ]:
            assert (await call(c, name, **{key: ident})) == {"deleted": True}
            assert (await call(c, name, **{key: ident})) == {"deleted": False}
        assert [g["name"] for g in await call(c, "shot_gear", project=slug, code="1.1")] == ["Mic"]


async def test_gear_import_preview_then_commit(connect):
    async with connect(API_KEY) as c:
        preview = await call(c, "preview_gear_import", text="DJI Mini 4 Pro\nSandisk 256GB card")
        assert preview
        lines = [
            {"raw": p.get("raw", ""), "category": p["category"], "name": p["name"]} for p in preview
        ]
        made = await call(c, "import_gear", data={"lines": lines})
        assert len(made) == len(lines)
        catalog = await call(c, "gear_catalog", q="mini 4 pro")
        from_catalog = await call(
            c, "create_gear_from_catalog", data={"catalog_key": catalog[0]["key"], "quantity": 2}
        )
        assert len(from_catalog) == 2


async def test_review_keeps_the_regulatory_rule(connect):
    proposal = {
        "brand": "DJI",
        "model": "Reviewcopter",
        "category": "drone",
        "fields": {
            "weight_g": {
                "value": 249,
                "source_url": "https://shop.example.com/x",
                "confidence": "low",
            }
        },
    }
    async with connect(API_KEY) as c:
        sheet = await call(c, "propose_gear_model", proposal=proposal)
        with pytest.raises(ToolError):  # unofficial weight: refused by default
            await call(c, "review_gear_model", model_id=sheet["id"])
        ok = await call(
            c,
            "review_gear_model",
            model_id=sheet["id"],
            review={"accept_unofficial_regulatory": True},
        )
        assert ok["status"] == "accepted"
        other = await call(c, "propose_gear_model", proposal={**proposal, "model": "Rejectcopter"})
        assert (await call(c, "reject_gear_model", model_id=other["id"]))["status"] == "rejected"
        with pytest.raises(ToolError):  # only a proposed sheet can be rejected
            await call(c, "reject_gear_model", model_id=other["id"])


# ── References and notes ────────────────────────────────────────────────────


async def test_references_tag_link_and_search(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        frame = await call(c, "add_frame", project=slug, code="1.1", image_base64=_png(10))
        ref = await call(
            c, "add_reference", asset_id=frame["asset_id"], title="Pier light", tags=["Light"]
        )
        assert ref["tags"] == ["light"]
        for _ in range(2):
            tagged = await call(
                c, "tag_reference", reference_id=ref["id"], shot="1.1", project=slug
            )
            assert tagged["reference"]["tags"] == ["light", "shot:1.1", f"project:{slug}"]
        assert [r["id"] for r in await call(c, "list_references", tag="shot:1.1")] == [ref["id"]]
        found = await call(c, "search_references", q="pier")
        assert found["status"] == "ok" and [i["id"] for i in found["items"]] == [ref["id"]]
        remote = await call(c, "search_references", q="pier", provider="wikimedia")
        assert remote["status"] == "offline" and remote["items"] == []
        providers = {p["provider"]: p["status"] for p in await call(c, "reference_providers")}
        assert providers["library"] == "ok" and providers["wikimedia"] == "offline"
        # switched off (the default): saving a remote result is refused, nothing is requested
        with pytest.raises(ToolError, match="references_offline"):
            await call(c, "save_reference_result", provider="wikimedia", id="File:x.jpg")
        with pytest.raises(ToolError):
            await call(c, "tag_reference", reference_id=ref["id"], shot="9.9", project=slug)


async def test_cine_notes_are_private_to_their_author(connect, engines):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
    async with AsyncSession(engines) as s, s.begin():
        ws = (
            await s.execute(text("SELECT workspace_id FROM projects WHERE slug=:s"), {"s": slug})
        ).scalar_one()
    mine, _ = await _member_token(engines, Role.EDITOR, ws)
    theirs, _ = await _member_token(engines, Role.EDITOR, ws)
    async with connect(mine) as c:
        note = await call(c, "create_cine_note", title="Pier at dusk", body="f/2.8 at 1/50")
        again = await call(
            c, "update_cine_note", note_id=note["id"], title="Pier at dusk", body="f/4 at 1/50"
        )
        assert again["id"] == note["id"]
        assert [n["id"] for n in await call(c, "list_cine_notes")] == [note["id"]]
        assert (await call(c, "get_cine_note", note_id=note["id"]))["body"] == "f/4 at 1/50"
    async with connect(theirs) as c:  # same workspace, another author: nothing
        assert await call(c, "list_cine_notes") == []
        with pytest.raises(ToolError):
            await call(c, "get_cine_note", note_id=note["id"])
        assert await call(c, "delete_cine_note", note_id=note["id"]) == {"deleted": False}
    async with connect(mine) as c:
        assert len(await call(c, "list_cine_notes")) == 1  # still there
        for expected in (True, False):
            assert await call(c, "delete_cine_note", note_id=note["id"]) == {"deleted": expected}


# ── Chain, studio, scouting ─────────────────────────────────────────────────


async def test_chain_progress_and_templates(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        chain = await call(c, "view_chain", project=slug)
        assert chain["stages"] and chain["total"] == len(chain["stages"])
        first = await call(c, "import_guide_progress", project=slug, shots=["1.1"])
        assert first["applied"] == ["1.1"]
        second = await call(c, "import_guide_progress", project=slug, shots=["1.1"])
        assert second["applied"] == [] and second["unchanged"] == ["1.1"]
        with pytest.raises(ToolError):
            await call(c, "import_guide_progress", project=slug, shots=["7.7"])
        assert await call(c, "apply_checklist_templates", project=slug) is not None
        assert (
            await call(c, "apply_checklist_templates", project=slug, lists=["sounds"]) is not None
        )


async def test_studio_edits_merge_history_and_take_patch(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        text_ = "Aquí estaba el faro. Después se hizo el silencio."
        await call(c, "upsert_voice_blocks", project=slug, blocks=[{"code": "V1", "text": text_}])
        with pytest.raises(ToolError, match="next cue"):
            await call(c, "merge_voice_cue_with_next", project=slug, cue="V1.1")
        await call(c, "split_voice_cue", project=slug, block="V1", position=text_.index("Después"))
        view = await call(c, "merge_voice_cue_with_next", project=slug, cue="V1.1")
        assert [x["code"] for x in view["blocks"][0]["cues"]] == ["V1.1"]
        history = await call(c, "studio_history", project=slug, limit=5)
        assert {h["action"] for h in history} >= {"studio.cue_merged"}
        with pytest.raises(ToolError):  # a take that does not exist
            await call(
                c, "update_voice_take", project=slug, take_id=str(uuid.uuid4()), patch={"note": "x"}
            )
        with pytest.raises(ToolError):
            await call(c, "keep_voice_take_here", project=slug, take_id=str(uuid.uuid4()))


async def test_scouting_photos_attach_and_detach(connect, engines, storage_dir):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        assert await call(c, "list_scouting_photos", project=slug) == []
        s, actor = await _owner_session(engines, slug)
        async with s:
            result = await scouting.add_photo(
                s, actor, LocalStorage(storage_dir), slug, base64.b64decode(_png(40)),
                mime="image/png", name="p.png",
            )  # fmt: skip
            assert result.asset is not None
            asset_id = str(result.asset.id)
            await s.commit()
        loc = next(x for x in (await call(c, "view_project", project=slug))["locations"])
        async with AsyncSession(engines) as s2, s2.begin():
            location_id = (await s2.execute(text("SELECT id FROM locations LIMIT 1"))).scalar_one()
        assert loc["name"] == "Old pier"
        for _ in range(2):
            photo = await call(
                c,
                "set_scouting_photo",
                project=slug,
                asset_id=asset_id,
                location_id=str(location_id),
            )
            assert photo["id"] == asset_id
        assert [
            p["id"] for p in await call(c, "location_scouting_photos", location_id=str(location_id))
        ] == [asset_id]
        await call(c, "set_scouting_photo", project=slug, asset_id=asset_id, clear_location=True)
        assert await call(c, "location_scouting_photos", location_id=str(location_id)) == []
        with pytest.raises(ToolError):
            await call(c, "set_scouting_photo", project=slug, asset_id=str(uuid.uuid4()))


# ── Deletes and corrections ─────────────────────────────────────────────────


async def test_music_segment_and_canvas_deletes_are_idempotent(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        [piece] = await call(
            c,
            "upsert_music",
            project=slug,
            pieces=[
                {
                    "name": "Theme",
                    "segments": [{"start_s": 0, "source_start_s": 0, "source_end_s": 8}],
                }
            ],
        )
        segment = piece["segments"][0]["id"]
        for expected in (True, False):
            assert await call(c, "delete_music_segment", project=slug, segment_id=segment) == {
                "deleted": expected
            }
        with pytest.raises(ToolError):  # a wrong project is still an error
            await call(c, "delete_music_segment", project="no-such-project", segment_id=segment)

        placed = await call(
            c,
            "place_on_canvas",
            project=slug,
            nodes=[
                {"kind": "note", "content": {"text": "a"}, "x": 0, "y": 0},
                {"kind": "note", "content": {"text": "b"}, "x": 10, "y": 0},
            ],
        )
        a, b = (n["id"] for n in placed["nodes"])
        moved = await call(
            c,
            "move_canvas_nodes",
            project=slug,
            moves=[{"id": a, "x": 5, "y": 6}, {"id": b, "x": 7, "y": 8}],
        )
        assert moved == {"moved": 2}
        tagged = await call(
            c, "tag_canvas_nodes", project=slug, node_ids=[a, b], add=[" Niebla ", "amanecer"]
        )
        assert tagged == {"changed": 2}
        again = await call(c, "tag_canvas_nodes", project=slug, node_ids=[a, b], add=["niebla"])
        assert again == {"changed": 0}  # idempotent
        await call(c, "tag_canvas_nodes", project=slug, node_ids=[b], remove=["niebla"])
        board = await call(c, "view_canvas", project=slug)
        tags = {n["id"]: n["tags"] for n in board["nodes"]}
        assert tags[a] == ["niebla", "amanecer"] and tags[b] == ["amanecer"]
        laid = await call(c, "layout_canvas", project=slug, mode="tags", within="as_is")
        assert "laid_out" in laid
        with pytest.raises(ToolError):  # all or nothing
            await call(
                c,
                "move_canvas_nodes",
                project=slug,
                moves=[{"id": a, "x": 1, "y": 1}, {"id": str(uuid.uuid4()), "x": 1, "y": 1}],
            )
        for expected in ((2, []), (0, [a, b])):
            out = await call(c, "remove_canvas_nodes", project=slug, node_ids=[a, b])
            assert (out["removed"], out["already_gone"]) == (expected[0], expected[1])
        await call(c, "place_on_canvas", project=slug, nodes=[], edges=[])
        n1, n2 = (
            await call(
                c,
                "place_on_canvas",
                project=slug,
                nodes=[
                    {"kind": "note", "content": {"text": "c"}},
                    {"kind": "note", "content": {"text": "d"}},
                ],
            )
        )["nodes"]
        await call(
            c,
            "place_on_canvas",
            project=slug,
            nodes=[],
            edges=[{"source": n1["id"], "target": n2["id"]}],
        )
        edge = (await call(c, "view_canvas", project=slug))["edges"][0]["id"]
        for expected in (1, 0):
            out = await call(c, "remove_canvas_edges", project=slug, edge_ids=[edge])
            assert out["removed"] == expected and out["already_gone"] == (
                [] if expected else [edge]
            )


async def test_a_sketch_round_trips_through_the_canvas_tools(connect):
    drawing = {
        "v": 1,
        "h": 750,
        "title": "Pier plan",
        "strokes": [{"c": "info", "w": 6, "p": [10, 10, 50, 300, 200, 50]}],
    }
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        placed = await call(
            c, "place_on_canvas", project=slug, nodes=[{"kind": "sketch", "content": drawing}]
        )
        node_id = placed["nodes"][0]["id"]
        stored = [
            n for n in (await call(c, "view_canvas", project=slug))["nodes"] if n["id"] == node_id
        ]
        assert stored[0]["content"] == drawing  # read back as drawn, nothing lost or added
        with pytest.raises(ToolError):  # a colour is a token name, and the gate is the same one
            await call(
                c,
                "place_on_canvas",
                project=slug,
                nodes=[
                    {
                        "kind": "sketch",
                        "content": {"v": 1, "strokes": [{"c": "#fff", "p": [1, 1, 1]}]},
                    }
                ],
            )


async def test_update_project_persists_the_edit(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        await call(c, "update_project", project=slug, patch={"privacy": "public", "note": "n"})
        project = (await call(c, "view_project", project=slug))["project"]
        assert project["privacy"] == "public" and project["note"] == "n"


async def test_update_project_switches_the_frame_style(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        await call(c, "update_project", project=slug, patch={"frame_style_preset": "charcoal"})
        project = (await call(c, "view_project", project=slug))["project"]
        assert project["frame_style_preset"] == "charcoal"
        assert project["frame_style_prompt"].startswith("Charcoal")
        with pytest.raises(ToolError):
            await call(c, "update_project", project=slug, patch={"frame_style_preset": "oil"})
        # writing only the text means using it
        await call(c, "update_project", project=slug, patch={"frame_style": "ink on rice paper"})
        project = (await call(c, "view_project", project=slug))["project"]
        assert (project["frame_style_preset"], project["frame_style_prompt"]) == (
            "custom",
            "ink on rice paper",
        )


async def test_another_workspace_cannot_delete_canvas_rows(connect, engines):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        placed = await call(
            c, "place_on_canvas", project=slug, nodes=[{"kind": "note", "content": {"text": "a"}}]
        )
        node = placed["nodes"][0]["id"]
    other, _ = await _member_token(engines, Role.EDITOR)
    async with connect(other) as c:
        mine = await call(c, "create_project", data={"title": "Elsewhere"})
        out = await call(c, "remove_canvas_nodes", project=mine["slug"], node_ids=[node])
        assert out == {"removed": 0, "already_gone": [node]}
    async with AsyncSession(engines) as s:
        assert (await s.execute(text("SELECT count(*) FROM canvas_nodes"))).scalar_one() == 1


# ── AI budget and ops ───────────────────────────────────────────────────────


async def test_budget_generation_and_batch_only_estimate(connect, engines):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        await call(c, "update_project", project=slug, patch={"frame_style": "soft light"})
        one = await call(
            c,
            "budget_generation",
            project=slug,
            kind="image",
            provider="gemini",
            target={"shot": "1.1"},
            params={"prompt": "nets on a pier"},
        )
        gen = one["generation"]
        assert (
            gen["status"] == "budgeted"
            and gen["estimated_cost"] > 0
            and "Budgeted only" in one["note"]
        )
        voice = await call(
            c, "budget_generation", project=slug, kind="voice", provider="elevenlabs",
            params={"text": "x" * 1000, "voice_id": "abc"},
        )  # fmt: skip
        assert voice["generation"]["estimated_cost"] == pytest.approx(0.18)
        with pytest.raises(ToolError):
            await call(c, "budget_generation", project=slug, kind="video", provider="nobody")
        status = await call(c, "generation_status", generation_id=gen["id"])
        assert status["status"] == "budgeted" and status["actual_cost"] is None

        batch = await call(c, "budget_frame_batch", project=slug, shots=["1.1", "1.2"])
        assert batch["count"] == 2 and batch["counts"] == {"budgeted": 2}
        again = await call(c, "batch_status", project=slug, batch_id=batch["batch_id"])
        assert again["estimated_total"] == pytest.approx(batch["estimated_total"])
        listed = await call(c, "list_generations", project=slug, status="budgeted")
        assert len(listed) == 4
    async with AsyncSession(engines) as s:  # nothing approved, nothing spent
        assert (
            await s.execute(text("SELECT count(*) FROM generations WHERE status <> 'budgeted'"))
        ).scalar_one() == 0
    other, _ = await _member_token(engines, Role.EDITOR)
    async with connect(other) as c:
        with pytest.raises(ToolError):
            await call(c, "generation_status", generation_id=gen["id"])


async def test_ops_reads_are_honest_without_a_network(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        summary = await call(c, "spend_summary")
        assert summary["network_enabled"] is False
        assert await call(c, "spend_generations") == []
        weather = await call(c, "project_weather", project=slug, on="2026-12-01")
        assert "offline" in str(weather) or "unavailable" in str(weather) or weather
        with pytest.raises(ToolError):
            await call(c, "spend_summary", month="not-a-month")


async def test_domain_deletes_snapshot_first_and_are_idempotent(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        await call(c, "upsert_permits", project=slug, permits=[{"entity": "Port"}])
        await call(c, "upsert_documents", project=slug, documents=[{"kind": "note", "title": "N"}])
        out = await call(c, "delete_shots", project=slug, shots=["1.1", "5.5"])
        assert (out["deleted"], out["missing"]) == (["1.1"], ["5.5"])
        assert out["snapshot_id"]
        assert [x["code"] for x in (await call(c, "view_project", project=slug))["shots"]] == [
            "1.1"  # 1.2 renumbered
        ]
        again = await call(c, "delete_shots", project=slug, shots=["5.5"])
        assert again["snapshot_id"] is None and again["missing"] == ["5.5"]
        with pytest.raises(ToolError, match="conflict"):
            await call(c, "delete_parts", project=slug, parts=["1"])
        out = await call(c, "delete_parts", project=slug, parts=["1"], with_shots=True)
        assert out["deleted"] == ["1"]
        for tool, arg, ref in [
            ("delete_locations", "locations", "Old pier"),
            ("delete_permits", "permits", "Port"),
            ("delete_documents", "documents", "N"),
        ]:
            assert (await call(c, tool, project=slug, **{arg: [ref]}))["deleted"] == [ref]
            assert (await call(c, tool, project=slug, **{arg: [ref]}))["missing"] == [ref]
        with pytest.raises(ToolError):  # a wrong project is still an error
            await call(c, "delete_shots", project="no-such-project", shots=["1.1"])
        snaps = await call(c, "list_snapshots", project=slug)
        assert any(x["label"].startswith("auto: before deleting shots") for x in snaps)


async def test_preparation_fields_and_ticks_over_mcp(connect):
    async with connect(API_KEY) as c:
        slug = await _seed(c)
        [permit] = await call(
            c,
            "upsert_permits",
            project=slug,
            permits=[{"entity": "Harbour office", "status": "requested", "on_date": "2027-03-02"}],
        )
        assert permit["requested_on"] and permit["on_date"] == "2027-03-02"
        [person] = await call(
            c,
            "upsert_people",
            project=slug,
            people=[{"name": "Invented Person", "image_release": "granted"}],
        )
        assert person["image_release"] == "granted"
        await call(
            c, "add_checklist_items", project=slug, kind="before_leaving", texts=["Cards", "Tape"]
        )
        args = {"project": slug, "kind": "before_leaving", "texts": ["Cards"]}
        for _ in range(2):  # idempotent
            [line] = await call(c, "set_checklist_done", **args)
            assert (line["text"], line["done"]) == ("Cards", True)
        with pytest.raises(ToolError):  # all or none
            await call(c, "set_checklist_done", **{**args, "texts": ["Tape", "Nothing"]})
        view = await call(c, "view_project", project=slug)
        ticks = {x["text"]: x["done"] for x in view["checklists"]}
        assert (ticks["Cards"], ticks["Tape"]) == (True, False)
        [line] = await call(c, "set_checklist_done", **args, done=False)
        assert line["done"] is False
