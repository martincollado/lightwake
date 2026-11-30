# SPDX-License-Identifier: AGPL-3.0-or-later
"""Comment threads (ADR-038 v2, DESIGN.md §6g).

A thread hangs from a ROW of the domain (a shot, a place, a permit...), never from the canvas:
the same thread shows as a pin on the canvas card and as a marker on the sheet. Only a thread on
an empty spot of the canvas (`anchor_kind="canvas"`) carries a position.

Rules (owner's decisions, ADR-038 v2):

- Whoever sees the project can comment, a viewer included (so these services use `need=VIEWER`
  and never `actor.write()`). A `client` cannot: they are below viewer and never reach a project.
  Comments belong to a PERSON: an actor with no `members` row (the MCP API key, the system) is
  refused.
- Resolve and reopen: the thread's author, an effective editor of the project, or the workspace
  owner. A resolved thread takes no replies until it is reopened.
- Deleting the row a thread hangs from ARCHIVES the thread (`archive_targets`, called by the
  delete services); it is kept, shown as archived, never blocks the delete, and a restore brings
  it back (`reconcile_archive`).
- Mentions are written in the body as `@[Name](member-uuid)`. Only people who see the project can
  be mentioned: a mention of anyone else is IGNORED (the text stays as a plain `@Name`, nobody is
  notified, and the result lists it in `ignored_mentions`).
- A mention notifies its target; a reply notifies the other people in the thread; a person who is
  both gets the mention only; nobody is ever notified of their own comment.
"""

from datetime import UTC, datetime
import re
from typing import Any
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.auth import Actor, rank
from lightwake_domain.enums import NotificationKind, Role, ThreadStatus
from lightwake_domain.errors import ConflictError, ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import (
    Comment,
    CommentThread,
    Document,
    Location,
    Member,
    Part,
    Permit,
    Person,
    Project,
    Shot,
    VoiceBlock,
)
from lightwake_domain.services import access, notifications
from lightwake_domain.services.common import audit, get_project, get_shot_by_code

MAX_BODY = 4000
CANVAS = "canvas"
#: anchor kind -> the model the thread hangs from (all of them belong to one project)
TARGETS: dict[str, Any] = {
    "shot": Shot,
    "location": Location,
    "permit": Permit,
    "part": Part,
    "document": Document,
    "person": Person,
    "voice_block": VoiceBlock,
}
ANCHOR_KINDS = (CANVAS, *TARGETS)
MENTION = re.compile(r"@\[([^\]\n]{1,120})\]\(([0-9a-fA-F-]{36})\)")


# ── mentions ────────────────────────────────────────────────────────────────


def parse_mentions(body: str) -> list[tuple[str, uuid.UUID]]:
    """The `@[Name](uuid)` marks of a body, in order, without repeats."""
    seen: dict[uuid.UUID, str] = {}
    for name, raw in MENTION.findall(body):
        try:
            seen.setdefault(uuid.UUID(raw), name)
        except ValueError:
            continue
    return [(name, member_id) for member_id, name in seen.items()]


def plain_text(body: str) -> str:
    """The body as someone reads it: each mark becomes `@Name`."""
    return MENTION.sub(lambda m: f"@{m.group(1)}", body)


async def _clean_body(
    session: AsyncSession, actor: Actor, project: Project, body: str
) -> tuple[str, list[uuid.UUID], list[str]]:
    """Validates the body; keeps the marks of people who see the project and turns the rest into
    plain `@Name`. Returns (body, mentioned member ids, names ignored)."""
    text = (body or "").strip()
    if not text:
        raise ValidationError("a comment cannot be empty")
    if len(text) > MAX_BODY:
        raise ValidationError("comment too long", max=MAX_BODY)
    allowed = await access.people_with_access(session, actor.workspace_id, project.id)
    mentioned: list[uuid.UUID] = []
    ignored: list[str] = []

    def keep(match: re.Match[str]) -> str:
        try:
            member_id = uuid.UUID(match.group(2))
        except ValueError:
            return f"@{match.group(1)}"
        if member_id in allowed:
            if member_id not in mentioned:
                mentioned.append(member_id)
            return match.group(0)
        if match.group(1) not in ignored:
            ignored.append(match.group(1))
        return f"@{match.group(1)}"

    return MENTION.sub(keep, text), mentioned, ignored


# ── lookups ─────────────────────────────────────────────────────────────────


async def _me(session: AsyncSession, actor: Actor) -> Member:
    actor.read()
    me = await access.member_of(session, actor)
    if me is None:
        raise ForbiddenError("comments belong to a person: this actor has no member")
    return me


async def _thread(
    session: AsyncSession, actor: Actor, thread_id: uuid.UUID
) -> tuple[CommentThread, Project, Role]:
    """The thread and its project, if the actor sees it (a thread of a project they do not see
    does not exist for them)."""
    actor.read()
    thread = await session.get(CommentThread, thread_id)
    if thread is None or thread.workspace_id != actor.workspace_id:
        raise NotFoundError("thread not found")
    role = await access.require_project(
        session, actor, thread.project_id, Role.VIEWER, what="thread"
    )
    project = await session.get(Project, thread.project_id)
    assert project is not None
    return thread, project, role


async def _anchor_label(session: AsyncSession, project: Project, thread: CommentThread) -> str:
    """A short name for the audit trail and notifications: `V2`, `S1`... or the canvas."""
    return await label_of(session, project, thread.anchor_kind, thread.target_id)


async def label_of(
    session: AsyncSession, project: Project, kind: str, target_id: uuid.UUID | None
) -> str:
    if kind == CANVAS or target_id is None:
        return "canvas"
    if kind == "shot":
        row = (
            await session.execute(
                select(Shot.order, Part.order)
                .join(Part, Part.id == Shot.part_id)
                .where(Shot.id == target_id)
            )
        ).first()
        return f"{row[1]}.{row[0]}" if row else "shot"
    model = TARGETS.get(kind)
    row_ = await session.get(model, target_id) if model else None
    for attr in ("name", "entity", "title"):
        if row_ is not None and getattr(row_, attr, None):
            return str(getattr(row_, attr))[:60]
    if kind == "part" and row_ is not None:
        return f"part {row_.order}"
    return kind


async def resolve_target(session: AsyncSession, project: Project, kind: str, ref: str) -> uuid.UUID:
    """The id of the row a sheet talks about, from what the sheet knows: a shot code (`1.2`), a
    place, permit or document by its name, a part by its number, a voice block by its code (`V2`)
    or, for any kind, the row's own id. Only rows of THIS project resolve."""
    if kind not in TARGETS:
        raise ValidationError("this anchor has no row", kind=kind)
    try:
        wanted = uuid.UUID(ref)
    except ValueError:
        wanted = None
    model = TARGETS[kind]
    if wanted is not None:
        found = (
            await session.execute(
                select(model.id).where(model.id == wanted, model.project_id == project.id)
            )
        ).scalar_one_or_none()
    elif kind == "shot":
        found = (await get_shot_by_code(session, project, ref)).id
    else:
        column = {
            "location": Location.name,
            "permit": Permit.entity,
            "document": Document.title,
            "person": Person.name,
        }.get(kind)
        if kind == "part" and ref.isdigit():
            stmt = select(Part.id).where(Part.project_id == project.id, Part.order == int(ref))
        elif kind == "voice_block":
            stmt = (
                select(VoiceBlock.id).where(
                    VoiceBlock.project_id == project.id,
                    VoiceBlock.order == int(ref.lstrip("Vv") or 0),
                )
                if ref.lstrip("Vv").isdigit()
                else None
            )
        elif column is not None:
            stmt = select(model.id).where(model.project_id == project.id, column == ref)
        else:
            stmt = None
        found = (await session.execute(stmt)).scalars().first() if stmt is not None else None
    if found is None:
        raise NotFoundError("the row to comment on does not exist in this project", kind=kind)
    return found


async def _check_anchor(
    session: AsyncSession,
    project: Project,
    kind: str,
    target_id: uuid.UUID | None,
    x: float | None,
    y: float | None,
) -> None:
    if kind not in ANCHOR_KINDS:
        raise ValidationError("unknown anchor", kind=kind, allowed=list(ANCHOR_KINDS))
    if kind == CANVAS:
        if target_id is not None or x is None or y is None:
            raise ValidationError("a canvas thread has a position (x, y) and no target")
        return
    if target_id is None:
        raise ValidationError("this anchor needs a target id", kind=kind)
    model = TARGETS[kind]
    found = (
        await session.execute(
            select(model.id).where(model.id == target_id, model.project_id == project.id)
        )
    ).first()
    if found is None:
        raise NotFoundError("the row to comment on does not exist in this project", kind=kind)


# ── writing ─────────────────────────────────────────────────────────────────


async def create_thread(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    *,
    anchor_kind: str,
    body: str,
    target_id: uuid.UUID | None = None,
    target_ref: str | None = None,
    field: str | None = None,
    canvas_x: float | None = None,
    canvas_y: float | None = None,
) -> dict[str, Any]:
    """Opens a thread with its first comment. Whoever sees the project (viewers included). The row
    is given by `target_id` or, as a sheet knows it, by `target_ref` (shot code, name...)."""
    me = await _me(session, actor)
    project = await get_project(session, actor, ref, need=Role.VIEWER)
    if target_id is None and target_ref and anchor_kind != CANVAS:
        target_id = await resolve_target(session, project, anchor_kind, target_ref)
    await _check_anchor(session, project, anchor_kind, target_id, canvas_x, canvas_y)
    if field is not None and (anchor_kind == CANVAS or not field.strip() or len(field) > 60):
        raise ValidationError("invalid field")
    clean, mentioned, ignored = await _clean_body(session, actor, project, body)
    thread = CommentThread(
        workspace_id=actor.workspace_id,
        project_id=project.id,
        anchor_kind=anchor_kind,
        target_id=target_id,
        field=field.strip() if field else None,
        canvas_x=canvas_x,
        canvas_y=canvas_y,
        status=ThreadStatus.OPEN.value,
        created_by=me.id,
    )
    session.add(thread)
    await session.flush()
    comment = await _add_comment(session, actor, me, thread, clean, mentioned)
    label = await _anchor_label(session, project, thread)
    await _notify(session, actor, project, thread, comment, label, replying=False)
    audit(
        session,
        actor,
        "comment.created",
        f"{project.slug}/{label}",
        thread=thread.id,
        excerpt=plain_text(clean)[:120],
    )
    await live.emit(session, project.id, live.COMMENTS, [thread.id], actor)
    out = await _thread_out(session, actor, thread, [comment])
    out["ignored_mentions"] = ignored
    return out


async def _add_comment(
    session: AsyncSession,
    actor: Actor,
    me: Member,
    thread: CommentThread,
    clean: str,
    mentioned: list[uuid.UUID],
) -> Comment:
    comment = Comment(
        workspace_id=actor.workspace_id,
        thread_id=thread.id,
        author=me.id,
        body=clean,
        mentions=mentioned,
    )
    session.add(comment)
    await session.flush()
    return comment


async def _notify(
    session: AsyncSession,
    actor: Actor,
    project: Project,
    thread: CommentThread,
    comment: Comment,
    label: str,
    *,
    replying: bool,
) -> None:
    allowed = await access.people_with_access(session, actor.workspace_id, project.id)
    payload = {
        "thread_id": str(thread.id),
        "comment_id": str(comment.id),
        "anchor_kind": thread.anchor_kind,
        "target_id": str(thread.target_id) if thread.target_id else None,
        "field": thread.field,
        "label": label,
        "excerpt": plain_text(comment.body)[:200],
    }
    mentioned = [m for m in comment.mentions if m in allowed]
    await notifications.notify(
        session, actor, mentioned, NotificationKind.MENTION, project.id, payload
    )
    if replying:
        before = set(
            (
                await session.execute(
                    select(Comment.author).where(
                        Comment.thread_id == thread.id, Comment.id != comment.id
                    )
                )
            ).scalars()
        )
        if thread.created_by:
            before.add(thread.created_by)
        others = [m for m in before if m and m not in mentioned and m in allowed]
        await notifications.notify(
            session, actor, others, NotificationKind.REPLY, project.id, payload
        )


async def reply(
    session: AsyncSession, actor: Actor, thread_id: uuid.UUID, body: str
) -> dict[str, Any]:
    me = await _me(session, actor)
    thread, project, _ = await _thread(session, actor, thread_id)
    if thread.status == ThreadStatus.RESOLVED:
        raise ConflictError("the thread is resolved: reopen it to reply", status=thread.status)
    if thread.status == ThreadStatus.ARCHIVED:
        raise ConflictError("the thread is archived", status=thread.status)
    clean, mentioned, ignored = await _clean_body(session, actor, project, body)
    comment = await _add_comment(session, actor, me, thread, clean, mentioned)
    thread.updated_at = datetime.now(UTC)
    label = await _anchor_label(session, project, thread)
    await _notify(session, actor, project, thread, comment, label, replying=True)
    audit(
        session,
        actor,
        "comment.created",
        f"{project.slug}/{label}",
        thread=thread.id,
        excerpt=plain_text(clean)[:120],
        reply="yes",
    )
    await live.emit(session, project.id, live.COMMENTS, [thread.id], actor)
    out = await _thread_out(session, actor, thread)
    out["ignored_mentions"] = ignored
    return out


async def _own_comment(
    session: AsyncSession, actor: Actor, comment_id: uuid.UUID
) -> tuple[Comment, CommentThread, Project]:
    me = await _me(session, actor)
    comment = await session.get(Comment, comment_id)
    if comment is None or comment.workspace_id != actor.workspace_id:
        raise NotFoundError("comment not found")
    thread, project, _ = await _thread(session, actor, comment.thread_id)
    if comment.author != me.id:
        raise ForbiddenError("you can only change your own comments")
    if comment.deleted_at is not None:
        raise NotFoundError("comment not found")
    return comment, thread, project


async def edit_comment(
    session: AsyncSession, actor: Actor, comment_id: uuid.UUID, body: str
) -> dict[str, Any]:
    """Only the author. New mentions notify; people already mentioned are not told twice."""
    comment, thread, project = await _own_comment(session, actor, comment_id)
    if thread.status != ThreadStatus.OPEN:
        raise ConflictError("the thread is not open", status=thread.status)
    clean, mentioned, ignored = await _clean_body(session, actor, project, body)
    fresh = [m for m in mentioned if m not in (comment.mentions or [])]
    comment.body = clean
    comment.mentions = mentioned
    comment.edited_at = datetime.now(UTC)
    await session.flush()
    if fresh:
        label = await _anchor_label(session, project, thread)
        stub = Comment(id=comment.id, thread_id=thread.id, body=clean, mentions=fresh)
        await _notify(session, actor, project, thread, stub, label, replying=False)
    audit(session, actor, "comment.edited", project.slug, thread=thread.id)
    await live.emit(session, project.id, live.COMMENTS, [thread.id], actor)
    out = await _thread_out(session, actor, thread)
    out["ignored_mentions"] = ignored
    return out


async def delete_comment(
    session: AsyncSession, actor: Actor, comment_id: uuid.UUID
) -> dict[str, Any]:
    """Soft delete of your own comment: the row stays (the thread keeps its shape) and its text is
    no longer shown."""
    comment, thread, project = await _own_comment(session, actor, comment_id)
    comment.deleted_at = datetime.now(UTC)
    await session.flush()
    audit(session, actor, "comment.deleted", project.slug, thread=thread.id)
    await live.emit(session, project.id, live.COMMENTS, [thread.id], actor)
    return await _thread_out(session, actor, thread)


async def _may_resolve(
    session: AsyncSession, actor: Actor, thread: CommentThread, role: Role
) -> bool:
    if access.sees_everything(actor) or rank(role) >= rank(Role.EDITOR):
        return True
    me = await access.member_of(session, actor)
    return me is not None and thread.created_by == me.id


async def resolve(session: AsyncSession, actor: Actor, thread_id: uuid.UUID) -> dict[str, Any]:
    """The thread's author, an editor of the project or the owner."""
    me = await _me(session, actor)
    thread, project, role = await _thread(session, actor, thread_id)
    if not await _may_resolve(session, actor, thread, role):
        raise ForbiddenError("only the author, an editor or the owner resolves a thread")
    if thread.status == ThreadStatus.ARCHIVED:
        raise ConflictError("the thread is archived", status=thread.status)
    if thread.status != ThreadStatus.RESOLVED:
        thread.status = ThreadStatus.RESOLVED.value
        thread.resolved_by = me.id
        thread.resolved_at = datetime.now(UTC)
        label = await _anchor_label(session, project, thread)
        audit(session, actor, "thread.resolved", f"{project.slug}/{label}", thread=thread.id)
        await session.flush()
        await live.emit(session, project.id, live.COMMENTS, [thread.id], actor)
    return await _thread_out(session, actor, thread)


async def reopen(session: AsyncSession, actor: Actor, thread_id: uuid.UUID) -> dict[str, Any]:
    await _me(session, actor)
    thread, project, role = await _thread(session, actor, thread_id)
    if not await _may_resolve(session, actor, thread, role):
        raise ForbiddenError("only the author, an editor or the owner reopens a thread")
    if thread.status == ThreadStatus.ARCHIVED:
        raise ConflictError("the thread is archived", status=thread.status)
    if thread.status == ThreadStatus.RESOLVED:
        thread.status = ThreadStatus.OPEN.value
        thread.resolved_by = None
        thread.resolved_at = None
        label = await _anchor_label(session, project, thread)
        audit(session, actor, "thread.reopened", f"{project.slug}/{label}", thread=thread.id)
        await session.flush()
        await live.emit(session, project.id, live.COMMENTS, [thread.id], actor)
    return await _thread_out(session, actor, thread)


# ── archive on delete, restore ──────────────────────────────────────────────


async def archive_targets(
    session: AsyncSession, project_id: uuid.UUID, kind: str, target_ids: list[uuid.UUID]
) -> int:
    """The row a thread hangs from is going away: keep the thread, mark it archived (and what it
    was, to bring it back). Never blocks the delete. Returns how many threads were archived."""
    if not target_ids:
        return 0
    now = datetime.now(UTC)
    result = await session.execute(
        update(CommentThread)
        .where(
            CommentThread.project_id == project_id,
            CommentThread.anchor_kind == kind,
            CommentThread.target_id.in_(target_ids),
            CommentThread.status != ThreadStatus.ARCHIVED.value,
        )
        .values(
            prev_status=CommentThread.status, status=ThreadStatus.ARCHIVED.value, archived_at=now
        )
    )
    return result.rowcount or 0  # ty: ignore[missing-attribute]


async def reconcile_archive(session: AsyncSession, project_id: uuid.UUID) -> dict[str, int]:
    """After a restore (rows deleted and re-created by id with Core statements): a thread whose row
    is gone is archived, an archived one whose row is back returns to what it was."""
    archived = restored = 0
    threads = list(
        (
            await session.execute(
                select(CommentThread).where(
                    CommentThread.project_id == project_id, CommentThread.anchor_kind != CANVAS
                )
            )
        ).scalars()
    )
    alive: dict[str, set[uuid.UUID]] = {}
    for kind, model in TARGETS.items():
        if any(t.anchor_kind == kind for t in threads):
            alive[kind] = set(
                (
                    await session.execute(select(model.id).where(model.project_id == project_id))
                ).scalars()
            )
    for t in threads:
        present = t.target_id in alive.get(t.anchor_kind, set())
        if not present and t.status != ThreadStatus.ARCHIVED:
            t.prev_status, t.status, t.archived_at = (
                t.status,
                ThreadStatus.ARCHIVED.value,
                datetime.now(UTC),
            )
            archived += 1
        elif present and t.status == ThreadStatus.ARCHIVED:
            t.status = t.prev_status or ThreadStatus.OPEN.value
            t.prev_status, t.archived_at = None, None
            restored += 1
    await session.flush()
    return {"archived": archived, "restored": restored}


# ── reading ─────────────────────────────────────────────────────────────────


def _comment_out(c: Comment, members: dict[uuid.UUID, Member]) -> dict[str, Any]:
    author = members.get(c.author) if c.author else None
    gone = c.deleted_at is not None
    return {
        "id": str(c.id),
        "author": {"member_id": str(author.id), "name": notifications.display_name(author)}
        if author
        else None,
        "author_name": notifications.display_name(author) if author else c.author_name,
        "body": None if gone else c.body,
        "text": None if gone else plain_text(c.body),
        "mentions": [] if gone else [str(m) for m in (c.mentions or [])],
        "deleted": gone,
        "edited_at": c.edited_at.isoformat() if c.edited_at else None,
        "created_at": c.created_at.isoformat(),
    }


async def _members(session: AsyncSession, actor: Actor) -> dict[uuid.UUID, Member]:
    return {
        m.id: m
        for m in (
            await session.execute(select(Member).where(Member.workspace_id == actor.workspace_id))
        ).scalars()
    }


async def _thread_out(
    session: AsyncSession,
    actor: Actor,
    thread: CommentThread,
    comments: list[Comment] | None = None,
    *,
    members: dict[uuid.UUID, Member] | None = None,
) -> dict[str, Any]:
    members = members or await _members(session, actor)
    await session.refresh(thread)
    for c in comments or []:
        await session.refresh(c)
    if comments is None:
        comments = list(
            (
                await session.execute(
                    select(Comment)
                    .where(Comment.thread_id == thread.id)
                    .order_by(Comment.created_at, Comment.id)
                )
            ).scalars()
        )
    labels = await anchor_labels(session, [thread])
    return _thread_dict(thread, comments, members, labels)


async def anchor_labels(
    session: AsyncSession, threads: list[CommentThread]
) -> dict[tuple[str, uuid.UUID], str]:
    """A short name for each row the threads hang from (`1.2` for a shot, the name of a place...),
    in one query per kind. A row that no longer exists has none (the thread is archived)."""
    wanted: dict[str, set[uuid.UUID]] = {}
    for t in threads:
        if t.target_id and t.anchor_kind in TARGETS:
            wanted.setdefault(t.anchor_kind, set()).add(t.target_id)
    out: dict[tuple[str, uuid.UUID], str] = {}
    for kind, ids in wanted.items():
        model = TARGETS[kind]
        if kind == "shot":
            rows = await session.execute(
                select(Shot.id, Part.order, Shot.order)
                .join(Part, Part.id == Shot.part_id)
                .where(Shot.id.in_(ids))
            )
            for sid, part_order, shot_order in rows:
                out[(kind, sid)] = f"{part_order}.{shot_order}"
        elif kind == "part":
            for pid, order in await session.execute(
                select(Part.id, Part.order).where(Part.id.in_(ids))
            ):
                out[(kind, pid)] = str(order)
        elif kind == "voice_block":
            for vid, order in await session.execute(
                select(VoiceBlock.id, VoiceBlock.order).where(VoiceBlock.id.in_(ids))
            ):
                out[(kind, vid)] = f"V{order}"
        else:
            column = {
                "location": Location.name,
                "permit": Permit.entity,
                "document": Document.title,
                "person": Person.name,
            }[kind]
            for rid, name in await session.execute(
                select(model.id, column).where(model.id.in_(ids))
            ):
                out[(kind, rid)] = str(name)[:80]
    return out


def _thread_dict(
    thread: CommentThread,
    comments: list[Comment],
    members: dict[uuid.UUID, Member],
    labels: dict[tuple[str, uuid.UUID], str] | None = None,
) -> dict[str, Any]:
    creator = members.get(thread.created_by) if thread.created_by else None
    resolver = members.get(thread.resolved_by) if thread.resolved_by else None
    return {
        "id": str(thread.id),
        "project_id": str(thread.project_id),
        "anchor": {
            "kind": thread.anchor_kind,
            "target_id": str(thread.target_id) if thread.target_id else None,
            "label": (labels or {}).get((thread.anchor_kind, thread.target_id))
            if thread.target_id
            else None,
            "field": thread.field,
            "x": float(thread.canvas_x) if thread.canvas_x is not None else None,
            "y": float(thread.canvas_y) if thread.canvas_y is not None else None,
        },
        "status": thread.status,
        "created_by_name": notifications.display_name(creator)
        if creator
        else thread.created_by_name,
        "resolved_by_name": notifications.display_name(resolver)
        if resolver
        else thread.resolved_by_name,
        "created_by": {"member_id": str(creator.id), "name": notifications.display_name(creator)}
        if creator
        else None,
        "resolved_by": {
            "member_id": str(resolver.id),
            "name": notifications.display_name(resolver),
        }
        if resolver
        else None,
        "resolved_at": thread.resolved_at.isoformat() if thread.resolved_at else None,
        "archived_at": thread.archived_at.isoformat() if thread.archived_at else None,
        "created_at": thread.created_at.isoformat(),
        "updated_at": thread.updated_at.isoformat(),
        "comments": [_comment_out(c, members) for c in comments],
    }


async def require_in_project(
    session: AsyncSession, actor: Actor, ref: str, thread_id: uuid.UUID
) -> None:
    """The thread must belong to the project in the URL: a thread of another project looks like
    one that does not exist."""
    project = await get_project(session, actor, ref, need=Role.VIEWER)
    thread = await session.get(CommentThread, thread_id)
    if thread is None or thread.project_id != project.id:
        raise NotFoundError("thread not found")


async def require_comment_in_project(
    session: AsyncSession, actor: Actor, ref: str, comment_id: uuid.UUID
) -> None:
    comment = await session.get(Comment, comment_id)
    if comment is None:
        raise NotFoundError("comment not found")
    await require_in_project(session, actor, ref, comment.thread_id)


async def get_thread(session: AsyncSession, actor: Actor, thread_id: uuid.UUID) -> dict[str, Any]:
    thread, _, _ = await _thread(session, actor, thread_id)
    await notifications.mark_thread_read(session, actor, thread.id)
    return await _thread_out(session, actor, thread)


async def list_threads(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    *,
    status: str | None = None,
    anchor_kind: str | None = None,
    target_id: uuid.UUID | None = None,
    target_ref: str | None = None,
    mine: bool = False,
    mentions_me: bool = False,
) -> list[dict[str, Any]]:
    """The project's threads with their comments, newest activity first. `mine`: threads you
    opened. `mentions_me`: threads where someone mentioned you. Each carries `unread`, whether you
    have an unread mention or reply in it."""
    actor.read()
    project = await get_project(session, actor, ref, need=Role.VIEWER)
    stmt = select(CommentThread).where(CommentThread.project_id == project.id)
    if status is not None:
        if status not in {s.value for s in ThreadStatus}:
            raise ValidationError("unknown status", status=status)
        stmt = stmt.where(CommentThread.status == status)
    if anchor_kind is not None:
        stmt = stmt.where(CommentThread.anchor_kind == anchor_kind)
    if target_id is None and target_ref and anchor_kind in TARGETS:
        try:
            target_id = await resolve_target(session, project, anchor_kind, target_ref)
        except NotFoundError:
            return []
    if target_id is not None:
        stmt = stmt.where(CommentThread.target_id == target_id)
    me = await access.member_of(session, actor)
    if mine:
        stmt = stmt.where(CommentThread.created_by == (me.id if me else None))
    if mentions_me:
        mentioned = select(Comment.thread_id).where(
            Comment.mentions.contains([me.id if me else uuid.UUID(int=0)]),
            Comment.deleted_at.is_(None),
        )
        stmt = stmt.where(CommentThread.id.in_(mentioned))
    threads = list(
        (await session.execute(stmt.order_by(CommentThread.updated_at.desc()))).scalars()
    )
    by_thread: dict[uuid.UUID, list[Comment]] = {}
    if threads:
        for c in (
            await session.execute(
                select(Comment)
                .where(Comment.thread_id.in_([t.id for t in threads]))
                .order_by(Comment.created_at, Comment.id)
            )
        ).scalars():
            by_thread.setdefault(c.thread_id, []).append(c)
    members = await _members(session, actor)
    labels = await anchor_labels(session, threads)
    unread = await notifications.unread_threads(session, actor, project.id)
    out = []
    for t in threads:
        d = _thread_dict(t, by_thread.get(t.id, []), members, labels)
        d["unread"] = str(t.id) in unread
        d["mentions_me"] = bool(me) and any(
            me.id in (c.mentions or []) for c in by_thread.get(t.id, []) if not c.deleted_at
        )
        out.append(d)
    return out


async def counts(session: AsyncSession, actor: Actor, ref: str) -> dict[str, Any]:
    """Per target (`<kind>:<target id>`, or `canvas`): how many open and resolved threads, for the
    pins and the sheet markers, plus the totals the panel shows in its chips."""
    actor.read()
    project = await get_project(session, actor, ref, need=Role.VIEWER)
    rows = (
        await session.execute(
            select(
                CommentThread.anchor_kind,
                CommentThread.target_id,
                CommentThread.status,
                func.count(),
            )
            .where(CommentThread.project_id == project.id)
            .group_by(CommentThread.anchor_kind, CommentThread.target_id, CommentThread.status)
        )
    ).all()
    per: dict[str, dict[str, int]] = {}
    for kind, target, status, n in rows:
        key = f"{kind}:{target}" if target else kind
        per.setdefault(key, {"open": 0, "resolved": 0, "archived": 0})[status] += n
    me = await access.member_of(session, actor)
    mine = 0
    mentions = 0
    if me is not None:
        mine = (
            await session.execute(
                select(func.count())
                .select_from(CommentThread)
                .where(
                    CommentThread.project_id == project.id,
                    CommentThread.created_by == me.id,
                    CommentThread.status == ThreadStatus.OPEN.value,
                )
            )
        ).scalar_one()
        mentions = (
            await session.execute(
                select(func.count(func.distinct(Comment.thread_id)))
                .select_from(Comment)
                .join(CommentThread, CommentThread.id == Comment.thread_id)
                .where(
                    CommentThread.project_id == project.id,
                    CommentThread.status == ThreadStatus.OPEN.value,
                    Comment.mentions.contains([me.id]),
                    Comment.deleted_at.is_(None),
                )
            )
        ).scalar_one()
    return {
        "targets": per,
        "open": sum(v["open"] for v in per.values()),
        "resolved": sum(v["resolved"] for v in per.values()),
        "archived": sum(v["archived"] for v in per.values()),
        "mine": mine,
        "mentions": mentions,
        "unread": len(await notifications.unread_threads(session, actor, project.id)),
    }
