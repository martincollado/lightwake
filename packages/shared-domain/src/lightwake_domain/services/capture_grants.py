# SPDX-License-Identifier: AGPL-3.0-or-later
"""The app permissions a person has granted, per client (ADR-044 open question 2, ADR-049).

Each time the clipper or the native app is connected, the authorization server stores a grant for
the `lightwake:capture` scope (clipper) or the `lightwake:mobile` scope (the app). This lists the
live ones of the caller and revokes them, which kills the refresh token and, within the cache
window, every access token derived from it (`capture_auth`). Only app grants are touched here: a
connector's grant (Claude, ChatGPT) is not an app permission and keeps its own path.

The grant tables are not granted to the app role (the authorization server reads them as the
owner), so these functions take an owner-role session and always filter by the caller's workspace
and user: nobody sees or revokes another person's grants.
"""

from dataclasses import dataclass
from datetime import datetime
import uuid

from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.errors import NotFoundError
from lightwake_domain.persistence.oauth_models import (
    McpOAuthClient,
    McpOAuthGrant,
    McpOAuthRefreshToken,
)
from lightwake_domain.services.common import audit
from lightwake_domain.services.mcp_oauth import APP_SCOPES


@dataclass(frozen=True)
class CaptureGrant:
    id: uuid.UUID
    client_id: uuid.UUID
    client_name: str
    scope: str  # `lightwake:capture` (clipper) or `lightwake:mobile` (the native app)
    granted_at: datetime
    last_used_at: datetime | None  # the last time the client renewed its token


def _mine(actor: Actor):
    return (
        McpOAuthGrant.workspace_id == actor.workspace_id,
        McpOAuthGrant.user_id == actor.user_id,
        McpOAuthGrant.revoked_at.is_(None),
        # app grants are single-scope (`parse_scope`): the scope is exactly one of these
        McpOAuthGrant.scope.in_(APP_SCOPES),
    )


async def list_own(session: AsyncSession, actor: Actor) -> list[CaptureGrant]:
    """Live app grants (capture and mobile) of the caller, the most recently granted first."""
    last_used = (
        select(func.max(McpOAuthRefreshToken.used_at))
        .where(McpOAuthRefreshToken.grant_id == McpOAuthGrant.id)
        .scalar_subquery()
    )
    rows = await session.execute(
        select(McpOAuthGrant, McpOAuthClient.client_name, last_used)
        .join(McpOAuthClient, McpOAuthClient.id == McpOAuthGrant.client_id)
        .where(*_mine(actor))
        .order_by(McpOAuthGrant.created_at.desc())
    )
    return [
        CaptureGrant(g.id, g.client_id, name, g.scope, g.created_at, used)
        for g, name, used in rows.all()
    ]


async def revoke(
    session: AsyncSession,
    actor: Actor,
    *,
    grant_id: uuid.UUID | None = None,
    client_id: uuid.UUID | None = None,
) -> list[uuid.UUID]:
    """Revokes one grant (`grant_id`) or all of the caller's grants of one client (`client_id`).
    Returns the ids revoked; `NotFoundError` when there is nothing live that is theirs."""
    if (grant_id is None) == (client_id is None):
        raise ValueError("give a grant or a client")
    where = list(_mine(actor))
    where.append(
        McpOAuthGrant.id == grant_id
        if grant_id is not None
        else McpOAuthGrant.client_id == client_id
    )
    revoked_rows = (
        await session.execute(
            update(McpOAuthGrant)
            .where(*where)
            .values(revoked_at=func.now())
            .returning(McpOAuthGrant.id, McpOAuthGrant.scope)
        )
    ).all()
    revoked = [gid for gid, _ in revoked_rows]
    scopes_by_id = dict(revoked_rows)
    if not revoked:
        raise NotFoundError("app permission not found")
    for gid in revoked:
        audit(session, actor, "capture.grant_revoked", str(gid), scope=scopes_by_id.get(gid, ""))
    return list(revoked)
