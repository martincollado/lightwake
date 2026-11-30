# SPDX-License-Identifier: AGPL-3.0-or-later
"""«What changed while I was away» (E75, ADR-038 §3): the count, kinds and people behind
«RECONECTADO · N CAMBIOS NUEVOS», read from the project's audit trail. Real PostgreSQL, RLS on."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta

import pytest

from lightwake_domain import live
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError, NotFoundError
from lightwake_domain.schemas import ProjectIn, ShotIn
from lightwake_domain.services import activity, comments
from lightwake_domain.services import projects as svc
from lightwake_domain.services.common import audit

LONG_AGO = datetime(2020, 1, 1, tzinfo=UTC)


def test_every_feed_action_maps_to_live_kinds_the_web_understands():
    assert set(activity.ACTION_KINDS) == set(activity.ACTION_TYPE)
    for action, kinds in activity.ACTION_KINDS.items():
        assert set(kinds) <= live.KINDS, action
    # an access change moves no page, so it is the one thing that carries no kind
    assert {a for a, k in activity.ACTION_KINDS.items() if not k} == {
        a for a, t in activity.ACTION_TYPE.items() if t == "acceso"
    }


async def _ask(scope, who, slug, since=LONG_AGO):
    async with scope(who) as s:
        return await activity.changes_since(s, who, slug, since)


async def _shot(scope, who, slug, code):
    async with scope(who) as s:
        await svc.upsert_shots(s, who, slug, [ShotIn(code=code, what="x")])


async def test_others_changes_count_and_your_own_web_edits_do_not(scope, owner, member_of):
    boss = await member_of(owner, Role.OWNER, "boss", projects=[])
    async with scope(boss) as s:
        slug = (await svc.create_project(s, boss, ProjectIn(title="Faro"))).slug
        other = (await svc.create_project(s, boss, ProjectIn(title="Otro"))).slug
    ed = await member_of(owner, Role.EDITOR, "ed", projects=[slug])
    ed2 = await member_of(owner, Role.EDITOR, "ed2", projects=[slug])
    t0 = (await _ask(scope, boss, slug))["until"]

    async with scope(ed) as s:
        await comments.create_thread(
            s, ed, slug, anchor_kind="canvas", canvas_x=1, canvas_y=2, body="hola"
        )
    await _shot(scope, ed2, slug, "1.1")
    await _shot(scope, boss, slug, "1.2")  # the caller's own web edit
    await _shot(scope, boss, other, "9.9")  # another project: never counted
    async with scope(boss) as s:  # assistant conversations and unknown actions stay out
        audit(s, boss, "assistant.thread_deleted", slug, specialist="x")
        audit(s, boss, "something.unknown", slug)

    seen = await _ask(scope, boss, slug, datetime.fromisoformat(t0))
    assert seen["count"] == 2
    assert seen["kinds"] == [live.COMMENTS, live.SHOTS]
    assert [p["name"] for p in seen["by"]] == ["ed", "ed2"]
    assert datetime.fromisoformat(seen["until"]) >= datetime.fromisoformat(t0)

    # the editor does not see their own comment, but does see the owner's shot
    mine = await _ask(scope, ed, slug, datetime.fromisoformat(t0))
    assert mine["count"] == 2 and mine["kinds"] == [live.SHOTS]
    assert [p["name"] for p in mine["by"]] == ["boss", "ed2"]

    # `since` filters, and chaining `until` starts from zero
    t1 = seen["until"]
    quiet = await _ask(scope, boss, slug, datetime.fromisoformat(t1))
    assert quiet["count"] == 0 and quiet["kinds"] == [] and quiet["by"] == []
    future = await _ask(scope, boss, slug, datetime.now(UTC) + timedelta(days=1))
    assert future["count"] == 0

    # the MCP and the worker under your own account ARE someone else (as the live pill treats them)
    async with scope(boss) as s:
        mcp = replace(boss, via="mcp")
        await svc.upsert_shots(s, mcp, slug, [ShotIn(code="1.3", what="mcp")])
        audit(s, replace(boss, via="worker", user_id="system"), "shots.upserted", slug)
    again = await _ask(scope, boss, slug, datetime.fromisoformat(t1))
    assert again["count"] == 2 and again["kinds"] == [live.SHOTS]
    assert [p["name"] for p in again["by"]] == ["boss"]  # the worker has no member to name

    # a naive timestamp is read as UTC instead of failing
    naive = await _ask(scope, boss, slug, datetime(2020, 1, 1))
    assert naive["count"] >= 4


async def test_access_changes_are_not_counted_and_the_count_is_capped(scope, owner, member_of):
    boss = await member_of(owner, Role.OWNER, "boss", projects=[])
    async with scope(boss) as s:
        slug = (await svc.create_project(s, boss, ProjectIn(title="Faro"))).slug
    ed = await member_of(owner, Role.EDITOR, "ed", projects=[slug])
    async with scope(ed) as s:
        audit(s, ed, "project.member_set", slug, who="x", role="viewer")
    assert (await _ask(scope, boss, slug))["count"] == 0
    async with scope(ed) as s:
        for _ in range(activity.MAX_CHANGES + 5):
            audit(s, ed, "comment.created", slug, thread="t")
    out = await _ask(scope, boss, slug)
    assert out["count"] == activity.MAX_CHANGES and out["kinds"] == [live.COMMENTS]


async def test_changes_follow_access_to_the_project(scope, owner, member_of):
    boss = await member_of(owner, Role.OWNER, "boss", projects=[])
    async with scope(boss) as s:
        slug = (await svc.create_project(s, boss, ProjectIn(title="Faro"))).slug
    outsider = await member_of(owner, Role.EDITOR, "outsider", projects=[])
    viewer = await member_of(owner, Role.VIEWER, "viewer", projects=[slug])
    client = await member_of(owner, Role.CLIENT, "client", projects=[slug])
    with pytest.raises(NotFoundError):
        await _ask(scope, outsider, slug)
    with pytest.raises(NotFoundError):
        await _ask(scope, boss, "no-such-project")
    seen = await _ask(scope, viewer, slug)  # the owner creating the project is someone else's act
    assert seen["count"] == 1 and seen["kinds"] == [live.PROJECT]
    with pytest.raises(ForbiddenError):
        await _ask(scope, client, slug)
