# SPDX-License-Identifier: AGPL-3.0-or-later
import asyncio
from datetime import UTC, datetime, timedelta

import asyncpg
import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.enums import JobStatus, Role
from lightwake_domain.errors import ForbiddenError
from lightwake_domain.persistence.models import Job
from lightwake_domain.services import jobs
from tests.conftest import OWNER_URL


async def _claim_and_commit(engine, now=None):
    async with AsyncSession(engine) as s, s.begin():
        job = await jobs.claim_next(s, now)
        return job.id if job else None


async def test_claims_by_priority_then_age_and_skips_future_jobs(scope, engines, owner):
    now = datetime.now(UTC)
    async with scope(owner) as s:
        low = await jobs.enqueue(s, owner, "a", priority=200)
        first = await jobs.enqueue(s, owner, "b", priority=10)
        second = await jobs.enqueue(s, owner, "c", priority=10)
        later = await jobs.enqueue(s, owner, "d", priority=1, run_after=now + timedelta(hours=1))
    owner_engine, _ = engines
    order = [await _claim_and_commit(owner_engine) for _ in range(4)]
    assert order == [first.id, second.id, low.id, None]  # `later` is not due yet
    assert await _claim_and_commit(owner_engine, now + timedelta(hours=2)) == later.id


async def test_claim_marks_running_and_counts_the_attempt(scope, engines, owner):
    async with scope(owner) as s:
        job = await jobs.enqueue(s, owner, "a")
    owner_engine, _ = engines
    await _claim_and_commit(owner_engine)
    async with scope(owner) as s:
        row = await s.get(Job, job.id)
        assert row is not None
        assert (row.status, row.attempts) == (JobStatus.RUNNING, 1)


async def test_two_claimers_never_get_the_same_job(scope, engines, owner, stranger):
    async with scope(owner) as s:
        await jobs.enqueue(s, owner, "a")
    async with scope(stranger) as s:  # claimers see jobs of every workspace
        await jobs.enqueue(s, stranger, "b")
    owner_engine, _ = engines
    # Both transactions are open at once, so the second really meets the first one's row lock.
    async with AsyncSession(owner_engine) as s1, s1.begin():
        j1 = await jobs.claim_next(s1)
        async with AsyncSession(owner_engine) as s2, s2.begin():
            j2 = await jobs.claim_next(s2)
            async with AsyncSession(owner_engine) as s3, s3.begin():
                j3 = await jobs.claim_next(s3)
            assert j1 and j2
            assert j1.id != j2.id
            assert j3 is None


async def test_many_concurrent_claimers_share_the_queue(scope, engines, owner):
    async with scope(owner) as s:
        for i in range(12):
            await jobs.enqueue(s, owner, "a", payload={"i": i})
    owner_engine, _ = engines
    got = await asyncio.gather(*[_claim_and_commit(owner_engine) for _ in range(12)])
    assert None not in got
    assert len(set(got)) == 12


async def test_failure_backs_off_exponentially_then_gives_up(scope, engines, owner):
    async with scope(owner) as s:
        job = await jobs.enqueue(s, owner, "a")
    owner_engine, _ = engines
    now = datetime.now(UTC)
    for attempt in range(1, jobs.MAX_ATTEMPTS + 1):
        assert await _claim_and_commit(owner_engine, now) == job.id
        async with AsyncSession(owner_engine) as s, s.begin():
            status = await jobs.mark_failed(s, job.id, "boom", now)
        if attempt < jobs.MAX_ATTEMPTS:
            assert status == JobStatus.PENDING
            wait = jobs.backoff(attempt)
            assert wait == timedelta(seconds=jobs.BACKOFF_BASE_S * 2 ** (attempt - 1))
            assert await _claim_and_commit(owner_engine, now + wait - timedelta(seconds=1)) is None
            now += wait
        else:
            assert status == JobStatus.FAILED
    assert await _claim_and_commit(owner_engine, now + timedelta(days=1)) is None
    async with scope(owner) as s:
        row = await s.get(Job, job.id)
        assert row is not None
        assert (row.status, row.attempts, row.error) == (JobStatus.FAILED, 5, "boom")


async def test_mark_done_stores_the_result(scope, engines, owner):
    async with scope(owner) as s:
        job = await jobs.enqueue(s, owner, "a")
    owner_engine, _ = engines
    await _claim_and_commit(owner_engine)
    async with AsyncSession(owner_engine) as s, s.begin():
        await jobs.mark_done(s, job.id, {"ok": True})
    async with scope(owner) as s:
        row = await s.get(Job, job.id)
        assert row is not None
        assert (row.status, row.result) == (JobStatus.DONE, {"ok": True})


async def test_stale_running_jobs_are_requeued(scope, engines, owner):
    async with scope(owner) as s:
        job = await jobs.enqueue(s, owner, "a")
    owner_engine, _ = engines
    await _claim_and_commit(owner_engine)
    async with AsyncSession(owner_engine) as s, s.begin():
        assert await jobs.requeue_stale(s, timedelta(minutes=15)) == 0
        future = datetime.now(UTC) + timedelta(minutes=16)
        assert await jobs.requeue_stale(s, timedelta(minutes=15), now=future) == 1
    assert await _claim_and_commit(owner_engine) == job.id


async def test_a_viewer_cannot_enqueue(scope, owner):
    viewer = Actor(workspace_id=owner.workspace_id, user_id="v", role=Role.VIEWER)
    async with scope(owner) as s:
        with pytest.raises(ForbiddenError):
            await jobs.enqueue(s, viewer, "a")


async def test_enqueue_notifies_on_commit(scope, owner):
    seen: list[str] = []
    conn = await asyncpg.connect(OWNER_URL.replace("+asyncpg", ""))
    try:
        await conn.add_listener(jobs.CHANNEL, lambda _c, _p, _ch, payload: seen.append(payload))
        async with scope(owner) as s:
            job = await jobs.enqueue(s, owner, "a")
            await asyncio.sleep(0.2)
            assert seen == []  # nothing before the commit
        for _ in range(20):
            if seen:
                break
            await asyncio.sleep(0.1)
        assert seen == [str(job.id)]
    finally:
        await conn.close()
