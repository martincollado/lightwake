# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deletes of the project's own rows: parts, shots, locations, permits, people and documents.

All of them go through `lightwake_domain.services.deletes` (ADR-036): an automatic project
snapshot is taken first, then the rows go with explicit cascade rules, in one transaction. The
answer carries `snapshot_id` and `snapshot_label` (the owner can undo by restoring that
snapshot with `restore_snapshot`; you, as editor, cannot), `deleted`, `missing`
(references already gone: not an error) and `cascade` (what went along). Files in storage stay.
"""

from typing import Annotated, Any

from pydantic import Field

from lightwake_domain.services import deletes as deletes_svc
from lightwake_mcp.scopes import WRITES
from lightwake_mcp.tools import Ctx

Refs = Annotated[list[str], Field(min_length=1, max_length=deletes_svc.MAX_BATCH)]

_SAFETY = (
    " An automatic snapshot of the project is taken first (snapshot_id and snapshot_label in the "
    "answer; the newest 20 automatic ones are kept). Deleting is for editors and owners, but only "
    "the owner can undo it: the owner can undo this by restoring that snapshot (restore_snapshot). "
    "Batch and idempotent: references already gone come back in missing. Files in storage are "
    "never deleted."
)


def _d(text: str) -> str:
    return text + _SAFETY


def register(ctx: Ctx) -> None:
    mcp, scoped = ctx.mcp, ctx.scoped
    keep = ctx.auto_snapshots_keep

    @mcp.tool(
        tags=WRITES,
        description=_d(
            "Delete shots by code (e.g. 1.2) or id. Their frames, gear, links and canvas nodes go; takes and sound cues stay, detached. The shots left in each part are renumbered 1..n, so later codes shift."
        ),
    )
    async def delete_shots(project: str, shots: Refs) -> dict[str, Any]:
        async with scoped() as (s, a):
            return (await deletes_svc.delete_shots(s, a, project, shots, keep_auto=keep)).to_dict()

    @mcp.tool(
        tags=WRITES,
        description=_d(
            "Delete every shot still marked `is_example` (the example shots a project template brought; one turns into a normal shot when it is edited). Same rules as delete_shots. Nothing to delete is not an error."
        ),
    )
    async def delete_example_shots(project: str) -> dict[str, Any]:
        async with scoped() as (s, a):
            return (await deletes_svc.delete_example_shots(s, a, project, keep_auto=keep)).to_dict()

    @mcp.tool(
        tags=WRITES,
        description=_d(
            "Delete parts by number (e.g. 2) or id. A part that still has shots is refused (conflict) unless with_shots is true; then its shots go by the delete_shots rules. Part numbers are not compacted."
        ),
    )
    async def delete_parts(project: str, parts: Refs, with_shots: bool = False) -> dict[str, Any]:
        async with scoped() as (s, a):
            result = await deletes_svc.delete_parts(
                s, a, project, parts, with_shots=with_shots, keep_auto=keep
            )
            return result.to_dict()

    @mcp.tool(
        tags=WRITES,
        description=_d(
            "Delete locations by id, slug or exact name. The shots stay, detached from them (the remaining places of each shot are renumbered, the first one primary)."
        ),
    )
    async def delete_locations(project: str, locations: Refs) -> dict[str, Any]:
        async with scoped() as (s, a):
            return (
                await deletes_svc.delete_locations(s, a, project, locations, keep_auto=keep)
            ).to_dict()

    @mcp.tool(
        tags=WRITES,
        description=_d("Delete permits by id or exact entity name. The shots stay, detached."),
    )
    async def delete_permits(project: str, permits: Refs) -> dict[str, Any]:
        async with scoped() as (s, a):
            return (
                await deletes_svc.delete_permits(s, a, project, permits, keep_auto=keep)
            ).to_dict()

    @mcp.tool(
        tags=WRITES,
        description=_d(
            "Delete the project's people by id or exact name (workspace contacts are refused). The shots stay, detached. The snapshot includes the project's people, so restoring it brings them back."
        ),
    )
    async def delete_people(project: str, people: Refs) -> dict[str, Any]:
        async with scoped() as (s, a):
            return (
                await deletes_svc.delete_people(s, a, project, people, keep_auto=keep)
            ).to_dict()

    @mcp.tool(
        tags=WRITES,
        description=_d(
            "Delete project documents (texts) by id or exact title. Canvas nodes that show them go too."
        ),
    )
    async def delete_documents(project: str, documents: Refs) -> dict[str, Any]:
        async with scoped() as (s, a):
            return (
                await deletes_svc.delete_documents(s, a, project, documents, keep_auto=keep)
            ).to_dict()
