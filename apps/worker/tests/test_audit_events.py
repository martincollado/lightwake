# SPDX-License-Identifier: AGPL-3.0-or-later
"""The worker's part of the audit trail: the retention sweep, `job.failed` and `job.stuck`."""

from datetime import UTC, datetime, timedelta
import uuid

import pytest
from sqlalchemy import text

from lightwake_domain import audit_events
from lightwake_domain.services import jobs
from lightwake_worker import maintenance
from lightwake_worker.handlers import HANDLERS
from lightwake_worker.runner import process_one


@pytest.fixture(autouse=True)
def _writer(app_factory):
    audit_events.configure(env="stg", factory=app_factory)
    yield
    audit_events._config.factory = None


async def _insert(engines, *, days_old: float, n: int = 1, action: str = "x.y") -> None:
    at = datetime.now(UTC) - timedelta(days=days_old)
    async with engines[0].begin() as c:
        for _ in range(n):
            await c.execute(
                text(
                    "INSERT INTO audit_events (id, at, product, env, category, action, outcome, "
                    "actor_type) VALUES (:id, :at, 'lightwake', 'stg', 'user', :a, 'success', 'user')"
                ),
                {"id": uuid.uuid4(), "at": at, "a": action},
            )


async def _all(engines, sql: str, **p):
    async with engines[0].connect() as c:
        return list((await c.execute(text(sql), p)).mappings())


async def test_the_retention_sweep_deletes_old_rows_in_batches_and_says_so(engines, owner_factory):
    await _insert(engines, days_old=100, n=5)
    await _insert(engines, days_old=89, n=2)
    deleted = await maintenance.sweep_audit_events(owner_factory, retention_days=90, batch=2)
    assert deleted == 5  # three batches: 2 + 2 + 1
    (left,) = await _all(engines, "SELECT count(*) AS n FROM audit_events WHERE action = 'x.y'")
    assert left["n"] == 2
    (event,) = await _all(engines, "SELECT * FROM audit_events WHERE action = 'audit.retention'")
    assert (event["category"], event["actor_type"], event["outcome"]) == (
        "system",
        "worker",
        "success",
    )
    assert event["metadata"]["deleted"] == 5 and event["metadata"]["oldest_remaining_at"]
    # nothing to delete still leaves the row the health view reads
    assert await maintenance.sweep_audit_events(owner_factory, retention_days=90) == 0
    rows = await _all(engines, "SELECT 1 FROM audit_events WHERE action = 'audit.retention'")
    assert len(rows) == 2


async def test_retention_is_at_least_one_day(engines, owner_factory):
    await _insert(engines, days_old=0.5)
    await _insert(engines, days_old=2)
    assert await maintenance.sweep_audit_events(owner_factory, retention_days=0) == 1


async def test_a_job_that_runs_out_of_attempts_leaves_job_failed(
    scope, owner, owner_factory, app_factory, storage, make_http, engines
):
    async with scope(owner) as s:
        job = await jobs.enqueue(s, owner, "no-such-kind", {})
        job_id = job.id
    now = datetime.now(UTC)
    async with make_http(lambda r: None) as http:
        for i in range(jobs.MAX_ATTEMPTS):
            now += timedelta(days=1 + i)
            assert await process_one(owner_factory, app_factory, storage, http, HANDLERS, now)
            if i < jobs.MAX_ATTEMPTS - 1:  # retried: no event yet
                assert await _all(engines, "SELECT 1 FROM audit_events") == []
    (event,) = await _all(engines, "SELECT * FROM audit_events WHERE action = 'job.failed'")
    assert (event["category"], event["outcome"], event["actor_type"]) == (
        "system",
        "failure",
        "worker",
    )
    assert event["target_id"] == str(job_id) and event["workspace_id"] == owner.workspace_id
    assert event["metadata"]["attempts"] == jobs.MAX_ATTEMPTS
    assert event["request_id"] == f"job:{job_id}"


async def test_requeue_stale_leaves_job_stuck(scope, owner, owner_factory, engines):
    async with scope(owner) as s:
        job = await jobs.enqueue(s, owner, "noop", {})
        job_id = job.id
    async with engines[0].begin() as c:
        await c.execute(
            text("UPDATE jobs SET status = 'running', updated_at = now() - interval '1 hour'")
        )
    async with owner_factory() as s, s.begin():
        assert await jobs.requeue_stale(s, timedelta(minutes=10)) == 1
    (event,) = await _all(engines, "SELECT * FROM audit_events WHERE action = 'job.stuck'")
    assert event["target_id"] == str(job_id) and event["category"] == "system"
