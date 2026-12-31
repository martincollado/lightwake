# SPDX-License-Identifier: AGPL-3.0-or-later
"""The files of a deleted project go, except the ones another file still points at."""

import uuid

import httpx
import pytest

from lightwake_domain.persistence.models import Asset, Generation
from lightwake_worker.handlers.generation import download_generation
from lightwake_worker.handlers.project_files import purge_project_files
from lightwake_worker.runner import Context


def _ctx(s, owner, storage, payload) -> Context:
    return Context(
        session=s,
        actor=owner,
        job_id=uuid.uuid4(),
        payload=payload,
        storage=storage,
        http=httpx.AsyncClient(),
    )


async def test_only_objects_nobody_has_are_removed(scope, storage, owner):
    gone, _ = await storage.put(owner.workspace_id, b"gone")
    shared, sha = await storage.put(owner.workspace_id, b"shared")
    async with scope(owner) as s:
        s.add(
            Asset(
                workspace_id=owner.workspace_id,
                kind="frame",
                key=shared,
                sha256=sha,
                mime="image/png",
                bytes=6,
                origin="uploaded",
            )
        )
        await s.flush()
        ctx = _ctx(s, owner, storage, {"keys": [gone, shared]})
        assert await purge_project_files(ctx) == {"removed": 1, "kept": 1}
        assert not await storage.exists(gone) and await storage.exists(shared)
        await purge_project_files(ctx)  # a retry finds the first one gone


async def test_a_key_of_another_workspace_is_never_touched(scope, storage, owner):
    foreign, _ = await storage.put(uuid.uuid4(), b"theirs")
    async with scope(owner) as s:
        with pytest.raises(ValueError):
            await purge_project_files(_ctx(s, owner, storage, {"keys": [foreign]}))
    assert await storage.exists(foreign)


async def test_a_late_download_does_not_bring_a_file_back(scope, storage, owner):
    async with scope(owner) as s:
        gen = Generation(
            workspace_id=owner.workspace_id,
            provider="test",
            kind="image",
            target={},
            status="completed",
            deleted_project_title="Costa",
        )
        s.add(gen)
        await s.flush()
        got = await download_generation(
            _ctx(s, owner, storage, {"generation_id": str(gen.id), "url": "https://x.test/a"})
        )
        assert "skipped" in got
