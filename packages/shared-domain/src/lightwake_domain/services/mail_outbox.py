# SPDX-License-Identifier: AGPL-3.0-or-later
"""Queues the `send_email` job (ADR-038 v2). Nothing here talks SMTP: the worker does, out of the
request. Off without `SMTP_URL`: every function returns False and writes nothing.

One job per notification and one per invitation (`key`), so queueing twice does nothing. The job
names a notification or an invitation by id and the worker reads the rest when it runs, so what is
mailed is what the recipient may still see then. The only secret a job carries is an invitation's
clear token (the link needs it and only its hash is stored); the worker erases it when it is done.
"""

from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import mail
from lightwake_domain.auth import system_actor
from lightwake_domain.persistence.models import Invitation, Job, Notification
from lightwake_domain.services import jobs

KIND = "send_email"
#: lower than the default (100): an email is not urgent but must not wait behind media work
PRIORITY = 90


async def _queue(
    session: AsyncSession, workspace_id: Any, key: str, payload: dict[str, Any]
) -> bool:
    exists = (
        await session.execute(
            select(Job.id).where(Job.kind == KIND, Job.payload["key"].astext == key).limit(1)
        )
    ).first()
    if exists is not None:
        return False
    await jobs.enqueue(
        session, system_actor(workspace_id), KIND, {"key": key, **payload}, priority=PRIORITY
    )
    return True


async def queue_notification(session: AsyncSession, notification: Notification) -> bool:
    """Queues the mail for a notification. The caller already checked that the person turned
    email on for this kind; your own copy of an approval request is not news and is never mailed."""
    if not mail.enabled() or (notification.payload or {}).get("own"):
        return False
    return await _queue(
        session,
        notification.workspace_id,
        f"notification:{notification.id}",
        {"notification_id": str(notification.id)},
    )


async def queue_invitation(
    session: AsyncSession, invitation: Invitation, token: str, inviter: str | None
) -> bool:
    """Queues the invitation mail (with the link). True when a mail was queued, so the answer to
    the owner can say «sent»; the link is returned either way."""
    if not mail.enabled():
        return False
    return await _queue(
        session,
        invitation.workspace_id,
        f"invitation:{invitation.id}",
        {"invitation_id": str(invitation.id), "token": token, "inviter": inviter or ""},
    )
