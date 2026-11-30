# SPDX-License-Identifier: AGPL-3.0-or-later
"""The job behind the NDJSON stream: heartbeats, refusals before the first event, and a turn that
finishes and persists even when nobody reads it (the client left)."""

import asyncio
import json

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker

from lightwake_domain import exchange
from lightwake_domain.assistant import service
from lightwake_domain.assistant.model import ModelReply
from lightwake_domain.assistant.stream import Job, encode, wants_ndjson
from lightwake_domain.errors import ConflictError
from lightwake_domain.persistence.models import AssistantMessage, AssistantUsage


def test_encode_is_one_compact_line_and_escapes_line_separators():
    line = encode({"event": "text", "delta": "a b ñ"})
    assert line.endswith(b"\n") and line.count(b"\n") == 1
    assert json.loads(line)["delta"] == "a b ñ"
    assert b"\xe2\x80\xa8" not in line  # U+2028 stays escaped, so splitlines cannot cut it


@pytest.mark.parametrize(
    ("accept", "expected"),
    [
        ("application/x-ndjson", True),
        ("text/html, application/x-ndjson;q=0.9", True),
        ("application/json", False),
        ("*/*", False),
        (None, False),
    ],
)
def test_wants_ndjson_only_when_named(accept, expected):
    assert wants_ndjson(accept) is expected


async def test_heartbeat_when_nothing_is_said_for_the_interval():
    async def slow():
        yield {"event": "step", "id": "a", "text": "a"}
        await asyncio.sleep(0.35)
        yield {"event": "final", "message": {}}

    job = Job(slow, heartbeat_s=0.1).start()
    await job.wait_started()
    kinds = [e["event"] async for e in job.events()]
    assert kinds[0] == "step" and kinds[-1] == "final"
    assert kinds.count("heartbeat") >= 2


async def test_no_heartbeats_when_not_asked_and_default_interval_is_ten_seconds():
    from lightwake_domain.assistant import stream

    assert stream.HEARTBEAT_S == 10.0

    async def quick():
        yield {"event": "final", "message": {}}

    job = Job(quick, heartbeat_s=0.01).start()
    assert [e["event"] async for e in job.events(heartbeats=False)] == ["final"]


async def test_a_refusal_before_the_first_event_reaches_the_waiter():
    async def refuse():
        raise ConflictError("no")
        yield  # pragma: no cover

    job = Job(refuse).start()
    with pytest.raises(ConflictError):
        await job.wait_started()


async def test_a_crash_after_the_first_event_becomes_an_error_event():
    async def crash():
        yield {"event": "step", "id": "a", "text": "a"}
        raise RuntimeError("secret detail")

    job = Job(crash).start()
    await job.wait_started()
    events = [e async for e in job.events(heartbeats=False)]
    assert events[-1]["event"] == "error" and "secret" not in str(events)


@pytest.fixture
def factory(engines):
    return async_sessionmaker(engines[1], expire_on_commit=False)


class Slow:
    name = "slow"

    async def reply(self, request):
        await asyncio.sleep(0.2)
        return ModelReply(text="Hecho. Gracias.", model="m")


async def test_a_turn_finishes_and_persists_when_the_client_never_reads(
    scope, factory, owner, example_v0
):
    async with scope(owner) as s:
        slug = (await exchange.import_v0(s, owner, example_v0)).slug

    async def make(session, actor):
        return Slow()

    def produce():
        return service.send_message(
            factory,
            owner,
            slug,
            "director",
            "hola",
            runtime=service.Runtime(network_enabled=True),
            model_for=make,
        )

    job = Job(produce, heartbeat_s=0.05).start()
    await job.wait_started()
    # the client leaves here: nothing ever drains the queue
    await job.wait_done()
    async with scope(owner) as s:
        rows = (
            (await s.execute(select(AssistantMessage).order_by(AssistantMessage.created_at)))
            .scalars()
            .all()
        )
        assert [(m.role, m.status) for m in rows] == [("user", "ok"), ("assistant", "ok")]
        assert rows[1].content == "Hecho. Gracias."
        assert (await s.execute(select(AssistantUsage.messages))).scalar_one() == 1
