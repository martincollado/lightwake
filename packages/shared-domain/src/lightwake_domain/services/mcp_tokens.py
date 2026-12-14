# SPDX-License-Identifier: AGPL-3.0-or-later
"""Per-user MCP API tokens (E20).

A token looks like `rdj_<prefix>_<secret>`. Only the prefix (a public selector, what the UI
lists), a per-token salt and `sha256(salt + token)` are stored, so a database leak does not give
usable tokens. The clear token is returned once, by `create`. Any member manages their own
tokens; nobody sees or revokes another user's.

`verify` is for the sign-in path (owner role: no workspace is known yet). The role of the
resulting actor is the member's role at that moment, never a snapshot.
"""

from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import secrets
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor, AgentRef
from lightwake_domain.enums import Role
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.models import McpToken, Member
from lightwake_domain.services import suspension
from lightwake_domain.services.common import audit

TOKEN_PREFIX = "rdj_"
MAX_ACTIVE = 20
_TOUCH_EVERY = timedelta(minutes=1)


def looks_like_token(value: str) -> bool:
    return value.startswith(TOKEN_PREFIX) and value.count("_") >= 2


def _digest(salt: str, token: str) -> str:
    return hashlib.sha256(f"{salt}{token}".encode()).hexdigest()


def _split(token: str) -> str | None:
    """The public prefix of a token, or None when it is not shaped like one."""
    parts = token.split("_", 2)
    if len(parts) != 3 or parts[0] != "rdj" or not parts[1] or not parts[2]:
        return None
    return parts[1]


async def create(session: AsyncSession, actor: Actor, name: str) -> tuple[McpToken, str]:
    """Returns the row and the clear token (shown once)."""
    actor.read()
    name = name.strip()
    if not 1 <= len(name) <= 80:
        raise ValidationError("name must be 1 to 80 characters")
    active = (
        await session.execute(
            select(func.count()).where(
                McpToken.workspace_id == actor.workspace_id,
                McpToken.user_id == actor.user_id,
                McpToken.revoked_at.is_(None),
            )
        )
    ).scalar_one()
    if active >= MAX_ACTIVE:
        raise ValidationError(f"at most {MAX_ACTIVE} active tokens", limit=MAX_ACTIVE)
    prefix = secrets.token_hex(4)
    token = f"{TOKEN_PREFIX}{prefix}_{secrets.token_urlsafe(32)}"
    salt = secrets.token_hex(16)
    row = McpToken(
        workspace_id=actor.workspace_id,
        user_id=actor.user_id,
        name=name,
        prefix=f"{TOKEN_PREFIX}{prefix}",
        salt=salt,
        token_hash=_digest(salt, token),
    )
    session.add(row)
    await session.flush()
    audit(session, actor, "mcp_token.created", row.prefix, name=name)
    return row, token


async def list_own(session: AsyncSession, actor: Actor) -> list[McpToken]:
    actor.read()
    return list(
        (
            await session.execute(
                select(McpToken)
                .where(
                    McpToken.workspace_id == actor.workspace_id,
                    McpToken.user_id == actor.user_id,
                    McpToken.revoked_at.is_(None),
                )
                .order_by(McpToken.created_at.desc())
            )
        ).scalars()
    )


async def revoke(session: AsyncSession, actor: Actor, token_id: uuid.UUID) -> None:
    actor.read()
    row = (
        await session.execute(
            select(McpToken).where(
                McpToken.id == token_id,
                McpToken.workspace_id == actor.workspace_id,
                McpToken.user_id == actor.user_id,
                McpToken.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("token not found")
    row.revoked_at = datetime.now(UTC)
    audit(session, actor, "mcp_token.revoked", row.prefix)


async def verify(session: AsyncSession, token: str) -> Actor | None:
    """Owner-role session. The actor for a valid, unrevoked token of a current member, else None.
    `AccountSuspendedError` / `WorkspaceSuspendedError` when the person or the workspace is
    suspended (ADR-054). Touches `last_used_at` at most once a minute."""
    prefix = _split(token)
    if prefix is None:
        return None
    row = (
        await session.execute(
            select(McpToken).where(
                McpToken.prefix == f"{TOKEN_PREFIX}{prefix}", McpToken.revoked_at.is_(None)
            )
        )
    ).scalar_one_or_none()
    if row is None or not hmac.compare_digest(row.token_hash, _digest(row.salt, token)):
        return None
    member = (
        await session.execute(
            select(Member).where(
                Member.workspace_id == row.workspace_id, Member.user_id == row.user_id
            )
        )
    ).scalar_one_or_none()
    if member is None:
        return None
    # a suspended person or workspace is refused with its own code (ADR-054), not as «invalid»
    await suspension.ensure_active(session, user_id=row.user_id, workspace_id=row.workspace_id)
    now = datetime.now(UTC)
    if row.last_used_at is None or now - row.last_used_at > _TOUCH_EVERY:
        row.last_used_at = now
    return Actor(
        workspace_id=row.workspace_id,
        user_id=row.user_id,
        role=Role(member.role),
        via="mcp",
        agent=AgentRef(kind="mcp", client="API", token_id=str(row.id)),
    )
