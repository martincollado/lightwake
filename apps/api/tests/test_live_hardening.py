# SPDX-License-Identifier: AGPL-3.0-or-later
"""Hardening of the live socket: session liveness, per-person cap and inbound message rate."""

import asyncio
from contextlib import ExitStack
from datetime import UTC, datetime, timedelta
import itertools

import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from starlette.websockets import WebSocketDisconnect

from lightwake_domain.testing import database_urls

from .live_support import ORIGIN, Socket, closes_with, connect, make_member, running_client

OWNER, APP = database_urls("api", "live")
_n = itertools.count(100)
CAP = 3


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    with running_client(
        OWNER,
        APP,
        tmp_path_factory.mktemp("storage"),
        LIVE_SESSION_RECHECK_S="0.3",
        LIVE_MAX_SOCKETS_PER_USER=str(CAP),
        LIVE_MAX_MESSAGES_PER_S="5",
        LIVE_MESSAGE_BURST="10",
    ) as c:
        yield c


def _slug(client) -> str:
    return client.post("/v1/projects", json={"title": "Hardening"}).json()["slug"]


async def _sql(query: str, **params) -> None:
    engine = create_async_engine(OWNER)
    async with engine.begin() as conn:
        await conn.execute(text(query), params)
    await engine.dispose()


def _member(client) -> tuple[dict[str, str], str]:
    headers = make_member(client, OWNER, "editor", next(_n), join=True)
    return headers, headers["Authorization"].removeprefix("Bearer ")


def _gone_within(ws: Socket, timeout: float = 5.0) -> int:
    with pytest.raises(WebSocketDisconnect) as gone:
        ws.until("never", timeout=timeout)
    return gone.value.code


def test_a_signed_out_session_is_closed_4401_within_one_recheck(client):
    slug = _slug(client)
    headers, token = _member(client)
    with connect(client, slug, headers) as ws:
        ws.until("hello")
        asyncio.run(_sql("DELETE FROM session WHERE token = :t", t=token))
        assert _gone_within(ws) == 4401
    assert closes_with(client, slug, headers) == 4401


def test_an_expired_session_is_closed_4401(client):
    slug = _slug(client)
    headers, token = _member(client)
    with connect(client, slug, headers) as ws:
        ws.until("hello")
        past = datetime.now(UTC) - timedelta(minutes=1)
        asyncio.run(_sql('UPDATE session SET "expiresAt" = :x WHERE token = :t', x=past, t=token))
        assert _gone_within(ws) == 4401


def test_a_valid_session_stays_connected_across_rechecks(client):
    slug = _slug(client)
    headers, _ = _member(client)
    with connect(client, slug, headers) as ws:
        ws.until("hello")
        ws.silent(1.0)  # several 0.3 s rechecks pass
        ws.send(type="ping")
        assert ws.until("pong")["type"] == "pong"


def test_revoking_one_session_leaves_another_persons_socket_open(client):
    slug = _slug(client)
    gone_headers, gone_token = _member(client)
    kept_headers, _ = _member(client)
    with connect(client, slug, gone_headers) as gone, connect(client, slug, kept_headers) as kept:
        gone.until("hello")
        kept.until("hello")
        asyncio.run(_sql("DELETE FROM session WHERE token = :t", t=gone_token))
        assert _gone_within(gone) == 4401
        kept.send(type="ping")
        assert kept.until("pong")["type"] == "pong"


def test_the_next_socket_over_the_per_person_cap_is_refused_4429(client):
    slug = _slug(client)
    headers, _ = _member(client)
    with ExitStack() as stack:
        sockets = [stack.enter_context(connect(client, slug, headers)) for _ in range(CAP)]
        for ws in sockets:
            ws.until("hello")
        assert closes_with(client, slug, headers) == 4429
        # someone else is not affected by this person's cap
        other, _ = _member(client)
        with connect(client, slug, other) as ws:
            ws.until("hello")
    # every socket closed: the person can connect again
    with connect(client, slug, headers) as ws:
        ws.until("hello")


def test_a_peer_flooding_messages_is_closed_1008(client):
    slug = _slug(client)
    headers, _ = _member(client)
    with client.websocket_connect(
        f"/v1/projects/{slug}/live", headers={"origin": ORIGIN, **headers}
    ) as session:
        ws = Socket(session)
        ws.until("hello")
        with pytest.raises(WebSocketDisconnect) as gone:
            for _ in range(200):
                ws.send(type="ping")
            ws.until("never", timeout=5)
    assert gone.value.code == 1008


def test_a_normal_client_is_not_rate_limited(client):
    slug = _slug(client)
    headers, _ = _member(client)
    with connect(client, slug, headers) as ws:
        ws.until("hello")
        for _ in range(8):  # under the burst
            ws.send(type="ping")
        for _ in range(8):
            assert ws.until("pong")["type"] == "pong"
