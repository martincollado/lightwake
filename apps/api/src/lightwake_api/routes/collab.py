# SPDX-License-Identifier: AGPL-3.0-or-later
"""Comments, notifications, spend approval requests and the activity feed (ADR-038 v2). A thin layer:
every route calls one domain service. Whoever sees a project can comment on it (viewers included);
notifications are the caller's own."""

from datetime import datetime
from typing import Any, Literal
import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field

from lightwake_api.deps import CurrentActor, Db
from lightwake_api.providers import AppSettings
from lightwake_domain.persistence.models import Project
from lightwake_domain.services import activity, approvals, comments, notifications

router = APIRouter(prefix="/v1", tags=["collaboration"])

AnchorKind = Literal[
    "canvas", "shot", "location", "permit", "part", "document", "person", "voice_block"
]


class ThreadIn(BaseModel):
    anchor_kind: AnchorKind
    body: str = Field(min_length=1, max_length=comments.MAX_BODY)
    target_id: uuid.UUID | None = None
    #: the row as a sheet knows it: a shot code, a place name, a part number... (or its id)
    target_ref: str | None = Field(default=None, max_length=200)
    field: str | None = Field(default=None, max_length=60)
    canvas_x: float | None = None
    canvas_y: float | None = None


class BodyIn(BaseModel):
    body: str = Field(min_length=1, max_length=comments.MAX_BODY)


@router.get("/projects/{ref}/comments")
async def list_threads(
    ref: str,
    actor: CurrentActor,
    db: Db,
    status: str | None = None,
    anchor_kind: str | None = None,
    target_id: uuid.UUID | None = None,
    target_ref: str | None = None,
    mine: bool = False,
    mentions_me: bool = False,
) -> list[dict[str, Any]]:
    return await comments.list_threads(
        db,
        actor,
        ref,
        status=status,
        anchor_kind=anchor_kind,
        target_id=target_id,
        target_ref=target_ref,
        mine=mine,
        mentions_me=mentions_me,
    )


@router.get("/projects/{ref}/comments/counts")
async def thread_counts(ref: str, actor: CurrentActor, db: Db) -> dict[str, Any]:
    return await comments.counts(db, actor, ref)


@router.post("/projects/{ref}/comments", status_code=201)
async def create_thread(ref: str, data: ThreadIn, actor: CurrentActor, db: Db) -> dict[str, Any]:
    return await comments.create_thread(db, actor, ref, **data.model_dump())


@router.get("/projects/{ref}/comments/{thread_id}")
async def get_thread(ref: str, thread_id: uuid.UUID, actor: CurrentActor, db: Db) -> dict[str, Any]:
    await comments.require_in_project(db, actor, ref, thread_id)
    return await comments.get_thread(db, actor, thread_id)


@router.post("/projects/{ref}/comments/{thread_id}/replies", status_code=201)
async def reply(
    ref: str, thread_id: uuid.UUID, data: BodyIn, actor: CurrentActor, db: Db
) -> dict[str, Any]:
    await comments.require_in_project(db, actor, ref, thread_id)
    return await comments.reply(db, actor, thread_id, data.body)


@router.post("/projects/{ref}/comments/{thread_id}/resolve")
async def resolve(ref: str, thread_id: uuid.UUID, actor: CurrentActor, db: Db) -> dict[str, Any]:
    await comments.require_in_project(db, actor, ref, thread_id)
    return await comments.resolve(db, actor, thread_id)


@router.post("/projects/{ref}/comments/{thread_id}/reopen")
async def reopen(ref: str, thread_id: uuid.UUID, actor: CurrentActor, db: Db) -> dict[str, Any]:
    await comments.require_in_project(db, actor, ref, thread_id)
    return await comments.reopen(db, actor, thread_id)


@router.patch("/projects/{ref}/comment-messages/{comment_id}")
async def edit_message(
    ref: str, comment_id: uuid.UUID, data: BodyIn, actor: CurrentActor, db: Db
) -> dict[str, Any]:
    await comments.require_comment_in_project(db, actor, ref, comment_id)
    return await comments.edit_comment(db, actor, comment_id, data.body)


@router.delete("/projects/{ref}/comment-messages/{comment_id}")
async def delete_message(
    ref: str, comment_id: uuid.UUID, actor: CurrentActor, db: Db
) -> dict[str, Any]:
    await comments.require_comment_in_project(db, actor, ref, comment_id)
    return await comments.delete_comment(db, actor, comment_id)


# ── Activity ────────────────────────────────────────────────────────────────


@router.get("/projects/{ref}/activity")
async def project_activity(
    ref: str,
    actor: CurrentActor,
    db: Db,
    person: uuid.UUID | None = None,
    types: str | None = None,
    since: datetime | None = None,
    limit: int = activity.DEFAULT_PAGE,
    cursor: str | None = None,
) -> dict[str, Any]:
    """`types` is a comma-separated list (plano,sitio,comentario...)."""
    wanted = [t for t in (types or "").split(",") if t]
    return await activity.list_activity(
        db, actor, ref, person=person, types=wanted or None, since=since, limit=limit, cursor=cursor
    )


@router.get("/projects/{ref}/changes")
async def project_changes(ref: str, actor: CurrentActor, db: Db, since: datetime) -> dict[str, Any]:
    """What other people changed since `since` (the client's reconnection summary)."""
    return await activity.changes_since(db, actor, ref, since)


# ── Notifications (always the caller's own) ─────────────────────────────────


class ReadIn(BaseModel):
    ids: list[uuid.UUID] = Field(min_length=1, max_length=200)


class PrefIn(BaseModel):
    in_app: bool | None = None
    email: bool | None = None


@router.get("/notifications")
async def list_notifications(
    actor: CurrentActor,
    db: Db,
    filter: str = "all",
    unread_only: bool = False,
    limit: int = notifications.DEFAULT_PAGE,
    before: datetime | None = None,
) -> dict[str, Any]:
    return await notifications.list_notifications(
        db, actor, filter=filter, unread_only=unread_only, limit=limit, before=before
    )


@router.get("/notifications/unread-count")
async def unread_count(actor: CurrentActor, db: Db) -> dict[str, int]:
    return {"unread": await notifications.unread_count(db, actor)}


@router.post("/notifications/read")
async def mark_read(data: ReadIn, actor: CurrentActor, db: Db) -> dict[str, int]:
    return {"marked": await notifications.mark_read(db, actor, data.ids)}


@router.post("/notifications/read-all")
async def mark_all_read(actor: CurrentActor, db: Db) -> dict[str, int]:
    return {"marked": await notifications.mark_all_read(db, actor)}


@router.get("/notifications/prefs")
async def get_prefs(actor: CurrentActor, db: Db) -> list[dict[str, Any]]:
    return await notifications.get_prefs(db, actor)


@router.put("/notifications/prefs/{kind}")
async def put_pref(kind: str, data: PrefIn, actor: CurrentActor, db: Db) -> dict[str, Any]:
    return await notifications.set_pref(db, actor, kind, in_app=data.in_app, email=data.email)


def _gen(g: Any, project: Project | None) -> dict[str, Any]:
    return {
        "id": str(g.id),
        "status": g.status,
        "kind": g.kind,
        "estimated_cost": float(g.estimated_cost) if g.estimated_cost is not None else None,
        "cost_unit": g.cost_unit,
        "project_slug": project.slug if project else None,
    }


@router.post("/notifications/{notification_id}/approve")
async def approve_request(
    notification_id: uuid.UUID, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict[str, Any]:
    """«Aprobar y generar», first half: the owner's yes (cap and policy checked as always). The
    run is the existing `POST /v1/projects/{ref}/generations/{gid}/run`, which the web calls next
    with `project_slug` from this answer."""
    gen = await approvals.approve_request(
        db, actor, notification_id, managed=settings.managed_providers
    )
    return _gen(gen, await db.get(Project, gen.project_id) if gen.project_id else None)


@router.post("/notifications/{notification_id}/reject")
async def reject_request(notification_id: uuid.UUID, actor: CurrentActor, db: Db) -> dict[str, Any]:
    gen = await approvals.reject_request(db, actor, notification_id)
    return _gen(gen, await db.get(Project, gen.project_id) if gen.project_id else None)
