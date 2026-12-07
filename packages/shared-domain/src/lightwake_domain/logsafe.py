# SPDX-License-Identifier: AGPL-3.0-or-later
"""Credential censorship for everything the services write down as text: logs, job errors.

Two layers, both pure and cheap:

- by NAME: a structlog processor (`censor`) replaces the value of any field whose name says it is
  a credential (`api_key`, `authorization`, `token`, ...);
- by VALUE: `redact` finds credential-shaped text in any string (provider key prefixes, `Bearer`
  tokens, `apikey=` parameters in URLs) and keeps only the prefix and the last four characters.
  A small registry of the exact keys this process has DECRYPTED (`register_secret`, called only
  from `provider_keys.load_for_adapter`) covers the keys that have no recognisable shape (hex
  strings). Nothing a caller merely submits is registered: the registry is process-wide, so a
  submitted string would rewrite other tenants' text. A candidate under test is masked in its own
  request only (`scoped_secret`).

`RedactingFilter` applies the by-value layer to stdlib `logging` records (uvicorn, httpx, ...).
`install()` hooks it into every record created in the process, whichever handler ends up
printing it, so no logger needs to opt in.

Masks keep at most a prefix shorter than eight characters and, for values of 20 characters or
more, the last four: enough to recognise a key, never enough to use or search for it.
"""

from collections import OrderedDict
from collections.abc import Generator, MutableMapping
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import date, datetime, time, timedelta
from decimal import Decimal
from enum import Enum
import logging
import re
from threading import Lock
from typing import Any
from uuid import UUID

#: names (case-insensitive substrings) whose values are never written
SENSITIVE_NAME = re.compile(
    r"api[_-]?key|apikey|authorization|secret|token|password|cookie|credential|ciphertext",
    re.IGNORECASE,
)
#: names that are a credential only when they are exactly this (`key_id`, `prefix` or `last4` are not)
SENSITIVE_EXACT = frozenset({"key"})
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
    re.compile(rf"(?<![A-Za-z0-9_-])(rdj_|lws_|aek_|r8_|ghp_|gho_|ghu_|ghs_|ghr_)({_TAIL}{{12,}})"),
    re.compile(rf"(?<![A-Za-z0-9_-])(github_)(pat_{_TAIL}{{20,}})"),
    # a scheme followed by something long that looks like a token (a token need not have a digit;
    # a prose word after "Bearer" is shorter than sixteen characters)
    re.compile(
        r"(?<![A-Za-z0-9_-])((?:Bearer|Basic)\s+)([A-Za-z0-9._~+/=\-]{16,})",
        re.IGNORECASE,
    ),
    # `Api-Key <v>` and `Client-ID <v>` (Unsplash) schemes: the value must hold a digit, so a long
    # prose word after them is left alone
    re.compile(
        r"(?<![A-Za-z0-9_-])((?:Api-?Key|Client-ID)\s+)((?=[A-Za-z0-9._~+/=\-]*\d)[A-Za-z0-9._~+/=\-]{16,})",
        re.IGNORECASE,
    ),
)
# `Authorization: <anything>`: with or without a scheme (`Bearer`, `Basic`, `token`, ...) the
# credential is the value, and the scheme stays. Values already masked are shorter than eight.
_AUTHORIZATION = re.compile(
    r"""(?ix)
    ((?<![A-Za-z0-9_-]) authorization ["']? \s* [:=] \s* ["']?
      (?: (?: bearer | basic | token | client-id | api-?key ) \s+ )? )
    (?! (?: bearer | basic | token | client-id | api-?key ) \s )  # a scheme word is not the value
    ([^\s"',;}&<>#]{8,})
    """
)
# `https://user:password@host`: the password goes. Bounded pieces, so it stays linear. A password
# that is already a mask (`…xyz1`) is left as it is (idempotent).
_USERINFO = re.compile(
    r"(?<![A-Za-z0-9+.\-])([A-Za-z][A-Za-z0-9+.\-]{1,15}://[^\s/:@]{1,128}:)(?!…)([^\s/@]{1,256})(?=@)"
)
# `?apikey=...`, `&key=...`, `api_key: ...`, `"password": "..."`: the name stays, the value goes.
_PARAM = re.compile(
    r"""(?ix)
    (
      (?: [?&] (?: api[_-]?key | key | token | access[_-]?token | secret | x-api-key )
        | (?<![A-Za-z0-9_-]) (?: xi-api-key | x-goog-api-key | x-litellm-api-key | api[_-]?key | x-api-key | password | secret | access[_-]?token )
          ["']? (?= \s*[:=])
      )
      ["']? \s* [:=] \s* ["']?
    )
    ([^\s"',;}&<>#]{6,})
    """
)

_known: OrderedDict[str, None] = OrderedDict()
_known_lock = Lock()
#: only keys that came out of `decrypt` get in, so the cap is about real stored keys; it is large
#: so that evicting one takes thousands of real keys, not a handful of requests
_KNOWN_MAX = 4096
#: a real provider key is longer than this; a short string would rewrite ordinary text
_KNOWN_MIN_LEN = 20
#: what a registrable value looks like: one unbroken run of key characters. Prose (spaces, colons,
#: quotes) never is, so a stored sentence cannot be turned into a find-and-replace on everybody's text
_KEY_SHAPE = re.compile(r"[A-Za-z0-9_\-.~+/=]+")
_sorted_known: tuple[str, ...] | None = None  # longest first; rebuilt after a change
#: a credential under test, masked only while the request that submitted it runs (never shared
#: with other requests, so submitting a string cannot change what anybody else sees)
_scoped: ContextVar[tuple[str, ...]] = ContextVar("logsafe_scoped_secrets", default=())
_SCOPED_MIN_LEN = 8


def mask(prefix: str, secret: str) -> str:
    """`prefix` + `…` + the last four of `secret` (only when it is long enough to afford them)."""
    tail = secret[-4:] if len(prefix) + len(secret) >= SHOW_LAST4_FROM else ""
    return f"{prefix}{_ELLIPSIS}{tail}"


def last4(secret: str) -> str:
    """What may be stored and shown of a key: its last four characters, or `****` if it is short
    (not an empty string: the web app reads an empty ending as "no key stored")."""
    return secret[-4:] if len(secret) >= SHOW_LAST4_FROM else "****"


def register_secret(value: str) -> None:
    """Remembers a clear credential this process DECRYPTED so `redact` can find it by value, in any
    shape. Call it only with a value that came out of `decrypt`, never with something a caller
    submitted (the registry is shared by every tenant). Only key-shaped values are kept (20+
    characters, no spaces or punctuation of prose). Bounded and held in memory only."""
    global _sorted_known
    if len(value) < _KNOWN_MIN_LEN or not _KEY_SHAPE.fullmatch(value):
        return
    with _known_lock:
        if value in _known:
            _known.move_to_end(value)
            return
        _known[value] = None
        while len(_known) > _KNOWN_MAX:
            _known.popitem(last=False)
        _sorted_known = None


def forget_secrets() -> None:
    global _sorted_known
    with _known_lock:
        _known.clear()
        _sorted_known = None


@contextmanager
def scoped_secret(value: str) -> Generator[None]:
    """Masks `value` (a credential submitted for a test) in everything `redact` handles in this
    context (this request's task and the ones it spawns) until the block ends. Not shared."""
    if len(value) < _SCOPED_MIN_LEN:
        yield
        return
    token = _scoped.set((*_scoped.get(), value))
    try:
        yield
    finally:
        _scoped.reset(token)


def redact(text: str, *, also: tuple[str, ...] = ()) -> str:
    """`text` with every credential-shaped piece masked. Idempotent. `also` are exact values to
    mask in this call only (a candidate that must not appear in an error text)."""
    if not text:
        return text
    global _sorted_known
    with _known_lock:
        if _sorted_known is None:
            _sorted_known = tuple(sorted(_known, key=len, reverse=True))
        known = _sorted_known
    extra = sorted({*_scoped.get(), *also}, key=len, reverse=True)
    for value in (*known, *extra):
        if len(value) >= _SCOPED_MIN_LEN and value in text:
            text = text.replace(value, mask("", value))
    # named parameters first: `apikey=sk-ant-...` keeps the last four of the whole value
    text = _AUTHORIZATION.sub(lambda m: m.group(1) + mask("", m.group(2)), text)
    text = _PARAM.sub(lambda m: m.group(1) + mask("", m.group(2)), text)
    text = _USERINFO.sub(lambda m: m.group(1) + mask("", m.group(2)), text)
    for pattern in _VALUE_PATTERNS:
        text = pattern.sub(lambda m: mask(m.group(1), m.group(2)), text)
    return text


#: values that are data, not text: kept as they are
_PLAIN = (bool, int, float, Decimal, UUID, datetime, date, time, timedelta, Enum)


def _text(value: Any) -> str:
    """`value` as censored text, whatever it is (an exception keeps its class name)."""
    try:
        if isinstance(value, BaseException):
            return redact(f"{type(value).__name__}: {value}")
        return redact(str(value))
    except Exception:  # a value whose own `__str__` fails
        return REDACTED


def _clean(value: Any) -> Any:
    if value is None or (isinstance(value, _PLAIN) and not isinstance(value, str)):
        return value
    if isinstance(value, str):
        return redact(value)
    if isinstance(value, bytes | bytearray):
        return redact(bytes(value).decode("utf-8", errors="replace"))
    if isinstance(value, dict):
        return {k: _clean_field(k, v) for k, v in value.items()}
    if isinstance(value, list):
        return [_clean(v) for v in value]
    if isinstance(value, tuple):  # also a namedtuple: rebuilt as a plain tuple
        return tuple(_clean(v) for v in value)
    if isinstance(value, set | frozenset):
        return [_clean(v) for v in value]  # a list: cleaned elements need not be hashable
    return _text(value)  # an exception, an object: whatever the renderer would print


def sanitize(value: Any) -> Any:
    """`redact` applied to every string inside `value` (dicts and lists too), and field names that
    say they are a credential blanked. For results and payloads that are about to be stored."""
    return _clean(value)


def _clean_field(name: Any, value: Any) -> Any:
    # numbers and flags are counters (`max_tokens`), not credentials
    if isinstance(name, str) and (
        SENSITIVE_NAME.search(name) or name.strip().lower() in SENSITIVE_EXACT
    ):
        if value is None or isinstance(value, bool | int | float):
            return value
        return REDACTED
    return _clean(value)


def censor(
    _logger: Any, _method: str, event_dict: MutableMapping[str, Any]
) -> MutableMapping[str, Any]:
    """structlog processor: put it AFTER `format_exc_info` and before the renderer."""
    # a log call never raises: a field that cannot be censored is dropped to the mask
    out: dict[str, Any] = {}
    for k, v in event_dict.items():
        try:
            out[k] = _clean_field(k, v)
        except Exception:  # RecursionError on a cyclic value, a hostile __str__, ...
            out[k] = REDACTED
    return out


_STD_ATTRS = frozenset(logging.LogRecord("", 0, "", 0, "", (), None).__dict__) | {
    "message",
    "asctime",
    "taskName",
}


class RedactingFilter(logging.Filter):
    """Masks credentials in the formatted message, the traceback, the stack and the `extra` fields
    of a record."""

    def filter(self, record: logging.LogRecord) -> bool:
        # `extra={...}` fields are set on the record after the factory made it, so they are cleaned
        # here too (this filter also sits on the handlers and in `Logger.makeRecord`).
        for name in [k for k in record.__dict__ if k not in _STD_ATTRS]:
            try:
                record.__dict__[name] = _clean_field(name, record.__dict__[name])
            except Exception:  # a log call never raises
                record.__dict__[name] = REDACTED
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

    original_make_record = logging.Logger.makeRecord

    def make_record(self: logging.Logger, *args: Any, **kwargs: Any) -> logging.LogRecord:
        record = original_make_record(self, *args, **kwargs)  # `extra` is applied in here
        _FILTER.filter(record)
        return record

    logging.Logger.makeRecord = make_record


def quiet_http_clients() -> None:
    """httpx logs every request line at INFO, URL included: keep it to warnings."""
    for name in ("httpx", "httpcore"):
        logging.getLogger(name).setLevel(logging.WARNING)
