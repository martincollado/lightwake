# SPDX-License-Identifier: AGPL-3.0-or-later
"""ADR-038 §1, the MCP side of the walk: EVERY tool of the server called as a member of only one of
two projects, against the project they are not on.

The same guarantees as the API walk (`apps/api/tests/test_project_access_walk.py`):

- **Complete by construction.** The tools come from the server's own tool list. Every parameter that
  looks like an id (`*_id`, `*_ids`, `id`) must be classified: it points at a row of the hidden
  project (the walk seeds one real row of every kind), or at something that is not project data. A
  new id parameter fails the test until it is classified.
- **Real ids**: the hidden project has a real asset, generation, batch, take, node, edge, proposal,
  snapshot, share, ... so a refusal is the access check, not an id nobody has.
- **Not vacuous**: the owner calls the same tools afterwards; none may answer "project not found" or
  refuse the SHAPE of its input.
- **No leak by aggregates**: the tools that name no project are called and the hidden project's
  canary and ids must appear in none of the answers.
- **Roles inside a project**: a project viewer who is a workspace editor is refused by every
  write tool of the project.
"""

import base64
from datetime import UTC, datetime, timedelta
import json
from pathlib import Path
import uuid

from fastmcp.exceptions import ToolError
import pytest
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker, create_async_engine

from lightwake_domain.persistence.models import AuthSession
from lightwake_domain.storage import LocalStorage
from lightwake_domain.testing import add_member
from lightwake_domain.testing_access import PNG, seed_rows

from .conftest import API_KEY, APP_URL, OWNER_URL

EXAMPLE = json.loads(
    (Path(__file__).resolve().parents[3] / "fixtures/example/planos.json").read_text("utf-8")
)
CANARY = "ZZCanaryHiddenZZ"

# Id-looking parameters that are not rows of a project, and why.
UNRELATED = {
    "item_id": "gear piece (workspace library)",
    "kit_id": "gear kit (workspace library)",
    "doc_id": "gear paper (workspace library)",
    "model_id": "gear model sheet (workspace library)",
    "note_id": "the member's own cinematography notes",
    "narrator_id": "a narrator of the workspace (library; editors write it)",
    "team_id": "a team (owner-only management)",
    "member_id": "a workspace member (owner-only management)",
    "reference_id": "the reference library (workspace level; its assets are checked on save)",
    "id": "a result id of the reference search providers",
    "external_ids": "provider ids of an external generation",
    "storage_key": "a key in the workspace's own storage",
    "template_id": "a project template of the built-in catalogue (not a row)",
}

# Arguments the generic builder cannot invent: a valid image, a text long enough, a kind that exists.
TOOL_ARGS = {
    "add_frame": lambda t: {"image_base64": base64.b64encode(PNG).decode()},
    "search": lambda t: {"text": "hello world"},
    "register_asset": lambda t: {"url": "https://images.example.org/a.png"},
    "enqueue_export": lambda t: {"kind": "guide"},
    "save_reference_result": lambda t: {"provider": "pexels"},
    "budget_generation": lambda t: {"kind": "image", "provider": "gemini"},
    "budget_frame_batch": lambda t: {"shots": ["1.1"]},
    "tag_reference": lambda t: {"reference_id": t["ids"]["reference"]},
}
# A project viewer may do these: they only read (the dry run renders the guide and queues nothing).
VIEWER_MAY = {
    "generate_guide": "dry_run is the default: it renders and queues nothing",
    "tag_reference": "a note on the workspace's library; seeing the project is enough",
    "create_comment_thread": "anyone who sees the project comments, a viewer included (v2)",
    "reply_to_comment_thread": "a viewer replies (v2)",
    "resolve_comment_thread": "the thread's author resolves it whatever their role (v2)",
    "mark_notifications_read": "your own notifications, whatever your role",
    "save_reference_result": "saves into the workspace's library; seeing the project is enough",
    "save_instagram_references": "saves links into the workspace's library; seeing the project "
    "is enough",
}

# Tools that take `take_id` of a VOICE take; every other `take_id` is a shot take.
VOICE_TAKE_TOOLS = {"update_voice_take", "keep_voice_take_here", "request_retake", "choose_take",
                    "activate_take"}  # fmt: skip


def _ref(root: dict, schema: dict) -> dict:
    while "$ref" in schema:
        node = root
        for part in schema["$ref"].lstrip("#/").split("/"):
            node = node[part]
        schema = node
    return schema


def _example(root: dict, schema: dict, t: dict, tool: str, name: str = "", depth: int = 0):
    ids = t["ids"]
    one = {
        "project": t["slug"],
        "asset_id": ids["asset"],
        "generation_id": ids["generation"],
        "location_id": ids["location_id"],
        "batch_id": ids["batch"],
        "proposal_id": ids["proposal"],
        "snapshot_id": ids["snapshot"],
        "share_id": ids["share"],
        "segment_id": ids["segment"],
        "entry_id": ids["member_entry"],
        "node_id": ids["node"],
        "take_id": ids["voice_take"] if tool in VOICE_TAKE_TOOLS else ids["shot_take"],
        "thread_id": ids["comment_thread"],
        "target_id": ids["shot_id"],
    }
    many = {
        "node_ids": [ids["node"]],
        "edge_ids": [ids["edge"]],
        "reference_asset_ids": [ids["frame_asset"]],
        "take_ids": [ids["shot_take"]],
    }
    if name in one:
        return one[name]
    if name in many:
        return many[name]
    schema = _ref(root, schema)
    if "enum" in schema:
        return schema["enum"][0]
    if "const" in schema:
        return schema["const"]
    for key in ("anyOf", "oneOf"):
        if key in schema:
            options = [o for o in schema[key] if _ref(root, o).get("type") != "null"]
            return _example(root, options[0], t, tool, name, depth) if options else None
    if "allOf" in schema:
        return _example(root, schema["allOf"][0], t, tool, name, depth)
    kind = schema.get("type")
    if kind == "object" or "properties" in schema:
        if depth > 5:
            return {}
        required = schema.get("required", [])
        return {
            k: _example(root, v, t, tool, k, depth + 1)
            for k, v in schema.get("properties", {}).items()
            if k in required
        }
    if kind == "array":
        if depth > 5 or schema.get("minItems", 0) == 0:
            return []
        return [_example(root, schema["items"], t, tool, name, depth + 1)] * schema["minItems"]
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
    return "x" * max(int(schema.get("minLength", 1)), 1)


def _is_id(name: str) -> bool:
    return name in ("id", "external_ids") or name.endswith(("_id", "_ids"))


async def _token(engines, uid: str) -> str:
    async with AsyncSession(engines) as s, s.begin():
        s.add(
            AuthSession(
                id=f"s-{uid}",
                token=f"tok-{uid}",
                userId=uid,
                expiresAt=datetime.now(UTC) + timedelta(days=1),
            )
        )
    return f"tok-{uid}"


@pytest.fixture
async def world(connect, engines, storage_dir):
    async with connect(API_KEY) as owner:  # the API key is the owner: it also makes the workspace
        slugs = {}
        for key, name in (("visible", "Walk visible"), ("hidden", f"Walk {CANARY}")):
            made = await owner.call_tool("import_v0", {"data": {**EXAMPLE, "proyecto": name}})
            slugs[key] = made.data["slug"]
    async with engines.connect() as conn:
        rows = (await conn.execute(text("SELECT slug, id, workspace_id FROM projects"))).all()
    by_slug = {r[0]: r for r in rows}
    ws = by_slug[slugs["hidden"]][2]
    member = await add_member(engines, ws, "m", "editor", projects=[slugs["visible"]])
    viewer = await add_member(
        engines, ws, "v", "editor", projects=[slugs["visible"]], project_role="viewer"
    )
    app_engine = create_async_engine(APP_URL)
    factory = async_sessionmaker(app_engine, expire_on_commit=False)
    storage = LocalStorage(storage_dir)
    hidden = by_slug[slugs["hidden"]]
    visible = by_slug[slugs["visible"]]
    w = {
        "member_token": await _token(engines, member.user_id),
        "viewer_token": await _token(engines, viewer.user_id),
        "hidden": {
            "slug": hidden[0],
            "id": str(hidden[1]),
            "ids": await seed_rows(OWNER_URL, factory, storage, ws, hidden[0], hidden[1], CANARY),
        },
        "visible": {
            "slug": visible[0],
            "id": str(visible[1]),
            "ids": await seed_rows(
                OWNER_URL, factory, storage, ws, visible[0], visible[1], "plain"
            ),
        },
    }
    await app_engine.dispose()
    return w


def _tags(tool) -> set[str]:
    return set(((tool.meta or {}).get("fastmcp") or {}).get("tags") or [])


def _plan(tools, target: dict):
    """(tool, args, classification) for every tool: `row` names a project row, `other` does not."""
    out = []
    for tool in tools:
        schema = tool.inputSchema
        props = schema.get("properties", {})
        row = "project" in props
        for name in props:
            if _is_id(name) and name not in UNRELATED:
                assert name in {
                    "asset_id",
                    "generation_id",
                    "location_id",
                    "batch_id",
                    "proposal_id",
                    "snapshot_id",
                    "share_id",
                    "segment_id",
                    "entry_id",
                    "node_id",
                    "take_id",
                    "thread_id",
                    "target_id",
                    "node_ids",
                    "edge_ids",
                    "reference_asset_ids",
                    "take_ids",
                }, (  # fmt: skip
                    f"{tool.name}: parameter {name!r} looks like an id and is classified nowhere; "
                    "point it at a row of the project in `_example` or list it in UNRELATED"
                )
                row = True
        args = {
            name: _example(schema, props[name], target, tool.name, name)
            for name in schema.get("required", [])
        }
        # the optional ones that name the project's rows go too (a tool may take either)
        for name in props:
            if name not in args and (name == "project" or (_is_id(name) and name not in UNRELATED)):
                args[name] = _example(schema, props[name], target, tool.name, name)
        if tool.name in TOOL_ARGS:
            args.update(TOOL_ARGS[tool.name](target))
        out.append((tool, args, "row" if row else "other"))
    return out


async def _call(client, name: str, args: dict):
    try:
        res = await client.call_tool(name, args)
    except ToolError as exc:
        return None, str(exc)
    return res, ""


async def test_the_mcp_walk(connect, world):
    w = world
    async with connect(API_KEY) as owner:
        tools = await owner.list_tools()
    hidden = w["hidden"]
    plan = _plan(tools, hidden)
    walked = [p for p in plan if p[2] == "row"]
    other = [p for p in plan if p[2] == "other"]
    assert len(walked) + len(other) == len(tools) and len(tools) >= 150
    print(f"\nMCP WALK: {len(tools)} tools, {len(walked)} walked as a non-member, "
          f"{len(other)} in the canary pass")  # fmt: skip

    # 1. a member of the other project: every tool that names a hidden row is refused
    failures = []
    async with connect(w["member_token"]) as member:
        for tool, args, _ in walked:
            res, error = await _call(member, tool.name, args)
            if res is not None:
                failures.append(f"{tool.name}: answered {str(res.data)[:120]}")
            elif not error.startswith(("not_found", "forbidden")):
                failures.append(f"{tool.name}: refused for another reason: {error[:140]}")
            elif CANARY.lower() in error.lower() or hidden["id"] in error:
                failures.append(f"{tool.name}: the refusal names the project: {error[:140]}")
    assert not failures, "\n".join(failures)

    # 2. the owner reaches the same tools: the refusals above were the access check
    reads_first = sorted(
        walked, key=lambda p: ("lightwake:read" not in _tags(p[0]), p[0].name == "delete_project")
    )
    failures = []
    async with connect(API_KEY) as owner:
        for tool, args, _ in reads_first:
            res, error = await _call(owner, tool.name, args)
            if "belong to a person" in error:
                continue  # comments need a person: the shared API key is refused by design (v2)
            if error.startswith("forbidden") or "project not found" in error:
                failures.append(f"{tool.name}: {error[:140]}")
            elif error and "Input validation error" in error:
                failures.append(f"{tool.name}: its input shape was refused: {error[:140]}")
    assert not failures, "\n".join(failures)

    # 3. tools that name no project: nothing of the hidden one in any answer
    needles = [CANARY.lower(), hidden["id"], *(
        v for k, v in hidden["ids"].items() if k not in ("gear_item", "kit", "member_entry", "reference")
    )]  # fmt: skip
    failures = []
    async with connect(w["member_token"]) as member:
        for tool, args, _ in other:
            res, error = await _call(member, tool.name, args)
            body = (json.dumps(res.data, default=str) if res is not None else error).lower()
            for needle in needles:
                if needle.lower() in body:
                    failures.append(f"{tool.name}: leaks {needle}")
                    break
    assert not failures, "\n".join(failures)


async def test_a_project_viewer_who_is_a_workspace_editor_is_refused_by_every_write_tool(
    connect, world
):
    w = world
    async with connect(API_KEY) as owner:
        tools = await owner.list_tools()
    plan = [p for p in _plan(tools, w["visible"]) if "project" in p[0].inputSchema["properties"]]
    writers = [
        p for p in plan if "lightwake:read" not in _tags(p[0]) and p[0].name not in VIEWER_MAY
    ]
    assert len(writers) >= 60, len(writers)
    print(f"\nMCP WALK as a project viewer: {len(writers)} write tools, all forbidden")
    failures = []
    async with connect(w["viewer_token"]) as viewer:
        for tool, args, _ in writers:
            res, error = await _call(viewer, tool.name, args)
            if res is not None or not error.startswith("forbidden"):
                failures.append(f"{tool.name}: {(error or str(res.data))[:140]}")
    assert not failures, "\n".join(failures)
