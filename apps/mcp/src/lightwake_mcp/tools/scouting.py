# SPDX-License-Identifier: AGPL-3.0-or-later
"""Scouting photos (services.scouting): read them and attach them to a location. Uploading the
photos themselves is done in the web app (binary uploads do not go through the MCP)."""

from typing import Any
import uuid

from pydantic_core import to_jsonable_python

from lightwake_domain.services import scouting as scouting_svc
from lightwake_mcp.scopes import READ_ONLY, WRITES
from lightwake_mcp.tools import Ctx


def register(ctx: Ctx) -> None:
    mcp, scoped = ctx.mcp, ctx.scoped

    @mcp.tool(tags=READ_ONLY)
    async def list_scouting_photos(project: str) -> list[dict[str, Any]]:
        """The scouting photos of a project with their EXIF, sun at capture and the location they
        are attached to (if any)."""
        async with scoped() as (s, a):
            return to_jsonable_python(await scouting_svc.list_photos(s, a, project))

    @mcp.tool(tags=READ_ONLY)
    async def location_scouting_photos(location_id: uuid.UUID) -> list[dict[str, Any]]:
        """The scouting photos attached to one location (by location id, see view_project)."""
        async with scoped() as (s, a):
            return to_jsonable_python(await scouting_svc.location_photos(s, a, location_id))

    @mcp.tool(tags=WRITES)
    async def set_scouting_photo(
        project: str,
        asset_id: uuid.UUID,
        location_id: uuid.UUID | None = None,
        clear_location: bool = False,
        timezone: str | None = None,
    ) -> dict[str, Any]:
        """Attach a scouting photo to a location (`location_id`), detach it (`clear_location`
        true) and/or say which IANA time zone its camera clock was in (`timezone`). Only what you
        send changes; idempotent. Returns the photo as listed."""
        async with scoped() as (s, a):
            await scouting_svc.set_photo(
                s,
                a,
                project,
                asset_id,
                location_id=location_id,
                timezone=timezone,
                clear_location=clear_location,
            )
            photos = await scouting_svc.list_photos(s, a, project)
            return to_jsonable_python(next(p for p in photos if p["id"] == str(asset_id)))
