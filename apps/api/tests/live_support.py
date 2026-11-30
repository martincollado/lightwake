# SPDX-License-Identifier: AGPL-3.0-or-later
"""Sync helpers for the WebSocket suites.

Starlette's `TestClient` runs the app on its own event loop in a thread, and httpx's ASGI transport
cannot speak WebSocket, so these suites are plain `def` tests that drive HTTP and sockets through
ONE `TestClient`. A reader thread with a deadline stops a broken hub from hanging the run.
"""

import asyncio
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import UTC, datetime, timedelta
import json
import os
from pathlib import Path
import queue
import threading

from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine
from starlette.testclient import TestClient, WebSocketTestSession

from lightwake_domain.testing import (
    DB_DOWN,
    DB_HOST,
    db_unavailable,
    install_legacy_access,
    reset_schema,
)

ORIGIN = "http://localhost:4321"


@contextmanager
def running_client(
    owner_url: str, app_url: str, storage: Path, *, legacy_access: bool = True, **env: str
) -> Iterator[TestClient]:
    """`legacy_access` (default) makes every member see every project, for the suites that are not
    about access; the suites about it pass False and run under the real per-project rule."""
    try:
        asyncio.run(reset_schema(owner_url))
        if legacy_access:
            asyncio.run(install_legacy_access(owner_url))
    except DB_DOWN:
        db_unavailable(f"no PostgreSQL on {DB_HOST}")
    os.environ.update(
        DATABASE_URL=app_url,
        OWNER_DATABASE_URL=owner_url,
        DEV_AUTH_BYPASS="true",
        SECRETS_KEY="test-secrets-key",
        AI_NETWORK_ENABLED="false",
        STORAGE_LOCAL_PATH=str(storage),
        STORAGE_BACKEND="local",
        WEB_ORIGIN=ORIGIN,
        OWNER_EMAIL="",
        **env,
    )
    from lightwake_api import auth
    from lightwake_api.settings import get_settings

    get_settings.cache_clear()
    auth._cache.clear()
    from lightwake_api.main import app

    with TestClient(app) as client:
        yield client
    for key in env:
        os.environ.pop(key, None)
    get_settings.cache_clear()


async def _insert_member(owner_url: str, uid: str, email: str, token: str) -> None:
    engine = create_async_engine(owner_url)
    async with engine.begin() as conn:
        await conn.execute(
            text("""INSERT INTO "user"(id,name,email,"emailVerified") VALUES (:i,:n,:e,true)"""),
            {"i": uid, "n": uid, "e": email},
        )
        await conn.execute(
            text("""INSERT INTO session(id,"expiresAt",token,"userId") VALUES (:i,:x,:t,:u)"""),
            {"i": f"s-{uid}", "x": datetime.now(UTC) + timedelta(days=1), "t": token, "u": uid},
        )
    await engine.dispose()


def make_member(
    client: TestClient,
    owner_url: str,
    role: str,
    n: int = 1,
    *,
    project_id: str | None = None,
    project_role: str | None = None,
    team_id: str | None = None,
    join: bool = False,
) -> dict[str, str]:
    """A signed-in member with `role` (through an invitation, optionally landing on a project
    and/or a team); returns its auth headers. `join` makes the first request now, so the member
    exists (and can be found in `/v1/members`) before the test uses the headers."""
    uid, email, token = f"u-{role}-{n}", f"{role}{n}@example.org", f"tok-{role}-{n}"
    asyncio.run(_insert_member(owner_url, uid, email, token))
    body: dict[str, object] = {"email": email, "role": role}
    if project_id:
        body.update(project_id=project_id, project_role=project_role or "editor")
    if team_id:
        body["team_id"] = team_id
    inv = client.post("/v1/invitations", json=body).json()
    headers = {"Authorization": f"Bearer {token}", "X-Invitation": inv["token"]}
    if join:
        assert client.get("/v1/me", headers=headers).status_code == 200
    return headers


def member_id(client: TestClient, headers: dict[str, str]) -> str:
    """The `members.id` of a member that already joined (read as the workspace owner)."""
    email = client.get("/v1/me", headers=headers).json()["email"]
    return next(m["id"] for m in client.get("/v1/members").json() if m["email"] == email)


def closes_with(
    client: TestClient, ref: str, headers: dict[str, str] | None = None, origin: str | None = ORIGIN
) -> int:
    """The close code the server answers a connection with (the socket must be refused)."""
    from starlette.websockets import WebSocketDisconnect

    h = {"origin": origin, **(headers or {})} if origin else dict(headers or {})
    session_ctx = client.websocket_connect(f"/v1/projects/{ref}/live", headers=h)
    with session_ctx as session:
        try:
            session.receive_text()
        except WebSocketDisconnect as gone:
            return gone.code
    raise AssertionError("the socket was accepted")


class Socket:
    """A WebSocket with a deadline on every read."""

    def __init__(self, session: WebSocketTestSession) -> None:
        self.session = session
        self.inbox: queue.Queue[dict | Exception] = queue.Queue()
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self) -> None:
        while True:
            try:
                self.inbox.put(json.loads(self.session.receive_text()))
            except Exception as exc:  # the socket closed
                self.inbox.put(exc)
                return

    def get(self, timeout: float = 5.0) -> dict:
        item = self.inbox.get(timeout=timeout)
        if isinstance(item, Exception):
            raise item
        return item

    def until(self, kind: str, timeout: float = 5.0) -> dict:
        """The next message of `type == kind`, skipping any other."""
        while True:
            msg = self.get(timeout)
            if msg["type"] == kind:
                return msg

    def silent(self, wait: float = 0.4) -> bool:
        try:
            item = self.inbox.get(timeout=wait)
        except queue.Empty:
            return True
        self.inbox.put(item)
        return False

    def send(self, **message: object) -> None:
        self.session.send_text(json.dumps(message))


@contextmanager
def connect(
    client: TestClient, ref: str, headers: dict[str, str] | None = None
) -> Iterator[Socket]:
    merged = {"origin": ORIGIN, **(headers or {})}
    with client.websocket_connect(f"/v1/projects/{ref}/live", headers=merged) as session:
        yield Socket(session)
