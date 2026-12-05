# SPDX-License-Identifier: AGPL-3.0-or-later
"""Credential censorship for everything the services write down as text: logs, job errors.

Two layers, both pure and cheap:

- by NAME: a structlog processor (`censor`) replaces the value of any field whose name says it is
  a credential (`api_key`, `authorization`, `token`, ...);
- by VALUE: `redact` finds credential-shaped text in any string (provider key prefixes, `Bearer`
  tokens, `apikey=` parameters in URLs) and keeps only the prefix and the last four characters.
  A small registry of the exact keys this process has handled (`register_secret`) covers the keys
  that have no recognisable shape (hex strings).

`RedactingFilter` applies the by-value layer to stdlib `logging` records (uvicorn, httpx, ...).
`install()` hooks it into every record created in the process, whichever handler ends up
printing it, so no logger needs to opt in.

Masks keep at most a prefix shorter than eight characters and, for values of 20 characters or
more, the last four: enough to recognise a key, never enough to use or search for it.
"""

from collections import OrderedDict
from collections.abc import MutableMapping
import logging
import re
from threading import Lock
from typing import Any

#: names (case-insensitive substrings) whose values are never written
SENSITIVE_NAME = re.compile(
    r"api[_-]?key|apikey|authorization|secret|token|password|cookie|credential|ciphertext",
    re.IGNORECASE,
)
REDACTED = "[redacted]"
_ELLIPSIS = "…"
#: the last four characters are shown only on values at least this long (a short value would
#: give away too much of itself)
SHOW_LAST4_FROM = 20  # (and `****` stands for the ending of a shorter one)

_TAIL = r"[A-Za-z0-9_\-]"
# (pattern, group 1 = the prefix to keep, group 2 = the rest)
_VALUE_PATTERNS: tuple[re.Pattern[str], ...] = (
    # a key starts where a word does: `task_notification_failed` is not an `sk_` key
    re.compile(rf"(?<![A-Za-z0-9_-])(sk-ant-|sk-|sk_)({_TAIL}{{16,}})"),
    re.compile(rf"(?<![A-Za-z0-9_-])(AIza)({_TAIL}{{30,}})"),
    re.compile(rf"(?<![A-Za-z0-9_-])(rdj_|lws_|aek_)({_TAIL}{{12,}})"),
    # a scheme followed by something that looks like a token (long, with a digit), not a word
    re.compile(
        r"(?<![A-Za-z0-9_-])((?:Bearer|Basic)\s+)((?=[A-Za-z0-9._~+/=\-]*\d)[A-Za-z0-9._~+/=\-]{16,})",
        re.IGNORECASE,
    ),
)
# `?apikey=...`, `&key=...`, `api_key: ...`, `"password": "..."`: the name stays, the value goes.
_PARAM = re.compile(
    r"""(?ix)
    (
      (?: [?&] (?: api[_-]?key | key | token | access[_-]?token | secret | x-api-key )
        | (?<![A-Za-z0-9_-]) (?: api[_-]?key | x-api-key | password | secret | access[_-]?token )
          ["']? (?= \s*[:=])
      )
      ["']? \s* [:=] \s* ["']?
    )
    ([^\s"',;}&<>#]{6,})
    """
)

_known: OrderedDict[str, None] = OrderedDict()
_known_lock = Lock()
_KNOWN_MAX = 256
_KNOWN_MIN_LEN = 8


def mask(prefix: str, secret: str) -> str:
    """`prefix` + `…` + the last four of `secret` (only when it is long enough to afford them)."""
    tail = secret[-4:] if len(prefix) + len(secret) >= SHOW_LAST4_FROM else ""
    return f"{prefix}{_ELLIPSIS}{tail}"


def last4(secret: str) -> str:
    """What may be stored and shown of a key: its last four characters, or `****` if it is short
    (not an empty string: the web app reads an empty ending as "no key stored")."""
    return secret[-4:] if len(secret) >= SHOW_LAST4_FROM else "****"


def register_secret(value: str) -> None:
    """Remembers a clear credential this process handled so `redact` can find it by value, in any
    shape. Bounded (the oldest are forgotten) and held in memory only."""
    if len(value) < _KNOWN_MIN_LEN:
        return
    with _known_lock:
        _known.pop(value, None)
        _known[value] = None
        while len(_known) > _KNOWN_MAX:
            _known.popitem(last=False)


def forget_secrets() -> None:
    with _known_lock:
        _known.clear()


def redact(text: str) -> str:
    """`text` with every credential-shaped piece masked. Idempotent."""
    if not text:
        return text
    with _known_lock:
        known = sorted(_known, key=len, reverse=True)
    for value in known:
        if value in text:
            text = text.replace(value, mask("", value))
    # named parameters first: `apikey=sk-ant-...` keeps the last four of the whole value
    text = _PARAM.sub(lambda m: m.group(1) + mask("", m.group(2)), text)
    for pattern in _VALUE_PATTERNS:
        text = pattern.sub(lambda m: mask(m.group(1), m.group(2)), text)
    return text


def _clean(value: Any) -> Any:
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, dict):
        return {k: _clean_field(k, v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return type(value)(_clean(v) for v in value)
    return value


def _clean_field(name: Any, value: Any) -> Any:
    # numbers and flags are counters (`max_tokens`), not credentials
    if isinstance(name, str) and SENSITIVE_NAME.search(name):
        if value is None or isinstance(value, bool | int | float):
            return value
        return REDACTED
    return _clean(value)


def censor(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """structlog processor: put it AFTER `format_exc_info` and before the renderer."""
    return {k: _clean_field(k, v) for k, v in event_dict.items()}


class RedactingFilter(logging.Filter):
    """Masks credentials in the formatted message, the traceback and the stack of a record."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # a broken format string is the logger's problem, not ours
            return True
        clean = redact(message)
        if clean != message:
            record.msg, record.args = clean, None
        if record.exc_info and not record.exc_text:
            record.exc_text = redact(logging.Formatter().formatException(record.exc_info))
        elif record.exc_text:
            record.exc_text = redact(record.exc_text)
        if record.stack_info:
            record.stack_info = redact(record.stack_info)
        return True


_FILTER = RedactingFilter()
_installed = False


def install() -> None:
    """Censors every stdlib record of the process (idempotent): the filter runs when a record is
    created, so it covers uvicorn, granian, httpx and our own loggers, whatever their handlers."""
    global _installed
    for handler in logging.getLogger().handlers:
        if _FILTER not in handler.filters:
            handler.addFilter(_FILTER)
    if _installed:
        return
    _installed = True
    previous = logging.getLogRecordFactory()

    def factory(*args: Any, **kwargs: Any) -> logging.LogRecord:
        record = previous(*args, **kwargs)
        _FILTER.filter(record)
        return record

    logging.setLogRecordFactory(factory)


def quiet_http_clients() -> None:
    """httpx logs every request line at INFO, URL included: keep it to warnings."""
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
