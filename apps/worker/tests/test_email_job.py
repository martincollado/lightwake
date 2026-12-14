# SPDX-License-Identifier: AGPL-3.0-or-later
"""`send_email` through the real queue with a fake SMTP call: nothing leaves the machine."""

from datetime import UTC, datetime, timedelta

import httpx
import pytest
from sqlalchemy import delete, select

from lightwake_domain import mail
from lightwake_domain.enums import NotificationKind, Role
from lightwake_domain.persistence.models import Job, ProjectMember
from lightwake_domain.schemas import ProjectIn
from lightwake_domain.services import access, jobs, notifications, workspaces
from lightwake_domain.services import projects as svc
from lightwake_domain.testing import add_member
from lightwake_worker.handlers import HANDLERS
from lightwake_worker.handlers import email as handler
from lightwake_worker.runner import process_one


class Outbox:
    def __init__(self):
        self.sent: list = []
        self.error: Exception | None = None

    def __call__(self, cfg, message):
        if self.error is not None:
            raise self.error
        self.sent.append(message)


@pytest.fixture
def outbox(monkeypatch):
    box = Outbox()
    monkeypatch.setattr(handler, "SEND", box)
    mail.configure(
        "smtps://u:p@smtp.example.com:465", "Lightwake <hi@example.com>", "https://lw.example"
    )
    yield box
    mail.reset()


async def _run(owner_factory, app_factory, storage, now=None):
    http = httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(500)))
    return await process_one(owner_factory, app_factory, storage, http, HANDLERS, now=now)


async def _job(scope, actor) -> Job:
    async with scope(actor) as s:
        return (await s.execute(select(Job).where(Job.kind == "send_email"))).scalar_one()


async def _queued_mention(engines, scope, owner, *, language=None):
    boss = await add_member(engines[0], owner.workspace_id, "boss", Role.OWNER, projects=[])
    async with scope(boss) as s:
        p = await svc.create_project(s, boss, ProjectIn(title="Faro"))
        slug, pid = p.slug, p.id
    ed = await add_member(engines[0], owner.workspace_id, "ed", Role.EDITOR, projects=[slug])
    async with scope(ed) as s:
        await notifications.set_pref(s, ed, "mention", email=True)
    async with scope(boss) as s:
        me = await access.member_of(s, ed)
        await notifications.notify(
            s, boss, [me.id], NotificationKind.MENTION, pid, {"label": "1.1", "excerpt": "mira"}
        )
    return boss, ed, slug


async def test_a_mention_is_mailed_in_the_recipients_language(
    engines, scope, owner, owner_factory, app_factory, storage, outbox
):
    boss, ed, slug = await _queued_mention(engines, scope, owner)
    assert await _run(owner_factory, app_factory, storage)
    [msg] = outbox.sent
    assert msg["To"] == "ed@example.org" and "te ha mencionado" in msg["Subject"]
    assert f"https://lw.example/p/{slug}" in msg.get_body(("plain",)).get_content()
    job = await _job(scope, boss)
    assert job.status == "done" and job.result == {"status": "sent"}
    assert not await _run(owner_factory, app_factory, storage)  # nothing left to do


async def test_the_preference_is_checked_again_when_the_job_runs(
    engines, scope, owner, owner_factory, app_factory, storage, outbox
):
    boss, ed, _ = await _queued_mention(engines, scope, owner)
    async with scope(ed) as s:
        await notifications.set_pref(s, ed, "mention", email=False)
    await _run(owner_factory, app_factory, storage)
    assert outbox.sent == []
    assert (await _job(scope, boss)).result == {"status": "skipped", "reason": "email_off"}


async def test_a_notification_of_a_project_the_person_lost_is_not_mailed(
    engines, scope, owner, owner_factory, app_factory, storage, outbox
):
    boss, ed, slug = await _queued_mention(engines, scope, owner)
    async with scope(boss) as s:
        me = await access.member_of(s, ed)
        await s.execute(delete(ProjectMember).where(ProjectMember.member_id == me.id))
    await _run(owner_factory, app_factory, storage)
    assert outbox.sent == []
    assert (await _job(scope, boss)).result["reason"] == "no_access"


async def test_a_transient_error_is_retried_with_backoff_then_sent(
    engines, scope, owner, owner_factory, app_factory, storage, outbox
):
    boss, _, _ = await _queued_mention(engines, scope, owner)
    outbox.error = mail.TransientMailError("smtp 451")
    now = datetime.now(UTC)
    await _run(owner_factory, app_factory, storage, now=now)
    job = await _job(scope, boss)
    assert job.status == "pending" and job.attempts == 1
    assert job.run_after is not None and job.run_after >= now + jobs.backoff(1) - timedelta(
        seconds=1
    )
    assert not await _run(owner_factory, app_factory, storage, now=now)  # not due yet
    outbox.error = None
    assert await _run(owner_factory, app_factory, storage, now=now + timedelta(minutes=5))
    assert len(outbox.sent) == 1 and (await _job(scope, boss)).status == "done"


async def test_a_permanent_error_is_recorded_and_not_retried(
    engines, scope, owner, owner_factory, app_factory, storage, outbox
):
    boss, _, _ = await _queued_mention(engines, scope, owner)
    outbox.error = mail.PermanentMailError("recipient refused: [550]")
    await _run(owner_factory, app_factory, storage)
    job = await _job(scope, boss)
    assert job.status == "done" and job.attempts == 1
    assert job.result["status"] == "failed" and job.result["permanent"] is True
    assert "550" in job.result["error"]


async def test_without_smtp_the_job_does_nothing(
    engines, scope, owner, owner_factory, app_factory, storage, outbox
):
    boss, _, _ = await _queued_mention(engines, scope, owner)
    mail.configure("", None, None)  # the owner removed SMTP before the worker got to it
    await _run(owner_factory, app_factory, storage)
    assert outbox.sent == []
    assert (await _job(scope, boss)).result == {"status": "disabled"}


async def _invite(scope, owner, email="new@example.org"):
    async with scope(owner) as s:
        inv, token = await workspaces.invite(s, owner, email, Role.EDITOR)
        assert await workspaces.deliver_invitation(s, owner, inv, token)
        return inv.id, token


async def test_an_invitation_is_mailed_with_its_link_and_the_token_is_erased(
    scope, owner, owner_factory, app_factory, storage, outbox
):
    _, token = await _invite(scope, owner)
    assert (await _job(scope, owner)).payload["token"] == token
    await _run(owner_factory, app_factory, storage)
    [msg] = outbox.sent
    assert msg["To"] == "new@example.org"
    assert f"https://lw.example/invitacion/{token}" in msg.get_body(("plain",)).get_content()
    job = await _job(scope, owner)
    assert job.result == {"status": "sent"} and "token" not in job.payload


async def test_a_revoked_invitation_is_not_mailed_and_its_token_goes(
    scope, owner, owner_factory, app_factory, storage, outbox
):
    inv_id, _ = await _invite(scope, owner)
    async with scope(owner) as s:
        await workspaces.revoke_invitation(s, owner, inv_id)
    await _run(owner_factory, app_factory, storage)
    assert outbox.sent == []
    job = await _job(scope, owner)
    assert job.result["status"] == "skipped" and "token" not in job.payload


async def test_the_token_is_erased_when_the_last_attempt_fails(
    scope, owner, owner_factory, app_factory, storage, outbox
):
    await _invite(scope, owner)
    outbox.error = mail.TransientMailError("down")
    now = datetime.now(UTC)
    for i in range(jobs.MAX_ATTEMPTS):
        await _run(owner_factory, app_factory, storage, now=now + timedelta(hours=i + 1))
    job = await _job(scope, owner)
    assert job.status == "failed" and "token" not in job.payload


async def test_a_permanent_mail_failure_leaves_a_system_event_without_the_recipient(
    engines, scope, owner, owner_factory, app_factory, storage, outbox
):
    from sqlalchemy import text

    from lightwake_domain import audit_events

    audit_events.configure(env="stg", factory=app_factory)
    try:
        boss, _, _ = await _queued_mention(engines, scope, owner)
        outbox.error = mail.PermanentMailError("recipient refused: someone@example.org [550]")
        await _run(owner_factory, app_factory, storage)
    finally:
        audit_events._config.factory = None
    async with engines[0].connect() as c:
        row = (
            await c.execute(
                text(
                    "SELECT category, outcome, actor_type, metadata FROM audit_events "
                    "WHERE action = 'mail.send_failed'"
                )
            )
        ).one()
    assert (row.category, row.outcome, row.actor_type) == ("system", "failure", "worker")
    assert row.metadata["permanent"] is True
    assert "someone@example.org" not in str(row.metadata)
