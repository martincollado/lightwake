# SPDX-License-Identifier: AGPL-3.0-or-later
"""The platform audit trail: one `audit_events` row for what happens on the instance.

Beside `audit_log` (the workspace's project activity feed, untouched), this is the trail an
operator reads: who signed in, what was refused, what failed, what was changed. Rules the writers
follow so that auditing never breaks what it observes:

- A SUCCESS is written in the SAME transaction as the action (`record_in_tx`, or `audit()` through
  the session hook below): if the action is rolled back, so is its event.
- A FAILURE, a denial, a 5xx, an exhausted job, goes through `record_detached`: its own connection
  (app role), best effort. If it fails there is one `audit_write_failed` log line and nothing else.
- Everything is validated and normalised in Python BEFORE the INSERT (`build_event`): addresses,
  lengths, enums, censored and size-capped metadata. The same-transaction INSERT also runs inside a
  SAVEPOINT, so an error nobody foresaw cannot abort the action.
- The insert is a Core INSERT with every column set here and no RETURNING: the app role has no
  SELECT on the table.
- Request context (request id, trace id, address, user agent, who) comes from `contextvars` set by
  `lightwake_domain.request_context`; services never pass it by hand.

Personal data: user ids, never addresses. Strings are masked for email shapes, and credentials are
censored by `logsafe`.

Settings (see docs/configuration.md): `AUDIT_ENV` (default `dev`) and `AUDIT_RETENTION_DAYS`
(default 90, at least 1). The product is fixed: `lightwake`.
"""

import asyncio
from collections.abc import Mapping
from contextvars import ContextVar
from dataclasses import dataclass, field
from datetime import UTC, datetime
import hmac
import ipaddress
import json
import math
import re
import threading
import time
from typing import Any
import uuid

from sqlalchemy import event, insert
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
from sqlalchemy.orm import Session
import structlog

from lightwake_domain import logsafe
from lightwake_domain.auth import Actor
from lightwake_domain.persistence.models import AuditEvent

log = structlog.get_logger(__name__)

PRODUCT = "lightwake"
CATEGORIES = frozenset({"user", "admin", "system", "security", "error"})
OUTCOMES = frozenset({"success", "failure", "denied"})
ACTOR_TYPES = frozenset(
    {"user", "operator", "service", "worker", "webhook", "api_key", "mcp", "anonymous"}
)
#: `Actor.via` -> `actor_type`. Anything not listed is a `service`.
VIA_ACTOR_TYPE = {
    "web": "user",
    "mobile": "user",
    "mcp": "mcp",
    "capture": "api_key",
    "space_key": "api_key",
    "scim": "service",
    "operator": "operator",
    "worker": "worker",
    "system": "worker",
}
#: vias whose `user_id` is a label, not a person: no `actor_id`
_NO_ACTOR_ID = frozenset({"worker", "system"})

DEFAULT_RETENTION_DAYS = 90
MAX_ACTION = 80
MAX_TEXT = 200  # target_type / target_id / actor_id
MAX_REQUEST_ID = 64
MAX_USER_AGENT = 256
MAX_METADATA_BYTES = 4096
#: how long a sampled event stays quiet for the same fingerprint (per process)
SAMPLE_WINDOW_S = 60.0
#: how long a detached write may take before it is given up (an outage must not hold a response)
DETACHED_TIMEOUT_S = 3.0

_ACTION = re.compile(r"[^a-z0-9_.:\-]+")
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_ENV = re.compile(r"[a-z0-9_\-]{1,20}")


# ── Configuration ────────────────────────────────────────────────────────────


@dataclass
class AuditConfig:
    env: str = "dev"
    retention_days: int = DEFAULT_RETENTION_DAYS
    #: app-role sessionmaker for the detached writer; None = detached events are dropped silently
    factory: async_sessionmaker[AsyncSession] | None = field(default=None, repr=False)
    #: server secret the email fingerprints are keyed with (the instance's SECRETS_KEY); never logged
    fingerprint_key: str = field(default="", repr=False)


_config = AuditConfig()


def configure(
    *,
    env: str | None = None,
    retention_days: int | None = None,
    factory: async_sessionmaker[AsyncSession] | None = None,
    fingerprint_key: str | None = None,
) -> AuditConfig:
    """Called once at start-up by the API, the MCP and the worker."""
    if env is not None:
        clean = env.strip().lower()
        _config.env = clean if _ENV.fullmatch(clean) else "dev"
    if retention_days is not None:
        _config.retention_days = max(1, int(retention_days))
    if factory is not None:
        _config.factory = factory
    if fingerprint_key is not None:
        _config.fingerprint_key = fingerprint_key
    return _config


def config() -> AuditConfig:
    return _config


class FingerprintKeyMissingError(RuntimeError):
    """No server key to fingerprint emails with (`configure(fingerprint_key=...)`)."""


def email_fingerprint(email: str) -> str:
    """`h:` + HMAC-SHA256 (hex) of the lower-cased, trimmed email, keyed with a subkey derived from
    the instance's server secret. The same address always gives the same value on one instance, so
    «this person came back after deleting their account» can be told by comparing a new sign-up's
    fingerprint with an `account.deleted` event's `actor_id`; the address cannot be recovered from
    it. Changing the server secret changes every fingerprint (older ones stop matching)."""
    secret = _config.fingerprint_key
    if not secret:
        raise FingerprintKeyMissingError("audit fingerprints need the instance's server key")
    subkey = hmac.new(secret.encode(), b"lightwake-audit-email-fingerprint-v1", "sha256").digest()
    digest = hmac.new(subkey, email.strip().lower().encode(), "sha256").hexdigest()
    return f"h:{digest}"


# ── Request context ──────────────────────────────────────────────────────────


@dataclass
class RequestInfo:
    """What is known about the request being served. A MUTABLE holder: the middleware creates it,
    the authentication fills in the actor, and the middleware reads it back afterwards, whichever
    task or context the code in between ran in."""

    request_id: str | None = None
    trace_id: str | None = None
    ip: str | None = None
    user_agent: str | None = None
    actor_type: str | None = None
    actor_id: str | None = None
    workspace_id: uuid.UUID | None = None
    #: set by the error handlers: which refusal this request ended in (`access.denied`, ...)
    event: str | None = None
    event_detail: dict[str, Any] = field(default_factory=dict)


_REQUEST: ContextVar[RequestInfo | None] = ContextVar("lightwake_audit_request", default=None)


def current_request() -> RequestInfo | None:
    return _REQUEST.get()


def set_request(info: RequestInfo | None) -> Any:
    """Returns the token for `reset_request`."""
    return _REQUEST.set(info)


def reset_request(token: Any) -> None:
    _REQUEST.reset(token)


def actor_type_for(via: str) -> str:
    return VIA_ACTOR_TYPE.get(via, "service")


def note_actor(actor: Actor) -> None:
    """The authentication calls this once it knows who is acting, so a refusal later in the same
    request is attributed to them."""
    info = _REQUEST.get()
    if info is None:
        return
    info.actor_type = actor_type_for(actor.via)
    info.actor_id = None if actor.via in _NO_ACTOR_ID else actor.user_id
    info.workspace_id = actor.workspace_id


# ── Categories ───────────────────────────────────────────────────────────────

#: Exact actions. Everything that is not a plain business action is listed on purpose.
CATEGORY_EXACT: dict[str, str] = {
    # security: who gets in, who may do what, credentials
    "auth.login": "security",
    "auth.logout": "security",
    "auth.admission_denied": "security",
    "auth.session_revoked": "security",
    "access.denied": "security",
    "ratelimit.rejected": "security",
    "quota.rejected": "security",
    "ai.budget_exceeded": "security",
    "capture.grant_revoked": "security",
    "integration.configured": "security",
    "integration.enabled": "security",
    # system: the platform doing its own work, or failing at it
    "job.failed": "system",
    "job.stuck": "system",
    "ai.call_failed": "system",
    "mail.send_failed": "system",
    "audit.retention": "system",
    "migration.applied": "system",
    "snapshot.pruned": "system",
    "webhook.stripe.received": "system",
    "webhook.stripe.failed": "system",
    # error
    "http.5xx": "error",
}
#: Prefixes, longest first at lookup time. `admin` is the operator's own actions.
CATEGORY_PREFIX: dict[str, str] = {
    "access.": "security",
    "account.": "security",
    "integration.": "security",
    "member.": "security",
    "project.member_": "security",
    "team.member_": "security",
    "mcp_token.": "security",
    "space_key.": "security",
    "provider_key.": "security",
    "scim.": "security",
    "scim_token.": "security",
    "user.": "security",  # suspension, reactivation, account deletion
    "workspace.": "security",
    "operator.": "admin",
    "webhook.": "system",
    "job.": "system",
}
#: The business actions that stay `user`: a prefix here is a decision, not a default. A new prefix
#: that is in neither table fails `test_audit_events_categories`.
USER_PREFIXES: set[str] = {
    "asset.",
    "assistant.",
    "comments.",
    "conform_package.",
    "cues.",
    "documents.",
    "guide.",
    "locations.",
    "markers.",
    "mix_spans.",
    "parts.",
    "people.",
    "permits.",
    "settings.",
    "voice_blocks.",
    "audio.",
    "brief.",
    "canvas.",
    "checklist.",
    "comment.",
    "document.",
    "dossier.",
    "export.",
    "frame.",
    "gear.",
    "gear_model.",
    "generation.",
    "location.",
    "montage.",
    "narrator.",
    "part.",
    "permit.",
    "person.",
    "project.",
    "proposal.",
    "reference.",
    "runner_package.",
    "scouting.",
    "share.",
    "shot.",
    "shots.",
    "snapshot.",
    "spend.",
    "studio.",
    "take.",
    "takes.",
    "team.",
    "thread.",
}


def register_categories(
    exact: Mapping[str, str] | None = None,
    prefixes: Mapping[str, str] | None = None,
    user_prefixes: set[str] | None = None,
) -> None:
    """An edition (Cloud, Enterprise) classifies the actions it adds with the same map."""
    for table, items in ((CATEGORY_EXACT, exact), (CATEGORY_PREFIX, prefixes)):
        for key, category in (items or {}).items():
            if category not in CATEGORIES:
                raise ValueError(f"unknown audit category {category!r} for {key!r}")
            table[key] = category
    USER_PREFIXES.update(user_prefixes or ())


def classified(action: str) -> str | None:
    """The category an action was classified into ON PURPOSE, or None when it falls to the default."""
    if action in CATEGORY_EXACT:
        return CATEGORY_EXACT[action]
    for prefix in sorted(CATEGORY_PREFIX, key=len, reverse=True):
        if action.startswith(prefix):
            return CATEGORY_PREFIX[prefix]
    if any(action.startswith(p) for p in USER_PREFIXES):
        return "user"
    return None


def category_for(action: str) -> str:
    return classified(action) or "user"


# ── Normalisation ────────────────────────────────────────────────────────────


def _text(value: object, limit: int) -> str | None:
    if value is None:
        return None
    s = value if isinstance(value, str) else str(value)
    s = _EMAIL.sub("[email]", logsafe.redact(s.replace("\x00", "")))
    s = s.strip()[:limit]
    return s or None


def clean_action(action: object) -> str:
    s = _ACTION.sub("_", str(action or "").strip().lower())[:MAX_ACTION].strip("_")
    return s or "unknown"


def clean_ip(value: object) -> str | None:
    """A valid address or None. `-` (the shared bucket of the rate limiter) and garbage are None."""
    if value is None:
        return None
    raw = str(value).strip().strip("[]").split("%", 1)[0]
    try:
        return str(ipaddress.ip_address(raw))
    except ValueError:
        return None


def _json_safe(value: Any, depth: int = 0) -> Any:
    if value is None or isinstance(value, bool | int):
        return value
    if isinstance(value, float):
        return value if math.isfinite(value) else str(value)
    if isinstance(value, str):
        return _text(value, 500) or ""
    if depth >= 4:
        return _text(value, 100) or ""
    if isinstance(value, Mapping):
        out: dict[str, Any] = {}
        for i, (k, v) in enumerate(value.items()):
            if i >= 40:
                out["truncated"] = True
                break
            out[(_text(k, 60) or "_")] = _json_safe(v, depth + 1)
        return out
    if isinstance(value, list | tuple | set | frozenset):
        items = list(value)
        return [_json_safe(v, depth + 1) for v in items[:20]]
    return _text(value, 200) or ""


def _size(data: object) -> int:
    return len(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode())


def clean_metadata(raw: object) -> dict[str, Any]:
    """Censored (credentials by name and by value, email shapes), JSON-safe and at most 4 KB. Over
    the limit, whole keys are dropped from the end and `truncated: true` says so."""
    if not isinstance(raw, Mapping) or not raw:
        return {}
    try:
        data = _json_safe(logsafe.sanitize(dict(raw)))
    except Exception:  # a value that defeats every cleaner: nothing is better than a crash
        return {"unreadable": True}
    if not isinstance(data, dict):
        return {}
    if _size(data) <= MAX_METADATA_BYTES:
        return data
    kept: dict[str, Any] = {"truncated": True}
    for key, value in data.items():
        if isinstance(value, str) and len(value) > 120:
            value = value[:120]
        trial = {**kept, key: value}
        if _size(trial) > MAX_METADATA_BYTES:
            continue
        kept = trial
    return kept


def build_event(
    action: object,
    *,
    category: str | None = None,
    outcome: str = "success",
    actor_type: str | None = None,
    actor_id: object = None,
    workspace_id: uuid.UUID | str | None = None,
    target_type: object = None,
    target_id: object = None,
    metadata: object = None,
    request: RequestInfo | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """The row to insert, validated: it never raises and never holds a value the table refuses.
    Missing request fields come from the context of the request being served."""
    ctx = request if request is not None else _REQUEST.get()
    act = clean_action(action)
    cat = category if category in CATEGORIES else category_for(act)
    out = outcome if outcome in OUTCOMES else "success"
    kind = actor_type if actor_type in ACTOR_TYPES else None
    who = actor_id
    ws = workspace_id
    if kind is None:
        kind = ctx.actor_type if ctx and ctx.actor_type in ACTOR_TYPES else "anonymous"
        if who is None and ctx is not None:
            who = ctx.actor_id
    if ws is None and ctx is not None:
        ws = ctx.workspace_id
    try:
        ws_id = ws if isinstance(ws, uuid.UUID) or ws is None else uuid.UUID(str(ws))
    except ValueError:
        ws_id = None
    when = now or datetime.now(UTC)
    return {
        "id": uuid.uuid4(),
        "at": when,
        "product": PRODUCT,
        "env": _config.env,
        "category": cat,
        "action": act,
        "outcome": out,
        "actor_type": kind,
        "actor_id": _text(who, MAX_TEXT),
        "workspace_id": ws_id,
        "target_type": _text(target_type, 40),
        "target_id": _text(target_id, MAX_TEXT),
        "request_id": _text(ctx.request_id, MAX_REQUEST_ID) if ctx else None,
        "trace_id": _text(ctx.trace_id, MAX_REQUEST_ID) if ctx else None,
        "ip": clean_ip(ctx.ip) if ctx else None,
        "user_agent": _text(ctx.user_agent, MAX_USER_AGENT) if ctx else None,
        "metadata": clean_metadata(metadata),
    }


def event_for_actor(
    actor: Actor,
    action: str,
    target: str | None = None,
    detail: Mapping[str, object] | None = None,
    *,
    outcome: str = "success",
) -> dict[str, Any]:
    """What `audit()` writes: the actor's own fields beat the request's (an operator acting on a
    workspace, a worker acting for one)."""
    act = clean_action(action)
    metadata: dict[str, Any] = dict(detail or {})
    return build_event(
        act,
        outcome=outcome,
        actor_type=actor_type_for(actor.via),
        actor_id=None if actor.via in _NO_ACTOR_ID else actor.user_id,
        workspace_id=actor.workspace_id,
        target_type=act.split(".", 1)[0],
        target_id=target,
        metadata=metadata,
    )


def refusal_for(exc: BaseException) -> tuple[str, dict[str, Any]] | None:
    """Which security event a domain error is, or None: a refusal of permission (`access.denied`), a
    quota or plan limit (`quota.rejected`), an AI budget or credit limit (`ai.budget_exceeded`).
    The edition decides by raising `EntitlementDeniedError` (Cloud too), so this covers it."""
    from lightwake_domain.errors import (
        BudgetError,
        EntitlementDeniedError,
        ForbiddenError,
        QuotaExceededError,
    )

    if isinstance(exc, ForbiddenError):
        return "access.denied", {"code": exc.code}
    if isinstance(exc, QuotaExceededError):
        return "quota.rejected", {"code": exc.code}
    if isinstance(exc, BudgetError):
        return "ai.budget_exceeded", {"code": exc.code}
    if isinstance(exc, EntitlementDeniedError):
        action = "ai.budget_exceeded" if exc.code.startswith("credits") else "quota.rejected"
        return action, {"code": exc.code}
    return None


# ── Same-transaction writer ──────────────────────────────────────────────────

_PENDING = "lightwake_audit_events_pending"


def queue(session: AsyncSession, row: dict[str, Any]) -> None:
    """For the synchronous `audit()`: the row waits on the session and is inserted, inside a
    savepoint, at the next flush (a commit always flushes, and `audit()` also adds its
    `audit_log` row, so a flush always comes). Rolled back with the action."""
    session.sync_session.info.setdefault(_PENDING, []).append(row)


def _insert_guarded(session: Session, row: dict[str, Any]) -> None:
    """Sync (inside the flush). A SAVEPOINT around one Core INSERT with no RETURNING."""
    try:
        conn = session.connection()
        with conn.begin_nested():
            conn.execute(insert(AuditEvent).values(**row))
    except Exception as exc:  # an event nobody foresaw must not abort the action
        log.warning("audit_write_failed", action=row.get("action"), error=type(exc).__name__)


@event.listens_for(Session, "before_flush")
def _drain_pending(session: Session, _ctx: object, _instances: object) -> None:
    rows = session.info.pop(_PENDING, None)
    for row in rows or ():
        _insert_guarded(session, row)


@event.listens_for(Session, "after_rollback")
def _forget_pending(session: Session) -> None:
    session.info.pop(_PENDING, None)


async def record_in_tx(
    session: AsyncSession,
    action: str,
    *,
    category: str | None = None,
    outcome: str = "success",
    actor_type: str | None = None,
    actor_id: object = None,
    workspace_id: uuid.UUID | str | None = None,
    target_type: object = None,
    target_id: object = None,
    metadata: object = None,
    request: RequestInfo | None = None,
) -> None:
    """A success, in the transaction of `session` (any role that may INSERT). For the writers that
    have no `Actor` (suspension by an operator, the retention sweep) and for the other editions."""
    row = build_event(
        action,
        category=category,
        outcome=outcome,
        actor_type=actor_type,
        actor_id=actor_id,
        workspace_id=workspace_id,
        target_type=target_type,
        target_id=target_id,
        metadata=metadata,
        request=request,
    )
    try:
        async with session.begin_nested():
            await session.execute(insert(AuditEvent).values(**row))
    except Exception as exc:
        log.warning("audit_write_failed", action=row["action"], error=type(exc).__name__)


# ── Detached (best effort) writer ────────────────────────────────────────────


async def _write_detached(row: dict[str, Any]) -> None:
    factory = _config.factory
    if factory is None:
        return
    try:
        async with asyncio.timeout(DETACHED_TIMEOUT_S):
            async with factory() as session, session.begin():
                await session.execute(insert(AuditEvent).values(**row))
    except Exception as exc:  # includes TimeoutError; auditing must never break the caller
        log.warning("audit_write_failed", action=row.get("action"), error=type(exc).__name__)


async def record_detached(
    action: str,
    *,
    category: str | None = None,
    outcome: str = "failure",
    actor_type: str | None = None,
    actor_id: object = None,
    workspace_id: uuid.UUID | str | None = None,
    target_type: object = None,
    target_id: object = None,
    metadata: object = None,
    request: RequestInfo | None = None,
) -> None:
    """A failure, a denial, a 5xx: its own connection and transaction, after the caller's rollback.
    Never raises."""
    try:
        row = build_event(
            action,
            category=category,
            outcome=outcome,
            actor_type=actor_type,
            actor_id=actor_id,
            workspace_id=workspace_id,
            target_type=target_type,
            target_id=target_id,
            metadata=metadata,
            request=request,
        )
        await _write_detached(row)
    except Exception as exc:  # build_event does not raise; this is the last net
        log.warning("audit_write_failed", action=str(action)[:80], error=type(exc).__name__)


class Sampler:
    """At most one event per fingerprint per window, per process; the ones skipped in between are
    counted and the next written one says how many (`suppressed`)."""

    def __init__(self, window_s: float = SAMPLE_WINDOW_S, max_keys: int = 2048) -> None:
        self.window_s = window_s
        self.max_keys = max_keys
        self._lock = threading.Lock()
        self._last: dict[str, tuple[float, int]] = {}

    def reset(self) -> None:
        with self._lock:
            self._last.clear()

    def take(self, key: str, now: float | None = None) -> int | None:
        """None = skip this one; else how many were suppressed since the last written one."""
        t = time.monotonic() if now is None else now
        with self._lock:
            last = self._last.get(key)
            if last is not None and t - last[0] < self.window_s:
                self._last[key] = (last[0], last[1] + 1)
                return None
            if len(self._last) >= self.max_keys:
                self._last.clear()
            self._last[key] = (t, 0)
            return last[1] if last else 0


SAMPLER = Sampler()


async def record_sampled(
    action: str,
    fingerprint: str,
    *,
    metadata: Mapping[str, object] | None = None,
    **fields: Any,
) -> None:
    """`record_detached` for what can come in floods (a 5xx loop, a client hammering a limit): one
    row per `fingerprint` per minute, with `metadata.suppressed` counting the ones skipped."""
    skipped = SAMPLER.take(f"{action}|{fingerprint}")
    if skipped is None:
        return
    meta = dict(metadata or {})
    if skipped:
        meta["suppressed"] = skipped
    await record_detached(action, metadata=meta, **fields)
