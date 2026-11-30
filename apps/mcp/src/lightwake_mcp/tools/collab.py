# SPDX-License-Identifier: AGPL-3.0-or-later
"""Comments, notifications and activity (ADR-038 v2). Thin: each tool calls one domain service.

Comments belong to a person: a call made with the shared API key (no person behind it) is refused
when it writes; a personal token or a web session works. Whoever sees the project can comment, a
viewer included, but the tools that write are tagged `WRITES` like every other tool that changes
rows: a connection with only `lightwake:read` cannot comment or mark anything read, and a workspace
viewer (whose connection never carries `lightwake:write`) comments in the web, not over MCP. A
project viewer who is a workspace editor can, with a write token."""

from datetime import datetime
from typing import Any
import uuid

from lightwake_domain.services import activity, comments, notifications
from lightwake_mcp.scopes import READ_ONLY, WRITES
from lightwake_mcp.tools import Ctx


def register(ctx: Ctx) -> None:
    mcp, scoped = ctx.mcp, ctx.scoped

    @mcp.tool(tags=READ_ONLY)
    async def list_comment_threads(
        project: str,
        status: str | None = None,
        anchor_kind: str | None = None,
        target_id: uuid.UUID | None = None,
        target_ref: str | None = None,
        mine: bool = False,
        mentions_me: bool = False,
    ) -> list[dict[str, Any]]:
        """The comment threads of a project (slug or id) with their comments, newest activity
        first. Filter by `status` (open, resolved, archived), by what they hang from
        (`anchor_kind`: canvas, shot, location, permit, part, document, person, voice_block, with
        `target_id` or `target_ref`: a shot code, a name, a part number), `mine` (threads you opened) or `mentions_me`."""
        async with scoped() as (s, a):
            return await comments.list_threads(
                s,
                a,
                project,
                status=status,
                anchor_kind=anchor_kind,
                target_id=target_id,
                target_ref=target_ref,
                mine=mine,
                mentions_me=mentions_me,
            )

    @mcp.tool(tags=WRITES)
    async def create_comment_thread(
        project: str,
        anchor_kind: str,
        body: str,
        target_id: uuid.UUID | None = None,
        target_ref: str | None = None,
        field: str | None = None,
        canvas_x: float | None = None,
        canvas_y: float | None = None,
    ) -> dict[str, Any]:
        """Open a thread with its first comment. It hangs from a row (`anchor_kind` shot, location,
        permit, part, document, person or voice_block, plus that row's `target_id`, or `target_ref` (a shot code like 1.2, a name, a part number), and optionally
        the sheet `field`) or from an empty spot of the canvas (`anchor_kind` canvas with
        `canvas_x`, `canvas_y`). Mention someone as `@[Name](member-id)`; only people who see the
        project are notified, the rest are listed in `ignored_mentions`. Anyone who sees the project
        can comment (viewers too); the call needs a person, not the shared API key."""
        async with scoped() as (s, a):
            return await comments.create_thread(
                s,
                a,
                project,
                anchor_kind=anchor_kind,
                body=body,
                target_id=target_id,
                target_ref=target_ref,
                field=field,
                canvas_x=canvas_x,
                canvas_y=canvas_y,
            )

    @mcp.tool(tags=WRITES)
    async def reply_to_comment_thread(thread_id: uuid.UUID, body: str) -> dict[str, Any]:
        """Answer a thread. A resolved or archived thread takes no replies: reopen it first."""
        async with scoped() as (s, a):
            return await comments.reply(s, a, thread_id, body)

    @mcp.tool(tags=WRITES)
    async def resolve_comment_thread(thread_id: uuid.UUID, reopen: bool = False) -> dict[str, Any]:
        """Resolve a thread, or reopen it with `reopen`. Allowed to the person who opened it, the
        editors of the project and the owner."""
        async with scoped() as (s, a):
            if reopen:
                return await comments.reopen(s, a, thread_id)
            return await comments.resolve(s, a, thread_id)

    @mcp.tool(tags=READ_ONLY)
    async def list_notifications(
        filter: str = "all", unread_only: bool = False, limit: int = 30
    ) -> dict[str, Any]:
        """Your notifications, newest first, with counts. `filter`: all, mentions or approvals."""
        async with scoped() as (s, a):
            return await notifications.list_notifications(
                s, a, filter=filter, unread_only=unread_only, limit=limit
            )

    @mcp.tool(tags=WRITES)
    async def mark_notifications_read(
        ids: list[uuid.UUID] | None = None, all: bool = False
    ) -> dict[str, int]:
        """Mark some of your notifications read (`ids`), or all of them (`all`)."""
        async with scoped() as (s, a):
            if all:
                return {"marked": await notifications.mark_all_read(s, a)}
            return {"marked": await notifications.mark_read(s, a, ids or [])}

    @mcp.tool(tags=READ_ONLY)
    async def list_project_activity(
        project: str,
        person: uuid.UUID | None = None,
        types: list[str] | None = None,
        since: datetime | None = None,
        limit: int = 20,
        cursor: str | None = None,
    ) -> dict[str, Any]:
        """The project's activity feed: who did what, newest first, from the project's audit
        trail. Filter by `person` (member id), `types` (plano, sitio, comentario, hilo_resuelto,
        gasto, acceso, propuesta, lienzo, proyecto) and `since`; page with `cursor`. Assistant
        conversations never appear."""
        async with scoped() as (s, a):
            return await activity.list_activity(
                s, a, project, person=person, types=types, since=since, limit=limit, cursor=cursor
            )
