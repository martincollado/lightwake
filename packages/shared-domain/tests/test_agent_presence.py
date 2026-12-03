# SPDX-License-Identifier: AGPL-3.0-or-later
"""Agents in the room (ADR-052): who the agent is, what its beacon says, and what the audit keeps."""

import asyncio
from dataclasses import replace
import json
import uuid

import asyncpg
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from lightwake_domain import live
from lightwake_domain.agent_presence import BeaconPublisher, build_beacon
from lightwake_domain.auth import MAX_AGENT_PEER_CHARS, Actor, AgentRef
from lightwake_domain.persistence.models import AuditEntry
from lightwake_domain.services.common import audit
from lightwake_domain.testing import database_urls

OWNER_URL, _ = database_urls("shared_domain")


def test_the_client_name_is_trimmed_and_cleaned_and_the_peer_id_is_stable():
    agent = AgentRef(kind="mcp", client="  <b>Cl\x00aude</b>" + "x" * 80, grant_id="g1")
    assert len(agent.client) <= 40
    assert "<" not in agent.client and "\x00" not in agent.client
    assert agent.peer_id == "agent:g1:na"
    assert replace(agent, session="abc").peer_id == "agent:g1:abc"
    assert AgentRef(kind="mcp", client="", token_id="t").client == "API"
    assert AgentRef(kind="mcp", client="API", token_id="t").peer_id == "agent:t:na"


def test_an_actor_has_no_agent_by_default(owner):
    assert Actor(workspace_id=uuid.uuid4(), user_id="u", role=owner.role).agent is None


def _beacon(**over) -> dict:
    args = {
        "inst": "mcp-1", "workspace_id": uuid.uuid4(), "project_id": uuid.uuid4(),
        "agent": AgentRef(kind="mcp", client="Claude", grant_id="g1", session="s1"),
        "user_id": "u1", "member_id": "m1", "person_name": "Nora", "op": "state",
        "status": "working", "tool": "move_shots", "label": "Moviendo 3 planos",
        "targets": ["1.1", "1.2", "1.3"],
    }  # fmt: skip
    return json.loads(build_beacon(**(args | over)))


def test_the_beacon_has_exactly_the_contract_shape():
    b = _beacon()
    assert set(b) == {"inst", "ws", "project", "peer", "op", "info", "state"}
    assert b["peer"] == "agent:g1:s1" and b["op"] == "state"
    info = b["info"]
    assert info["peer"] == b["peer"] and info["kind"] == "agent" and info["name"] == "Claude"
    assert info["agent"] == {"kind": "mcp", "client": "Claude"}
    assert info["onBehalfOf"] == {"user": "u1", "member": "m1", "name": "Nora"}
    assert info["user"] == "u1" and info["image"] is None
    assert info["color"] == live.color_of("m1") and 0 <= info["color"] < live.PEER_COLORS
    assert b["state"] == {
        "activity": {
            "status": "working",
            "tool": "move_shots",
            "label": "Moviendo 3 planos",
            "targets": ["1.1", "1.2", "1.3"],
        }
    }


def test_a_beacon_caps_targets_and_without_a_member_colours_by_user():
    b = _beacon(targets=[str(i) for i in range(50)], member_id=None)
    assert len(b["state"]["activity"]["targets"]) == 20
    assert b["info"]["onBehalfOf"]["member"] is None
    assert b["info"]["color"] == live.color_of("u1")


async def test_the_publisher_notifies_on_the_presence_channel_and_never_raises(engines):
    heard: asyncio.Queue[str] = asyncio.Queue()
    conn = await asyncpg.connect(OWNER_URL.replace("+asyncpg", ""))
    await conn.add_listener(
        live.PRESENCE_CHANNEL, lambda _c, _p, _ch, payload: heard.put_nowait(payload)
    )
    engine = create_async_engine(OWNER_URL)
    try:
        raw = json.dumps(_beacon())
        assert await BeaconPublisher(engine).publish(raw) is True
        async with asyncio.timeout(3):
            assert json.loads(await heard.get())["peer"] == "agent:g1:s1"
        assert await BeaconPublisher(engine).publish("x" * 9000) is False  # too big for NOTIFY
        broken = create_async_engine("postgresql+asyncpg://nobody:x@127.0.0.1:1/none")
        assert await BeaconPublisher(broken).publish(raw) is False  # down: logged, not raised
        await broken.dispose()
    finally:
        await engine.dispose()
        await conn.close()


async def test_the_audit_keeps_its_actor_format_and_puts_the_agent_in_the_detail(engines, owner):
    owner_engine, _ = engines
    agent = AgentRef(kind="mcp", client="Claude", grant_id="g1", session="s1")
    async with AsyncSession(owner_engine) as s, s.begin():
        audit(s, replace(owner, via="mcp", agent=agent), "shots.moved", "p", n=3)
        audit(s, owner, "shots.moved", "p", n=1)
    async with AsyncSession(owner_engine) as s:
        rows = (await s.execute(select(AuditEntry).order_by(AuditEntry.at))).scalars().all()
    by_agent, by_person = (r for r in rows if r.action == "shots.moved")
    assert by_agent.actor == "mcp:u-owner"
    assert by_agent.detail["n"] == "3"
    assert by_agent.detail["agent"] == {"kind": "mcp", "client": "Claude", "peer": "agent:g1:s1"}
    assert by_person.actor == "web:u-owner" and "agent" not in by_person.detail


def test_a_client_session_header_cannot_make_the_peer_id_long():
    agent = AgentRef(kind="mcp", client="Claude", grant_id=str(uuid.uuid4()), session="s" * 500)
    assert len(agent.peer_id) <= MAX_AGENT_PEER_CHARS
    assert _beacon(agent=agent)["peer"] == agent.peer_id  # the event and the beacon say the same
