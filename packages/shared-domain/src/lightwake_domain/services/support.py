# SPDX-License-Identifier: AGPL-3.0-or-later
"""Support tickets from the studio (ADR-046, `SupportDesk`). The base validates and builds the frozen
context from the session; the edition's desk stores the ticket and answers it. Community has no desk:
`desk_info()` says so and every write answers `support_unavailable`.

Any member from viewer up may ask. A client may not: a client has no bell
(`notifications._me` requires a viewer), so staff's answer would never reach them.

A ticket belongs to a PERSON, not to a workspace: the desk is always asked with the session's
`user_id`, so a teammate never reads what someone else wrote to support. The workspace is part of
the frozen context (where it was opened from), not the boundary.
"""

from dataclasses import asdict
import re
from typing import Any
import uuid

import structlog

from lightwake_domain.auth import Actor
from lightwake_domain.errors import NotFoundError, SupportUnavailableError, ValidationError
from lightwake_domain.extensions import (
    SupportContext,
    SupportMessage,
    SupportThread,
    SupportTicket,
    get_extensions,
)
from lightwake_domain.extensions.protocols import SUPPORT_KINDS

_log = structlog.get_logger(__name__)

MAX_SUBJECT = 120
MAX_BODY = 4000
MAX_PATH = 300
LOCALES = ("es", "en")

_CONTROL = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")


def desk_info() -> dict[str, Any]:
    """Whether the studio offers the form. Without a desk the web shows its own `CONTACT_EMAIL`."""
    return {"available": get_extensions().support.available()}


def _text(value: str, *, field: str, limit: int, single_line: bool) -> str:
    cleaned = _CONTROL.sub("", value).strip()
    if single_line:
        cleaned = " ".join(cleaned.split())
    if not cleaned:
        raise ValidationError(f"{field} is empty", field=field)
    if len(cleaned) > limit:
        raise ValidationError(f"{field} is longer than {limit}", field=field, limit=limit)
    return cleaned


def _path(value: str | None) -> str | None:
    """A path inside the studio, nothing else: never a full URL (it is shown to staff as text)."""
    if not value:
        return None
    path = value.strip()[:MAX_PATH]
    if not path.startswith("/") or path.startswith("//") or _CONTROL.search(path):
        return None
    return path


def _desk():
    desk = get_extensions().support
    if not desk.available():
        raise SupportUnavailableError("this instance has no support desk")
    return desk


def ticket_out(ticket: SupportTicket) -> dict[str, Any]:
    out = asdict(ticket)
    out["id"] = str(ticket.id)
    out["created_at"] = ticket.created_at.isoformat()
    out["last_activity_at"] = ticket.last_activity_at.isoformat()
    return out


def message_out(message: SupportMessage) -> dict[str, Any]:
    return {
        "id": str(message.id),
        "sender": message.sender,
        "body": message.body,
        "created_at": message.created_at.isoformat(),
    }


def thread_out(thread: SupportThread) -> dict[str, Any]:
    return {
        "ticket": ticket_out(thread.ticket),
        "messages": [message_out(m) for m in thread.messages],
    }


async def open_ticket(
    actor: Actor,
    *,
    kind: str,
    subject: str,
    body: str,
    path: str | None = None,
    locale: str = "es",
) -> dict[str, Any]:
    actor.read()
    if kind not in SUPPORT_KINDS:
        raise ValidationError(f"kind is one of {', '.join(SUPPORT_KINDS)}", field="kind")
    context = SupportContext(
        user_id=actor.user_id,
        workspace_id=actor.workspace_id,
        role=str(actor.role),
        edition=get_extensions().edition.name,
        locale=locale if locale in LOCALES else LOCALES[0],
        path=_path(path),
    )
    ticket = await _desk().open_ticket(
        context,
        kind,
        _text(subject, field="subject", limit=MAX_SUBJECT, single_line=True),
        _text(body, field="body", limit=MAX_BODY, single_line=False),
    )
    return ticket_out(ticket)


async def my_tickets(actor: Actor) -> list[dict[str, Any]]:
    actor.read()
    desk = get_extensions().support
    if not desk.available():
        return []
    return [ticket_out(t) for t in await desk.my_tickets(actor.user_id)]


async def get_thread(actor: Actor, ticket_id: uuid.UUID) -> dict[str, Any]:
    actor.read()
    thread = await _desk().thread(actor.user_id, ticket_id)
    if thread is None:
        raise NotFoundError("no such ticket")
    return thread_out(thread)


async def reply(actor: Actor, ticket_id: uuid.UUID, body: str) -> dict[str, Any]:
    actor.read()
    message = await _desk().reply(
        actor.user_id,
        ticket_id,
        _text(body, field="body", limit=MAX_BODY, single_line=False),
    )
    if message is None:
        raise NotFoundError("no such ticket")
    return message_out(message)


async def forget_person(user_id: str) -> None:
    """The account is gone: the desk forgets that person's tickets, when it has the optional
    `forget` companion (Community has no desk, so nothing to forget). Call it AFTER the deletion
    committed. Best effort: it never raises, so it can never fail the deletion."""
    forget = getattr(get_extensions().support, "forget", None)
    if forget is None:
        return
    try:
        await forget(user_id)
    except Exception:
        _log.exception("support_forget_failed", user_id=user_id)
