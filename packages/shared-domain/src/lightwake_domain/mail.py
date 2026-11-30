# SPDX-License-Identifier: AGPL-3.0-or-later
"""Outgoing mail: one configuration per instance, the same one the web app uses for magic links
(`SMTP_URL`, `SMTP_FROM`), and a small stdlib SMTP sender.

- Off until the owner sets `SMTP_URL`: nothing is ever queued or sent without it.
- The secret lives only in the environment (a Secret in production), never in a ConfigMap or argv.
- `send` is synchronous on purpose and only the worker calls it (through `asyncio.to_thread`),
  never a request.
- Errors are classified: `TransientMailError` is worth retrying (network, 4xx), `PermanentMailError`
  is not (5xx, a refused recipient, bad credentials).
"""

from dataclasses import dataclass
from email.message import EmailMessage
from email.utils import formatdate, make_msgid
import os
import smtplib
import ssl
from urllib.parse import unquote, urlsplit

DEFAULT_FROM = "lightwake@localhost"
TIMEOUT_S = 20.0
_LOOPBACK = {"localhost", "127.0.0.1", "::1"}


class MailError(Exception):
    """Base of the two outcomes a send can have."""


class TransientMailError(MailError):
    """Try again later: the server was unreachable or answered 4xx."""


class PermanentMailError(MailError):
    """Do not retry: the server refused (5xx), the address or the configuration is wrong."""


@dataclass(frozen=True)
class MailConfig:
    url: str
    sender: str = DEFAULT_FROM
    #: public origin of the web app, no trailing slash (links in the mail point here)
    origin: str = ""

    def __repr__(self) -> str:  # the URL carries the password: never print it
        return f"MailConfig(sender={self.sender!r}, origin={self.origin!r})"


_configured: MailConfig | None = None
_explicit = False


def configure(url: str | None, sender: str | None, origin: str | None) -> None:
    """Called once at start-up by the API and the worker with their settings. An empty URL turns
    mail off for this process, whatever the environment says."""
    global _configured, _explicit
    _explicit = True
    _configured = (
        MailConfig(url.strip(), (sender or "").strip() or DEFAULT_FROM, (origin or "").rstrip("/"))
        if url and url.strip()
        else None
    )


def reset() -> None:
    """Back to reading the environment (tests)."""
    global _configured, _explicit
    _configured, _explicit = None, False


def config() -> MailConfig | None:
    """The mail configuration in force, or None when mail is off. A process that never called
    `configure` (the MCP server) reads the same variables from its environment."""
    if _explicit:
        return _configured
    url = (os.environ.get("SMTP_URL") or "").strip()
    if not url:
        return None
    return MailConfig(
        url,
        (os.environ.get("SMTP_FROM") or "").strip() or DEFAULT_FROM,
        (os.environ.get("WEB_ORIGIN") or "").rstrip("/"),
    )


def enabled() -> bool:
    return config() is not None


def build_message(
    cfg: MailConfig, to: str, subject: str, text: str, html: str | None
) -> EmailMessage:
    """Plain text first, HTML as the alternative. Headers cannot carry a line break."""
    msg = EmailMessage()
    msg["From"] = cfg.sender
    msg["To"] = to
    msg["Subject"] = " ".join(subject.split())
    msg["Date"] = formatdate(localtime=False)
    domain = cfg.sender.rsplit("@", 1)[-1].strip("> ") or "localhost"
    msg["Message-ID"] = make_msgid(domain=domain)
    msg["Auto-Submitted"] = "auto-generated"
    msg["X-Auto-Response-Suppress"] = "All"
    msg.set_content(text)
    if html:
        msg.add_alternative(html, subtype="html")
    return msg


def _classify(exc: Exception) -> MailError:
    if isinstance(exc, smtplib.SMTPRecipientsRefused):
        codes = [code for code, _ in exc.recipients.values()]
        if codes and all(400 <= c < 500 for c in codes):
            return TransientMailError(f"recipient deferred: {codes}")
        return PermanentMailError(f"recipient refused: {codes}")
    if isinstance(exc, smtplib.SMTPAuthenticationError):
        return PermanentMailError(f"authentication refused ({exc.smtp_code})")
    if isinstance(exc, smtplib.SMTPResponseException):
        kind = TransientMailError if 400 <= exc.smtp_code < 500 else PermanentMailError
        return kind(f"smtp {exc.smtp_code}")
    if isinstance(exc, smtplib.SMTPNotSupportedError):
        return PermanentMailError("the server does not support what is needed")
    if isinstance(exc, (smtplib.SMTPException, OSError, TimeoutError)):
        return TransientMailError(f"{type(exc).__name__}")
    return PermanentMailError(f"{type(exc).__name__}")


def send(cfg: MailConfig, message: EmailMessage) -> None:
    """Delivers one message. `smtps://` is implicit TLS (port 465); `smtp://` uses STARTTLS when
    the server offers it (port 587 unless the URL says otherwise). Credentials never travel in
    clear text: without TLS they are refused unless the host is this machine."""
    try:
        parts = urlsplit(cfg.url)
    except ValueError as exc:
        raise PermanentMailError("SMTP_URL is not a valid URL") from exc
    if parts.scheme not in ("smtp", "smtps") or not parts.hostname:
        raise PermanentMailError("SMTP_URL must look like smtps://user:pass@host:465")
    secure = parts.scheme == "smtps"
    try:
        port = parts.port or (465 if secure else 587)
    except ValueError as exc:
        raise PermanentMailError("SMTP_URL has an invalid port") from exc
    user = unquote(parts.username) if parts.username else None
    password = unquote(parts.password) if parts.password else None
    try:
        context = ssl.create_default_context()
        server: smtplib.SMTP = (
            smtplib.SMTP_SSL(parts.hostname, port, timeout=TIMEOUT_S, context=context)
            if secure
            else smtplib.SMTP(parts.hostname, port, timeout=TIMEOUT_S)
        )
        with server:
            server.ehlo()
            encrypted = secure
            if not secure and server.has_extn("starttls"):
                server.starttls(context=context)
                server.ehlo()
                encrypted = True
            if user:
                if not encrypted and parts.hostname not in _LOOPBACK:
                    raise PermanentMailError("refusing to send credentials without TLS")
                server.login(user, password or "")
            server.send_message(message)
    except MailError:
        raise
    except Exception as exc:
        raise _classify(exc) from exc
