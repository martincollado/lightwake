# SPDX-License-Identifier: AGPL-3.0-or-later
"""The live socket (ADR-038 §3): handshake, authorisation, events, presence, revocation."""

import asyncio
import json
import uuid

import asyncpg
import pytest
from starlette.websockets import WebSocketDisconnect

from lightwake_domain import live
from lightwake_domain.testing import database_urls

from .live_support import ORIGIN, Socket, connect, make_member, running_client

OWNER, APP = database_urls("api", "live")


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    with running_client(OWNER, APP, tmp_path_factory.mktemp("storage")) as c:
        yield c


def _project(client, title: str) -> dict:
    created = client.post("/v1/projects", json={"title": title}).json()
    return created


def _put_shot(client, slug: str, what: str = "x") -> None:
    assert client.put(f"/v1/projects/{slug}/shots", json=[{"code": "1.1", "what": what}]).is_success


def _closes_with(client, ref: str, headers=None, origin=ORIGIN) -> int:
    """The close code the server answers a connection with."""
    h = {"origin": origin, **(headers or {})} if origin else dict(headers or {})
    with (
        client.websocket_connect(f"/v1/projects/{ref}/live", headers=h) as session,
        pytest.raises(WebSocketDisconnect) as gone,
    ):
        session.receive_text()
    return gone.value.code


def test_a_member_joins_and_hears_hello(client):
    project = _project(client, "Hola")
    with connect(client, project["slug"]) as ws:
        hello = ws.get()
    assert hello["type"] == "hello"
    assert hello["you"]["name"] == "Dev"
    assert hello["you"]["color"] in range(8)
    assert hello["peers"] == []
    assert hello["heartbeat_s"] == 25.0


def test_not_signed_in_is_closed_4401(client):
    project = _project(client, "Auth")
    assert _closes_with(client, project["slug"], {"authorization": "Bearer nope"}) == 4401


def test_a_runner_token_cannot_open_a_socket(client):
    project = _project(client, "Runner")
    assert (
        _closes_with(client, project["slug"], {"authorization": "Bearer rdj_abcd_whatever"}) == 4403
    )


def test_a_foreign_origin_is_refused_at_the_handshake(client):
    project = _project(client, "Origin")
    with (
        pytest.raises(WebSocketDisconnect),
        client.websocket_connect(
            f"/v1/projects/{project['slug']}/live", headers={"origin": "https://evil.example"}
        ),
    ):
        pass


def test_a_missing_project_is_4404(client):
    assert _closes_with(client, "no-such-project") == 4404


def test_a_client_role_cannot_see_the_project_4403(client):
    project = _project(client, "Roles")
    headers = make_member(client, OWNER, "client")
    assert _closes_with(client, project["slug"], headers) == 4403


def test_a_suspended_workspace_closes_the_handshake_4403_not_an_error(client):
    """ADR-054: `actor_for` raises a domain error for a suspension, not an HTTPException."""
    from sqlalchemy.ext.asyncio import AsyncSession, create_async_engine

    from lightwake_api.auth import drop_cached_actors
    from lightwake_domain.services import suspension

    project = _project(client, "Suspended")
    headers = make_member(client, OWNER, "editor", n=9, join=True)
    workspace = uuid.UUID(client.get("/v1/me", headers=headers).json()["workspace"]["id"])

    async def flip(on: bool) -> None:
        engine = create_async_engine(OWNER)
        try:
            async with AsyncSession(engine) as s, s.begin():
                run = suspension.suspend_workspace if on else suspension.reactivate_workspace
                await run(s, workspace, reason="test", operator="operator:ops@example.org")
        finally:
            await engine.dispose()

    asyncio.run(flip(True))
    drop_cached_actors()
    try:
        assert _closes_with(client, project["slug"], headers) == 4403
    finally:
        asyncio.run(flip(False))
        drop_cached_actors()


def test_events_reach_the_room_with_kind_and_ids_only(client):
    project = _project(client, "Eventos")
    with connect(client, project["slug"]) as ws:
        ws.until("hello")
        _put_shot(client, project["slug"])
        event = ws.until("event")
    assert event["kind"] == live.SHOTS
    assert event["by"] == "dev-user"
    assert event["via"] == "web"
    assert set(event) == {"type", "id", "kind", "ids", "by", "via"}  # no workspace, no project


def test_events_of_another_project_are_never_delivered(client):
    mine, other = _project(client, "Mia"), _project(client, "Otra")
    with connect(client, mine["slug"]) as ws:
        ws.until("hello")
        _put_shot(client, other["slug"], "de la otra")  # committed first...
        client.patch(f"/v1/projects/{mine['slug']}", json={"subtitle": "marca"})  # ...then mine
        event = ws.until("event")
    # the first event heard is MINE (the project update), never the other project's shots
    assert event["kind"] == live.PROJECT


def test_presence_is_broadcast_to_the_others_and_never_echoed(client):
    project = _project(client, "Presencia")
    with connect(client, project["slug"]) as a, connect(client, project["slug"]) as b:
        a_you = a.until("hello")["you"]
        b_hello = b.until("hello")
        assert [p["peer"] for p in b_hello["peers"]] == [a_you["peer"]]
        assert a.until("joined")["peer"]["peer"] == b_hello["you"]["peer"]
        b.send(
            type="presence",
            cursor={"x": 10, "y": 20},
            selection=["n1", "n2"],
            viewport={"x": 1, "y": 2, "zoom": 0.5},
            editing={"kind": "shot", "id": "1.1"},
            forged="ignored",
        )
        msg = a.until("presence")
        assert msg["peer"] == b_hello["you"]["peer"]
        assert msg["state"] == {
            "cursor": {"x": 10.0, "y": 20.0},
            "selection": ["n1", "n2"],
            "viewport": {"x": 1.0, "y": 2.0, "zoom": 0.5},
            "editing": {"kind": "shot", "id": "1.1"},
        }
        assert b.silent()  # the sender never gets its own frames back
    # leaving is announced
    with connect(client, project["slug"]) as c:
        assert c.until("hello")["peers"] == []


def test_leaving_is_announced(client):
    project = _project(client, "Salida")
    with connect(client, project["slug"]) as a:
        a.until("hello")
        with connect(client, project["slug"]) as b:
            you = b.until("hello")["you"]
            assert a.until("joined")["peer"]["peer"] == you["peer"]
        assert a.until("left")["peer"] == you["peer"]


def test_presence_is_throttled_and_the_last_state_wins(client):
    project = _project(client, "Throttle")
    with connect(client, project["slug"]) as a, connect(client, project["slug"]) as b:
        a.until("hello")
        b.until("hello")
        for n in range(40):
            b.send(type="presence", cursor={"x": n, "y": n})
        last = None
        while True:
            try:
                msg = a.get(timeout=1.0)
            except Exception:
                break
            if msg["type"] == "presence":
                last = msg
    assert last is not None
    assert last["state"]["cursor"] == {"x": 39.0, "y": 39.0}  # the trailing frame is never lost


def test_a_message_over_the_limit_closes_the_socket(client):
    project = _project(client, "Grande")
    with client.websocket_connect(
        f"/v1/projects/{project['slug']}/live", headers={"origin": ORIGIN}
    ) as session:
        session.receive_text()
        session.send_text(json.dumps({"type": "presence", "pad": "x" * 20000}))
        with pytest.raises(WebSocketDisconnect) as gone:
            session.receive_text()
    assert gone.value.code == 1009


def test_revoking_a_member_closes_their_sockets(client):
    project = _project(client, "Revocar")
    headers = make_member(client, OWNER, "editor")
    with client.websocket_connect(
        f"/v1/projects/{project['slug']}/live", headers={"origin": ORIGIN, **headers}
    ) as session:
        you = json.loads(session.receive_text())["you"]
        hub = client.app.state.hub
        dropped = client.portal.call(hub.revoke, you["member"], uuid.UUID(project["id"]))
        assert dropped == 1
        with pytest.raises(WebSocketDisconnect) as gone:
            session.receive_text()
    assert gone.value.code == 4000  # reconnect; get_project decides again


def test_revocation_travels_through_notify_to_every_process(client):
    project = _project(client, "Revocar2")
    headers = make_member(client, OWNER, "editor", n=2)
    with client.websocket_connect(
        f"/v1/projects/{project['slug']}/live", headers={"origin": ORIGIN, **headers}
    ) as session:
        you = json.loads(session.receive_text())["you"]
        payload = json.dumps(
            {
                "v": 1,
                "id": str(uuid.uuid7()),
                "ws": client.get("/v1/me").json()["workspace"]["id"],
                "project": None,
                "kind": live.ACCESS_REVOKED,
                "ids": [you["member"]],
                "by": "x",
                "via": "web",
            }
        )

        async def notify() -> None:
            conn = await asyncpg.connect(OWNER.replace("+asyncpg", ""))
            await conn.execute("SELECT pg_notify($1, $2)", live.CHANNEL, payload)
            await conn.close()

        asyncio.run(notify())
        with pytest.raises(WebSocketDisconnect) as gone:
            session.receive_text()
    assert gone.value.code == 4000  # reconnect; get_project decides again


def test_a_socket_in_a_room_hears_nothing_after_it_left(client):
    project = _project(client, "Cerrada")
    with connect(client, project["slug"]) as ws:
        ws.until("hello")
    hub = client.app.state.hub
    assert client.portal.call(lambda: dict(hub.rooms)) == {}


def test_socket_type_is_exported():
    assert Socket
