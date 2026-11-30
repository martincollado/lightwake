# SPDX-License-Identifier: AGPL-3.0-or-later
"""The live socket and the `/events` stream under the REAL per-project access rule (ADR-038 §1, §3).

The other live suites run with the legacy-access trigger (every member sees every project) because
they are not about access. This one never installs it: who may join a project socket is whatever
`get_project` says, and losing access closes the connection through the real routes
(`DELETE /v1/projects/{ref}/members/{entry}`, `DELETE /v1/teams/{id}/members/{member}`,
`DELETE /v1/members/{id}`), the real `access_changed` NOTIFY and the real hub.

Database `lightwake_test_api_live_access` (or the TEST_* env vars).
"""

import itertools
import json
import threading
import time

import pytest
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from lightwake_domain.testing import database_urls

from .live_support import (
    ORIGIN,
    Socket,
    closes_with,
    connect,
    make_member,
    member_id,
    running_client,
)

OWNER, APP = database_urls("api", "live_access")
_n = itertools.count(1)


@pytest.fixture(scope="module")
def client(tmp_path_factory):
    with running_client(OWNER, APP, tmp_path_factory.mktemp("storage"), legacy_access=False) as c:
        yield c


def _project(client: TestClient, title: str) -> dict:
    created = client.post("/v1/projects", json={"title": title})
    assert created.status_code == 201, created.text
    return created.json()


def _hello(client: TestClient, ref: str, headers: dict[str, str] | None = None) -> dict:
    with connect(client, ref, headers) as ws:
        return ws.get()


# ── Joining ──────────────────────────────────────────────────────────────────


def test_a_workspace_member_who_is_not_on_the_project_gets_4404(client):
    project = _project(client, "Hidden from editors")
    headers = make_member(client, OWNER, "editor", next(_n), join=True)
    assert closes_with(client, project["slug"], headers) == 4404
    assert closes_with(client, project["id"], headers) == 4404  # by id too
    # being a member of ANOTHER project changes nothing about this one
    other = _project(client, "Theirs")
    mine = make_member(
        client, OWNER, "editor", next(_n), project_id=other["id"], project_role="editor", join=True
    )
    assert _hello(client, other["slug"], mine)["type"] == "hello"
    assert closes_with(client, project["slug"], mine) == 4404


def test_a_project_member_joins(client):
    project = _project(client, "Shared with an editor")
    headers = make_member(
        client, OWNER, "editor", next(_n), project_id=project["id"], project_role="editor"
    )
    hello = _hello(client, project["slug"], headers)  # the first request also accepts the invite
    assert hello["type"] == "hello"
    viewer = make_member(
        client, OWNER, "viewer", next(_n), project_id=project["id"], project_role="viewer"
    )
    assert _hello(client, project["slug"], viewer)["type"] == "hello"  # reading is enough


def test_a_member_through_a_team_joins(client):
    project = _project(client, "Shared with a team")
    headers = make_member(client, OWNER, "editor", next(_n), join=True)
    team = client.post("/v1/teams", json={"name": f"Crew {next(_n)}"}).json()
    assert closes_with(client, project["slug"], headers) == 4404
    mid = member_id(client, headers)
    assert client.put(f"/v1/teams/{team['id']}/members/{mid}").is_success
    assert closes_with(client, project["slug"], headers) == 4404  # the team is not on the project
    assert client.post(
        f"/v1/projects/{project['slug']}/members", json={"role": "editor", "team_id": team["id"]}
    ).is_success
    assert _hello(client, project["slug"], headers)["type"] == "hello"


def test_a_project_client_role_is_refused_with_4403(client):
    """`client` on a project is "associated as a client": it exists for client links and has no
    in-app access (below viewer). The member knows the project exists, so 403 and not 404."""
    project = _project(client, "Client role")
    headers = make_member(
        client,
        OWNER,
        "editor",
        next(_n),
        project_id=project["id"],
        project_role="client",
        join=True,
    )
    assert closes_with(client, project["slug"], headers) == 4403
    # the same person is a plain 403 on the REST routes of the project
    assert client.get(f"/v1/projects/{project['slug']}", headers=headers).status_code == 403
    # a workspace `client` member who is an EDITOR of the project is capped to client as well
    capped = make_member(
        client,
        OWNER,
        "client",
        next(_n),
        project_id=project["id"],
        project_role="editor",
        join=True,
    )
    assert closes_with(client, project["slug"], capped) == 4403


def test_the_workspace_owner_joins_any_project(client):
    owned = _project(client, "Owner made it")
    # made by an editor, who is its only member: the owner is on no row of it
    editor = make_member(client, OWNER, "editor", next(_n), join=True)
    made = client.post("/v1/projects", json={"title": "Editor made it"}, headers=editor).json()
    assert _hello(client, made["slug"], editor)["type"] == "hello"  # the creator is its editor
    assert _hello(client, made["slug"])["type"] == "hello"  # the dev owner, no project row
    assert _hello(client, owned["slug"])["type"] == "hello"
    assert _hello(client, made["id"])["type"] == "hello"


# ── Losing access closes the socket, and the reconnect is refused ───────────


def _world(client: TestClient, via: str) -> dict:
    """A project and an editor who sees it `via` a direct membership or a team."""
    n = next(_n)
    project = _project(client, f"World {via} {n}")
    slug = project["slug"]
    if via == "direct":
        headers = make_member(
            client, OWNER, "editor", n, project_id=project["id"], project_role="editor", join=True
        )
        mid = member_id(client, headers)
        entries = client.get(f"/v1/projects/{slug}/members").json()["entries"]
        entry = next(e["id"] for e in entries if e.get("member_id") == mid)
        return {
            "id": project["id"],
            "slug": slug,
            "headers": headers,
            "member": mid,
            "entry": entry,
        }
    headers = make_member(client, OWNER, "editor", n, join=True)
    mid = member_id(client, headers)
    team = client.post("/v1/teams", json={"name": f"Team {n}"}).json()
    assert client.put(f"/v1/teams/{team['id']}/members/{mid}").is_success
    added = client.post(
        f"/v1/projects/{slug}/members", json={"role": "editor", "team_id": team["id"]}
    )
    assert added.is_success, added.text
    return {
        "id": project["id"],
        "slug": slug,
        "headers": headers,
        "member": mid,
        "team": team["id"],
        "entry": added.json()["id"],
    }


def _remove_project_entry(client, w):
    assert client.delete(f"/v1/projects/{w['slug']}/members/{w['entry']}").status_code == 204


def _remove_from_team(client, w):
    assert client.delete(f"/v1/teams/{w['team']}/members/{w['member']}").is_success


def _remove_team_entry(client, w):
    assert client.delete(f"/v1/projects/{w['slug']}/members/{w['entry']}").status_code == 204


def _delete_team(client, w):
    assert client.delete(f"/v1/teams/{w['team']}").status_code == 204


def _remove_from_workspace(client, w):
    assert client.delete(f"/v1/members/{w['member']}").status_code == 204


def _demote_to_client(client, w):
    """Still on the project, but the WORKSPACE role drops below reading: the cached actor would
    keep the old role, so the hub also drops the API's actor cache before it closes the socket."""
    done = client.patch(f"/v1/members/{w['member']}", json={"role": "client"})
    assert done.status_code == 200, done.text


# case -> (how they see the project, what takes it away, the code of the refused reconnect)
CASES = {
    "project_entry": ("direct", _remove_project_entry, 4404),
    "team_member": ("team", _remove_from_team, 4404),
    "team_entry": ("team", _remove_team_entry, 4404),
    "team_deleted": ("team", _delete_team, 4404),
    "workspace": ("direct", _remove_from_workspace, 4403),  # no member row: not an instance member
    "demoted_to_client": ("direct", _demote_to_client, 4403),  # a member, but below reading
}


@pytest.mark.parametrize("case", CASES)
def test_losing_access_closes_the_socket_and_the_reconnect_is_refused(client, case):
    via, revoke, refused = CASES[case]
    w = _world(client, via)
    headers = {"origin": ORIGIN, **w["headers"]}
    with client.websocket_connect(f"/v1/projects/{w['slug']}/live", headers=headers) as session:
        ws = Socket(session)
        assert ws.get()["type"] == "hello"
        revoke(client, w)
        with pytest.raises(WebSocketDisconnect) as gone:
            ws.until("never", timeout=8)
    assert gone.value.code == 4000  # reconnect: get_project decides again
    assert closes_with(client, w["slug"], w["headers"]) == refused


def test_removing_one_member_leaves_the_others_connected(client):
    w = _world(client, "direct")
    other = make_member(
        client,
        OWNER,
        "editor",
        next(_n),
        project_id=w["id"],
        project_role="editor",
        join=True,
    )
    with (
        connect(client, w["slug"], w["headers"]) as gone_ws,
        connect(client, w["slug"], other) as kept,
    ):
        gone_ws.until("hello")
        kept.until("hello")
        _remove_project_entry(client, w)
        with pytest.raises(WebSocketDisconnect) as gone:
            gone_ws.until("never", timeout=8)
        assert gone.value.code == 4000
        kept.until("left", timeout=5)  # the others hear that they left, and stay connected
        kept.send(type="ping")
        assert kept.until("pong")["type"] == "pong"


# ── /events: the project's audit trail as server-sent events ────────────────


def _stream(client: TestClient, slug: str, headers: dict[str, str]):
    """Reads `/events` in a thread: the test client only returns once the stream has ended, which
    is exactly what a revoked stream must do."""
    out: dict = {}

    def run() -> None:
        r = client.get(f"/v1/projects/{slug}/events", headers=headers)
        out["status"], out["body"] = r.status_code, r.text

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, out


def _actions(body: str) -> list[str]:
    return [json.loads(row[6:])["action"] for row in body.splitlines() if row.startswith("data: ")]


def test_events_refuses_a_member_who_is_not_on_the_project(client):
    project = _project(client, "Events hidden")
    headers = make_member(client, OWNER, "editor", next(_n), join=True)
    assert client.get(f"/v1/projects/{project['slug']}/events", headers=headers).status_code == 404


@pytest.mark.parametrize("case", CASES)
def test_events_ends_when_access_is_lost_and_sends_nothing_more(client, case):
    via, revoke, refused = CASES[case]
    w = _world(client, via)
    thread, out = _stream(client, w["slug"], w["headers"])
    time.sleep(0.8)  # connected; the first poll found nothing and the next one is 2 s away
    revoke(client, w)
    # a change made AFTER the access was lost: the stream must not carry it to the ex-member
    shot = client.put(
        f"/v1/projects/{w['slug']}/shots", json=[{"code": "1.1", "what": "after revocation"}]
    )
    assert shot.is_success, shot.text
    thread.join(timeout=10)
    assert not thread.is_alive(), "the stream stayed open after access was lost"
    assert out["status"] == 200
    assert "shot" not in "".join(_actions(out["body"]))  # only what was there before the removal
    again = client.get(f"/v1/projects/{w['slug']}/events", headers=w["headers"])
    assert again.status_code == {4404: 404, 4403: 403}[refused]


def test_events_carries_the_trail_to_a_member_until_they_lose_access(client):
    w = _world(client, "direct")
    thread, out = _stream(client, w["slug"], w["headers"])
    time.sleep(0.8)
    shot = client.put(
        f"/v1/projects/{w['slug']}/shots", json=[{"code": "1.1", "what": "while a member"}]
    )
    assert shot.is_success, shot.text
    time.sleep(2.6)  # one more poll delivers it
    _remove_project_entry(client, w)
    thread.join(timeout=10)
    assert not thread.is_alive()
    changes = [
        json.loads(line[6:]) for line in out["body"].splitlines() if line.startswith("data: ")
    ]
    assert changes, out["body"]
    assert all(c["target"].startswith(w["slug"]) for c in changes)
