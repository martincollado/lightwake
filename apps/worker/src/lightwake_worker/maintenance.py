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

from sqlalchemy import delete, select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
import structlog

from lightwake_domain import audit_events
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
#: a purge is only forgotten once it is this old: a job claimed before the workspace went may still
#: store a file after a pass, so a later one takes it too (with a daily pass, the next day's)
PURGE_SETTLE = timedelta(hours=24)
#: objects one pass removes at most: the purge runs between jobs and must not hold them back
PURGE_BATCH = 200
#: how soon the next pass comes when one stopped at that cap
PURGE_RESUME_S = 60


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


#: rows one DELETE of the audit retention sweep removes
AUDIT_BATCH = 5000


async def sweep_audit_events(
    owner: async_sessionmaker[AsyncSession],
    *,
    retention_days: int = audit_events.DEFAULT_RETENTION_DAYS,
    now: datetime | None = None,
    batch: int = AUDIT_BATCH,
) -> int:
    """Deletes the `audit_events` older than `retention_days` (at least 1), `batch` rows per
    transaction, as the owner role (the app role may only INSERT). Then writes ONE
    `system/audit.retention` row with what was deleted and the oldest row left, even when nothing
    was deleted: the operator's health view reads the last sweep from it. Returns the count."""
    cutoff = (now or datetime.now(UTC)) - timedelta(days=max(1, retention_days))
    deleted = 0
    while True:
        async with owner_scope(owner) as s:
            result = await s.execute(
                text(
                    "DELETE FROM audit_events WHERE id IN "
                    "(SELECT id FROM audit_events WHERE at < :cutoff ORDER BY at LIMIT :n)"
                ),
                {"cutoff": cutoff, "n": batch},
            )
            count = result.rowcount or 0  # ty: ignore[missing-attribute]
        deleted += count
        if count < batch:
            break
    async with owner_scope(owner) as s:
        oldest = (await s.execute(text("SELECT min(at) FROM audit_events"))).scalar_one()
        await audit_events.record_in_tx(
            s,
            "audit.retention",
            category="system",
            actor_type="worker",
            metadata={
                "deleted": deleted,
                "oldest_remaining_at": oldest.isoformat() if oldest else None,
                "retention_days": max(1, retention_days),
            },
        )
    if deleted:
        log.info("worker.audit_events_purged", deleted=deleted)
    return deleted


async def purge_deleted_storage(
    owner: async_sessionmaker[AsyncSession],
    storage: Storage,
    *,
    now: datetime | None = None,
    batch: int = PURGE_BATCH,
) -> tuple[dict[uuid.UUID, int], bool]:
    """(workspace -> files removed, whether the cap stopped the pass with work left). At most
    `batch` objects go per pass. A note stays until a pass that emptied the workspace and was made
    `PURGE_SETTLE` after the deletion; a failure leaves it too, and holds no other back."""
    now = now or datetime.now(UTC)
    async with owner_scope(owner) as s:
        due = (
            await s.execute(
                select(StoragePurge.purged_workspace_id, StoragePurge.requested_at)
                .where(StoragePurge.requested_at <= now - PURGE_GRACE)
                .order_by(StoragePurge.requested_at)
            )
        ).all()
    removed: dict[uuid.UUID, int] = {}
    left = batch
    more = False
    for workspace_id, requested_at in due:
        if left <= 0:
            more = True
            break
        try:
            async with owner_scope(owner) as s:
                if await s.get(Workspace, workspace_id) is not None:
                    # a restored backup may bring the workspace back: its files are not ours to take
                    log.error("worker.purge_of_a_live_workspace", workspace_id=str(workspace_id))
                    continue
            gone = await storage.delete_workspace(workspace_id, left)
            removed[workspace_id] = gone
            if gone >= left:  # the cap stopped it: files may be left, so the note stays
                more = True
                break
            left -= gone
            if requested_at <= now - PURGE_SETTLE:
                async with owner_scope(owner) as s:
                    await s.execute(
                        delete(StoragePurge).where(StoragePurge.purged_workspace_id == workspace_id)
                    )
        except Exception as exc:
            log.warning("worker.purge_failed", workspace_id=str(workspace_id), error=str(exc))
    if removed:
        log.info("worker.storage_purged", workspaces=len(removed), files=sum(removed.values()))
    return removed, more
