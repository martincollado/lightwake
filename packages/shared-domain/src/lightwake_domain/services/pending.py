# SPDX-License-Identifier: AGPL-3.0-or-later
"""What is left to resolve in a project: one answer for the API and the MCP."""

from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import exchange
from lightwake_domain.auth import Actor
from lightwake_domain.enums import PermitStatus, RealityStatus


async def pending(session: AsyncSession, actor: Actor, ref: str) -> dict[str, Any]:
    """`no_site`: shots with no location. `no_coords`: shots that have locations, none of them
    indoors and none with coordinates."""
    doc = await exchange.export_project(session, actor, ref)
    lacking = {
        loc["name"]
        for loc in doc["locations"]
        if (loc["lat"] is None or loc["lon"] is None) and loc.get("setting") != "interior"
    }
    shots = doc["shots"]
    return {
        "to_check": [s["code"] for s in shots if s["reality"]["status"] == RealityStatus.TO_CHECK],
        "no_site": [s["code"] for s in shots if not s["locations"]],
        "no_coords": [
            s["code"] for s in shots if s["locations"] and set(s["locations"]) <= lacking
        ],
        "permits_not_requested": [
            p["entity"] for p in doc["permits"] if p["status"] == PermitStatus.NOT_REQUESTED
        ],
        "no_frame": [s["code"] for s in shots if not s["frame"]],
        "not_shot": [s["code"] for s in shots if s["shoot_status"] == "pending"],
    }
