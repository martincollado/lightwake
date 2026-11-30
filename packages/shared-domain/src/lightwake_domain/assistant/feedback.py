# SPDX-License-Identifier: AGPL-3.0-or-later
"""Forwarding a thumbs to Lens in the background and keeping the outcome on the answer.

The forward is best effort and in-process: it is a task beside the request, with no queue behind it.
If the API process stops after the rating committed and before the forward ends, nothing resumes
it, and the answer keeps `feedback_lens_status` empty (still pending) or `failed`: that column is
the record of what did not reach Lens, and the rating itself is never lost. A person re-pressing a
thumb sends it again.

Ratings of one answer are sent one at a time, and each one sends what is stored WHEN ITS TURN comes
(not what it was asked with), so the last thing the person did is the last thing Lens is told; a
rating that was replaced or taken back before its turn is skipped. The rating's `feedback_at` is
its version: an outcome is stored only on the rating it belongs to.
"""

import asyncio
from collections.abc import Coroutine
from datetime import UTC, datetime
from typing import Any
import uuid
import weakref

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker
import structlog

from lightwake_domain.ai import lens
from lightwake_domain.ai.transport import Transport
from lightwake_domain.db import workspace_scope
from lightwake_domain.persistence.models import AssistantMessage

log = structlog.get_logger(__name__)

#: attempts to write the outcome: the request that stored the thumbs may not have committed yet
RECORD_WAITS: tuple[float, ...] = (0.2, 0.4, 0.8, 1.6)

#: strong references, so a task is not collected while it runs
_running: set[asyncio.Task[str]] = set()

#: one lock per answer being forwarded (in this process): its ratings go out in order
_locks: weakref.WeakValueDictionary[uuid.UUID, asyncio.Lock] = weakref.WeakValueDictionary()


def spawn(coro: Coroutine[Any, Any, str]) -> None:
    """Runs `forward(...)` beside the request, not after it: the request's transaction commits when
    the response is done (FastAPI closes dependencies after background tasks), and the outcome is
    recorded only once the thumbs is there, which `_record` waits for."""
    task = asyncio.ensure_future(coro)
    _running.add(task)
    task.add_done_callback(_running.discard)


async def _record(
    factory: async_sessionmaker[AsyncSession],
    workspace_id: uuid.UUID,
    message_id: uuid.UUID,
    version: datetime,
    status: str,
) -> None:
    """Stores the outcome on the rating it belongs to: if the person has changed or taken back the
    rating since, the row no longer has this version and nothing is written."""
    async with workspace_scope(factory, workspace_id) as session:
        await session.execute(
            update(AssistantMessage)
            .where(
                AssistantMessage.id == message_id,
                AssistantMessage.workspace_id == workspace_id,
                AssistantMessage.feedback_at == version,
            )
            .values(feedback_lens_status=status, feedback_lens_at=datetime.now(UTC))
        )


async def _stored(
    factory: async_sessionmaker[AsyncSession], workspace_id: uuid.UUID, message_id: uuid.UUID
) -> tuple[int | None, str | None, datetime | None]:
    async with workspace_scope(factory, workspace_id) as session:
        row = (
            await session.execute(
                select(
                    AssistantMessage.feedback_score,
                    AssistantMessage.feedback_comment,
                    AssistantMessage.feedback_at,
                ).where(
                    AssistantMessage.id == message_id, AssistantMessage.workspace_id == workspace_id
                )
            )
        ).first()
    return (row[0], row[1], row[2]) if row else (None, None, None)


async def forward(
    factory: async_sessionmaker[AsyncSession],
    workspace_id: uuid.UUID,
    message_id: uuid.UUID,
    trace_id: str | None,
    version: datetime,
    person_id: str,
    config: lens.LensFeedback | None,
    transport: Transport,
) -> str:
    """Sends the stored thumbs of an answer and stores `sent`, `failed` or `skipped` (no Lens
    configured, or the answer has no trace) on the rating of `version` (its `feedback_at`). Returns
    the status, or `superseded` when that rating was replaced or taken back before its turn."""
    lock = _locks.get(message_id)
    if lock is None:
        lock = _locks[message_id] = asyncio.Lock()
    async with lock:
        score = comment = at = None
        # the request that stored the rating may not have committed yet: wait for its version,
        # but not for a rating that a newer one has already replaced
        for wait in RECORD_WAITS:
            await asyncio.sleep(wait)
            try:
                score, comment, at = await _stored(factory, workspace_id, message_id)
            except Exception:  # bookkeeping again: never fails anything
                log.warning("lens_feedback_read_failed")
                return "failed"
            if at == version or (at is not None and at > version):
                break
        if at != version or score is None:
            return "superseded"
        if config is None or not trace_id:
            status = "skipped"
        else:
            ok = await lens.send_feedback(
                transport,
                config,
                trace_id=trace_id,
                thumb=int(score),
                comment=comment,
                person_id=person_id,
            )
            status = "sent" if ok else "failed"
        try:
            await _record(factory, workspace_id, message_id, version, status)
        except Exception:  # the outcome is bookkeeping: it never fails anything
            log.warning("lens_feedback_record_failed", status=status)
        return status
