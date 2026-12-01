# SPDX-License-Identifier: AGPL-3.0-or-later
"""Periodic housekeeping of the worker. No provider is ever called and nothing is paid.

Notifications are kept `RETENTION_DAYS` (90) and then removed, read or not (ADR-038 v2). The owner
role only LISTS the workspaces (maintenance, as the stale-job requeue does); each delete runs as
the app role bound to ONE workspace, because under FORCE row-level security an unbound delete
removes nothing at all.

The files of a deleted workspace (`storage_purges`) are removed here too. That table is only the
owner role's: the workspace it speaks of no longer exists, so there is no scope to bind."""

from datetime import UTC, datetime, timedelta
import uuid

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
import structlog

from lightwake_domain.db import owner_scope, workspace_scope
from lightwake_domain.persistence.models import StoragePurge, Workspace
from lightwake_domain.services import notifications
from lightwake_domain.storage import Storage

log = structlog.get_logger()

#: how often the worker runs the cleanup (once a day)
INTERVAL_S = 24 * 3600
#: wait before removing the files of a deleted workspace: an upload or a render that was already
#: running may still be writing under its prefix
PURGE_GRACE = timedelta(hours=1)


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


async def purge_deleted_storage(
    owner: async_sessionmaker[AsyncSession],
    storage: Storage,
    *,
    now: datetime | None = None,
) -> dict[uuid.UUID, int]:
    """workspace -> how many files were removed. A failure leaves the row, so the next pass tries
    again; the others are not held back by it."""
    cutoff = (now or datetime.now(UTC)) - PURGE_GRACE
    async with owner_scope(owner) as s:
        due = list(
            (
                await s.execute(
                    select(StoragePurge.purged_workspace_id).where(
                        StoragePurge.requested_at <= cutoff
                    )
                )
            ).scalars()
        )
    removed: dict[uuid.UUID, int] = {}
    for workspace_id in due:
        try:
            async with owner_scope(owner) as s:
                if await s.get(Workspace, workspace_id) is not None:
                    # a restored backup may bring the workspace back: its files are not ours to take
                    log.error("worker.purge_of_a_live_workspace", workspace_id=str(workspace_id))
                    continue
            removed[workspace_id] = await storage.delete_workspace(workspace_id)
            async with owner_scope(owner) as s:
                await s.execute(
                    delete(StoragePurge).where(StoragePurge.purged_workspace_id == workspace_id)
                )
        except Exception as exc:
            log.warning("worker.purge_failed", workspace_id=str(workspace_id), error=str(exc))
    if removed:
        log.info("worker.storage_purged", workspaces=len(removed), files=sum(removed.values()))
    return removed
