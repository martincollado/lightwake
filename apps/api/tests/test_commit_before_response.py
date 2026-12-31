# SPDX-License-Identifier: AGPL-3.0-or-later
"""A 2xx means the write is stored: the transaction commits before the response starts.

`httpx.ASGITransport` returns once the whole app call is over, so it can't see the order. These tests
drive the ASGI app by hand and look at the database at the moment the response starts."""

import json

import pytest
from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

from lightwake_api.capture_auth import CaptureDb, MobileDb
from lightwake_api.deps import Db, LenientDb
from lightwake_api.space_key_auth import KeyDb
from lightwake_domain.testing import database_urls

OWNER, _APP = database_urls("api")


async def _post(app, path: str, body: dict, on_start) -> int:
    """POST over raw ASGI; `on_start` runs when the response starts, before the client gets it."""
    raw = json.dumps(body).encode()
    status = 0
    sent = False

    async def receive() -> dict:
        nonlocal sent
        if sent:
            return {"type": "http.disconnect"}
        sent = True
        return {"type": "http.request", "body": raw, "more_body": False}

    async def send(message: dict) -> None:
        nonlocal status
        if message["type"] == "http.response.start":
            status = message["status"]
            await on_start(status)

    scope = {
        "type": "http",
        "asgi": {"version": "3.0"},
        "http_version": "1.1",
        "method": "POST",
        "scheme": "http",
        "path": path,
        "raw_path": path.encode(),
        "root_path": "",
        "query_string": b"",
        "headers": [
            (b"host", b"test"),
            (b"content-type", b"application/json"),
            (b"content-length", str(len(raw)).encode()),
        ],
        "client": ("127.0.0.1", 1),
        "server": ("test", 80),
    }
    await app(scope, receive, send)
    return status


async def _stored(slug: str) -> int:
    engine = create_async_engine(OWNER)
    try:
        async with engine.connect() as conn:
            return await conn.scalar(
                text("SELECT count(*) FROM projects WHERE slug = :s"), {"s": slug}
            )
    finally:
        await engine.dispose()


async def test_the_write_is_stored_when_the_response_starts(client):
    from lightwake_api.main import app

    seen: list[int] = []

    async def on_start(_status: int) -> None:
        seen.append(await _stored("commit-order"))

    body = {"title": "Commit order"}
    assert await _post(app, "/v1/projects", body, on_start) in (200, 201)
    assert seen == [1]


async def test_a_failed_commit_is_not_reported_as_saved(client):
    from lightwake_api.main import app

    class CommitFailedError(Exception):
        pass

    started: list[int] = []

    async def on_start(status: int) -> None:
        started.append(status)

    def fail(_session) -> None:
        raise CommitFailedError

    session_class = AsyncSession.sync_session_class
    event.listen(session_class, "before_commit", fail)
    try:
        await _post(app, "/v1/projects", {"title": "Commit fails"}, on_start)
    except CommitFailedError:
        pass  # Starlette answers 500 and raises it again for the server's log
    finally:
        event.remove(session_class, "before_commit", fail)
    assert started == [500]
    assert await _stored("commit-fails") == 0


@pytest.mark.parametrize("alias", [Db, LenientDb, CaptureDb, MobileDb, KeyDb])
async def test_every_session_dependency_ends_before_the_response(alias):
    assert alias.__metadata__[0].scope == "function"
