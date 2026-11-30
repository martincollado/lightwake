# SPDX-License-Identifier: AGPL-3.0-or-later
"""The daily cleanup of notifications (ADR-038 v2): 90 days, per workspace, as the app role."""

from datetime import UTC, datetime, timedelta

from sqlalchemy import text

from lightwake_domain.testing import add_member
from lightwake_worker import maintenance


async def _seed(engines, actor, label: str, ages: list[int]) -> None:
    owner_engine, _ = engines
    member = await add_member(owner_engine, actor.workspace_id, f"u-{label}", "editor", projects=[])
    async with owner_engine.begin() as conn:
        mid = (
            await conn.execute(
                text("SELECT id FROM members WHERE user_id = :u"), {"u": member.user_id}
            )
        ).scalar_one()
        for days in ages:
            await conn.execute(
                text(
                    "INSERT INTO notifications (id, workspace_id, recipient, kind, payload, created_at) "
                    "VALUES (gen_random_uuid(), :w, :m, 'mention', '{}'::jsonb, :at)"
                ),
                {"w": actor.workspace_id, "m": mid, "at": datetime.now(UTC) - timedelta(days=days)},
            )


async def _count(engines, workspace_id) -> int:
    owner_engine, _ = engines
    async with owner_engine.connect() as conn:
        return (
            await conn.execute(
                text("SELECT count(*) FROM notifications WHERE workspace_id = :w"),
                {"w": workspace_id},
            )
        ).scalar_one()


async def test_only_notifications_older_than_90_days_go_in_every_workspace(
    engines, owner, stranger, owner_factory, app_factory
):
    await _seed(engines, owner, "a", [1, 89, 91, 400])
    await _seed(engines, stranger, "b", [2, 120])
    removed = await maintenance.purge_old_notifications(owner_factory, app_factory)
    assert removed == {owner.workspace_id: 2, stranger.workspace_id: 1}
    assert await _count(engines, owner.workspace_id) == 2
    assert await _count(engines, stranger.workspace_id) == 1
    # idempotent
    assert (
        sum((await maintenance.purge_old_notifications(owner_factory, app_factory)).values()) == 0
    )


async def test_the_cutoff_is_configurable_and_uses_the_given_clock(
    engines, owner, owner_factory, app_factory
):
    await _seed(engines, owner, "c", [10, 40])
    future = datetime.now(UTC) + timedelta(days=60)
    removed = await maintenance.purge_old_notifications(
        owner_factory, app_factory, days=30, now=future
    )
    assert removed[owner.workspace_id] == 2  # both are older than 30 days at that date
    assert await _count(engines, owner.workspace_id) == 0
