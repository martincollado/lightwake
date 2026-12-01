# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
"""Per-workspace SCIM bearer tokens, stored hashed (same scheme as the MCP's `rdj_` tokens).

A token looks like `scim_<prefix>_<secret>`. Only the public prefix, a salt and `sha256(salt +
token)` are stored, so a database leak does not give usable tokens. The clear token is returned once,
by `create`. `verify` runs before any workspace is known, so it takes an owner-role session.
"""

from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import secrets
import uuid

from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import Member, ScimToken
from lightwake_domain.services import workspaces
from lightwake_domain.services.common import audit

TOKEN_PREFIX = "scim_"
MAX_ACTIVE = 10
#: roles a SCIM token may hand out by default: never `owner` (an owner is made inside the product)
ASSIGNABLE_ROLES = (Role.EDITOR, Role.VIEWER, Role.CLIENT)
_TOUCH_EVERY = timedelta(minutes=1)


def _digest(salt: str, token: str) -> str:
    return hashlib.sha256(f"{salt}{token}".encode()).hexdigest()


def _prefix_of(token: str) -> str | None:
    parts = token.split("_", 2)
    if len(parts) != 3 or parts[0] != "scim" or not parts[1] or not parts[2]:
        return None
    return f"{TOKEN_PREFIX}{parts[1]}"


def parse_role(value: object) -> Role:
    """A role SCIM may assign, or `ValidationError` (owner is refused on purpose)."""
    try:
        role = Role(str(value).strip().lower())
    except ValueError:
        raise ValidationError("unknown role", role=str(value)) from None
    if role not in ASSIGNABLE_ROLES:
        raise ValidationError("SCIM cannot assign this role: owners are made inside Lightwake")
    return role


async def create(
    session: AsyncSession, actor: Actor, name: str, default_role: str = "viewer"
) -> tuple[ScimToken, str]:
    """Owner only. Returns the row and the clear token (shown once)."""
    actor.admin()
    # the actor may be a cached role: a just-demoted owner must not mint a durable token, so the
    # membership row, read under the lock `set_role` takes, decides
    await workspaces.lock_memberships(session)
    me = (
        await session.execute(
            select(Member)
            .where(Member.workspace_id == actor.workspace_id, Member.user_id == actor.user_id)
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if me is None or me.role != Role.OWNER:
        raise ForbiddenError("only an owner can create a SCIM token")
    name = name.strip()
    if not 1 <= len(name) <= 80:
        raise ValidationError("name must be 1 to 80 characters")
    role = parse_role(default_role)
    active = (
        await session.execute(
            select(func.count()).where(
                ScimToken.workspace_id == actor.workspace_id, ScimToken.revoked_at.is_(None)
            )
        )
    ).scalar_one()
    if active >= MAX_ACTIVE:
        raise ValidationError(f"at most {MAX_ACTIVE} active SCIM tokens", limit=MAX_ACTIVE)
    for attempt in (1, 2):  # a public prefix is 32 random bits: retry once on a collision
        prefix = secrets.token_hex(4)
        token = f"{TOKEN_PREFIX}{prefix}_{secrets.token_urlsafe(32)}"
        salt = secrets.token_hex(16)
        row = ScimToken(
            workspace_id=actor.workspace_id,
            name=name,
            prefix=f"{TOKEN_PREFIX}{prefix}",
            salt=salt,
            token_hash=_digest(salt, token),
            default_role=role.value,
        )
        try:
            async with session.begin_nested():
                session.add(row)
                await session.flush()
            break
        except IntegrityError:
            if attempt == 2:
                raise
    audit(session, actor, "scim_token.created", row.prefix, name=name)
    return row, token


async def list_tokens(session: AsyncSession, actor: Actor) -> list[ScimToken]:
    actor.admin()
    return list(
        (
            await session.execute(
                select(ScimToken)
                .where(ScimToken.workspace_id == actor.workspace_id, ScimToken.revoked_at.is_(None))
                .order_by(ScimToken.created_at.desc())
            )
        ).scalars()
    )


async def revoke(session: AsyncSession, actor: Actor, token_id: uuid.UUID) -> None:
    actor.admin()
    row = (
        await session.execute(
            select(ScimToken).where(
                ScimToken.id == token_id,
                ScimToken.workspace_id == actor.workspace_id,
                ScimToken.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("token not found")
    row.revoked_at = datetime.now(UTC)
    audit(session, actor, "scim_token.revoked", row.prefix)


async def verify(session: AsyncSession, token: str) -> ScimToken | None:
    """Owner-role session. The row for a valid, unrevoked token, else None. Touches `last_used_at`
    at most once a minute. Compares in constant time and does the same work for an unknown prefix."""
    prefix = _prefix_of(token)
    row = None
    if prefix is not None:
        row = (
            await session.execute(
                select(ScimToken).where(ScimToken.prefix == prefix, ScimToken.revoked_at.is_(None))
            )
        ).scalar_one_or_none()
    salt, expected = (row.salt, row.token_hash) if row else ("0" * 32, "0" * 64)
    ok = hmac.compare_digest(expected, _digest(salt, token))
    if row is None or not ok:
        return None
    now = datetime.now(UTC)
    if row.last_used_at is None or now - row.last_used_at > _TOUCH_EVERY:
        row.last_used_at = now
    return row
