# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-038 §1: the walk. A workspace with two projects, a member of only one of them, and EVERY
route of the API called as that member against the project they are not on.

What makes it more than a list of requests:

- **Complete by construction.** The routes come from the app's OpenAPI document. Every path
  parameter must be classified (a project ref, an id the walk seeds for the hidden project, or a
  parameter of something that is not project data); a new parameter name fails the test until it is
  classified. Every route must be walked or allow-listed with a reason, and the two lists are
  checked against the full count.
- **Real ids.** The hidden project gets one real row of every id-addressable kind (asset, generation,
  batch, take, cue, music segment, node, edge, proposal, snapshot, share, export, package, thread,
  location, gear), so a 404 is the access check and not a made-up id that nothing would find.
- **Not vacuous.** After the member, the OWNER calls the same requests: none may answer 404
  "project not found", 422 (a body the walk cannot build would prove nothing) or 5xx.
- **No leak by aggregates.** The routes that name no project (lists, spend, gear, search...) are
  called too, and the hidden project's canary string and ids must appear in none of the answers.
- **Roles inside a project.** A workspace editor who is only a viewer of the project gets 403 on
  every write route of it.
"""

import asyncio
from datetime import UTC, datetime, timedelta
import json
import re
import uuid

import httpx
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_domain.testing_access import seed_rows

from .conftest import ROOT, database_urls, running_app

OWNER, APP = database_urls("api", "access_walk")
EXAMPLE = json.loads((ROOT / "fixtures/example/planos.json").read_text())
CANARY = "ZZCanaryHiddenZZ"
PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
WAV = b"RIFF" + b"\x00" * 40
PDF = b"%PDF-1.7\n% fake\n"

# Paths that are not project data, with the reason they are not walked as the member.
ALLOWLIST: dict[str, str] = {
    "/healthz": "liveness probe, no data",
    "/v1/share/{token}": "public client link: its own token, unchanged semantics (ADR-038 §1)",
    "/v1/share/{token}/frames/{code}": "public client link: its own token",
    # the native app's routes take only its own token (ADR-049); their per-project access is
    # walked with that token in test_mobile.py
    **{
        path: "native app route: mobile token only (test_mobile.py)"
        for path in (
            "/v1/mobile/workspaces",
            "/v1/mobile/projects",
            "/v1/mobile/projects/{ref}/shots",
            "/v1/mobile/projects/{ref}/sites",
            "/v1/mobile/projects/{ref}/notes",
            "/v1/mobile/projects/{ref}/notes/{node_id}",
            "/v1/mobile/projects/{ref}/notes/{node_id}/promote",
            "/v1/mobile/projects/{ref}/parts",
            "/v1/mobile/projects/{ref}/photos",
            "/v1/mobile/projects/{ref}/images/{asset_id}",
            "/v1/mobile/projects/{ref}/sketches",
            "/v1/mobile/projects/{ref}/sketches/{node_id}",
        )
    },
}

# Path parameters that are not project data (workspace-level things), by name -> why.
UNRELATED_PARAMS = {
    "item_id": "gear piece (workspace library)",
    "kit_id": "gear kit (workspace library)",
    "place_id": "a private place of the member (library; owner only, test_places.py)",
    "narrator_id": "a narrator of the workspace (library; editors write it)",
    "doc_id": "gear paper (workspace library)",
    "model_id": "gear model sheet (workspace library)",
    "job_id": "gear photo job (workspace library)",
    "generation_id": "gear enrichment (a generation with no project)",
    "reference_id": "a library reference (workspace level; the service checks visibility and the editor role)",
    "note_id": "the member's own cinematography notes",
    "token_id": "the member's own MCP token",
    "key_id": "a space key of the workspace (owner settings, not project data)",
    "grant_id": "a capture permission of the member's own (another person's is a 404)",
    "client_id": "an OAuth client, for the member's own capture permissions",
    "provider": "provider key (owner settings)",
    "integration_id": "an integration of the workspace registry (workspace level, not project data)",
    "token": "public share token",
    "team_id": "a team (owner-only management)",
    "member_id": "a workspace member (owner-only management)",
    "invitation_id": "an invitation (owner-only management)",
    "notification_id": "the member's own notification (ADR-038 v2): it is found by recipient",
    "kind": "a notification kind (the member's own preferences)",
    "ticket_id": "the member's own support ticket: the desk finds it by the session's user_id",
}


# ── Building the world ───────────────────────────────────────────────────────


@pytest.fixture(scope="module")
async def world(tmp_path_factory):
    async with running_app(
        OWNER, APP, tmp_path_factory.mktemp("storage"), legacy_access=False
    ) as client:
        yield client, await _build(client)


async def _sql(sql: str, **params):
    engine = create_async_engine(OWNER)
    try:
        async with engine.begin() as conn:
            result = await conn.execute(text(sql), params)
            return result.all() if result.returns_rows else []
    finally:
        await engine.dispose()


async def _member(client, name: str, role: str, project_id: str, project_role: str):
    uid = f"u-{name}"
    email = f"{uid}@example.org"
    await _sql(
        """INSERT INTO "user"(id,name,email,"emailVerified") VALUES (:i,:n,:e,true)""",
        i=uid,
        n=name,
        e=email,
    )
    await _sql(
        """INSERT INTO session(id,"expiresAt",token,"userId") VALUES (:i,:x,:t,:u)""",
        i=f"s-{uid}",
        x=datetime.now(UTC) + timedelta(days=1),
        t=f"tok-{uid}",
        u=uid,
    )
    r = await client.post(
        "/v1/invitations",
        json={"email": email, "role": role, "project_id": project_id, "project_role": project_role},
    )
    assert r.status_code == 201, r.text
    headers = {"Authorization": f"Bearer tok-{uid}", "X-Invitation": r.json()["token"]}
    assert (await client.get("/v1/me", headers=headers)).status_code == 200  # joins
    return headers


async def _seed(ws, slug, pid, canary) -> dict[str, str]:
    from lightwake_api.main import app

    return await seed_rows(OWNER, app.state.app_factory, app.state.storage, ws, slug, pid, canary)


async def _build(client) -> dict:
    visible = (
        await client.post("/v1/import/v0", json={**EXAMPLE, "proyecto": "Walk visible"})
    ).json()
    hidden = (
        await client.post("/v1/import/v0", json={**EXAMPLE, "proyecto": f"Walk {CANARY}"})
    ).json()
    assert CANARY.lower() in hidden["slug"]
    vid = (await _sql("SELECT id FROM projects WHERE slug = :s", s=visible["slug"]))[0][0]
    hid = (await _sql("SELECT id FROM projects WHERE slug = :s", s=hidden["slug"]))[0][0]
    ws = (await _sql("SELECT workspace_id FROM projects WHERE id = :i", i=hid))[0][0]
    member = await _member(client, "m", "editor", str(vid), "editor")
    viewer = await _member(client, "v", "editor", str(vid), "viewer")
    return {
        "visible": visible["slug"],
        "hidden": hidden["slug"],
        "hidden_id": str(hid),
        "ws": ws,
        "member": member,
        "viewer": viewer,
        "visible_id": str(vid),
        # one real row of every id-addressable kind in each project
        "ids": await _seed(ws, hidden["slug"], hid, CANARY),
        "vids": await _seed(ws, visible["slug"], vid, "plain"),
    }


# ── Requests from the OpenAPI document ───────────────────────────────────────


def _target(w: dict, which: str) -> dict:
    """The project a request is aimed at: its slug, id and one real row of every kind."""
    if which == "hidden":
        return {"slug": w["hidden"], "id": w["hidden_id"], "ids": w["ids"]}
    return {"slug": w["visible"], "id": w["visible_id"], "ids": w["vids"]}


def _resolve(spec: dict, schema: dict) -> dict:
    while "$ref" in schema:
        node = spec
        for part in schema["$ref"].lstrip("#/").split("/"):
            node = node[part]
        schema = node
    return schema


# Bodies the generic builder cannot invent: a kind that must exist, a change the service can parse.
BODY_OVERRIDES = {
    ("POST", "/v1/projects/{ref}/exports"): lambda t: {"kind": "guide", "dates": []},
    ("POST", "/v1/projects/{ref}/generations"): lambda t: {
        "kind": "image",
        "provider": "gemini",
        "target": {"shot": "1.1"},
        "params": {"prompt": "x"},
        "project": None,
    },
    ("POST", "/v1/projects/{ref}/generations/batch"): lambda t: {"shots": ["1.1"]},
    ("POST", "/v1/projects/{ref}/proposals"): lambda t: {
        "request": "x",
        "summary": "s",
        "changes": [{"op": "add_note", "data": {"text": "x"}, "why": "y"}],
    },
    ("POST", "/v1/projects/{ref}/canvas/nodes"): lambda t: [
        {"kind": "note", "content": {"text": "x"}}
    ],
    ("POST", "/v1/projects/{ref}/canvas/edges"): lambda t: [
        {"source": t["ids"]["node"], "target": t["ids"]["node"]}
    ],
    ("PATCH", "/v1/projects/{ref}/canvas/nodes/positions"): lambda t: [
        {"id": t["ids"]["node"], "x": 1, "y": 1}
    ],
    ("PUT", "/v1/projects/{ref}/canvas/nodes/tags"): lambda t: {
        "nodes": [{"id": t["ids"]["node"], "tags": ["walk"]}]
    },
    ("POST", "/v1/projects/{ref}/shots/{code}/gear/kit"): lambda t: {"kit_id": t["ids"]["kit"]},
    ("PUT", "/v1/projects/{ref}/shots/{code}/gear"): lambda t: {
        "item_ids": [t["ids"]["gear_item"]]
    },
    ("POST", "/v1/projects/{ref}/montage/conform"): lambda t: {},
    ("PUT", "/v1/projects/{ref}/montage"): lambda t: {"take_ids": [t["ids"]["shot_take"]]},
    ("PUT", "/v1/projects/{ref}/cover"): lambda t: {"asset_id": t["ids"]["frame_asset"]},
    ("PATCH", "/v1/projects/{ref}/permits"): lambda t: {"items": [{"id": t["ids"]["permit"]}]},
    ("PATCH", "/v1/projects/{ref}/people"): lambda t: {
        "items": [{"id": t["ids"]["person"], "image_release": "granted"}]
    },
    ("POST", "/v1/projects/{ref}/comments"): lambda t: {
        "anchor_kind": "canvas",
        "canvas_x": 1,
        "canvas_y": 1,
        "body": "walk",
    },
}
# Form fields of the multipart routes.
FORM_OVERRIDES = {("PUT", "/v1/runner/rushes/{ref}"): {"report": json.dumps({"takes": []})}}


def _example(spec: dict, schema: dict, t: dict, name: str = "", depth: int = 0):
    """A minimal valid value for a schema; ids named like project rows point at this project's."""
    ids = t["ids"]
    named = {
        "asset_id": ids["asset"],
        "project": t["slug"],
        "project_id": t["id"],
        "generation_id": ids["generation"],
        "location_id": ids["location_id"],
        "take_id": ids["shot_take"],
        "node_id": ids["node"],
        "edge_id": ids["edge"],
        "package_id": ids["package"],
        "kit_id": ids["kit"],
    }
    if name in named:
        return named[name]
    schema = _resolve(spec, schema)
    if "enum" in schema:
        return schema["enum"][0]
    if "const" in schema:
        return schema["const"]
    for key in ("anyOf", "oneOf"):
        if key in schema:
            options = [o for o in schema[key] if _resolve(spec, o).get("type") != "null"]
            return _example(spec, options[0], t, name, depth) if options else None
    if "allOf" in schema:
        return _example(spec, schema["allOf"][0], t, name, depth)
    kind = schema.get("type")
    if kind == "object" or "properties" in schema:
        if depth > 5:
            return {}
        required = schema.get("required", [])
        return {
            k: _example(spec, v, t, k, depth + 1)
            for k, v in schema.get("properties", {}).items()
            if k in required
        }
    if kind == "array":
        if depth > 5 or schema.get("minItems", 0) == 0:
            return []
        return [_example(spec, schema["items"], t, name, depth + 1)] * schema["minItems"]
    if kind == "integer":
        return max(int(schema.get("minimum", 1)), 1)
    if kind == "number":
        return max(float(schema.get("minimum", 1)), 1)
    if kind == "boolean":
        return True
    fmt = schema.get("format")
    if fmt == "uuid":
        return str(uuid.uuid4())
    if fmt == "date":
        return "2026-11-25"
    if fmt == "date-time":
        return "2026-11-25T10:00:00Z"
    return "x" * max(int(schema.get("minLength", 1)), 1) if not schema.get("pattern") else "a"


def _path_value(path: str, name: str, t: dict) -> str | None:
    """The value of a path parameter for project `t`; None if it is not project data."""
    ids = t["ids"]
    fixed = {
        "ref": t["slug"],
        "key": ids["location_key"],
        "version": "1",
        "index": "0",
        "specialist": "director",
        "cue": "V1.1",
        "cue_id": ids["sound_cue"],
        "segment_id": ids["segment"],
        "edge_id": ids["edge"],
        "node_id": ids["node"],
        "export_id": ids["export"],
        "batch_id": ids["batch"],
        "gid": ids["generation"],
        "pid": ids["proposal"],
        "share_id": ids["share"],
        "sid": ids["snapshot"],
        "location_id": ids["location_id"],
        "document_id": ids["document"],
        "permit_id": ids["permit"],
        "person_id": ids["person"],
        "entry_id": ids["member_entry"],
    }
    if name in fixed:
        return fixed[name]
    if name == "item_id" and "/checklists/" in path:
        return ids["checklist_line"]
    if name == "code":
        return "V1" if "/blocks/" in path else "1.1"
    if name == "thread_id" and "/comments/" in path:
        return ids["comment_thread"]  # a real thread of this project (ADR-038 v2)
    if name == "comment_id":
        return ids["comment"]
    if name in ("message_id", "thread_id", "turn_id"):
        return str(uuid.uuid4())
    if name == "take_id":
        return ids["voice_take"] if "/studio/" in path else ids["shot_take"]
    if name == "package_id":
        return ids["conform"] if "/conform/" in path else ids["package"]
    if name == "asset_id":
        return ids["scouting_asset"] if "/scouting/" in path else ids["asset"]
    return None


def _operations(spec: dict):
    for path, ops in sorted(spec["paths"].items()):
        for method, op in sorted(ops.items()):
            yield path, method.upper(), op


def _build_request(spec: dict, t: dict, path: str, method: str, op: dict) -> dict | None:
    """kwargs for httpx, or None when a path parameter is not project data (UNRELATED_PARAMS)."""
    url = path
    for name in re.findall(r"\{(\w+)\}", path):
        value = _path_value(path, name, t)
        if value is None:
            assert name in UNRELATED_PARAMS, (
                f"{method} {path}: path parameter {name!r} is classified nowhere; give it a value "
                "for a project in `_path_value` or list it in UNRELATED_PARAMS"
            )
            return None
        url = url.replace("{" + name + "}", value)
    params = {}
    for p in op.get("parameters", []):
        if p["in"] == "query" and p.get("required"):
            params[p["name"]] = _example(spec, p["schema"], t, p["name"])
    if method == "DELETE" and path == "/v1/projects/{ref}":
        params["confirm"] = "x"
    kwargs: dict = {"url": url, "params": params}
    body = op.get("requestBody")
    if body:
        content = body["content"]
        if "application/json" in content:
            override = BODY_OVERRIDES.get((method, path))
            kwargs["json"] = (
                override(t)
                if override
                else _example(spec, content["application/json"]["schema"], t)
            )
        else:
            schema = _resolve(spec, content["multipart/form-data"]["schema"])
            files, data = {}, dict(FORM_OVERRIDES.get((method, path), {}))
            for k, v in schema.get("properties", {}).items():
                v = _resolve(spec, v)
                item = _resolve(spec, v.get("items", {}))
                if v.get("contentMediaType") or item.get("contentMediaType"):
                    files[k] = (f"{k}.png", PNG, "image/png")
                elif k in schema.get("required", []) and k not in data:
                    data[k] = str(_example(spec, v, t, k))
            kwargs.update(files=files or None, data=data or None)
    return kwargs


async def _send(client: httpx.AsyncClient, method: str, kwargs: dict, headers=None):
    kwargs = dict(kwargs)
    url = kwargs.pop("url")
    try:
        return await asyncio.wait_for(
            client.request(method, url, headers=headers, timeout=30, **kwargs), 20
        )
    except TimeoutError:  # a stream that opened (and never ends) for someone who must not see it
        return httpx.Response(599, text=f"{method} {url} did not answer: a stream was opened")


def _problem(r: httpx.Response) -> dict:
    try:
        return r.json() if isinstance(r.json(), dict) else {}
    except ValueError:
        return {}


@pytest.fixture(scope="module")
def routes(world):
    _, w = world
    from lightwake_api.main import app

    spec = app.openapi()
    target = _target(w, "hidden")
    walked, other, allowed = [], [], []
    for path, method, op in _operations(spec):
        if path in ALLOWLIST:
            allowed.append((method, path))
            continue
        kwargs = _build_request(spec, target, path, method, op)
        if kwargs is None or not re.search(r"\{(ref|asset_id|location_id|package_id)\}", path):
            other.append((path, method, op, kwargs))
        else:
            walked.append((path, method, op, kwargs))
    return {"spec": spec, "walked": walked, "other": other, "allowed": allowed}


def test_every_route_is_walked_or_allow_listed(routes):
    total = sum(len(ops) for ops in routes["spec"]["paths"].values())
    # `other` routes are the ones that name no project row: the canary pass below calls them
    assert len(routes["walked"]) + len(routes["other"]) + len(routes["allowed"]) == total
    assert len(routes["walked"]) >= 130, len(routes["walked"])  # a regression in the OpenAPI walk
    print(
        f"\nACCESS WALK: {total} operations, {len(routes['walked'])} walked as a non-member, "
        f"{len(routes['other'])} in the canary pass, {len(routes['allowed'])} allow-listed"
    )


# ── As a member of the OTHER project ────────────────────────────────────────

# Streaming or long-lived: the member's call ends at once (the project does not exist for them), the
# owner's would never end.
OWNER_PROBE_SKIPS = {("GET", "/v1/projects/{ref}/events"): "server-sent events never end"}


async def test_a_non_member_gets_404_or_403_on_every_route_of_a_project_they_are_not_on(
    world, routes
):
    client, w = world
    failures = []
    for path, method, _op, kwargs in routes["walked"]:
        r = await _send(client, method, kwargs, w["member"])
        body = r.text
        if r.status_code not in (403, 404):
            failures.append(f"{method} {path}: {r.status_code} {body[:150]}")
        elif CANARY.lower() in body.lower() or w["hidden_id"] in body:
            failures.append(f"{method} {path}: the answer names the hidden project: {body[:150]}")
    assert not failures, "\n".join(failures)


async def test_the_owner_reaches_the_same_routes_so_the_404s_were_the_access_check(world, routes):
    """Non-vacuity: the member's 404 means something only if the same request, from someone who
    may, is not refused for being malformed or for the project not existing."""
    client, w = world
    order = {"GET": 0, "PUT": 1, "PATCH": 1, "POST": 2, "DELETE": 3}
    rows = sorted(
        routes["walked"],
        key=lambda r: (r[0] == "/v1/projects/{ref}" and r[1] == "DELETE", order[r[1]]),
    )
    failures = []
    for path, method, _op, kwargs in rows:
        if (method, path) in OWNER_PROBE_SKIPS:
            continue
        r = await _send(client, method, kwargs)
        problem = _problem(r)
        # 422 with `detail` is FastAPI refusing the SHAPE of the request: it proves nothing about
        # access. 422 with a `code` is the service's own business rule: the request got through
        # the access check to the logic, which is exactly what this probe is after.
        if (
            (r.status_code == 422 and "detail" in problem)
            or r.status_code in (401, 403)
            or r.status_code >= 500
        ):
            failures.append(f"{method} {path}: {r.status_code} {r.text[:160]}")
        elif r.status_code == 404 and "project not found" in str(problem.get("title", "")):
            failures.append(f"{method} {path}: the hidden project does not exist for the owner")
    assert not failures, "\n".join(failures)


# ── Routes that name no project: nothing of the hidden one in any answer ────


async def test_aggregates_and_lists_never_mention_the_hidden_project(world, routes):
    client, w = world
    # the gear library and teams are workspace-level: their own ids may appear
    workspace_level = {"gear_item", "kit", "member_entry", "reference"}
    needles = [
        CANARY.lower(),
        w["hidden_id"],
        *(v for k, v in w["ids"].items() if k not in workspace_level),
    ]
    failures = []
    seen = 0
    for path, method, _op, kwargs in routes["other"]:
        if kwargs is None:
            # workspace-level by id (gear, notes...): GET it as the member for the canary only
            if method != "GET":
                continue
            kwargs = {"url": path, "params": {}}
            for name in re.findall(r"\{(\w+)\}", path):
                kwargs["url"] = kwargs["url"].replace(
                    "{" + name + "}",
                    w["ids"]["gear_item"] if name == "item_id" else str(uuid.uuid4()),
                )
        elif method not in ("GET", "POST", "PUT"):
            continue
        if path.startswith("/v1/settings/mcp-tokens") or path in ("/v1/import/v0",):
            continue  # they create the member's own things; nothing of the project can come back
        r = await _send(client, method, kwargs, w["member"])
        seen += 1
        text_ = r.text.lower()
        if r.status_code >= 500:
            failures.append(f"{method} {path}: {r.status_code}")
        for needle in needles:
            if needle.lower() in text_:
                failures.append(f"{method} {path}: {r.status_code} leaks {needle}")
                break
    assert seen >= 50, seen
    assert not failures, "\n".join(failures)


# ── Inside the project the member is on: roles ──────────────────────────────

# POSTs that only read or render (no change to the project), by method and path.
READ_ONLY_POSTS = {
    "/v1/projects/{ref}/comments": "anyone who sees the project comments, a viewer included (v2)",
    "/v1/projects/{ref}/comments/{thread_id}/replies": "a viewer replies (v2)",
    "/v1/projects/{ref}/comments/{thread_id}/resolve": "own-thread rule, checked in test_collab",
    "/v1/projects/{ref}/comments/{thread_id}/reopen": "own-thread rule, checked in test_collab",
    "/v1/projects/{ref}/comment-messages/{comment_id}": "your own comment, whatever your role",
    "/v1/projects/{ref}/exports/guide": "renders the guide and returns it: a read",
    "/v1/projects/{ref}/exports/guide/preview": "renders the guide and its contents in memory: a read",
}


async def test_a_project_viewer_who_is_a_workspace_editor_cannot_write_anywhere_in_it(
    world, routes
):
    """The effective role is the lower of the two: 403 on every write route of the project."""
    client, w = world
    visible = _target(w, "visible")
    from lightwake_api.main import app

    spec = app.openapi()
    failures, checked = [], 0
    for path, method, op in _operations(spec):
        if (
            "{ref}" not in path
            or method == "GET"
            or path in READ_ONLY_POSTS
            or path.startswith("/v1/mobile/")  # mobile token only: walked in test_mobile.py
        ):
            continue
        kwargs = _build_request(spec, visible, path, method, op)
        if kwargs is None:
            continue
        r = await _send(client, method, kwargs, w["viewer"])
        checked += 1
        if r.status_code != 403:
            failures.append(f"{method} {path}: {r.status_code} {r.text[:120]}")
    assert checked >= 80, checked
    print(f"\nACCESS WALK as a project viewer: {checked} write routes, all 403")
    assert not failures, "\n".join(failures)


async def test_the_member_sees_their_own_project_and_only_it(world):
    client, w = world
    listed = (await client.get("/v1/projects", headers=w["member"])).json()
    assert w["visible"] in [p["slug"] for p in listed] and w["hidden"] not in [
        p["slug"] for p in listed
    ]
    assert (
        await client.get(f"/v1/projects/{w['visible']}", headers=w["member"])
    ).status_code == 200
    everyone = (await client.get("/v1/projects")).json()
    assert {w["visible"], w["hidden"]} <= {p["slug"] for p in everyone}


async def test_a_runner_token_cannot_reach_the_files_of_a_hidden_project(world):
    client, w = world
    made = await client.post(
        "/v1/settings/mcp-tokens", json={"name": "runner"}, headers=w["member"]
    )
    assert made.status_code in (200, 201), made.text
    token = made.json()["token"]
    asset = w["ids"]["asset"]
    r = await client.get(f"/v1/assets/{asset}", headers={"Authorization": f"Bearer {token}"})
    assert r.status_code == 404
    for kind in ("frame_asset", "scouting_asset"):  # covers, frames, photos: same rule
        r = await client.get(
            f"/v1/assets/{w['ids'][kind]}", headers={"Authorization": f"Bearer {token}"}
        )
        assert r.status_code == 404, kind
    for path in (
        f"/v1/runner/packages/{w['ids']['package']}",
        f"/v1/runner/conform/{w['ids']['conform']}",
    ):
        r = await client.get(path, headers={"Authorization": f"Bearer {token}"})
        assert r.status_code in (403, 404), path
    assert (await client.get(f"/v1/assets/{asset}")).status_code == 200  # the owner can


# Who changes who sees what, and the settings, is the owner's: a member gets 403 on all of it.
OWNER_ONLY = ("/v1/teams", "/v1/invitations", "/v1/members/", "/v1/settings/")


async def test_managing_teams_invitations_members_and_settings_is_the_owners(world, routes):
    client, w = world
    ran, failures = 0, []
    for path, method, op, _ in routes["other"]:
        if method == "GET" or not path.startswith(OWNER_ONLY):
            continue
        if path.startswith(("/v1/settings/mcp-tokens", "/v1/invitations/accept")):
            continue  # a member's own token / accepting their own invitation
        from lightwake_api.main import app

        kwargs = {"url": path, "params": {}}
        for name in re.findall(r"\{(\w+)\}", path):
            kwargs["url"] = kwargs["url"].replace("{" + name + "}", str(uuid.uuid4()))
        body = op.get("requestBody")
        if body and "application/json" in body["content"]:
            kwargs["json"] = _example(
                app.openapi(), body["content"]["application/json"]["schema"], _target(w, "hidden")
            )
        r = await _send(client, method, kwargs, w["member"])
        ran += 1
        if r.status_code != 403:
            failures.append(f"{method} {path}: {r.status_code} {r.text[:100]}")
    assert ran >= 12, ran
    assert not failures, "\n".join(failures)


async def test_a_hotlinked_image_of_a_hidden_project_is_not_even_redirected(world):
    client, w = world
    asset = w["ids"]["external_asset"]
    assert (await client.get(f"/v1/assets/{asset}", headers=w["member"])).status_code == 404
    owner = await client.get(f"/v1/assets/{asset}", follow_redirects=False)
    assert owner.status_code == 307 and owner.headers["location"].startswith("https://images.")
