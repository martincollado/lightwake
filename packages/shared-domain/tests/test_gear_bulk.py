# SPDX-License-Identifier: AGPL-3.0-or-later
"""Gear for many shots at once: atomic, idempotent, and it says what it really added so that undoing
takes off only that. Real PostgreSQL, requests as the app role."""

import asyncio
import uuid

import pytest
from sqlalchemy import select

from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import AuditEntry
from lightwake_domain.schemas import (
    SHOT_GEAR_MAX,
    GearItemIn,
    ProjectIn,
    ShotGearIn,
    ShotIn,
    ShotsGearIn,
    ShotsGearRemoveIn,
)
from lightwake_domain.services import gear as svc
from lightwake_domain.services import projects as projects_svc
from lightwake_domain.testing import add_member

CODES = ["1.1", "1.2", "1.3"]


@pytest.fixture
async def team(engines, scope, owner):
    """A project with three shots, two pieces, and members: owner, viewer and an outsider editor
    who is on no project."""
    boss = await add_member(engines[0], owner.workspace_id, owner.user_id, Role.OWNER)
    async with scope(boss) as s:
        slug = (await projects_svc.create_project(s, boss, ProjectIn(title="Film"))).slug
        await projects_svc.upsert_shots(s, boss, slug, [ShotIn(code=c, what=c) for c in CODES])
        cam = await svc.create_item(s, boss, GearItemIn(category="camera", name="Cam"))
        mic = await svc.create_item(s, boss, GearItemIn(category="microphone", name="Mic"))
    ws = owner.workspace_id
    return {
        "slug": slug,
        "boss": boss,
        "cam": cam.id,
        "mic": mic.id,
        "viewer": await add_member(engines[0], ws, "u-viewer", Role.VIEWER),
        "outsider": await add_member(engines[0], ws, "u-out", Role.EDITOR, projects=[]),
    }


async def _add(scope, who: Actor, slug: str, codes: list[str], items: list[uuid.UUID]) -> list:
    async with scope(who) as s:
        out = await svc.add_gear_to_shots(s, who, slug, ShotsGearIn(codes=codes, item_ids=items))
    return out["added"]


async def _remove(scope, who: Actor, slug: str, items: list) -> list:
    async with scope(who) as s:
        out = await svc.remove_gear_from_shots(s, who, slug, ShotsGearRemoveIn(items=items))
    return out["removed"]


async def _gear(scope, who: Actor, slug: str) -> dict[str, list[str]]:
    async with scope(who) as s:
        return {c: [i["name"] for i in await svc.shot_gear(s, who, slug, c)] for c in CODES}


async def _entries(scope, who: Actor) -> list[tuple[str, str, str]]:
    async with scope(who) as s:
        rows = await s.execute(
            select(AuditEntry.action, AuditEntry.detail).where(
                AuditEntry.action.like("shots.gear_%")
            )
        )
        return sorted((action, d["shot"], d["count"]) for action, d in rows)


async def test_adds_only_what_is_missing_and_undoes_only_that(scope, team):
    boss, slug, cam, mic = team["boss"], team["slug"], team["cam"], team["mic"]
    async with scope(boss) as s:
        await svc.set_shot_gear(s, boss, slug, "1.1", ShotGearIn(item_ids=[mic]))  # had it
        await svc.set_shot_gear(s, boss, slug, "1.2", ShotGearIn(item_ids=[cam, mic]))

    added = await _add(scope, boss, slug, CODES, [cam, mic])
    assert added == [
        {"code": "1.1", "item_ids": [str(cam)]},
        {"code": "1.3", "item_ids": [str(cam), str(mic)]},
    ]
    assert await _gear(scope, boss, slug) == {
        "1.1": ["Mic", "Cam"],
        "1.2": ["Cam", "Mic"],
        "1.3": ["Cam", "Mic"],
    }
    assert await _add(scope, boss, slug, CODES, [cam, mic]) == []  # a retry adds nothing

    removed = await _remove(scope, boss, slug, added)
    assert [(x["code"], sorted(x["item_ids"])) for x in removed] == [
        (x["code"], sorted(x["item_ids"])) for x in added
    ]
    assert await _gear(scope, boss, slug) == {"1.1": ["Mic"], "1.2": ["Cam", "Mic"], "1.3": []}
    assert await _remove(scope, boss, slug, added) == []  # and so does a retry of the undo
    # one entry per call that changed something
    assert await _entries(scope, boss) == [
        ("shots.gear_added", "1.1, 1.3", "3"),
        ("shots.gear_removed", "1.1, 1.3", "3"),
    ]


async def test_overlapping_retries_add_each_link_once(scope, team):
    boss, slug, cam = team["boss"], team["slug"], team["cam"]
    both = await asyncio.gather(*[_add(scope, boss, slug, CODES, [cam]) for _ in range(2)])
    assert sorted(len(x) for x in both) == [0, 3]
    assert await _gear(scope, boss, slug) == {c: ["Cam"] for c in CODES}


async def test_a_failure_changes_nothing(scope, team):
    boss, slug, cam, mic = team["boss"], team["slug"], team["cam"], team["mic"]
    with pytest.raises(NotFoundError, match="shot not found"):
        await _add(scope, boss, slug, ["1.1", "9.9"], [cam])
    with pytest.raises(NotFoundError, match="gear item not found"):
        await _add(scope, boss, slug, CODES, [cam, uuid.uuid4()])
    with pytest.raises(ValidationError, match="named twice"):
        await _add(scope, boss, slug, ["1.1", "01.1"], [cam])
    # the last shot is full: the ones before it stay as they were too
    async with scope(boss) as s:
        full = [
            (await svc.create_item(s, boss, GearItemIn(category="accessory", name=f"P{n}"))).id
            for n in range(SHOT_GEAR_MAX)
        ]
        await svc.set_shot_gear(s, boss, slug, "1.3", ShotGearIn(item_ids=full))
    with pytest.raises(ValidationError, match="too many"):
        await _add(scope, boss, slug, CODES, [mic])
    got = await _gear(scope, boss, slug)
    assert got["1.1"] == [] and got["1.2"] == [] and len(got["1.3"]) == SHOT_GEAR_MAX
    with pytest.raises(NotFoundError, match="shot not found"):
        await _remove(
            scope,
            boss,
            slug,
            [{"code": "1.3", "item_ids": full}, {"code": "9.9", "item_ids": [cam]}],
        )
    assert len((await _gear(scope, boss, slug))["1.3"]) == SHOT_GEAR_MAX
    assert await _entries(scope, boss) == []


async def test_roles_projects_and_workspaces(engines, scope, team, stranger):
    boss, slug, cam = team["boss"], team["slug"], team["cam"]
    await _add(scope, boss, slug, ["1.1"], [cam])
    undo = [{"code": "1.1", "item_ids": [str(cam)]}]
    for who, error in ((team["viewer"], ForbiddenError), (team["outsider"], NotFoundError)):
        with pytest.raises(error):
            await _add(scope, who, slug, CODES, [cam])
        with pytest.raises(error):
            await _remove(scope, who, slug, undo)

    other = await add_member(engines[0], stranger.workspace_id, "u-b", Role.OWNER)
    async with scope(other) as s:
        theirs = (await projects_svc.create_project(s, other, ProjectIn(title="Theirs"))).slug
        await projects_svc.upsert_shots(s, other, theirs, [ShotIn(code="1.1", what="x")])
    with pytest.raises(NotFoundError, match="project not found"):
        await _add(scope, other, slug, ["1.1"], [cam])
    with pytest.raises(NotFoundError, match="gear item not found"):
        await _add(scope, other, theirs, ["1.1"], [cam])  # our piece in their project
    assert (await _gear(scope, boss, slug))["1.1"] == ["Cam"]

    # a second project of ours: a code means the shot of the project named, and no other
    async with scope(boss) as s:
        second = (await projects_svc.create_project(s, boss, ProjectIn(title="Second"))).slug
        await projects_svc.upsert_shots(s, boss, second, [ShotIn(code="1.1", what="x")])
    with pytest.raises(NotFoundError, match="shot not found"):
        await _add(scope, boss, second, ["1.2"], [cam])
    assert await _remove(scope, boss, second, undo) == []
    assert (await _gear(scope, boss, slug))["1.1"] == ["Cam"]


def test_the_bounds_of_a_call():
    one = uuid.uuid4()
    for bad in (
        {"codes": [], "item_ids": [one]},
        {"codes": ["1.1"], "item_ids": []},
        {"codes": ["1.1", "1.1"], "item_ids": [one]},
        {"codes": ["1.1"], "item_ids": [one, one]},
        {"codes": [str(n) for n in range(501)], "item_ids": [one]},
        {"codes": ["1.1"], "item_ids": [uuid.uuid4() for _ in range(SHOT_GEAR_MAX + 1)]},
    ):
        with pytest.raises(ValueError):
            ShotsGearIn(**bad)
    with pytest.raises(ValueError):
        ShotsGearRemoveIn(items=[{"code": "1.1", "item_ids": []}] * 2)
