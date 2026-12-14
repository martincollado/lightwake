# SPDX-License-Identifier: AGPL-3.0-or-later
"""`send_email`: mails one notification or one invitation (ADR-038 v2). Never paid work.

- Reads the row when it runs, so it mails what is true NOW: a notification the person has since
  turned off, deleted, or lost the project of is skipped, and so is an invitation that was revoked,
  accepted or has expired. Skipping finishes the job (nothing to retry).
- Off without `SMTP_URL` (`disabled`): the job finishes, sends nothing.
- A transient SMTP error (network, 4xx) raises, so the queue retries it with its exponential
  backoff (30 s, 60 s, ... up to `jobs.MAX_ATTEMPTS`); a permanent one (5xx, refused address, bad
  credentials) finishes the job with `status: failed` and the reason, and is not retried.
- An invitation job carries the clear token (the link needs it). It is erased as soon as the job
  ends: sent, skipped, failed, or out of attempts.
- Idempotent per notification / invitation: the queueing side creates one job per key, and the
  job can be re-run without side effects other than the mail itself.
"""

import asyncio
from collections.abc import Callable
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any
import uuid

from sqlalchemy import select, update
import structlog

from lightwake_domain import audit_events, mail, mail_templates
from lightwake_domain.db import workspace_scope
from lightwake_domain.enums import Role
from lightwake_domain.persistence.models import (
    Invitation,
    Job,
    Member,
    Notification,
    NotificationPref,
    Project,
    Workspace,
)
from lightwake_domain.services import access, jobs
from lightwake_worker.runner import Context

log = structlog.get_logger()

#: the SMTP call; tests replace it. It runs in a thread: smtplib blocks.
SEND: Callable[[mail.MailConfig, EmailMessage], None] = mail.send


async def _scrub(ctx: Context) -> None:
    """Erases the invitation token from the job's payload (own transaction: it must survive a
    handler that is about to raise)."""
    if "token" not in ctx.payload or ctx.scope is None:
        return
    async with workspace_scope(ctx.scope, ctx.actor.workspace_id) as s:
        job = await s.get(Job, ctx.job_id)
        if job is not None and "token" in job.payload:
            await s.execute(
                update(Job)
                .where(Job.id == ctx.job_id)
                .values(payload={k: v for k, v in job.payload.items() if k != "token"})
            )


async def _audit_mail_failed(ctx: Context, *, permanent: bool, error: Exception) -> None:
    """`mail.send_failed` (system): never the recipient; the error text is censored and its email
    shapes masked by the writer."""
    await audit_events.record_detached(
        "mail.send_failed",
        category="system",
        outcome="failure",
        actor_type="worker",
        workspace_id=ctx.actor.workspace_id,
        target_type="job",
        target_id=str(ctx.job_id),
        metadata={
            "permanent": permanent,
            "attempts": ctx.attempts,
            "error": f"{type(error).__name__}: {error}"[:300],
        },
        request=audit_events.RequestInfo(request_id=f"job:{ctx.job_id}"),
    )


async def _deliver(
    ctx: Context, cfg: mail.MailConfig, to: str, rendered: mail_templates.Rendered
) -> dict[str, Any]:
    message = mail.build_message(cfg, to, rendered.subject, rendered.text, rendered.html)
    try:
        await asyncio.to_thread(SEND, cfg, message)
    except mail.PermanentMailError as exc:
        log.warning("email.permanent_failure", error=str(exc))
        await _audit_mail_failed(ctx, permanent=True, error=exc)
        await _scrub(ctx)
        return {"status": "failed", "permanent": True, "error": str(exc)[:300]}
    except mail.TransientMailError as exc:
        job = await ctx.session.get(Job, ctx.job_id)
        if job is not None and job.attempts >= jobs.MAX_ATTEMPTS:
            await _scrub(ctx)  # the last attempt: the queue marks the job failed
            await _audit_mail_failed(ctx, permanent=False, error=exc)
        raise
    await _scrub(ctx)
    return {"status": "sent"}


async def _notification(ctx: Context, cfg: mail.MailConfig) -> dict[str, Any]:
    try:
        nid = uuid.UUID(str(ctx.payload.get("notification_id")))
    except ValueError:
        return {"status": "skipped", "reason": "bad_payload"}
    row = await ctx.session.get(Notification, nid)
    if row is None or (row.payload or {}).get("own"):
        return {"status": "skipped", "reason": "gone"}
    member = await ctx.session.get(Member, row.recipient)
    if member is None:
        return {"status": "skipped", "reason": "gone"}
    pref = (
        await ctx.session.execute(
            select(NotificationPref).where(
                NotificationPref.member_id == member.id, NotificationPref.kind == row.kind
            )
        )
    ).scalar_one_or_none()
    if pref is None or not pref.email:
        return {"status": "skipped", "reason": "email_off"}
    project: Project | None = None
    if row.project_id is not None:
        project = await ctx.session.get(Project, row.project_id)
        reach = await access.people_with_access(
            ctx.session, row.workspace_id, row.project_id, need=Role.CLIENT
        )
        if project is None or member.id not in reach:
            return {"status": "skipped", "reason": "no_access"}
    by_raw = (row.payload or {}).get("by")
    by = await ctx.session.get(Member, uuid.UUID(by_raw)) if by_raw else None
    workspace = await ctx.session.get(Workspace, row.workspace_id)
    lang = mail_templates.pick_language(
        member.language, workspace.default_language if workspace else None
    )
    rendered = mail_templates.render_notification(
        row.kind,
        dict(row.payload or {}),
        lang=lang,
        origin=cfg.origin,
        by_name=(by.name or by.email.split("@", 1)[0]) if by else None,
        project_title=project.title if project else None,
        project_slug=project.slug if project else None,
        recipient_name=member.name,
    )
    return await _deliver(ctx, cfg, member.email, rendered)


async def _invitation(ctx: Context, cfg: mail.MailConfig) -> dict[str, Any]:
    token = str(ctx.payload.get("token") or "")
    try:
        iid: uuid.UUID | None = uuid.UUID(str(ctx.payload.get("invitation_id")))
    except ValueError:
        iid = None
    inv = await ctx.session.get(Invitation, iid) if iid else None
    if (
        inv is None
        or inv.accepted_at is not None
        or inv.expires_at <= datetime.now(UTC)
        or not token
    ):
        await _scrub(ctx)
        return {"status": "skipped", "reason": "gone"}
    workspace = await ctx.session.get(Workspace, inv.workspace_id)
    # someone who already has an account in this workspace is mailed in their own language
    known = (
        await ctx.session.execute(
            select(Member).where(Member.workspace_id == inv.workspace_id, Member.email == inv.email)
        )
    ).scalar_one_or_none()
    project = await ctx.session.get(Project, inv.project_id) if inv.project_id else None
    rendered = mail_templates.render_invitation(
        lang=mail_templates.pick_language(
            known.language if known else None, workspace.default_language if workspace else None
        ),
        link=f"{cfg.origin}/invitacion/{token}",
        inviter=str(ctx.payload.get("inviter") or "") or None,
        workspace=workspace.name if workspace else "",
        role=inv.role,
        project_title=project.title if project else None,
        expires=inv.expires_at.date(),
        origin=cfg.origin,
    )
    return await _deliver(ctx, cfg, inv.email, rendered)


async def send_email(ctx: Context) -> dict[str, Any]:
    cfg = mail.config()
    if cfg is None:
        await _scrub(ctx)
        return {"status": "disabled"}
    if "invitation_id" in ctx.payload:
        return await _invitation(ctx, cfg)
    return await _notification(ctx, cfg)
