# SPDX-License-Identifier: AGPL-3.0-or-later
"""Takes, the montage order and the conform package (services.takes)."""

from typing import Annotated, Any
import uuid

from pydantic import BaseModel, ConfigDict, Field
from pydantic_core import to_jsonable_python

from lightwake_domain.enums import Role
from lightwake_domain.services import takes as takes_svc
from lightwake_domain.services.common import get_project
from lightwake_mcp.scopes import READ_ONLY, WRITES
from lightwake_mcp.tools import Ctx


class TakeUpdate(BaseModel):
    """One take's edit. Only the fields sent change; `note`, `metaphor` and `shot` accept null to
    clear. Mirrors the API's take patch."""

    model_config = ConfigDict(extra="forbid")
    take_id: uuid.UUID
    rating: int | None = Field(default=None, ge=0, le=5)
    best: bool | None = None
    note: str | None = Field(default=None, max_length=2000)
    metaphor: str | None = Field(default=None, max_length=500)
    shot: str | None = Field(default=None, max_length=16)


def register(ctx: Ctx) -> None:
    mcp, scoped = ctx.mcp, ctx.scoped

    @mcp.tool(tags=READ_ONLY)
    async def list_takes(
        project: str, shot: str | None = None, best: bool | None = None
    ) -> list[dict[str, Any]]:
        """The takes (rushes) the local runner reported for a project, with rating, best, note,
        metaphor, the shot code they belong to and their montage position. Source paths are never
        returned. `shot` ('1.1') and `best` narrow the list."""
        async with scoped() as (s, a):
            return to_jsonable_python(
                await takes_svc.list_takes(s, a, project, shot=shot, best=best)
            )

    @mcp.tool(tags=WRITES)
    async def update_takes(
        project: str, updates: Annotated[list[TakeUpdate], Field(max_length=200)]
    ) -> list[dict[str, Any]]:
        """Rate and annotate takes in one batch (all or nothing): rating 0-5, best (marking a take
        best appends it to the montage; unmarking removes it), note, metaphor and the shot code it
        belongs to (null clears). Only the fields you send change, so repeating a call changes
        nothing more. Returns the takes after the edit."""
        async with scoped() as (s, a):
            await get_project(s, a, project, Role.EDITOR)  # first: an empty batch resolves it too
            out = []
            for item in updates:
                changes = {k: getattr(item, k) for k in item.model_fields_set if k != "take_id"}
                out.append(await takes_svc.update_take(s, a, project, item.take_id, **changes))
            return to_jsonable_python(out)

    @mcp.tool(tags=READ_ONLY)
    async def get_montage(project: str) -> list[dict[str, Any]]:
        """The montage: the best takes in the order they will be cut."""
        async with scoped() as (s, a):
            return to_jsonable_python(await takes_svc.get_montage(s, a, project))

    @mcp.tool(tags=WRITES)
    async def set_montage_order(
        project: str, take_ids: Annotated[list[uuid.UUID], Field(max_length=500)]
    ) -> list[dict[str, Any]]:
        """Make the montage exactly these take ids, in this order. Every id must be a best take of
        the project; best takes left out stay best but leave the montage. Idempotent."""
        async with scoped() as (s, a):
            return to_jsonable_python(await takes_svc.set_montage(s, a, project, take_ids))

    @mcp.tool(tags=WRITES)
    async def prepare_conform(project: str) -> dict[str, Any]:
        """Freeze the current montage into a conform package for the local runner (DaVinci
        Resolve). Each call creates a new package; returns its id and how many items it has. The
        runner fetches the manifest itself, so source paths never travel through the MCP."""
        async with scoped() as (s, a):
            export = await takes_svc.create_conform_package(s, a, project)
            manifest = export.params["manifest"]
            return {
                "package_id": str(export.id),
                "project": manifest["project"],
                "items": len(manifest["items"]),
                "command": f"lightwake-local conform --package {export.id}",
                "note": (
                    "Run it on the Mac that has Resolve, after `lightwake-local login` (the montage "
                    "page shows the exact uvx command for this instance, docs/runner.md). It is a "
                    "dry run until you add --execute."
                ),
            }
