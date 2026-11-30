# SPDX-License-Identifier: AGPL-3.0-or-later
"""Background work with NDJSON output (ADR-025 §6). Pattern adapted from the owner's other project.

A streaming response must not be the thing that does the work: when the client leaves, Starlette
cancels the response generator and the work would die half done (the cap already reserved, the
message never stored). So the work runs in its own task, with a strong reference, and the response
only drains a queue. If nobody reads, the task still finishes.

Contract of the producer given to `Job`:
- before it yields its first event it may raise any exception: it reaches whoever awaits
  `wait_started()`, which is the moment to answer with a real HTTP status (403, 409, 429...);
- from the first event on a response is in flight: failures are an `error` event;
- it ends with its last event (`final` or `error`); the queue closes when the task ends.

No web dependencies: the caller builds its own response from `lines()` or `events()`.
"""

import asyncio
from collections.abc import AsyncIterator, Callable
import json
import logging
from typing import Any

log = logging.getLogger(__name__)

NDJSON = "application/x-ndjson"
HEARTBEAT_S = 10.0

Event = dict[str, Any]
Producer = Callable[[], AsyncIterator[Event]]

_END = object()
_running: set[asyncio.Task[None]] = set()  # the loop keeps only weak references to tasks


def encode(event: Event) -> bytes:
    """One NDJSON line: compact UTF-8 JSON and a final newline."""
    text = json.dumps(event, ensure_ascii=False, separators=(",", ":"))
    # valid inside JSON, but str.splitlines() cuts on them and a cut line loses the event
    text = text.replace("\u2028", "\\u2028").replace("\u2029", "\\u2029").replace("\x85", "\\u0085")
    return (text + "\n").encode()


def wants_ndjson(accept: str | None) -> bool:
    """Only when the client names it; no header or anything else means plain JSON."""
    if not accept:
        return False
    return any(p.split(";")[0].strip().lower() == NDJSON for p in accept.split(","))


class Job:
    def __init__(self, producer: Producer, *, heartbeat_s: float | None = None) -> None:
        self._producer = producer
        self._heartbeat_s = heartbeat_s  # None: HEARTBEAT_S at read time (tests change it)
        self._queue: asyncio.Queue[Any] = asyncio.Queue()
        self._started: asyncio.Future[None] = asyncio.get_running_loop().create_future()
        self._task: asyncio.Task[None] | None = None

    def start(self) -> Job:
        self._task = asyncio.create_task(self._run())
        _running.add(self._task)
        self._task.add_done_callback(_running.discard)
        return self

    async def wait_started(self) -> None:
        """Waits for the first event; re-raises what the producer raised before it."""
        await asyncio.shield(self._started)

    async def wait_done(self) -> None:
        if self._task is not None:
            await asyncio.shield(self._task)

    async def _run(self) -> None:
        try:
            async for event in self._producer():
                if not self._started.done():
                    self._started.set_result(None)
                self._queue.put_nowait(event)
            if not self._started.done():
                self._started.set_result(None)
        except asyncio.CancelledError:
            if not self._started.done():
                self._started.cancel()
            raise
        except BaseException as exc:
            if not self._started.done():
                self._started.set_exception(exc)
                self._started.exception()  # nobody else will see it if the client already left
            else:
                log.exception("assistant_job_failed: %s", type(exc).__name__)
                self._queue.put_nowait(
                    {"event": "error", "code": "internal", "message": "The response was cut"}
                )
        finally:
            self._queue.put_nowait(_END)

    async def events(self, *, heartbeats: bool = True) -> AsyncIterator[Event]:
        """The events, with a `heartbeat` whenever `heartbeat_s` passes with nothing to say."""
        while True:
            try:
                item = await asyncio.wait_for(
                    self._queue.get(),
                    (HEARTBEAT_S if self._heartbeat_s is None else self._heartbeat_s)
                    if heartbeats
                    else None,
                )
            except TimeoutError:
                yield {"event": "heartbeat"}
                continue
            if item is _END:
                return
            yield item

    async def lines(self) -> AsyncIterator[bytes]:
        async for event in self.events():
            yield encode(event)
