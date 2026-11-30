# SPDX-License-Identifier: AGPL-3.0-or-later
"""Deletes and corrections that have a service: music segments and the canvas (services.audio,
services.canvas). Gear and note deletes live with their areas (gear_setup, references).

Rows of the dominion (parts, shots, locations, permits, people, project documents) are in
`deletes.py`: they take an automatic snapshot first (ADR-036).

Deleting something already gone is not an error: the answer says `deleted: false`. The project is
resolved first, so a wrong project still fails.
"""

from typing import Annotated, Any
import uuid

from pydantic import BaseModel, ConfigDict, Field

from lightwake_domain.enums import Role
from lightwake_domain.services import audio as audio_svc
from lightwake_domain.services import canvas as canvas_svc
from lightwake_domain.services.common import get_project
from lightwake_mcp.scopes import WRITES
from lightwake_mcp.tools import Ctx
from lightwake_mcp.tools._common import removed


class NodeMove(BaseModel):
    model_config = ConfigDict(extra="forbid")
    id: uuid.UUID
    x: float
    y: float


def register(ctx: Ctx) -> None:
    mcp, scoped = ctx.mcp, ctx.scoped

    @mcp.tool(tags=WRITES)
    async def delete_music_segment(project: str, segment_id: uuid.UUID) -> dict[str, Any]:
        """Remove one music segment from the timeline (ids come from view_audio or upsert_music).
        The piece and its audio file stay. Video projects only. Idempotent: a segment already gone
        answers deleted false."""
        async with scoped() as (s, a):
            await get_project(s, a, project, Role.EDITOR)
            return {"deleted": await removed(audio_svc.delete_segment(s, a, project, segment_id))}

    @mcp.tool(tags=WRITES)
    async def remove_canvas_nodes(
        project: str, node_ids: Annotated[list[uuid.UUID], Field(max_length=500)]
    ) -> dict[str, Any]:
        """Remove nodes from the canvas (batch). The shots and rows they point at stay: the canvas
        is only layout. Idempotent: ids already gone are reported, not an error."""
        async with scoped() as (s, a):
            await get_project(s, a, project, Role.EDITOR)
            gone = []
            for node_id in dict.fromkeys(node_ids):
                if not await removed(canvas_svc.remove_node(s, a, node_id)):
                    gone.append(str(node_id))
            return {"removed": len(set(node_ids)) - len(gone), "already_gone": gone}

    @mcp.tool(tags=WRITES)
    async def remove_canvas_edges(
        project: str, edge_ids: Annotated[list[uuid.UUID], Field(max_length=500)]
    ) -> dict[str, Any]:
        """Remove edges from the canvas of the project (batch). Nodes stay. Idempotent: ids
        already gone (or from another project) are reported, not an error."""
        async with scoped() as (s, a):
            await get_project(s, a, project, Role.EDITOR)
            gone = []
            for edge_id in dict.fromkeys(edge_ids):
                if not await removed(canvas_svc.remove_edge(s, a, project, edge_id)):
                    gone.append(str(edge_id))
            return {"removed": len(set(edge_ids)) - len(gone), "already_gone": gone}

    @mcp.tool(tags=WRITES)
    async def move_canvas_nodes(
        project: str, moves: Annotated[list[NodeMove], Field(max_length=500)]
    ) -> dict[str, Any]:
        """Set the positions of canvas nodes (batch, all or nothing): {id, x, y} each. Moving never
        changes the rows the nodes point at. Idempotent."""
        async with scoped() as (s, a):
            await get_project(s, a, project, Role.EDITOR)
            await canvas_svc.move_nodes(s, a, [(m.id, m.x, m.y) for m in moves])
            return {"moved": len(moves)}
