# SPDX-License-Identifier: AGPL-3.0-or-later
"""Comment threads inside the project exchange document (ADR-038 v2, exchange format 2).

The discussion travels with the project when it is exported (`export_threads`, switched on by
`exchange.export_project(include_comments=True)`) and comes back with `import_threads` (also run by
`exchange.import_project`).

Document shape (`doc["people"]` and `doc["threads"]`):

- `people`: `{"key": "p1", "name", "email"}`. Authors, creators, resolvers and mentioned people are
  referred to by `key`. The email is written only when the exporting actor is an effective editor
  of the project (a viewer gets names): the email is what an import uses to find the same person.
- `threads`: `{"id", "anchor", "status", "prev_status", "created_by", "created_at", "resolved_by",
  "resolved_at", "archived_at", "comments"}`. The anchor is `{"kind", "id", "key", "external_key",
  "label", "field", "x", "y"}`: `id` is the exported row's id in the same document and `key` its
  stable key (shot code, part number, voice code, name of a place, permit, document or person), so
  the import finds the row in the target project by key, never by id.
- `comments`: `{"id", "author", "body", "mentions", "created_at", "edited_at", "deleted"}`. The body
  keeps its mentions as `@[Name](person key)`. A deleted comment is exported as a tombstone: no
  body, no mentions, only who and when.

Import rules:

- Authors and resolvers map to the member of THIS workspace with the same email (case-insensitive).
  With no email or no such member the person stays a plain display name. No account is ever
  created and no access granted.
- A mention stays a mention only if its email maps to a member who sees the target project;
  otherwise it becomes plain `@Name`.
- Rows are inserted directly (no notifications, no per-thread events, nobody is mentioned by an
  import). Ids derive from the source id and the target project (`uuid5`), so running the same
  import again changes nothing. A thread already in this project under its source id is skipped,
  so importing a document into the project it came from adds nothing.
- A thread whose row is not in the target project (or that was archived in the source) arrives
  archived, with the status it had in `prev_status`, instead of failing.
"""

from datetime import UTC, datetime
import re
from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.auth import Actor, rank
from lightwake_domain.enums import Role, ThreadStatus
from lightwake_domain.errors import ValidationError
from lightwake_domain.persistence.models import (
    Comment,
    CommentThread,
    Member,
    Person,
    Project,
    Shot,
)
from lightwake_domain.services import access, comments, notifications
from lightwake_domain.services.common import audit, get_project

#: exchange documents this module reads (older ones simply have no `threads`)
FORMATS = ("lightwake/1", "lightwake/2")
MAX_THREADS = 2000
MAX_COMMENTS = 20000
_NAMESPACE = uuid.UUID("5f0c2b1e-6a63-4d0e-9b57-7d2f8a1c4e10")
_MARK = re.compile(r"@\[([^\]\n]{1,120})\]\(([^)\n]{1,64})\)")
_STATUSES = {s.value for s in ThreadStatus}


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _when(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        parsed = datetime.fromisoformat(str(value))
    except ValueError:
        return None
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def _text(value: Any, limit: int) -> str | None:
    return value.strip()[:limit] if isinstance(value, str) and value.strip() else None


# ── export ──────────────────────────────────────────────────────────────────


async def export_threads(
    session: AsyncSession,
    actor: Actor,
    project: Project,
    keys: dict[tuple[str, uuid.UUID], dict[str, Any]],
) -> dict[str, Any]:
    """`{"people": [...], "threads": [...]}` of the project. `keys` maps (kind, row id) to
    `{"key", "external_key"}` for the rows the document already lists."""
    pid = project.id
    role = await access.project_role(session, actor, pid)
    with_email = role is not None and rank(role) >= rank(Role.EDITOR)
    threads = list(
        (
            await session.execute(
                select(CommentThread)
                .where(CommentThread.project_id == pid)
                .order_by(CommentThread.created_at, CommentThread.id)
            )
        ).scalars()
    )
    if not threads:
        return {"people": [], "threads": []}
    by_thread: dict[uuid.UUID, list[Comment]] = {t.id: [] for t in threads}
    for c in (
        await session.execute(
            select(Comment)
            .where(Comment.thread_id.in_(list(by_thread)))
            .order_by(Comment.created_at, Comment.id)
        )
    ).scalars():
        by_thread[c.thread_id].append(c)
    members = {
        m.id: m
        for m in (
            await session.execute(select(Member).where(Member.workspace_id == actor.workspace_id))
        ).scalars()
    }
    person_ids = {
        t.target_id for t in threads if t.anchor_kind == "person" and t.target_id is not None
    }
    if person_ids:
        for row in (
            await session.execute(
                select(Person.id, Person.name).where(
                    Person.project_id == pid, Person.id.in_(person_ids)
                )
            )
        ).all():
            keys[("person", row[0])] = {"key": row[1], "external_key": None}

    people: dict[uuid.UUID, dict[str, Any]] = {}

    def person(member_id: uuid.UUID | None, fallback: str | None) -> str | None:
        member = members.get(member_id) if member_id else None
        if member is None:
            return None if not fallback else _named(fallback)
        if member.id not in people:
            people[member.id] = {
                "key": f"p{len(people) + 1}",
                "name": notifications.display_name(member),
                "email": member.email if with_email else None,
            }
        return str(people[member.id]["key"])

    named: dict[str, dict[str, Any]] = {}

    def _named(name: str) -> str:
        if name not in named:
            named[name] = {"key": f"n{len(named) + 1}", "name": name, "email": None}
        return str(named[name]["key"])

    def body_of(c: Comment) -> str:
        def swap(match: re.Match[str]) -> str:
            try:
                member_id = uuid.UUID(match.group(2))
            except ValueError:
                return f"@{match.group(1)}"
            key = person(member_id, None) if member_id in members else None
            return f"@[{match.group(1)}]({key})" if key else f"@{match.group(1)}"

        return _MARK.sub(swap, c.body)

    out: list[dict[str, Any]] = []
    for t in threads:
        info = keys.get((t.anchor_kind, t.target_id)) if t.target_id else None
        archived = t.status == ThreadStatus.ARCHIVED.value
        out.append(
            {
                "id": str(t.id),
                "anchor": {
                    "kind": t.anchor_kind,
                    "id": str(t.target_id) if t.target_id else None,
                    "key": info["key"] if info else None,
                    "external_key": info["external_key"] if info else None,
                    "label": info["key"] if info else None,
                    "field": t.field,
                    "x": float(t.canvas_x) if t.canvas_x is not None else None,
                    "y": float(t.canvas_y) if t.canvas_y is not None else None,
                },
                "status": t.status,
                "prev_status": t.prev_status if archived else None,
                "created_by": person(t.created_by, t.created_by_name),
                "created_at": _iso(t.created_at),
                "resolved_by": person(t.resolved_by, t.resolved_by_name),
                "resolved_at": _iso(t.resolved_at),
                "archived_at": _iso(t.archived_at),
                "comments": [
                    {
                        "id": str(c.id),
                        "author": person(c.author, c.author_name),
                        "body": None if c.deleted_at else body_of(c),
                        "mentions": []
                        if c.deleted_at
                        else [
                            k for m in (c.mentions or []) if m in members if (k := person(m, None))
                        ],
                        "created_at": _iso(c.created_at),
                        "edited_at": _iso(c.edited_at),
                        "deleted": c.deleted_at is not None,
                    }
                    for c in by_thread[t.id]
                ],
            }
        )
    return {"people": [*people.values(), *named.values()], "threads": out}


# ── import ──────────────────────────────────────────────────────────────────


async def _resolve(
    session: AsyncSession, project: Project, anchor: dict[str, Any]
) -> uuid.UUID | None:
    kind = anchor.get("kind")
    if kind not in comments.TARGETS:
        return None
    if kind == "shot" and anchor.get("external_key"):
        found = (
            (
                await session.execute(
                    select(Shot.id).where(
                        Shot.project_id == project.id, Shot.external_key == anchor["external_key"]
                    )
                )
            )
            .scalars()
            .first()
        )
        if found is not None:
            return found
    key = anchor.get("key")
    if not isinstance(key, str) or not key:
        return None
    try:
        return await comments.resolve_target(session, project, str(kind), key)
    except Exception:
        return None


async def import_threads(
    session: AsyncSession, actor: Actor, ref: str, doc: dict[str, Any]
) -> dict[str, int]:
    """Adds the document's threads and comments to the project. Idempotent. Returns counts."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    report = {"threads": 0, "comments": 0, "archived": 0, "skipped": 0}
    fmt = doc.get("format")
    if fmt is not None and fmt not in FORMATS:
        raise ValidationError("unknown exchange format", format=str(fmt))
    threads = doc.get("threads") or []
    if not isinstance(threads, list) or not threads:
        return report
    if len(threads) > MAX_THREADS:
        raise ValidationError("too many threads", max=MAX_THREADS)
    if sum(len(t.get("comments") or []) for t in threads if isinstance(t, dict)) > MAX_COMMENTS:
        raise ValidationError("too many comments", max=MAX_COMMENTS)

    by_email = {
        m.email.strip().lower(): m
        for m in (
            await session.execute(select(Member).where(Member.workspace_id == actor.workspace_id))
        ).scalars()
    }
    allowed = await access.people_with_access(session, actor.workspace_id, project.id)
    people = {
        p["key"]: p for p in (doc.get("people") or []) if isinstance(p, dict) and p.get("key")
    }

    def member_of(key: Any) -> Member | None:
        info = people.get(key) if isinstance(key, str) else None
        email = _text(info.get("email"), 320) if info else None
        return by_email.get(email.lower()) if email else None

    def name_of(key: Any) -> str | None:
        info = people.get(key) if isinstance(key, str) else None
        return _text(info.get("name"), 200) if info else None

    def clean_body(raw: str, member_ids: list[uuid.UUID]) -> str:
        def swap(match: re.Match[str]) -> str:
            who = member_of(match.group(2))
            if who is not None and who.id in allowed:
                if who.id not in member_ids:
                    member_ids.append(who.id)
                return f"@[{match.group(1)}]({who.id})"
            return f"@{match.group(1)}"

        return _MARK.sub(swap, raw)

    have_threads = set(
        (
            await session.execute(
                select(CommentThread.id).where(CommentThread.project_id == project.id)
            )
        ).scalars()
    )
    now = datetime.now(UTC)
    new_ids: list[uuid.UUID] = []
    for raw in threads:
        if not isinstance(raw, dict) or not raw.get("id"):
            report["skipped"] += 1
            continue
        source = str(raw["id"])
        try:
            if uuid.UUID(source) in have_threads:  # the thread's own project: nothing to add
                report["skipped"] += 1
                continue
        except ValueError:
            pass
        thread_id = uuid.uuid5(_NAMESPACE, f"{project.id}:{source}")
        if thread_id in have_threads:
            report["skipped"] += 1
            continue
        anchor = raw.get("anchor") if isinstance(raw.get("anchor"), dict) else {}
        kind = str(anchor.get("kind") or "")
        if kind != comments.CANVAS and kind not in comments.TARGETS:
            report["skipped"] += 1
            continue
        status = raw.get("status") if raw.get("status") in _STATUSES else "open"
        prev = raw.get("prev_status") if raw.get("prev_status") in ("open", "resolved") else None
        archived_at = _when(raw.get("archived_at"))
        x, y = anchor.get("x"), anchor.get("y")
        target: uuid.UUID | None = None
        if kind == comments.CANVAS:
            if not isinstance(x, int | float) or not isinstance(y, int | float):
                report["skipped"] += 1
                continue
        else:
            target = await _resolve(session, project, anchor)
            if target is None and status != ThreadStatus.ARCHIVED.value:
                prev, status, archived_at = status, ThreadStatus.ARCHIVED.value, now
            elif target is None:
                prev = prev or "open"
        if status == ThreadStatus.ARCHIVED.value:
            archived_at = archived_at or now
            prev = prev or "open"
        else:
            prev, archived_at = None, None
        field = _text(anchor.get("field"), 60) if kind != comments.CANVAS else None
        creator, resolver = member_of(raw.get("created_by")), member_of(raw.get("resolved_by"))
        session.add(
            CommentThread(
                id=thread_id,
                workspace_id=actor.workspace_id,
                project_id=project.id,
                anchor_kind=kind,
                target_id=target,
                field=field,
                canvas_x=x if kind == comments.CANVAS else None,
                canvas_y=y if kind == comments.CANVAS else None,
                status=status,
                prev_status=prev,
                created_by=creator.id if creator else None,
                created_by_name=None if creator else name_of(raw.get("created_by")),
                resolved_by=resolver.id if resolver else None,
                resolved_by_name=None if resolver else name_of(raw.get("resolved_by")),
                resolved_at=_when(raw.get("resolved_at")),
                archived_at=archived_at,
                created_at=_when(raw.get("created_at")) or now,
            )
        )
        await session.flush()
        have_threads.add(thread_id)
        new_ids.append(thread_id)
        report["threads"] += 1
        report["archived"] += status == ThreadStatus.ARCHIVED.value
        for item in raw.get("comments") or []:
            if not isinstance(item, dict) or not item.get("id"):
                continue
            deleted = bool(item.get("deleted"))
            body = "" if deleted else (item.get("body") or "")
            if not deleted and (not isinstance(body, str) or not body.strip()):
                continue
            mentioned: list[uuid.UUID] = []
            text = "" if deleted else clean_body(body.strip()[: comments.MAX_BODY * 2], mentioned)
            author = member_of(item.get("author"))
            created = _when(item.get("created_at")) or now
            session.add(
                Comment(
                    id=uuid.uuid5(_NAMESPACE, f"{project.id}:{source}:{item['id']}"),
                    workspace_id=actor.workspace_id,
                    thread_id=thread_id,
                    author=author.id if author else None,
                    author_name=None if author else name_of(item.get("author")),
                    body=text[: comments.MAX_BODY * 2],
                    mentions=mentioned,
                    created_at=created,
                    edited_at=_when(item.get("edited_at")),
                    deleted_at=(_when(item.get("edited_at")) or created) if deleted else None,
                )
            )
            report["comments"] += 1
    await session.flush()
    if new_ids:
        audit(
            session,
            actor,
            "comments.imported",
            project.slug,
            threads=report["threads"],
            comments=report["comments"],
        )
        await live.emit(session, project.id, live.COMMENTS, new_ids, actor)
    return report
