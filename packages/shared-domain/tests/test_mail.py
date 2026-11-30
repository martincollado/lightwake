# SPDX-License-Identifier: AGPL-3.0-or-later
"""Email: templates (es/en, escaping, excerpt), the SMTP sender with a fake `smtplib`, and the
queueing rules (off without SMTP, preferences, no duplicates, invitations). No network."""

import smtplib
from typing import ClassVar

import pytest
from sqlalchemy import select

from lightwake_domain import mail, mail_templates
from lightwake_domain.enums import NotificationKind, Role
from lightwake_domain.persistence.models import Job
from lightwake_domain.schemas import ProjectIn
from lightwake_domain.services import notifications, workspaces
from lightwake_domain.services import projects as svc


@pytest.fixture(autouse=True)
def _mail_reset():
    mail.reset()
    yield
    mail.reset()


def _on():
    mail.configure(
        "smtps://u:p@smtp.example.com:465", "Lightwake <hi@example.com>", "https://lw.example"
    )


# ── templates ───────────────────────────────────────────────────────────────


def test_mention_in_both_languages_with_links_and_footer():
    payload = {"label": "1.2", "excerpt": "mira esto"}
    kw = dict(origin="https://lw.example", by_name="Ana", project_title="Faro", project_slug="faro")
    es = mail_templates.render_notification("mention", payload, lang="es", **kw)
    en = mail_templates.render_notification("mention", payload, lang="en", **kw)
    assert es.subject == "Ana te ha mencionado en «Faro»"
    assert en.subject == "Ana mentioned you in “Faro”"
    for r, settings in ((es, "Ajustes → Notificaciones"), (en, "Settings → Notifications")):
        assert "https://lw.example/p/faro" in r.text and "https://lw.example/p/faro" in r.html
        assert "https://lw.example/ajustes/notificaciones" in r.text
        assert settings in r.text
    assert "> mira esto" in es.text


def test_html_is_escaped_and_has_no_remote_resources():
    r = mail_templates.render_notification(
        "mention",
        {"label": "<b>x</b>", "excerpt": '<script>alert(1)</script> "q"'},
        lang="es",
        origin="https://lw.example",
        by_name="<img src=x onerror=1>",
        project_title="A & B",
        project_slug="a-b",
        recipient_name="Eve<",
    )
    assert "<script>" not in r.html and "<img" not in r.html
    assert "&lt;script&gt;" in r.html and "A &amp; B" in r.html
    assert "<img" not in r.html and "http://" not in r.html


def test_excerpt_is_cut_and_a_cost_only_in_approval_requests():
    long = "palabra " * 100
    r = mail_templates.render_notification(
        "reply", {"label": "1", "excerpt": long}, lang="en", by_name="B", project_title="P"
    )
    quoted = next(line for line in r.text.splitlines() if line.startswith("> "))[2:]
    assert len(quoted) <= mail_templates.EXCERPT_CHARS and quoted.endswith("…")
    req = mail_templates.render_notification(
        "approval_request",
        {"cost": "0.9000", "unit": "USD", "label": "Música"},
        lang="es",
        by_name="Ed",
        project_title="Faro",
    )
    assert "0.9000 USD" in req.text
    res = mail_templates.render_notification(
        "approval_result",
        {"cost": "0.9000", "unit": "USD", "label": "Música", "status": "approved"},
        lang="es",
        project_title="Faro",
    )
    assert "0.9000" not in res.text and "aprobado" in res.subject


def test_subject_has_no_line_breaks_and_unknown_language_falls_back():
    r = mail_templates.render_notification(
        "access_granted", {"title": "x", "role": "editor"}, lang="fr", project_title="Fa\nro"
    )
    assert "\n" not in r.subject and "Ya tienes acceso" in r.subject
    assert mail_templates.pick_language(None, "en-GB") == "en"


def test_invitation_template():
    r = mail_templates.render_invitation(
        lang="en",
        link="https://lw.example/invitacion/tok",
        inviter="Ana",
        workspace="Studio",
        role="editor",
        project_title="Faro",
        expires="2026-12-01",
    )
    assert "Ana invites you to Studio" in r.subject
    assert "https://lw.example/invitacion/tok" in r.text and "ignore it" in r.text
    assert "Faro" in r.text and "http://" not in r.html


# ── sender ──────────────────────────────────────────────────────────────────


class FakeSMTP:
    """Stands in for smtplib.SMTP / SMTP_SSL: records what the sender does."""

    log: ClassVar[list] = []
    raise_on_send: Exception | None = None
    starttls_offered = True

    def __init__(self, host, port, timeout=None, context=None):
        self.kind = "ssl" if context is not None and type(self).__name__ == "FakeSSL" else "plain"
        FakeSMTP.log.append(("connect", host, port))

    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False

    def ehlo(self):
        pass

    def has_extn(self, name):
        return FakeSMTP.starttls_offered

    def starttls(self, context=None):
        FakeSMTP.log.append(("starttls",))

    def login(self, user, password):
        FakeSMTP.log.append(("login", user, password))

    def send_message(self, msg):
        if FakeSMTP.raise_on_send:
            raise FakeSMTP.raise_on_send
        FakeSMTP.log.append(("send", msg["To"], msg["Subject"]))


class FakeSSL(FakeSMTP):
    pass


@pytest.fixture
def smtp(monkeypatch):
    FakeSMTP.log = []
    FakeSMTP.raise_on_send = None
    FakeSMTP.starttls_offered = True
    monkeypatch.setattr(smtplib, "SMTP", FakeSMTP)
    monkeypatch.setattr(smtplib, "SMTP_SSL", FakeSSL)
    return FakeSMTP


def _msg(cfg):
    return mail.build_message(cfg, "to@example.com", "Hola\nmundo", "text", "<p>html</p>")


def test_message_is_multipart_with_safe_headers():
    cfg = mail.MailConfig("smtps://h", "Lightwake <hi@example.com>")
    m = _msg(cfg)
    assert m["Subject"] == "Hola mundo" and m["Auto-Submitted"] == "auto-generated"
    assert m.get_body(("plain",)) is not None and m.get_body(("html",)) is not None
    assert "example.com" in m["Message-ID"]
    assert "password" not in repr(mail.MailConfig("smtps://u:password@h"))


def test_smtps_login_and_send(smtp):
    cfg = mail.MailConfig("smtps://us%40er:pa%3Ass@smtp.example.com", "a@b.c")
    mail.send(cfg, _msg(cfg))
    assert smtp.log == [
        ("connect", "smtp.example.com", 465),
        ("login", "us@er", "pa:ss"),
        ("send", "to@example.com", "Hola mundo"),
    ]


def test_smtp_uses_starttls_and_refuses_clear_credentials(smtp):
    cfg = mail.MailConfig("smtp://u:p@relay.example.com:2525", "a@b.c")
    mail.send(cfg, _msg(cfg))
    assert ("starttls",) in smtp.log and ("connect", "relay.example.com", 2525) in smtp.log
    smtp.log.clear()
    smtp.starttls_offered = False
    with pytest.raises(mail.PermanentMailError, match="without TLS"):
        mail.send(cfg, _msg(cfg))
    assert not any(e[0] == "login" for e in smtp.log)
    local = mail.MailConfig("smtp://u:p@localhost:1025", "a@b.c")
    mail.send(local, _msg(local))  # this machine: allowed


@pytest.mark.parametrize(
    ("exc", "kind"),
    [
        (smtplib.SMTPServerDisconnected("x"), mail.TransientMailError),
        (TimeoutError(), mail.TransientMailError),
        (ConnectionRefusedError(), mail.TransientMailError),
        (smtplib.SMTPResponseException(451, b"try later"), mail.TransientMailError),
        (smtplib.SMTPResponseException(554, b"no"), mail.PermanentMailError),
        (smtplib.SMTPAuthenticationError(535, b"bad"), mail.PermanentMailError),
        (smtplib.SMTPRecipientsRefused({"a": (550, b"x")}), mail.PermanentMailError),
        (smtplib.SMTPRecipientsRefused({"a": (450, b"x")}), mail.TransientMailError),
    ],
)
def test_errors_are_classified(smtp, exc, kind):
    smtp.raise_on_send = exc
    cfg = mail.MailConfig("smtps://h", "a@b.c")
    with pytest.raises(kind):
        mail.send(cfg, _msg(cfg))


def test_bad_url_is_permanent():
    for url in ("not a url", "http://host", "smtp://"):
        with pytest.raises(mail.PermanentMailError):
            mail.send(mail.MailConfig(url), _msg(mail.MailConfig(url)))


def test_config_from_environment_and_explicit_off(monkeypatch):
    monkeypatch.delenv("SMTP_URL", raising=False)
    assert not mail.enabled()
    monkeypatch.setenv("SMTP_URL", "smtp://h:25")
    monkeypatch.setenv("WEB_ORIGIN", "https://lw.example/")
    cfg = mail.config()
    assert (
        cfg is not None and cfg.sender == mail.DEFAULT_FROM and cfg.origin == "https://lw.example"
    )
    mail.configure("", None, None)  # an explicit empty value wins over the environment
    assert not mail.enabled()


# ── queueing (real PostgreSQL) ──────────────────────────────────────────────


async def _jobs(scope, actor):
    async with scope(actor) as s:
        return list((await s.execute(select(Job).where(Job.kind == "send_email"))).scalars())


async def _world(scope, owner, member_of):
    boss = await member_of(owner, Role.OWNER, "boss", projects=[])
    async with scope(boss) as s:
        p = await svc.create_project(s, boss, ProjectIn(title="Faro"))
        slug = p.slug
        pid = p.id
    ed = await member_of(owner, Role.EDITOR, "ed", projects=[slug])
    return boss, ed, pid


async def _notify(scope, actor, to, kind=NotificationKind.MENTION, pid=None):
    async with scope(actor) as s:
        me = await notifications.access.member_of(s, to)
        return await notifications.notify(
            s, actor, [me.id], kind, pid, {"label": "1", "excerpt": "hola"}
        )


async def test_email_is_queued_only_with_smtp_and_the_preference(scope, owner, member_of):
    boss, ed, pid = await _world(scope, owner, member_of)
    async with scope(ed) as s:
        await notifications.set_pref(s, ed, "mention", email=True)
    await _notify(scope, boss, ed, pid=pid)  # no SMTP: nothing queued
    assert await _jobs(scope, boss) == []
    _on()
    await _notify(scope, boss, ed, NotificationKind.REPLY, pid)  # reply: email pref is off
    assert await _jobs(scope, boss) == []
    [row] = await _notify(scope, boss, ed, pid=pid)
    [job] = await _jobs(scope, boss)
    assert job.payload["notification_id"] == str(row.id) and "token" not in job.payload


async def test_approval_request_mail_needs_the_owner_to_enable_email(scope, owner, member_of):
    boss, ed, pid = await _world(scope, owner, member_of)
    _on()
    await _notify(scope, ed, boss, NotificationKind.APPROVAL_REQUEST, pid)
    assert await _jobs(scope, boss) == []  # in-app always, email only if enabled
    async with scope(boss) as s:
        await notifications.set_pref(s, boss, "approval_request", email=True)
    await _notify(scope, ed, boss, NotificationKind.APPROVAL_REQUEST, pid)
    assert len(await _jobs(scope, boss)) == 1


async def test_queueing_twice_makes_one_job(scope, owner, member_of):
    boss, ed, pid = await _world(scope, owner, member_of)
    _on()
    async with scope(ed) as s:
        await notifications.set_pref(s, ed, "mention", email=True)
    [row] = await _notify(scope, boss, ed, pid=pid)
    async with scope(boss) as s:
        from lightwake_domain.persistence.models import Notification
        from lightwake_domain.services import mail_outbox

        n = await s.get(Notification, row.id)
        assert await mail_outbox.queue_notification(s, n) is False
    assert len(await _jobs(scope, boss)) == 1


async def test_invitation_queues_mail_only_with_smtp_and_keeps_the_link(scope, owner):
    async with scope(owner) as s:
        inv, token = await workspaces.invite(s, owner, "New@Example.com", Role.EDITOR)
        assert await workspaces.deliver_invitation(s, owner, inv, token) is False
    assert await _jobs(scope, owner) == []
    _on()
    async with scope(owner) as s:
        inv, token = await workspaces.invite(s, owner, "new2@example.com", Role.EDITOR)
        assert await workspaces.deliver_invitation(s, owner, inv, token) is True
        assert await workspaces.deliver_invitation(s, owner, inv, token) is False  # once
        inv_id = inv.id
    [job] = await _jobs(scope, owner)
    assert job.payload["invitation_id"] == str(inv_id) and job.payload["token"] == token
