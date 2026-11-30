# SPDX-License-Identifier: AGPL-3.0-or-later
"""Heartbeat and dead-socket sweep of the live socket, with the timers shrunk to milliseconds."""

import queue
import time

import pytest
from starlette.websockets import WebSocketDisconnect

from lightwake_domain.testing import database_urls

from .live_support import connect, running_client

OWNER, APP = database_urls("api", "live")


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    with running_client(
        OWNER,
        APP,
        tmp_path_factory.mktemp("storage"),
        LIVE_HEARTBEAT_S="0.1",
        LIVE_IDLE_TIMEOUT_S="0.5",
    ) as c:
        yield c


def _project(client, title: str) -> str:
    return client.post("/v1/projects", json={"title": title}).json()["slug"]


def test_the_server_pings_and_a_pong_keeps_the_socket_alive(client):
    slug = _project(client, "Latido")
    with connect(client, slug) as ws:
        hello = ws.until("hello")
        assert hello["heartbeat_s"] == 0.1
        # the server clock, so a client can ask «what changed since» without trusting its own
        assert abs(hello["t"] - time.time() * 1000) < 5000
        started = time.monotonic()
        pings = 0
        while time.monotonic() - started < 1.5:  # three times the idle timeout
            if ws.until("ping", timeout=2)["type"] == "ping":
                pings += 1
                ws.send(type="pong")
        assert pings >= 5
        ws.send(type="ping")
        assert ws.until("pong")["type"] == "pong"


def test_a_silent_socket_is_closed_as_dead(client):
    slug = _project(client, "Muerto")
    with connect(client, slug) as ws:
        ws.until("hello")
        with pytest.raises(WebSocketDisconnect) as gone:
            deadline = time.monotonic() + 3
            while time.monotonic() < deadline:  # never answers a ping
                try:
                    ws.get(timeout=0.5)
                except queue.Empty:
                    continue
            pytest.fail("the dead socket was never closed")
    assert gone.value.code == 1013  # try again: the client reconnects and refetches
