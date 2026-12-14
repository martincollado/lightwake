# SPDX-License-Identifier: AGPL-3.0-or-later
"""`python -m lightwake_worker.main`: LISTEN lightwake_jobs + poll, clean SIGTERM.

One loop runs the jobs one at a time; GENERATION_LANES more loops run only `run_generation` (paid
generations, E2E-08), so a long batch never holds back mail or exports, and vice versa."""

import asyncio
import contextlib
from datetime import timedelta
import os
import signal
import time

import asyncpg
import httpx
import structlog

from lightwake_domain import audit_events, mail
from lightwake_domain.ai import tracing
from lightwake_domain.ai.endpoints import serves
from lightwake_domain.ai.factory import default_generator_factory
from lightwake_domain.ai.specs_researchers import default_researcher
from lightwake_domain.db import make_engine, make_sessionmaker, owner_scope
from lightwake_domain.services import jobs
from lightwake_domain.storage import storage_from_env
from lightwake_worker import isolation, maintenance, media_image
from lightwake_worker.handlers import GENERATION_KINDS, HANDLERS
from lightwake_worker.logging import configure_logging
from lightwake_worker.runner import AIConfig, process_one
from lightwake_worker.settings import Settings
from lightwake_worker.transport import HttpxTransport

log = structlog.get_logger()

#: how often the main loop looks for jobs left `running` by a dead worker. A job only counts as
#: stale after `stale_after_s` (15 min), so a minute's granularity changes nothing; doing it on
#: every 5 s poll was one UPDATE per pass for an event that almost never happens
REQUEUE_EVERY_S = 60.0


async def _listen(dsn: str, wakes: list[asyncio.Event], stop: asyncio.Event) -> None:
    """Best effort: if LISTEN is unavailable the poll still finds the jobs."""

    def _wake(*_: object) -> None:
        for wake in wakes:
            wake.set()

    while not stop.is_set():
        try:
            conn = await asyncpg.connect(dsn)
            await conn.add_listener(jobs.CHANNEL, _wake)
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
    audit_events.configure(
        env=settings.audit_env, retention_days=settings.audit_retention_days, factory=app
    )
    storage = storage_from_env(settings.storage_backend, settings.storage_local_path, settings.gcs)
    wake = asyncio.Event()
    lane_wakes = [asyncio.Event() for _ in range(settings.generation_lanes)]
    listener = asyncio.create_task(
        _listen(settings.owner_database_url.replace("+asyncpg", ""), [wake, *lane_wakes], stop)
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
            secrets_key=settings.keyring,
            researcher=lambda provider, key: default_researcher(
                provider,
                key,
                transport,
                vertex=settings.vertex if provider in settings.managed_providers else None,
                gemini_model=settings.research_model,
            ),
            managed_providers=settings.managed_providers,
            generators=lambda provider, kind, key: default_generator_factory(
                provider,
                kind,
                key,
                vertex=settings.vertex,
                music_location=settings.vertex_music_location,
                voice_gateway=serves(settings.managed_providers, "elevenlabs", "voice"),
            ),
            pacing=settings.pacing_rules,
            max_attempts=settings.generation_max_attempts,
        )

        async def lane(lane_wake: asyncio.Event) -> None:
            """Only paid generations; each waits for its pacing slot in the queue, never here."""
            while not stop.is_set():
                try:
                    while not stop.is_set() and await process_one(
                        owner, app, storage, http, HANDLERS, ai=ai, kinds=GENERATION_KINDS
                    ):
                        pass
                except Exception as exc:  # a lane must outlive a database blip
                    log.warning("worker.lane_failed", error=str(exc))
                lane_wake.clear()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(lane_wake.wait(), settings.poll_interval_s)

        lanes = [asyncio.create_task(lane(w)) for w in lane_wakes]
        last_cleanup: float | None = None  # first pass runs at start-up, then once a day
        next_purge = time.monotonic()  # the same, unless a pass stops at its cap
        next_requeue = time.monotonic()  # stale jobs are looked for at start-up, then each minute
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
                    try:
                        await maintenance.sweep_audit_events(
                            owner, retention_days=audit_events.config().retention_days
                        )
                    except Exception as exc:
                        log.warning("worker.audit_retention_failed", error=str(exc))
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
                if time.monotonic() >= next_requeue:
                    async with owner_scope(owner) as s:
                        requeued = await jobs.requeue_stale(
                            s, timedelta(seconds=settings.stale_after_s)
                        )
                    if requeued:
                        log.warning("worker.requeued_stale", count=requeued)
                    next_requeue = time.monotonic() + REQUEUE_EVERY_S
                while not stop.is_set() and await process_one(
                    owner,
                    app,
                    storage,
                    http,
                    HANDLERS,
                    download_hosts=settings.download_allowed_hosts,
                    ai=ai,
                    exclude=GENERATION_KINDS,
                ):
                    pass
                wake.clear()
                with contextlib.suppress(TimeoutError):
                    await asyncio.wait_for(wake.wait(), settings.poll_interval_s)
        finally:
            stop.set()
            for w in lane_wakes:
                w.set()
            await asyncio.gather(*lanes, return_exceptions=True)  # a call in flight finishes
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
