# SPDX-License-Identifier: AGPL-3.0-or-later
"""MCP tools for comments, notifications and activity (ADR-038 v2): a person comments (a viewer
too), the shared API key is refused because comments belong to a person, mentions notify, and the
activity feed lists what happened. Through the real MCP app, RLS on."""

from datetime import UTC, datetime, timedelta
import json
from pathlib import Path

from fastmcp.exceptions import ToolError
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.persistence.models import AuthSession
from lightwake_domain.testing import add_member

from .conftest import API_KEY

EXAMPLE = json.loads(
    (Path(__file__).resolve().parents[3] / "fixtures/example/planos.json").read_text("utf-8")
)


async def _token(engines, uid: str) -> str:
    async with AsyncSession(engines) as s, s.begin():
        s.add(
            AuthSession(
                id=f"s-{uid}",
                token=f"tok-{uid}",
                userId=uid,
                expiresAt=datetime.now(UTC) + timedelta(days=1),
            )
        )
    return f"tok-{uid}"


async def test_comment_tools_roles_mentions_notifications_and_activity(connect, engines):
    async with connect(API_KEY) as boss:
        slug = (await boss.call_tool("import_v0", {"data": {**EXAMPLE, "proyecto": "Hilos"}})).data[
            "slug"
        ]
        # the shared key has no person behind it: it reads, but it cannot comment
        with pytest.raises(ToolError, match="belong to a person"):
            await boss.call_tool(
                "create_comment_thread",
                {
                    "project": slug,
                    "anchor_kind": "canvas",
                    "canvas_x": 1,
                    "canvas_y": 1,
                    "body": "x",
                },
            )
    async with engines.connect() as conn:
        ws = (await conn.execute(text("SELECT workspace_id FROM projects LIMIT 1"))).scalar_one()
    await add_member(engines, ws, "ed", "editor")
    # a workspace editor who is only a VIEWER of this project: the case that must be able to comment
    await add_member(engines, ws, "vi", "editor", project_role="viewer")
    async with engines.connect() as conn:
        ed_member = (
            await conn.execute(text("SELECT id FROM members WHERE user_id = 'ed'"))
        ).scalar_one()
    ed_token, vi_token = await _token(engines, "ed"), await _token(engines, "vi")

    async with connect(vi_token) as viewer:  # a project viewer comments, and mentions the editor
        made = (
            await viewer.call_tool(
                "create_comment_thread",
                {
                    "project": slug,
                    "anchor_kind": "canvas",
                    "canvas_x": 5,
                    "canvas_y": 6,
                    "body": f"@[Ed]({ed_member}) mira esto",
                },
            )
        ).data
        assert made["status"] == "open" and made["comments"][0]["mentions"] == [str(ed_member)]
        # a project viewer is not an editor there: they resolve their own thread, not anyone's
        resolved = (
            await viewer.call_tool("resolve_comment_thread", {"thread_id": made["id"]})
        ).data
        assert resolved["status"] == "resolved"
        reopened = (
            await viewer.call_tool(
                "resolve_comment_thread", {"thread_id": made["id"], "reopen": True}
            )
        ).data
        assert reopened["status"] == "open"

    async with connect(ed_token) as editor:
        inbox = (await editor.call_tool("list_notifications", {"filter": "mentions"})).data
        assert inbox["unread"] == 1 and inbox["items"][0]["payload"]["thread_id"] == made["id"]
        replied = (
            await editor.call_tool(
                "reply_to_comment_thread", {"thread_id": made["id"], "body": "visto"}
            )
        ).data
        assert len(replied["comments"]) == 2
        threads = (await editor.call_tool("list_comment_threads", {"project": slug})).data
        assert [t["id"] for t in threads] == [made["id"]]
        marked = (await editor.call_tool("mark_notifications_read", {"all": True})).data
        assert marked == {"marked": 1}
        feed = (
            await editor.call_tool(
                "list_project_activity", {"project": slug, "types": ["comentario"]}
            )
        ).data
        assert sorted(i["action"] for i in feed["items"]) == [
            "comment.created",
            "comment.created",
            "thread.reopened",
        ]
