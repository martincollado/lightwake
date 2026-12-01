# SPDX-License-Identifier: AGPL-3.0-or-later
"""The worker removes the files of deleted workspaces (`storage_purges`, account deletion)."""

from datetime import UTC, datetime, timedelta
import uuid

from sqlalchemy import select

from lightwake_domain.persistence.models import StoragePurge
from lightwake_worker import maintenance


async def _pending(owner_factory) -> list[uuid.UUID]:
    async with owner_factory() as s:
        return list((await s.execute(select(StoragePurge.purged_workspace_id))).scalars())


async def _note(owner_factory, *ids) -> None:
    async with owner_factory() as s, s.begin():
        s.add_all([StoragePurge(purged_workspace_id=i) for i in ids])


async def test_files_go_after_the_grace_and_only_those(owner_factory, storage, owner):
    gone = uuid.uuid4()
    for n in range(2):
        await storage.put(gone, f"f{n}".encode())
    kept, _ = await storage.put(owner.workspace_id, b"f0")
    await _note(owner_factory, gone)

    # just deleted: a running upload may still be writing there
    assert await maintenance.purge_deleted_storage(owner_factory, storage) == ({}, False)
    assert await _pending(owner_factory) == [gone]

    later = datetime.now(UTC) + maintenance.PURGE_GRACE + timedelta(minutes=1)
    assert await maintenance.purge_deleted_storage(owner_factory, storage, now=later) == (
        {gone: 2},
        False,
    )
    assert await _pending(owner_factory) == [gone]  # not forgotten yet
    assert await storage.exists(kept)

    # a job claimed before the deletion stores a file after that pass: the later one takes it
    late, _ = await storage.put(gone, b"late render")
    settled = datetime.now(UTC) + maintenance.PURGE_SETTLE + timedelta(minutes=1)
    assert await maintenance.purge_deleted_storage(owner_factory, storage, now=settled) == (
        {gone: 1},
        False,
    )
    assert not await storage.exists(late)
    assert await _pending(owner_factory) == []
    assert await storage.exists(kept)


async def test_the_files_of_a_workspace_that_exists_are_never_taken(owner_factory, storage, owner):
    """A restored backup can bring back a workspace whose purge is still noted."""
    kept, _ = await storage.put(owner.workspace_id, b"mine")
    await _note(owner_factory, owner.workspace_id)
    later = datetime.now(UTC) + timedelta(days=1)
    assert await maintenance.purge_deleted_storage(owner_factory, storage, now=later) == ({}, False)
    assert await storage.exists(kept)
    assert await _pending(owner_factory) == [owner.workspace_id]


async def test_a_failure_is_retried_and_holds_nothing_else_back(owner_factory, storage):
    bad, good = uuid.uuid4(), uuid.uuid4()
    await storage.put(good, b"x")
    await _note(owner_factory, bad, good)

    class Flaky:
        async def delete_workspace(self, workspace_id, limit=None):
            if workspace_id == bad:
                raise OSError("bucket unreachable")
            return await storage.delete_workspace(workspace_id, limit)

    later = datetime.now(UTC) + maintenance.PURGE_SETTLE + timedelta(minutes=1)
    removed = await maintenance.purge_deleted_storage(owner_factory, Flaky(), now=later)
    assert removed == ({good: 1}, False)
    assert await _pending(owner_factory) == [bad]


async def test_a_pass_stops_at_its_cap_and_keeps_the_note(owner_factory, storage):
    big, small = uuid.uuid4(), uuid.uuid4()
    for n in range(5):
        await storage.put(big, f"b{n}".encode())
    await storage.put(small, b"s")
    await _note(owner_factory, big)
    await _note(owner_factory, small)  # noted later: it waits its turn
    later = datetime.now(UTC) + maintenance.PURGE_SETTLE + timedelta(minutes=1)

    async def one_pass():
        return await maintenance.purge_deleted_storage(owner_factory, storage, now=later, batch=2)

    assert await one_pass() == ({big: 2}, True)
    assert await one_pass() == ({big: 2}, True)
    assert sorted(await _pending(owner_factory)) == sorted([big, small])
    assert await one_pass() == ({big: 1, small: 1}, True)  # the cap, used up on the last file
    assert await _pending(owner_factory) == [small]
    assert await one_pass() == ({small: 0}, False)
    assert await _pending(owner_factory) == []
