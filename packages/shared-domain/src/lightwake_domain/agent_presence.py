# SPDX-License-Identifier: AGPL-3.0-or-later
"""Agent presence beacons (ADR-052): how a process that acts for a person (the MCP, later the
assistant and the worker) tells the project's room «this agent is working on X».

A beacon is the same message the API hub publishes for a person (`lightwake_presence`), with
`info.kind = "agent"` and `state.activity`. It goes out on its OWN autocommit connection, never
inside the tool's transaction, and a failure here must never fail the tool: `publish` logs and
returns False. The payload carries ids, the client's name and a server-made label, never tool
arguments or model text.
"""

import asyncio
import json
import uuid

from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine
import structlog

from lightwake_domain.auth import AgentRef, clean_label
from lightwake_domain.live import PRESENCE_CHANNEL, color_of

log = structlog.get_logger(__name__)

MAX_TARGETS = 20
MAX_LABEL_CHARS = 120
MAX_NAME_CHARS = 80
BEACON_TIMEOUT_S = 2.0
# NOTIFY refuses 8000 bytes; a beacon is far smaller, this is only a guard
MAX_BEACON_BYTES = 7500


def build_beacon(
    *,
    inst: str,
    workspace_id: uuid.UUID,
    project_id: uuid.UUID,
    agent: AgentRef,
    user_id: str,
    member_id: str | None,
    person_name: str,
    op: str,
    status: str,
    tool: str,
    label: str,
    targets: list[str],
    color: int | None = None,
) -> str:
    """The JSON of one beacon: the contract the hub and the clients code against."""
    peer = agent.peer_id
    body = {
        "inst": inst,
        "ws": str(workspace_id),
        "project": str(project_id),
        "peer": peer,
        "op": op,
        "info": {
            "peer": peer,
            "kind": "agent",
            "name": agent.client,
            "agent": {"kind": agent.kind, "client": agent.client},
            "onBehalfOf": {
                "user": user_id,
                "member": member_id,
                "name": clean_label(person_name, MAX_NAME_CHARS) or "?",
            },
            "user": user_id,
            "color": color if color is not None else color_of(member_id or user_id),
            "image": None,
        },
        "state": {
            "activity": {
                "status": status,
                "tool": tool[:64],
                "label": clean_label(label, MAX_LABEL_CHARS),
                "targets": [t for t in targets if t][:MAX_TARGETS],
            }
        },
    }
    return json.dumps(body, separators=(",", ":"), ensure_ascii=False)


class BeaconPublisher:
    """Sends beacons with `pg_notify` on an AUTOCOMMIT connection of its own."""

    def __init__(self, engine: AsyncEngine) -> None:
        self._engine = engine.execution_options(isolation_level="AUTOCOMMIT")

    async def publish(self, raw: str) -> bool:
        if len(raw.encode()) >= MAX_BEACON_BYTES:
            log.warning("agent_presence.too_big", size=len(raw))
            return False
        try:
            async with asyncio.timeout(BEACON_TIMEOUT_S), self._engine.connect() as conn:
                await conn.execute(
                    text("SELECT pg_notify(:channel, :payload)"),
                    {"channel": PRESENCE_CHANNEL, "payload": raw},
                )
        except Exception:  # a beacon is best effort: the tool goes on
            log.warning("agent_presence.publish_failed", exc_info=True)
            return False
        return True
