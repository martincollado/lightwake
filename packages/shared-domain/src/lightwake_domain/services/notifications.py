# SPDX-License-Identifier: AGPL-3.0-or-later
"""Notifications (ADR-038 v2, DESIGN.md §6g): one row per person and event, the bell's list, the
unread count, per-kind preferences and the 90-day retention.

- `notify` is how a member's action creates rows. It never notifies the actor, honours each person's
  in-app preference (an approval request ignores it: it always arrives), and tells that person's
  live sockets at commit (`live.emit_notification`) so the bell updates without a refresh.
- `broadcast` is the other way, and only for the operator's kinds (`OPERATOR_KINDS`): a notice or
  a support reply written by whoever runs the instance (Cloud's console), with the owner session.
  Those always arrive in the app and are not a preference.
- Everything that READS notifications filters on `recipient == the actor's member`. Row-level
  security isolates workspaces, not people, so this filter is the whole privacy of the bell.
- A notification that names a project is hidden once its reader loses access to that project (its
  excerpt is project data), through `access.project_filter`.
- Email: `deliver_by_email` queues a `send_email` job for a person who turned `email` on for that
  kind, and only when the instance has an SMTP server configured (`mail.enabled`). The worker sends
  it, out of the request, re-checking the preference and the person's access when it runs.
"""

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any, cast
import uuid

from sqlalchemy import delete, func, insert, literal, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import NotificationKind, Role
from lightwake_domain.errors import ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import (
    Member,
    Notification,
    NotificationPref,
    Project,
)
from lightwake_domain.services import access, mail_outbox

RETENTION_DAYS = 90
MAX_PAGE = 100
DEFAULT_PAGE = 30
#: these always arrive in the app: the owner has to see a request to be able to decide it
ALWAYS_IN_APP = frozenset(
    {
        NotificationKind.APPROVAL_REQUEST,
        NotificationKind.ANNOUNCEMENT,
        NotificationKind.SUPPORT_REPLY,
    }
)
#: written by the operator through `broadcast`, never by `notify`; not offered as a preference
OPERATOR_KINDS = frozenset({NotificationKind.ANNOUNCEMENT, NotificationKind.SUPPORT_REPLY})
#: what a notice carries, in every interface language (the operator writes both)
BROADCAST_LOCALES = ("es", "en")
BROADCAST_SEVERITIES = ("info", "warn", "critical")
MAX_BROADCAST_TITLE = 200
MAX_BROADCAST_BODY = 2000
MAX_BROADCAST_HREF = 300
FILTERS = {
    "all": None,
    "mentions": (NotificationKind.MENTION.value,),
    "approvals": (
        NotificationKind.APPROVAL_REQUEST.value,
        NotificationKind.APPROVAL_RESULT.value,
    ),
}


def display_name(member: Member | None) -> str:
    """What to call a person: their name, else the part of the email before the @."""
    if member is None:
        return ""
    return member.name or member.email.split("@", 1)[0]


async def deliver_by_email(
    session: AsyncSession, notification: Notification, member: Member
) -> None:
    """Queues the email for this notification. Called only for a person who turned `email` on for
    this kind; does nothing (and writes nothing) when the instance has no SMTP configured."""
    await mail_outbox.queue_notification(session, notification)


async def _prefs(
    session: AsyncSession, member_ids: Iterable[uuid.UUID]
) -> dict[tuple[uuid.UUID, str], NotificationPref]:
    ids = list(member_ids)
    if not ids:
        return {}
    rows = (
        await session.execute(select(NotificationPref).where(NotificationPref.member_id.in_(ids)))
    ).scalars()
    return {(r.member_id, r.kind): r for r in rows}


async def notify(
    session: AsyncSession,
    actor: Actor,
    recipients: Iterable[uuid.UUID],
    kind: NotificationKind | str,
    project_id: uuid.UUID | None,
    payload: dict[str, Any],
    *,
    include_self: bool = False,
) -> list[Notification]:
    """Creates one notification per recipient (members.id) and tells their live sockets. Skips the
    actor's own member (unless `include_self`) and anyone who switched this kind off in the app.
    Returns the rows created."""
    kind = NotificationKind(kind)
    me = await access.member_of(session, actor)
    wanted = list(dict.fromkeys(recipients))
    if me is not None and not include_self:
        wanted = [r for r in wanted if r != me.id]
    if not wanted:
        return []
    known = set(
        (
            await session.execute(
                select(Member.id).where(
                    Member.workspace_id == actor.workspace_id, Member.id.in_(wanted)
                )
            )
        ).scalars()
    )
    prefs = await _prefs(session, wanted)
    created: list[Notification] = []
    for member_id in wanted:
        if member_id not in known:
            continue
        pref = prefs.get((member_id, kind.value))
        if pref is not None and not pref.in_app and kind not in ALWAYS_IN_APP:
            continue
        row = Notification(
            workspace_id=actor.workspace_id,
            recipient=member_id,
            kind=kind.value,
            project_id=project_id,
            payload={**payload, "by": str(me.id) if me else None},
        )
        session.add(row)
        created.append(row)
    await session.flush()
    for row in created:
        await live.emit_notification(session, actor, row.recipient, row.id, project_id)
        pref = prefs.get((row.recipient, kind.value))
        if pref is not None and pref.email:
            member = await session.get(Member, row.recipient)
            if member is not None:
                await deliver_by_email(session, row, member)
    return created


# ── the operator's notices ──────────────────────────────────────────────────


def _bilingual(payload: dict[str, Any], key: str, limit: int, *, required: bool) -> dict[str, str]:
    raw = payload.get(key)
    if raw is None and not required:
        return {}
    if not isinstance(raw, dict):
        raise ValidationError(f"{key} is a text per language", field=key)
    out: dict[str, str] = {}
    for locale in BROADCAST_LOCALES:
        text = raw.get(locale)
        text = text.strip() if isinstance(text, str) else ""
        if not text:
            raise ValidationError(f"{key} needs every language", field=key, locale=locale)
        if len(text) > limit:
            raise ValidationError(f"{key} is longer than {limit}", field=key, limit=limit)
        out[locale] = text
    return out


def broadcast_payload(kind: NotificationKind, payload: dict[str, Any]) -> dict[str, Any]:
    """What a broadcast row carries, checked and trimmed to the fields the bell reads.

    - `announcement`: `title` and `body` in every language, `severity`, optional `href` (a path of
      the studio, never a full URL).
    - `support_reply`: `ticket_id` and the ticket's `subject` as the person wrote it; the bell words
      the rest from its own catalogue.
    """
    href = payload.get("href")
    if href is not None and (
        not isinstance(href, str)
        or not href.startswith("/")
        or href.startswith("//")
        or len(href) > MAX_BROADCAST_HREF
    ):
        raise ValidationError("href is a path of the studio", field="href")
    if kind == NotificationKind.ANNOUNCEMENT:
        severity = payload.get("severity", "info")
        if severity not in BROADCAST_SEVERITIES:
            raise ValidationError(
                f"severity is one of {', '.join(BROADCAST_SEVERITIES)}", field="severity"
            )
        out: dict[str, Any] = {
            "title": _bilingual(payload, "title", MAX_BROADCAST_TITLE, required=True),
            "body": _bilingual(payload, "body", MAX_BROADCAST_BODY, required=True),
            "severity": severity,
        }
    elif kind == NotificationKind.SUPPORT_REPLY:
        try:
            ticket = str(uuid.UUID(str(payload.get("ticket_id"))))
        except ValueError as exc:
            raise ValidationError("ticket_id is a ticket id", field="ticket_id") from exc
        subject = payload.get("subject")
        subject = subject.strip() if isinstance(subject, str) else ""
        if not subject or len(subject) > MAX_BROADCAST_TITLE:
            raise ValidationError("subject is the ticket's subject", field="subject")
        out = {"ticket_id": ticket, "subject": subject}
    else:
        raise ValidationError("only the operator's kinds are broadcast", kind=kind.value)
    if href is not None:
        out["href"] = href
    return out


async def broadcast(
    session: AsyncSession,
    *,
    kind: NotificationKind | str,
    reference: str,
    payload: dict[str, Any],
    workspace_id: uuid.UUID | None = None,
    user_id: str | None = None,
) -> int:
    """Writes one bell row per membership the audience matches, in ONE statement, and returns how
    many it wrote: all of them or none, never a half-sent notice to resume.

    For the instance's operator (Cloud's console), with the OWNER session: no workspace scope, the
    audience crosses workspaces. Narrow it with `workspace_id` (one workspace) and/or `user_id`
    (one person: in every workspace they belong to, or in `workspace_id` only). Neither means
    everybody. A person in three workspaces gets three rows, one per bell, read separately.

    `reference` is the idempotency key (`announcement:<id>`, `support_reply:<message id>`), stored
    as `payload.ref`: calling again with the same reference writes nothing for the memberships that
    already have it. There is no live push: the bell polls every minute and on focus.
    """
    kind = NotificationKind(kind)
    if kind not in OPERATOR_KINDS:
        raise ValidationError("only the operator's kinds are broadcast", kind=kind.value)
    reference = reference.strip()
    if not reference or len(reference) > 120:
        raise ValidationError("reference is the idempotency key", field="reference")
    body = {**broadcast_payload(kind, payload), "ref": reference}

    existing = select(Notification.id).where(
        Notification.recipient == Member.id,
        Notification.kind == kind.value,
        Notification.payload["ref"].astext == reference,
    )
    # `id` has a Python-side default only, which an INSERT ... SELECT does not run: mint it here.
    audience = select(
        func.gen_random_uuid(),
        Member.workspace_id,
        Member.id,
        literal(kind.value),
        literal(body, type_=JSONB),
    ).where(~existing.exists())
    if workspace_id is not None:
        audience = audience.where(Member.workspace_id == workspace_id)
    if user_id is not None:
        audience = audience.where(Member.user_id == user_id)
    result = cast(
        CursorResult,
        await session.execute(
            insert(Notification).from_select(
                ["id", "workspace_id", "recipient", "kind", "payload"], audience
            )
        ),
    )
    return result.rowcount or 0


# ── reading ─────────────────────────────────────────────────────────────────


async def _me(session: AsyncSession, actor: Actor) -> Member:
    actor.read()
    me = await access.member_of(session, actor)
    if me is None:
        raise ForbiddenError("only a member of the workspace has notifications")
    return me


def _visible(actor: Actor, me: Member) -> list[Any]:
    return [
        Notification.workspace_id == actor.workspace_id,
        Notification.recipient == me.id,
        access.project_filter(actor, Notification.project_id, workspace_level=True),
    ]


async def _count(session: AsyncSession, where: list[Any]) -> int:
    return (
        await session.execute(select(func.count()).select_from(Notification).where(*where))
    ).scalar_one()


async def list_notifications(
    session: AsyncSession,
    actor: Actor,
    *,
    filter: str = "all",
    unread_only: bool = False,
    limit: int = DEFAULT_PAGE,
    before: datetime | None = None,
) -> dict[str, Any]:
    """The bell's list, newest first, with the counts of the chips (`all`, `mentions`,
    `approvals`) and the unread total."""
    if filter not in FILTERS:
        raise ValidationError("unknown filter", filter=filter)
    me = await _me(session, actor)
    limit = max(1, min(limit, MAX_PAGE))
    base = _visible(actor, me)
    where = list(base)
    if (kinds := FILTERS[filter]) is not None:
        where.append(Notification.kind.in_(kinds))
    if unread_only:
        where.append(Notification.read_at.is_(None))
    if before is not None:
        where.append(Notification.created_at < before)
    rows = list(
        (
            await session.execute(
                select(Notification)
                .where(*where)
                .order_by(Notification.created_at.desc(), Notification.id.desc())
                .limit(limit + 1)
            )
        ).scalars()
    )
    more = len(rows) > limit
    rows = rows[:limit]
    members = {
        m.id: m
        for m in (
            await session.execute(select(Member).where(Member.workspace_id == actor.workspace_id))
        ).scalars()
    }
    projects = {
        p.id: p
        for p in (
            await session.execute(
                select(Project).where(Project.id.in_([r.project_id for r in rows if r.project_id]))
            )
        ).scalars()
        if rows
    }
    counts = {
        "all": await _count(session, base),
        "mentions": await _count(
            session, [*base, Notification.kind.in_(FILTERS["mentions"] or ())]
        ),
        "approvals": await _count(
            session, [*base, Notification.kind.in_(FILTERS["approvals"] or ())]
        ),
        "unread": await _count(session, [*base, Notification.read_at.is_(None)]),
    }
    return {
        "items": [_out(r, members, projects, me) for r in rows],
        "counts": counts,
        "unread": counts["unread"],
        "next_before": rows[-1].created_at.isoformat() if more and rows else None,
    }


def _out(
    row: Notification,
    members: dict[uuid.UUID, Member],
    projects: dict[uuid.UUID, Project],
    me: Member,
) -> dict[str, Any]:
    by_raw = (row.payload or {}).get("by")
    by = members.get(uuid.UUID(by_raw)) if by_raw else None
    project = projects.get(row.project_id) if row.project_id else None
    payload = dict(row.payload or {})
    status = payload.get("status")
    return {
        "id": str(row.id),
        "kind": row.kind,
        "project": {"id": str(project.id), "slug": project.slug, "title": project.title}
        if project
        else None,
        "payload": payload,
        "by": {"member_id": str(by.id), "name": display_name(by)} if by else None,
        "read": row.read_at is not None,
        "created_at": row.created_at.isoformat(),
        # an approval request is only actionable by the owner it was sent to, while pending
        "actionable": row.kind == NotificationKind.APPROVAL_REQUEST.value
        and status == "pending"
        and not payload.get("own")
        and row.recipient == me.id,
    }


async def unread_count(session: AsyncSession, actor: Actor) -> int:
    me = await _me(session, actor)
    return await _count(session, [*_visible(actor, me), Notification.read_at.is_(None)])


async def mark_read(session: AsyncSession, actor: Actor, ids: Iterable[uuid.UUID]) -> int:
    """Marks the given notifications as read. Only YOURS: someone else's id is simply not found."""
    me = await _me(session, actor)
    wanted = list(dict.fromkeys(ids))
    if not wanted:
        return 0
    found = set(
        (
            await session.execute(
                select(Notification.id).where(
                    Notification.recipient == me.id,
                    Notification.workspace_id == actor.workspace_id,
                    Notification.id.in_(wanted),
                )
            )
        ).scalars()
    )
    if found != set(wanted):
        raise NotFoundError("notification not found")
    result = await session.execute(
        update(Notification)
        .where(Notification.id.in_(found), Notification.read_at.is_(None))
        .values(read_at=datetime.now(UTC))
    )
    return result.rowcount or 0  # ty: ignore[missing-attribute]


async def mark_all_read(session: AsyncSession, actor: Actor) -> int:
    me = await _me(session, actor)
    result = await session.execute(
        update(Notification)
        .where(
            Notification.recipient == me.id,
            Notification.workspace_id == actor.workspace_id,
            Notification.read_at.is_(None),
        )
        .values(read_at=datetime.now(UTC))
    )
    return result.rowcount or 0  # ty: ignore[missing-attribute]


async def mark_thread_read(session: AsyncSession, actor: Actor, thread_id: uuid.UUID) -> None:
    """Opening a thread reads its mention and reply notifications."""
    me = await access.member_of(session, actor)
    if me is None:
        return
    await session.execute(
        update(Notification)
        .where(
            Notification.recipient == me.id,
            Notification.workspace_id == actor.workspace_id,
            Notification.read_at.is_(None),
            Notification.kind.in_([NotificationKind.MENTION.value, NotificationKind.REPLY.value]),
            Notification.payload["thread_id"].astext == str(thread_id),
        )
        .values(read_at=datetime.now(UTC))
    )


async def unread_threads(session: AsyncSession, actor: Actor, project_id: uuid.UUID) -> set[str]:
    """Thread ids with an unread mention or reply for the actor in this project (the pin's dot)."""
    me = await access.member_of(session, actor)
    if me is None:
        return set()
    rows = (
        await session.execute(
            select(Notification.payload["thread_id"].astext).where(
                Notification.recipient == me.id,
                Notification.workspace_id == actor.workspace_id,
                Notification.project_id == project_id,
                Notification.read_at.is_(None),
                Notification.kind.in_(
                    [NotificationKind.MENTION.value, NotificationKind.REPLY.value]
                ),
            )
        )
    ).scalars()
    return {r for r in rows if r}


# ── preferences ─────────────────────────────────────────────────────────────


async def get_prefs(session: AsyncSession, actor: Actor) -> list[dict[str, Any]]:
    """One entry per kind with what applies: stored choices, else in app on and email off. An
    approval request is locked to the app."""
    me = await _me(session, actor)
    stored = {k: p for (_, k), p in (await _prefs(session, [me.id])).items()}
    out = []
    for kind in NotificationKind:
        if kind in OPERATOR_KINDS:
            continue
        pref = stored.get(kind.value)
        locked = kind in ALWAYS_IN_APP
        out.append(
            {
                "kind": kind.value,
                "in_app": True if locked else (pref.in_app if pref else True),
                "email": pref.email if pref else False,
                "locked": locked,
            }
        )
    return out


async def set_pref(
    session: AsyncSession,
    actor: Actor,
    kind: str,
    *,
    in_app: bool | None = None,
    email: bool | None = None,
) -> dict[str, Any]:
    """Stores a person's choice for one kind. Turning the app off for an approval request is
    refused: it must always reach the owner."""
    me = await _me(session, actor)
    try:
        parsed = NotificationKind(kind)
    except ValueError as exc:
        raise ValidationError("unknown notification kind", kind=kind) from exc
    if parsed in OPERATOR_KINDS:
        raise ValidationError("this kind is not a preference", kind=kind)
    if parsed in ALWAYS_IN_APP and in_app is False:
        raise ValidationError("this kind always arrives in the app", kind=kind)
    row = (
        await session.execute(
            select(NotificationPref).where(
                NotificationPref.member_id == me.id, NotificationPref.kind == parsed.value
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = NotificationPref(
            workspace_id=actor.workspace_id,
            member_id=me.id,
            kind=parsed.value,
            in_app=True,
            email=False,
        )
        session.add(row)
    if in_app is not None:
        row.in_app = in_app
    if email is not None:
        row.email = email
    await session.flush()
    return next(p for p in await get_prefs(session, actor) if p["kind"] == parsed.value)


# ── retention ───────────────────────────────────────────────────────────────


async def delete_older_than(
    session: AsyncSession,
    workspace_id: uuid.UUID,
    days: int = RETENTION_DAYS,
    now: datetime | None = None,
) -> int:
    """Removes the workspace's notifications older than `days` (read or not). The session must be
    bound to the workspace: under FORCE RLS an unscoped delete removes nothing."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=days)
    result = await session.execute(
        delete(Notification).where(
            Notification.workspace_id == workspace_id, Notification.created_at < cutoff
        )
    )
    return result.rowcount or 0  # ty: ignore[missing-attribute]


async def owners(session: AsyncSession, workspace_id: uuid.UUID) -> list[Member]:
    return list(
        (
            await session.execute(
                select(Member).where(
                    Member.workspace_id == workspace_id, Member.role == Role.OWNER.value
                )
            )
        ).scalars()
    )


# ── events other services announce ──────────────────────────────────────────


async def access_granted(
    session: AsyncSession,
    actor: Actor,
    member_ids: Iterable[uuid.UUID],
    project: Project,
    role: str,
    *,
    include_self: bool = False,
) -> None:
    """Tells people they now have a project (a member added, an invitation accepted)."""
    await notify(
        session,
        actor,
        member_ids,
        NotificationKind.ACCESS_GRANTED,
        project.id,
        {"role": role, "title": project.title},
        include_self=include_self,
    )


async def proposal_accepted(
    session: AsyncSession, actor: Actor, project: Project, proposal: Any, applied: int
) -> None:
    """Tells the person who asked for a proposal that someone accepted it (the actor, if it was
    them, is never told)."""
    raw = proposal.created_by or ""
    user_id = raw.split(":", 1)[1] if ":" in raw else raw
    if not user_id:
        return
    member = (
        await session.execute(
            select(Member).where(
                Member.workspace_id == actor.workspace_id, Member.user_id == user_id
            )
        )
    ).scalar_one_or_none()
    if member is None:
        return
    await notify(
        session,
        actor,
        [member.id],
        NotificationKind.PROPOSAL_ACCEPTED,
        project.id,
        {
            "proposal_id": str(proposal.id),
            "summary": (proposal.summary or proposal.request)[:200],
            "applied": applied,
        },
    )


# ── spend approval requests ─────────────────────────────────────────────────


async def settle_requests(
    session: AsyncSession, actor: Actor, generation_id: uuid.UUID, status: str
) -> int:
    """A generation was approved or discarded, by whatever road: every pending request for it is
    closed (`status` is `approved` or `rejected`) and the person who asked is told. Called by
    `generations.approve` and `discard`, so the button on the sheet and the one in the bell agree."""
    rows = list(
        (
            await session.execute(
                select(Notification).where(
                    Notification.workspace_id == actor.workspace_id,
                    Notification.kind == NotificationKind.APPROVAL_REQUEST.value,
                    Notification.payload["generation_id"].astext == str(generation_id),
                    Notification.payload["status"].astext == "pending",
                )
            )
        ).scalars()
    )
    if not rows:
        return 0
    me = await access.member_of(session, actor)
    now = datetime.now(UTC)
    requesters: dict[str, dict[str, Any]] = {}
    for row in rows:
        payload = dict(row.payload or {})
        payload["status"] = status
        payload["decided_by"] = str(me.id) if me else None
        row.payload = payload
        if row.read_at is None:
            row.read_at = now
        if payload.get("requester"):
            requesters[payload["requester"]] = payload
    await session.flush()
    for requester, payload in requesters.items():
        project_id = rows[0].project_id
        await notify(
            session,
            actor,
            [uuid.UUID(requester)],
            NotificationKind.APPROVAL_RESULT,
            project_id,
            {
                "generation_id": str(generation_id),
                "status": status,
                "cost": payload.get("cost"),
                "unit": payload.get("unit"),
                "label": payload.get("label"),
            },
        )
    return len(rows)
