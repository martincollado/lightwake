# SPDX-License-Identifier: AGPL-3.0-or-later
"""Periodic housekeeping of the worker. No provider is ever called and nothing is paid.

Notifications are kept `RETENTION_DAYS` (90) and then removed, read or not (ADR-038 v2). The owner
role only LISTS the workspaces (maintenance, as the stale-job requeue does); each delete runs as
the app role bound to ONE workspace, because under FORCE row-level security an unbound delete
removes nothing at all."""

from datetime import UTC, datetime
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
import structlog

from lightwake_domain.db import owner_scope, workspace_scope
from lightwake_domain.persistence.models import Workspace
from lightwake_domain.services import notifications

log = structlog.get_logger()

#: how often the worker runs the cleanup (once a day)
INTERVAL_S = 24 * 3600


async def purge_old_notifications(
    owner: async_sessionmaker[AsyncSession],
    app: async_sessionmaker[AsyncSession],
    *,
    days: int = notifications.RETENTION_DAYS,
    now: datetime | None = None,
) -> dict[uuid.UUID, int]:
    """workspace -> how many notifications older than `days` were removed."""
    async with owner_scope(owner) as s:
        workspaces = list((await s.execute(select(Workspace.id))).scalars())
    removed: dict[uuid.UUID, int] = {}
    for workspace_id in workspaces:
        async with workspace_scope(app, workspace_id) as s:
            removed[workspace_id] = await notifications.delete_older_than(
                s, workspace_id, days, now or datetime.now(UTC)
            )
    if any(removed.values()):
        log.info("worker.notifications_purged", removed=sum(removed.values()))
    return removed
