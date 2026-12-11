# SPDX-License-Identifier: AGPL-3.0-or-later
"""Suspending people and workspaces, and cutting access in an incident (ADR-054).

The data is never touched: a suspension only stops access, and reactivating restores it as it was.

Two halves:

- **The check**, `ensure_active`, is what every way of resolving a person into an `Actor` calls
  (`workspaces.resolve_member`, `member_in`, personal tokens, space keys, the MCP key, the worker's
  claim and the share links). It fails closed with `AccountSuspendedError` (checked first) or
  `WorkspaceSuspendedError`.
- **The operations**, for the operator console of an edition (Cloud) and nobody else: the base
  exposes no HTTP route for them. Every one takes a session that BYPASSES RLS (the owner role) and
  an `operator` label `<via>:<id>` (`operator:ana@example.com`) for `audit_log.actor` (cut to its 64
  characters). A reason of at least 3 characters is mandatory. Suspending and
  reactivating are idempotent: asking for the state it already is in changes nothing and returns
  `changed: False`. The caller commits.

Caches: the API forgets its cached people at the next access event (sent at commit, so every API
replica does); the MCP's own cache (and a replica that missed the event) honours a change within
15 seconds at most.
"""

from datetime import UTC, datetime
import re
from typing import Any, cast
import uuid

from sqlalchemy import ColumnElement, CursorResult, delete, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role
from lightwake_domain.errors import (
    AccountSuspendedError,
    NotFoundError,
    ValidationError,
    WorkspaceSuspendedError,
)
from lightwake_domain.persistence.models import (
    AuthSession,
    AuthUser,
    ClientShare,
    McpToken,
    Member,
    SpaceKey,
    Workspace,
)
from lightwake_domain.persistence.oauth_models import McpOAuthGrant
from lightwake_domain.services import access
from lightwake_domain.services.common import audit

MIN_REASON = 3
MAX_ACTOR = 64  # audit_log.actor
MAX_TARGET = 120  # audit_log.target
REVOKABLE = frozenset({"sessions", "mcp_tokens", "space_keys", "shares"})
#: what each kind of target can have revoked: a workspace has no sessions of its own (people keep
#: theirs, and only lose that workspace), and a link or a client share belongs to one workspace
_FOR_USER = frozenset({"sessions", "mcp_tokens", "space_keys"})
_FOR_WORKSPACE = frozenset({"mcp_tokens", "space_keys", "shares"})
_OPERATOR = re.compile(r"^([a-z][a-z_]*):(\S.*)$")


# ── The check ───────────────────────────────────────────────────────────────


async def user_suspended(session: AsyncSession, user_id: str) -> bool:
    """Whether this login is suspended. Ids that are not rows of `user` (the dev user of a bypass,
    the MCP API key) are never suspended. Read fresh, never from the identity map."""
    at = (
        await session.execute(select(AuthUser.suspended_at).where(AuthUser.id == user_id))
    ).scalar_one_or_none()
    return at is not None


async def workspace_suspended(session: AsyncSession, workspace_id: uuid.UUID) -> bool:
    at = (
        await session.execute(select(Workspace.suspended_at).where(Workspace.id == workspace_id))
    ).scalar_one_or_none()
    return at is not None


async def ensure_active(
    session: AsyncSession, *, user_id: str | None = None, workspace_id: uuid.UUID | None = None
) -> None:
    """Raises `AccountSuspendedError` when the person is suspended, else `WorkspaceSuspendedError`
    when the workspace is. The person goes first: a suspended person is never told about a
    workspace. Owner-role session (or any that can read `user` and `workspaces`)."""
    if user_id is not None and await user_suspended(session, user_id):
        raise AccountSuspendedError("this account is suspended")
    if workspace_id is not None and await workspace_suspended(session, workspace_id):
        raise WorkspaceSuspendedError("this workspace is suspended", workspace_id=workspace_id)


# ── The operations ──────────────────────────────────────────────────────────


def _reason(reason: str) -> str:
    text = (reason or "").strip()
    if len(text) < MIN_REASON:
        raise ValidationError(f"a reason of at least {MIN_REASON} characters is required")
    return text


def _operator(operator: str) -> tuple[str, str]:
    """`<via>:<id>` cut to the 64 characters of `audit_log.actor` (as Cloud does with the email of
    `operator:<email>`: a long address must not fail an incident action): `(via, id)`."""
    label = (operator or "").strip()[:MAX_ACTOR]
    found = _OPERATOR.match(label)
    if found is None:
        raise ValidationError("operator must look like 'operator:<id>'")
    return found.group(1), found.group(2)


def _actor_in(workspace_id: uuid.UUID, operator: str) -> Actor:
    via, who = _operator(operator)
    return Actor(workspace_id=workspace_id, user_id=who, role=Role.OWNER, via=via)


async def _memberships(session: AsyncSession, user_id: str) -> list[tuple[uuid.UUID, uuid.UUID]]:
    """`(workspace id, member id)` of every workspace the person belongs to."""
    rows = await session.execute(
        select(Member.workspace_id, Member.id)
        .where(Member.user_id == user_id)
        .order_by(Member.created_at, Member.id)
    )
    return [(w, m) for w, m in rows.all()]


async def _user(session: AsyncSession, user_id: str) -> AuthUser:
    row = (
        await session.execute(select(AuthUser).where(AuthUser.id == user_id))
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("user not found", user_id=user_id)
    return row


async def _workspace(session: AsyncSession, workspace_id: uuid.UUID) -> Workspace:
    row = (
        await session.execute(select(Workspace).where(Workspace.id == workspace_id))
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("workspace not found", workspace_id=str(workspace_id))
    return row


async def _audit_user(
    session: AsyncSession, user: AuthUser, action: str, operator: str, **detail: object
) -> int:
    """One row in every workspace the person belongs to; the access event makes each API replica
    forget its cached actors and drops the person's live sockets. Returns how many workspaces."""
    members = await _memberships(session, user.id)
    for workspace_id, member_id in members:
        audit(
            session,
            _actor_in(workspace_id, operator),
            action,
            user.email[:MAX_TARGET],
            **detail,
        )
        await access.access_changed(session, workspace_id, member_id, None)
    return len(members)


async def suspend_user(
    session: AsyncSession, user_id: str, *, reason: str, operator: str
) -> dict[str, object]:
    """Suspends the login: from now on every way in is refused and every session is deleted, so
    the person is signed out at once. Nothing else is deleted. Already suspended: no change."""
    reason = _reason(reason)
    _operator(operator)
    user = await _user(session, user_id)
    if user.suspended_at is not None:
        return {"changed": False, "sessions_deleted": 0, "workspaces_audited": 0}
    user.suspended_at = datetime.now(UTC)
    user.suspended_reason = reason
    sessions = await _delete_sessions(session, user_id)
    audited = await _audit_user(
        session, user, "user.suspend", operator, reason=reason, sessions_deleted=sessions
    )
    # a person with no membership leaves no audit row (the log is per workspace): say so
    return {"changed": True, "sessions_deleted": sessions, "workspaces_audited": audited}


async def reactivate_user(
    session: AsyncSession, user_id: str, *, reason: str, operator: str
) -> dict[str, object]:
    """Lifts the suspension. Sessions that were deleted stay deleted: the person signs in again."""
    reason = _reason(reason)
    _operator(operator)
    user = await _user(session, user_id)
    if user.suspended_at is None:
        return {"changed": False, "workspaces_audited": 0}
    user.suspended_at = None
    user.suspended_reason = None
    audited = await _audit_user(session, user, "user.reactivate", operator, reason=reason)
    return {"changed": True, "workspaces_audited": audited}


async def suspend_workspace(
    session: AsyncSession, workspace_id: uuid.UUID, *, reason: str, operator: str
) -> dict[str, object]:
    """Suspends the workspace: nobody acts in it (API, MCP, keys, tokens), its share links answer
    404 and its queued jobs wait. The data stays. Already suspended: no change."""
    reason = _reason(reason)
    _operator(operator)
    ws = await _workspace(session, workspace_id)
    if ws.suspended_at is not None:
        return {"changed": False}
    ws.suspended_at = datetime.now(UTC)
    ws.suspended_reason = reason
    audit(
        session,
        _actor_in(workspace_id, operator),
        "workspace.suspend",
        ws.name[:MAX_TARGET],
        reason=reason,
    )
    await access.access_changed(session, workspace_id, None, None)
    return {"changed": True}


async def reactivate_workspace(
    session: AsyncSession, workspace_id: uuid.UUID, *, reason: str, operator: str
) -> dict[str, object]:
    reason = _reason(reason)
    _operator(operator)
    ws = await _workspace(session, workspace_id)
    if ws.suspended_at is None:
        return {"changed": False}
    ws.suspended_at = None
    ws.suspended_reason = None
    audit(
        session,
        _actor_in(workspace_id, operator),
        "workspace.reactivate",
        ws.name[:MAX_TARGET],
        reason=reason,
    )
    await access.access_changed(session, workspace_id, None, None)
    return {"changed": True}


async def _delete_sessions(session: AsyncSession, user_id: str) -> int:
    result = await session.execute(delete(AuthSession).where(AuthSession.userId == user_id))
    return int(cast("CursorResult[Any]", result).rowcount or 0)


async def _revoke(
    session: AsyncSession,
    model: type[McpToken | McpOAuthGrant | SpaceKey | ClientShare],
    *conditions: ColumnElement[bool],
) -> int:
    """Sets `revoked_at` on the live rows that match; returns how many."""
    result = await session.execute(
        update(model)
        .where(model.revoked_at.is_(None), *conditions)
        .values(revoked_at=datetime.now(UTC))
    )
    return int(cast("CursorResult[Any]", result).rowcount or 0)


async def revoke_access(
    session: AsyncSession,
    *,
    workspace_id: uuid.UUID | None = None,
    user_id: str | None = None,
    what: set[str] | frozenset[str],
    reason: str,
    operator: str,
) -> dict[str, object]:
    """Cuts the credentials of ONE target in an incident. IRREVERSIBLE: a revoked token, grant,
    key or share link stays revoked (only the person can make a new one; there is no undo, and
    reactivating a suspension does not bring them back). Sessions deleted only sign the person out.

    Exactly one of `workspace_id` or `user_id`:

    - a user: `sessions` (all deleted), `mcp_tokens` (their personal tokens in every workspace AND
      their MCP/app OAuth grants: Claude, the mobile app and the clipper) and `space_keys` (the
      keys they made);
    - a workspace: `mcp_tokens` (personal tokens bound to it and the OAuth grants consented in
      it), `space_keys` and `shares` (client links).

    A `what` that does not apply to the target is refused, so a wrong call cannot look like it
    worked. Returns `{"revoked": {what: count of live rows revoked}, "workspaces_audited": n}`; one
    `access.revoke` audit row per affected workspace (a user: each workspace they belong to; a
    workspace: itself), each carrying the same totals."""
    reason = _reason(reason)
    _operator(operator)
    if (workspace_id is None) == (user_id is None):
        raise ValidationError("exactly one of workspace_id or user_id is required")
    wanted = frozenset(what)
    if not wanted or not wanted <= REVOKABLE:
        raise ValidationError(f"what must be a non-empty subset of {sorted(REVOKABLE)}")
    allowed = _FOR_WORKSPACE if workspace_id is not None else _FOR_USER
    if not wanted <= allowed:
        raise ValidationError(
            f"{sorted(wanted - allowed)} does not apply to a "
            f"{'workspace' if workspace_id is not None else 'user'}"
        )
    counts: dict[str, int] = {}
    affected: list[tuple[uuid.UUID, uuid.UUID | None]]
    if user_id is not None:
        user = await _user(session, user_id)
        target = user.email[:MAX_TARGET]
        affected = list(await _memberships(session, user_id))
        if "sessions" in wanted:
            counts["sessions"] = await _delete_sessions(session, user_id)
        if "mcp_tokens" in wanted:
            counts["mcp_tokens"] = await _revoke(session, McpToken, McpToken.user_id == user_id)
            counts["oauth_grants"] = await _revoke(
                session, McpOAuthGrant, McpOAuthGrant.user_id == user_id
            )
        if "space_keys" in wanted:
            counts["space_keys"] = await _revoke(session, SpaceKey, SpaceKey.user_id == user_id)
    else:
        assert workspace_id is not None
        ws = await _workspace(session, workspace_id)
        target = ws.name[:MAX_TARGET]
        affected = [(workspace_id, None)]
        if "mcp_tokens" in wanted:
            counts["mcp_tokens"] = await _revoke(
                session, McpToken, McpToken.workspace_id == workspace_id
            )
            counts["oauth_grants"] = await _revoke(
                session, McpOAuthGrant, McpOAuthGrant.workspace_id == workspace_id
            )
        if "space_keys" in wanted:
            counts["space_keys"] = await _revoke(
                session, SpaceKey, SpaceKey.workspace_id == workspace_id
            )
        if "shares" in wanted:
            counts["shares"] = await _revoke(
                session, ClientShare, ClientShare.workspace_id == workspace_id
            )
    for ws_id, member_id in affected:
        audit(
            session,
            _actor_in(ws_id, operator),
            "access.revoke",
            target,
            what=",".join(sorted(wanted)),
            counts=",".join(f"{k}={v}" for k, v in sorted(counts.items())),
            reason=reason,
        )
        await access.access_changed(session, ws_id, member_id, None)
    return {"revoked": counts, "workspaces_audited": len(affected)}
