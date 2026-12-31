# SPDX-License-Identifier: AGPL-3.0-or-later
"""Optimistic concurrency for the sheets that save a whole row (ADR-038 §3).

A sheet sends `expected_updated_at`, the `updated_at` it read. If the row changed since, the save
is refused with a `stale` conflict that carries the row as it is now, and the sheet offers to look
at the change, overwrite it or drop the edit. Absent = no check, so the MCP and old clients keep
working. The comparison is exact (the client sends the string it received, microseconds included),
and the row is locked first so two saves arriving together cannot both pass.
"""

from datetime import UTC, date, datetime
from decimal import Decimal
from typing import Any
import uuid

from sqlalchemy import inspect
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.errors import ConflictError


class StaleError(ConflictError):
    """The row changed after the sheet read it. `current` is the row as it is now (JSON-able)."""

    code = "stale"

    def __init__(self, message: str = "", *, current: dict[str, Any]) -> None:
        super().__init__(message or "this record changed while you were editing it")
        self.current = current


def _json(value: Any) -> Any:
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, date | uuid.UUID):
        return str(value) if isinstance(value, uuid.UUID) else value.isoformat()
    if isinstance(value, Decimal):
        return float(value)
    return value


def row_json(row: Any, **extra: Any) -> dict[str, Any]:
    """The columns of a row as plain JSON (what the sheet shows), plus derived `extra` keys."""
    cols = {c.key: _json(getattr(row, c.key)) for c in inspect(row).mapper.column_attrs}
    # never sent back: whose a place is, and which place a location was copied from
    for private in ("workspace_id", "place_id", "owner_member_id", "shared"):
        cols.pop(private, None)
    return {**cols, **extra}


def _aware(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


async def require_fresh(
    session: AsyncSession, row: Any, expected: datetime | None, **extra: Any
) -> None:
    """Refuses the write when `row` is newer than `expected` (no-op when `expected` is None).

    Locks the row (`FOR UPDATE`) and reloads it, so the comparison and the write that follows
    see the same state. Call it before changing the row."""
    if expected is None:
        return
    await session.refresh(row, with_for_update=True)
    if _aware(row.updated_at) != _aware(expected):
        raise StaleError(current=row_json(row, **extra))
