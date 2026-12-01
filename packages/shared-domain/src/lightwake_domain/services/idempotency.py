# SPDX-License-Identifier: AGPL-3.0-or-later
"""Idempotency keys for creates (ADR-044 captures, ADR-049 the app's notes, sketches and photos).

One table, `capture_receipts`: a row per (workspace, person, key) with the hash of what was
sent. The first request inserts the row inside its own transaction and the unique constraint makes
a concurrent retry wait for it: when the first commits the second reads its answer, when it rolls
back the second takes the key. Same key and same hash replays the stored answer; same key and
another hash is a 409."""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime, timedelta
import hashlib
import json
import re
from typing import Any
import uuid

from sqlalchemy import delete, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.errors import ConflictError, ValidationError
from lightwake_domain.persistence.models import CaptureReceipt

#: Receipts live 30 days (the client's offline queue is days at most; the floor is 24 h).
RECEIPT_TTL = timedelta(days=30)

_KEY = re.compile(r"^[A-Za-z0-9_.:\-]{8,128}$")


def check_key(key: str | None) -> str | None:
    if key is None:
        return None
    if not _KEY.match(key):
        raise ValidationError("the idempotency key must be 8 to 128 of A-Z a-z 0-9 _ . : -")
    return key


def hash_of(*parts: Any) -> str:
    """Of what the person sent (and where): a retry has to hash the same."""
    return hashlib.sha256(json.dumps(parts, sort_keys=True, default=str).encode()).hexdigest()


async def claim(
    session: AsyncSession, actor: Actor, key: str, digest: str
) -> CaptureReceipt | None:
    """Reserves the key. None = it is ours (go on); a receipt = someone already holds it. Two
    concurrent retries meet at the unique constraint: the second waits for the first to commit."""
    await session.execute(
        delete(CaptureReceipt).where(
            CaptureReceipt.workspace_id == actor.workspace_id,
            CaptureReceipt.created_at < datetime.now(UTC) - RECEIPT_TTL,
        )
    )
    claimed = (
        await session.execute(
            pg_insert(CaptureReceipt)
            .values(
                id=uuid.uuid4(),
                workspace_id=actor.workspace_id,
                user_id=actor.user_id,
                idempotency_key=key,
                request_hash=digest,
            )
            .on_conflict_do_nothing(index_elements=["workspace_id", "user_id", "idempotency_key"])
            .returning(CaptureReceipt.id)
        )
    ).scalar_one_or_none()
    if claimed is not None:
        return None
    return await receipt(session, actor, key)


async def receipt(session: AsyncSession, actor: Actor, key: str) -> CaptureReceipt:
    return (
        await session.execute(
            select(CaptureReceipt).where(
                CaptureReceipt.workspace_id == actor.workspace_id,
                CaptureReceipt.user_id == actor.user_id,
                CaptureReceipt.idempotency_key == key,
            )
        )
    ).scalar_one()


async def replayed_or_run(
    session: AsyncSession,
    actor: Actor,
    *,
    key: str | None,
    digest: str,
    status: int,
    run: Callable[[], Awaitable[dict[str, Any]]],
) -> tuple[int, dict[str, Any], bool]:
    """`(status, body, replayed)` of a create. Without a key it is just `run()`. With one, the
    first request runs and stores its JSON answer; a retry with the same payload gets that answer
    back, another payload is a 409. If `run` fails nothing is stored and the key stays free (the
    claim is part of the request's own transaction). `run` returns JSON-ready data. `digest` must
    cover the kind of create and the project, so the same key anywhere else is a 409."""
    key = check_key(key)
    if key is None:
        return status, await run(), False
    held = await claim(session, actor, key, digest)
    if held is not None:
        if held.request_hash != digest:
            raise ConflictError("this idempotency key was used with another payload")
        if held.response is None:  # cannot happen once the first committed; never guess
            raise ConflictError("this idempotency key has no stored answer")
        return held.status_code or status, held.response, True
    body = await run()
    mine = await receipt(session, actor, key)
    mine.status_code, mine.response = status, body
    await session.flush()
    return status, body, False
