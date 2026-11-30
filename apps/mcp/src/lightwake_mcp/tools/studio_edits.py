# SPDX-License-Identifier: AGPL-3.0-or-later
"""More voice studio edits (services.studio). Every edit answers with the fresh studio view, like
the ones in server.py."""

from typing import Annotated, Any
import uuid

from pydantic import Field
from pydantic_core import to_jsonable_python

from lightwake_domain.services import studio as studio_svc
from lightwake_mcp.scopes import READ_ONLY, WRITES
from lightwake_mcp.tools import Ctx


def register(ctx: Ctx) -> None:
    mcp, scoped = ctx.mcp, ctx.scoped

    @mcp.tool(tags=READ_ONLY)
    async def studio_history(
        project: str, limit: Annotated[int, Field(ge=1, le=200)] = 20
    ) -> list[dict[str, Any]]:
        """The direction's history of a video project: its studio edits (cuts, joins, retakes,
        chosen takes, vision), newest first, with who did them."""
        async with scoped() as (s, a):
            return to_jsonable_python(await studio_svc.history(s, a, project, limit))

    @mcp.tool(tags=WRITES)
    async def merge_voice_cue_with_next(project: str, cue: str) -> dict[str, Any]:
        """Join a cue ('V7.2') with the one after it: their takes move to the first cue and are
        marked for review. NOT idempotent: a second call joins the next one again, and it fails
        when there is no next cue. Undo with split_voice_cue."""
        async with scoped() as (s, a):
            await studio_svc.merge_cue_with_next(s, a, project, cue)
            return to_jsonable_python(await studio_svc.studio_view(s, a, project))

    @mcp.tool(tags=WRITES)
    async def update_voice_take(
        project: str, take_id: uuid.UUID, patch: studio_svc.TakePatchIn
    ) -> dict[str, Any]:
        """Edit a voice take: the recorder's `note`, the `director_note` and `placement` (rule to
        place it by the rule, measured to go back to where it was said). Only the fields sent
        change; nothing moves by itself. Idempotent."""
        async with scoped() as (s, a):
            await studio_svc.update_take(s, a, project, take_id, patch)
            return to_jsonable_python(await studio_svc.studio_view(s, a, project))

    @mcp.tool(tags=WRITES)
    async def keep_voice_take_here(project: str, take_id: uuid.UUID) -> dict[str, Any]:
        """«Keep it here»: the block's current hole becomes the one the take was recorded for,
        which clears its review mark. Idempotent; fails when the block has no timed shots."""
        async with scoped() as (s, a):
            await studio_svc.keep_here(s, a, project, take_id)
            return to_jsonable_python(await studio_svc.studio_view(s, a, project))
