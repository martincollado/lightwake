# SPDX-License-Identifier: AGPL-3.0-or-later
"""Live events (ADR-038 §3): a service write notifies at COMMIT, once, and never on rollback.

A real LISTEN connection reads `lightwake_live`. Silence cannot be awaited, so after a rollback a
marker is committed and must be the first thing heard.
"""

import asyncio
from collections.abc import AsyncIterator
import json
import uuid

import asyncpg
import pytest

from lightwake_domain import live
from lightwake_domain.auth import Actor
from lightwake_domain.canvas_layout import LayoutMode
from lightwake_domain.enums import NodeKind
from lightwake_domain.schemas import (
    DocumentIn,
    EdgeIn,
    LocationIn,
    MarkerIn,
    NodeIn,
    PartIn,
    PermitIn,
    PersonIn,
    ProjectIn,
    ProjectPatch,
    RealityIn,
    ShotIn,
    VoiceBlockIn,
)
from lightwake_domain.services import canvas, snapshots
from lightwake_domain.services import projects as svc
from lightwake_domain.testing import database_urls

OWNER_URL, _ = database_urls("shared_domain")


class Heard:
    def __init__(self) -> None:
        self.queue: asyncio.Queue[dict] = asyncio.Queue()

    async def next(self) -> dict:
        async with asyncio.timeout(3):
            return await self.queue.get()

    def drain(self) -> list[dict]:
        out = []
        while not self.queue.empty():
            out.append(self.queue.get_nowait())
        return out


@pytest.fixture
async def heard(engines) -> AsyncIterator[Heard]:
    conn = await asyncpg.connect(OWNER_URL.replace("+asyncpg", ""))
    box = Heard()
    await conn.add_listener(
        live.CHANNEL, lambda _c, _pid, _ch, payload: box.queue.put_nowait(json.loads(payload))
    )
    yield box
    await conn.close()


async def _settle() -> None:
    await asyncio.sleep(0.15)  # NOTIFY is delivered by the server after COMMIT returns


async def _project(scope, owner: Actor) -> str:
    async with scope(owner) as s:
        p = await svc.create_project(s, owner, ProjectIn(title="En vivo"))
        slug = p.slug
    await _settle()
    return slug


async def test_a_write_emits_exactly_one_event_after_commit(scope, owner, heard):
    slug = await _project(scope, owner)
    await _settle()
    heard.drain()
    async with scope(owner) as s:
        await svc.upsert_shots(s, owner, slug, [ShotIn(code="1.1", what="Uno")])
        await _settle()
        assert heard.drain() == []  # nothing leaves before the commit
    event = await heard.next()
    await _settle()
    assert heard.drain() == []  # exactly one
    assert event["kind"] == live.SHOTS
    assert event["ws"] == str(owner.workspace_id)
    assert event["by"] == "u-owner"
    assert event["via"] == "web"
    assert len(event["ids"]) == 1
    assert event["v"] == 1
    uuid.UUID(event["id"])
    uuid.UUID(event["project"])


async def test_nothing_is_emitted_on_rollback(scope, owner, heard):
    slug = await _project(scope, owner)
    await _settle()
    heard.drain()
    with pytest.raises(RuntimeError):
        async with scope(owner) as s:
            await svc.upsert_shots(s, owner, slug, [ShotIn(code="1.1", what="Uno")])
            raise RuntimeError("the unit of work fails")
    async with scope(owner) as s:
        await live.emit(s, None, "marker", None, owner)
    first = await heard.next()
    assert first["kind"] == "marker"  # the rolled-back write never came before it
    assert heard.drain() == []


async def test_event_ids_are_unique_and_ordered(scope, owner, heard):
    slug = await _project(scope, owner)
    await _settle()
    heard.drain()
    for n in range(3):
        async with scope(owner) as s:
            await svc.upsert_parts(s, owner, slug, [PartIn(order=n + 1, name=f"P{n}")])
    events = [await heard.next() for _ in range(3)]
    ids = [e["id"] for e in events]
    assert len(set(ids)) == 3
    assert ids == sorted(ids)  # uuid7 is time-ordered


async def test_a_big_batch_sends_no_ids_and_stays_under_the_notify_limit(scope, owner, heard):
    slug = await _project(scope, owner)
    await _settle()
    heard.drain()
    items = [ShotIn(code=f"1.{n}", what="x") for n in range(1, 121)]
    async with scope(owner) as s:
        await svc.upsert_shots(s, owner, slug, items)
    event = await heard.next()
    assert event["kind"] == live.SHOTS
    assert event["ids"] is None  # past MAX_IDS: "ask again for the kind"


def test_payload_is_capped_even_with_huge_ids(owner):
    big = ["x" * 400 for _ in range(live.MAX_IDS)]
    raw = live.build_payload(uuid.uuid4(), live.SHOTS, big, owner)
    assert len(raw.encode()) < 8000
    assert json.loads(raw)["ids"] is None


async def test_every_write_service_family_emits_its_kind(scope, owner, heard):
    slug = await _project(scope, owner)
    async with scope(owner) as s:
        await svc.upsert_parts(s, owner, slug, [PartIn(order=1, name="P")])
        await svc.upsert_shots(s, owner, slug, [ShotIn(code="1.1", what="Uno")])
        await svc.upsert_shots(s, owner, slug, [ShotIn(code="1.2", what="Dos")])
    await _settle()
    heard.drain()

    async def kinds(call) -> set[str]:
        async with scope(owner) as s:
            await call(s)
        await _settle()
        return {e["kind"] for e in heard.drain()}

    assert live.PROJECT in await kinds(
        lambda s: svc.update_project(s, owner, slug, ProjectPatch(title="Nuevo"))
    )
    assert live.PARTS in await kinds(
        lambda s: svc.upsert_parts(s, owner, slug, [PartIn(order=2, name="Q")])
    )
    assert live.SHOTS in await kinds(
        lambda s: svc.set_reality(s, owner, slug, "1.1", RealityIn(status="safe"))
    )
    assert live.SHOTS in await kinds(lambda s: svc.move_shots(s, owner, slug, ["1.2", "1.1"]))
    assert live.LOCATIONS in await kinds(
        lambda s: svc.upsert_locations(s, owner, slug, [LocationIn(name="Faro")])
    )
    assert live.PERMITS in await kinds(
        lambda s: svc.upsert_permits(s, owner, slug, [PermitIn(entity="Ayuntamiento")])
    )
    assert live.PEOPLE in await kinds(
        lambda s: svc.upsert_people(s, owner, slug, [PersonIn(name="Ana", project_level=True)])
    )
    assert live.DOCUMENTS in await kinds(
        lambda s: svc.upsert_documents(
            s, owner, slug, [DocumentIn(kind="note", title="T", body_md="b")]
        )
    )
    assert live.VOICE in await kinds(
        lambda s: svc.upsert_voice_blocks(s, owner, slug, [VoiceBlockIn(code="V1", text="Hola")])
    )
    assert live.MIX in await kinds(
        lambda s: svc.upsert_markers(s, owner, slug, [MarkerIn(time_s=1, name="m")])
    )
    assert live.SNAPSHOTS in await kinds(lambda s: snapshots.take(s, owner, slug, "manual"))


async def test_canvas_writes_emit_canvas_events(scope, owner, heard):
    slug = await _project(scope, owner)
    async with scope(owner) as s:
        await svc.upsert_shots(s, owner, slug, [ShotIn(code="1.1", what="Uno")])
        nodes = await canvas.place_nodes(
            s,
            owner,
            slug,
            [
                NodeIn(kind=NodeKind.NOTE, x=0, y=0, content={"text": "a"}),
                NodeIn(kind=NodeKind.NOTE, x=400, y=0, content={"text": "b"}),
            ],
        )
        ids = [n.id for n in nodes]
    await _settle()  # the setup's own events land first, so they never leak into the asserts
    heard.drain()

    async def kinds(call) -> list[dict]:
        async with scope(owner) as s:
            await call(s)
        await _settle()
        return heard.drain()

    placed = await kinds(
        lambda s: canvas.place_nodes(
            s, owner, slug, [NodeIn(kind=NodeKind.NOTE, x=900, y=0, content={"text": "c"})]
        )
    )
    assert [e["kind"] for e in placed] == [live.CANVAS]
    moved = await kinds(lambda s: canvas.move_nodes(s, owner, [(ids[0], 5, 6), (ids[1], 7, 8)]))
    assert [e["kind"] for e in moved] == [live.CANVAS]  # one event for two nodes
    assert sorted(moved[0]["ids"]) == sorted(str(i) for i in ids)
    edged = await kinds(
        lambda s: canvas.add_edges(s, owner, slug, [EdgeIn(source=ids[0], target=ids[1])])
    )
    assert [e["kind"] for e in edged] == [live.CANVAS]
    laid = await kinds(lambda s: canvas.layout_canvas(s, owner, slug, LayoutMode.PARTS))
    assert live.CANVAS in {e["kind"] for e in laid}
    gone = await kinds(lambda s: canvas.remove_node(s, owner, ids[0]))
    assert [e["kind"] for e in gone] == [live.CANVAS]


async def test_access_revoked_is_an_event_of_the_same_channel(scope, owner, heard):
    member = uuid.uuid4()
    async with scope(owner) as s:
        await live.emit_access_revoked(s, owner, member)
    event = await heard.next()
    assert event["kind"] == live.ACCESS_REVOKED
    assert event["ids"] == [str(member)]
    assert event["project"] is None


async def test_an_agent_event_names_the_agent_and_a_person_event_does_not(scope, owner, heard):
    from dataclasses import replace

    from lightwake_domain.auth import AgentRef

    slug = await _project(scope, owner)
    await _settle()
    heard.drain()
    agent = AgentRef(kind="mcp", client="Claude", grant_id="g-1", session="s-9")
    async with scope(replace(owner, via="mcp", agent=agent)) as s:
        await svc.upsert_shots(s, owner, slug, [ShotIn(code="1.1", what="Uno")])
        await live.emit(s, None, live.PROJECT, None, replace(owner, via="mcp", agent=agent))
    by_agent = [await heard.next(), await heard.next()]
    assert {e["agent"]["peer"] for e in by_agent if "agent" in e} == {"agent:g-1:s-9"}
    explicit = next(e for e in by_agent if e["kind"] == live.PROJECT)
    assert explicit["agent"] == {"peer": "agent:g-1:s-9", "name": "Claude"}
    assert explicit["via"] == "mcp"
    async with scope(owner) as s:
        await svc.upsert_shots(s, owner, slug, [ShotIn(code="1.2", what="Dos")])
    assert "agent" not in await heard.next()
