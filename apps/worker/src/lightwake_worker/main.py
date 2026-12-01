# SPDX-License-Identifier: AGPL-3.0-or-later
"""`python -m lightwake_worker.main`: LISTEN lightwake_jobs + poll, one job at a time, clean SIGTERM."""

import asyncio
import contextlib
from datetime import timedelta
import os
import signal
import time

import asyncpg
import httpx
import structlog

from lightwake_domain import mail
from lightwake_domain.ai import tracing
from lightwake_domain.ai.specs_researchers import default_researcher
from lightwake_domain.db import make_engine, make_sessionmaker, owner_scope
from lightwake_domain.services import jobs
from lightwake_domain.storage import storage_from_env
from lightwake_worker import isolation, maintenance, media_image
from lightwake_worker.handlers import HANDLERS
from lightwake_worker.logging import configure_logging
from lightwake_worker.runner import AIConfig, process_one
from lightwake_worker.settings import Settings
from lightwake_worker.transport import HttpxTransport

log = structlog.get_logger()


async def _listen(dsn: str, wake: asyncio.Event, stop: asyncio.Event) -> None:
    """Best effort: if LISTEN is unavailable the poll still finds the jobs."""
    while not stop.is_set():
        try:
            conn = await asyncpg.connect(dsn)
            await conn.add_listener(jobs.CHANNEL, lambda *_: wake.set())
            log.info("worker.listening", channel=jobs.CHANNEL)
            while not stop.is_set() and not conn.is_closed():
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(stop.wait(), 1)
            await conn.close()
        except (OSError, asyncpg.PostgresError) as exc:
            log.warning("worker.listen_failed", error=str(exc))
            await asyncio.sleep(5)


async def run(settings: Settings, stop: asyncio.Event) -> None:
    mail.configure(settings.smtp_url, settings.smtp_from, settings.web_origin)
    isolation.configure(settings.isolate_renders, settings.isolated_job_timeout_s)
    media_image.configure(vips_concurrency=settings.vips_concurrency)
    # spans of the paid calls (spec research) to Lens; a no-op unless LENS_TRACING_ENABLED + litellm
    if (lens := settings.lens_config(os.environ.get("LIGHTWAKE_VERSION", "dev"))) is not None:
        tracing.configure(lens)
    owner_engine = make_engine(settings.owner_database_url, pool_size=2)
    app_engine = make_engine(settings.database_url, pool_size=3)
    owner, app = make_sessionmaker(owner_engine), make_sessionmaker(app_engine)
    storage = storage_from_env(settings.storage_backend, settings.storage_local_path, settings.gcs)
    wake = asyncio.Event()
    listener = asyncio.create_task(
        _listen(settings.owner_database_url.replace("+asyncpg", ""), wake, stop)
    )
    log.info(
        "worker.start",
        version=os.environ.get("LIGHTWAKE_VERSION", "dev"),
        handlers=sorted(HANDLERS),
        mail=mail.enabled(),
    )
    async with httpx.AsyncClient() as http:
        transport = HttpxTransport()
        ai = AIConfig(
            network_enabled=settings.ai_network_enabled,
            secrets_key=settings.secrets_key,
            researcher=lambda provider, key: default_researcher(
                provider,
                key,
                transport,
                vertex=settings.vertex if provider in settings.managed_providers else None,
                gemini_model=settings.research_model,
            ),
            managed_providers=settings.managed_providers,
        )
        last_cleanup: float | None = None  # first pass runs at start-up, then once a day
        next_purge = time.monotonic()  # the same, unless a pass stops at its cap
        try:
            while not stop.is_set():
                if (
                    last_cleanup is None
                    or time.monotonic() - last_cleanup >= maintenance.INTERVAL_S
                ):
                    try:
                        await maintenance.purge_old_notifications(owner, app)
                    except Exception as exc:  # housekeeping must never stop the jobs
                        log.warning("worker.cleanup_failed", error=str(exc))
                    last_cleanup = time.monotonic()
                if time.monotonic() >= next_purge:
                    more = False
                    try:
                        _, more = await maintenance.purge_deleted_storage(owner, storage)
                    except Exception as exc:
                        log.warning("worker.cleanup_failed", error=str(exc))
                    # capped passes leave work: they come back soon, with the jobs in between
                    next_purge = time.monotonic() + (
                        maintenance.PURGE_RESUME_S if more else maintenance.INTERVAL_S
                    )
                async with owner_scope(owner) as s:
                    requeued = await jobs.requeue_stale(
                        s, timedelta(seconds=settings.stale_after_s)
                    )
                if requeued:
                    log.warning("worker.requeued_stale", count=requeued)
                while not stop.is_set() and await process_one(
                    owner,
                    app,
                    storage,
                    http,
                    HANDLERS,
                    download_hosts=settings.download_allowed_hosts,
                    ai=ai,
                ):
                    pass
                wake.clear()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(wake.wait(), settings.poll_interval_s)
        finally:
            stop.set()
            await asyncio.to_thread(tracing.shutdown)  # exports what is queued; never raises
            await listener
            await owner_engine.dispose()
            await app_engine.dispose()
    log.info("worker.stopped")


def main() -> None:
    settings = Settings()
    configure_logging(json=settings.log_json)

    async def _main() -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        await run(settings, stop)

    asyncio.run(_main())


if __name__ == "__main__":
    main()
