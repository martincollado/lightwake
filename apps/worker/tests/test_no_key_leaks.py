# SPDX-License-Identifier: AGPL-3.0-or-later
"""A job that fails with a key in its exception: the key is in neither `jobs.error`, the export's
error, nor the worker's output. Worker half of the canary check (the domain and the API have theirs)."""

import logging

import httpx
from sqlalchemy import select
import structlog

from lightwake_domain import logsafe
from lightwake_domain.persistence.models import Job
from lightwake_domain.services import jobs
from lightwake_worker.logging import configure_logging
from lightwake_worker.runner import process_one

CANARY = "sk-ant-api03-ZQ7K2WX9PL4MN8RT5VB1cd34"


async def _boom(ctx):
    logging.getLogger("httpx").info("HTTP Request: GET https://h.test/v1?apikey=%s", CANARY)
    raise RuntimeError(f"provider refused {CANARY} (https://h.test/v1?apikey={CANARY})")


async def test_a_failing_job_leaks_no_key(
    scope, owner, owner_factory, app_factory, storage, make_http, capsys, caplog
):
    logsafe.forget_secrets()
    configure_logging(json=True)
    try:
        async with scope(owner) as s:
            await jobs.enqueue(s, owner, "boom")
        with caplog.at_level(logging.INFO):
            async with make_http(lambda r: httpx.Response(500)) as http:
                assert await process_one(owner_factory, app_factory, storage, http, {"boom": _boom})
        async with scope(owner) as s:
            job = (await s.execute(select(Job))).scalar_one()
            stored = job.error or ""
        out = capsys.readouterr()
        everything = "\n".join([stored, out.out, out.err, caplog.text])
        assert "provider refused" in stored and "job.failed" in out.out  # it did fail and say so
        assert CANARY not in everything and CANARY[:8] not in everything
    finally:
        structlog.reset_defaults()


async def _returns_a_failure(ctx):
    # a handler that does not raise but reports the failure, exception text included
    return {"ok": False, "error": f"provider refused {CANARY}", "detail": [f"apikey={CANARY}"]}


async def test_a_failure_result_returned_normally_is_redacted_before_it_is_stored(
    scope, owner, owner_factory, app_factory, storage, make_http
):
    logsafe.forget_secrets()
    async with scope(owner) as s:
        await jobs.enqueue(s, owner, "soft")
    async with make_http(lambda r: httpx.Response(500)) as http:
        assert await process_one(
            owner_factory, app_factory, storage, http, {"soft": _returns_a_failure}
        )
    async with scope(owner) as s:
        job = (await s.execute(select(Job))).scalar_one()
        stored = str(job.result)
    assert "provider refused" in stored and job.status == "done"
    assert CANARY not in stored and CANARY[:8] not in stored
