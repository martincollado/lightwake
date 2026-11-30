# SPDX-License-Identifier: AGPL-3.0-or-later
"""`ingest_cine_source`: the worker indexes a corpus source with the owner session, idempotently."""

import httpx
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lightwake_domain.enums import JobStatus
from lightwake_domain.persistence.models import Job
from lightwake_domain.services import cine, jobs
from lightwake_domain.storage import LocalStorage
from lightwake_domain.testing import HashEmbedder
from lightwake_worker.handlers import HANDLERS
from lightwake_worker.handlers import cine as handler
from lightwake_worker.runner import process_one

SOURCE = cine.SourceIn(
    key="test:en:colour",
    kind="notes",
    title="Colour test",
    license="CC0 1.0",
    url="https://example.org/colour",
    language="en",
    content="## Grading\nA grade gives the film its palette and its mood.\n\n## White balance\n"
    "Set white balance on set so skin tones stay true.",
)


async def test_ingest_job_indexes_once(engines, scope, owner, tmp_path, monkeypatch):
    owner_engine, app_engine = engines
    monkeypatch.setattr(handler, "EMBEDDER_FACTORY", HashEmbedder)
    async with AsyncSession(owner_engine) as s, s.begin():
        sid = await cine.upsert_source(s, SOURCE)
    for _ in range(2):
        async with scope(owner) as s:
            await jobs.enqueue(s, owner, "ingest_cine_source", {"source_id": str(sid)})
    om, am = async_sessionmaker(owner_engine), async_sessionmaker(app_engine)
    async with httpx.AsyncClient() as http:
        while await process_one(om, am, LocalStorage(tmp_path), http, HANDLERS):
            pass
    async with AsyncSession(owner_engine) as s:
        done = (await s.execute(select(Job).order_by(Job.created_at))).scalars().all()
        assert [j.status for j in done] == [JobStatus.DONE, JobStatus.DONE]
        assert [j.result["status"] for j in done] == ["indexed", "unchanged"]
        n = (await s.execute(text("SELECT count(*) FROM cine_chunks"))).scalar_one()
        assert n == 2


async def test_index_note_job_runs_in_the_workspace_scope(
    engines, scope, owner, tmp_path, monkeypatch
):
    from lightwake_domain.services import cine_notes

    owner_engine, app_engine = engines
    monkeypatch.setattr(handler, "EMBEDDER_FACTORY", HashEmbedder)
    async with scope(owner) as s:
        await cine_notes.create_note(
            s, owner, cine_notes.NoteIn("Lección", "Revisar baterías la noche antes.", "es")
        )
    om, am = async_sessionmaker(owner_engine), async_sessionmaker(app_engine)
    async with httpx.AsyncClient() as http:
        while await process_one(om, am, LocalStorage(tmp_path), http, HANDLERS):
            pass
    async with AsyncSession(owner_engine) as s:
        job = (await s.execute(select(Job).where(Job.kind == "index_cine_note"))).scalar_one()
        assert job.status == JobStatus.DONE and job.result["status"] == "indexed"
