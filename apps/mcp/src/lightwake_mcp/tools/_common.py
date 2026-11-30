# SPDX-License-Identifier: AGPL-3.0-or-later
"""Small helpers shared by the tool modules."""

from collections.abc import Awaitable
from typing import Any

from lightwake_domain.errors import NotFoundError


async def removed(call: Awaitable[Any]) -> bool:
    """Runs a delete service. True when it removed a row, False when the row was already gone.

    Only the row-level not-found is swallowed: resolve the project (or anything whose absence is a
    real mistake) BEFORE calling this, so a wrong project still fails. A row of another workspace
    looks the same as a missing one (RLS hides it) and is left untouched.
    """
    try:
        await call
    except NotFoundError:
        return False
    return True
