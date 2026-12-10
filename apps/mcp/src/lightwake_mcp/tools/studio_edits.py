# SPDX-License-Identifier: AGPL-3.0-or-later
"""More voice studio edits (services.studio). Every edit answers with the fresh studio view, like
the ones in server.py."""

from typing import Annotated, Any
import uuid

from pydantic import Field
from pydantic_core import to_jsonable_python

from lightwake_domain.services import audio as audio_svc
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

    @mcp.tool(tags=WRITES)
    async def delete_voice_takes(
        project: str,
        take_ids: Annotated[list[uuid.UUID], Field(min_length=1, max_length=500)],
    ) -> dict[str, Any]:
        """Delete voice takes by id (from studio_view or view_audio), any source. Batch and
        idempotent: ids already gone come back in `missing`, `deleted` lists the ones removed. A
        deleted take takes its punch-ins with it. Deleting the chosen take of a cue (or block)
        makes the most recent remaining take the chosen one (`promoted`); with none left the cue
        is «not recorded» again. The audio file and any generation (spend record) stay. Answers
        with the result and the fresh studio view."""
        async with scoped() as (s, a):
            result = await studio_svc.delete_voice_takes(s, a, project, take_ids)
            view = await studio_svc.studio_view(s, a, project)
            return to_jsonable_python({**result, "studio": view})

    @mcp.tool(tags=WRITES)
    async def cover_with_music(
        project: str, head: bool = True, tail: bool = True
    ) -> dict[str, Any]:
        """Fix a silent start or end of the mix (view_audio `mix_check` warns with `mix.head_silence`
        / `mix.tail_silence` from 0.5 s): the first music segment starts at 0 and/or the last ends at
        the guide's duration, with a fade where it grew. Idempotent. Refused (`mix_no_music`) when
        the project has no music with a file. Answers with what changed and the new `mix_check`."""
        async with scoped() as (s, a):
            return to_jsonable_python(
                await audio_svc.cover_with_music(s, a, project, head=head, tail=tail)
            )

    @mcp.tool(tags=WRITES)
    async def trim_to_content(project: str) -> dict[str, Any]:
        """Fix a silent end: the guide's duration becomes the last audible second of the mix. Only
        the tail is trimmed (a silent head is reported, fix it with cover_with_music). Idempotent.
        Refused (`mix_nothing_sounds`) when nothing sounds."""
        async with scoped() as (s, a):
            return to_jsonable_python(await audio_svc.trim_to_content(s, a, project))
