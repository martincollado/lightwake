# SPDX-License-Identifier: AGPL-3.0-or-later
"""The private library of places (ADR-057): who sees a place, what putting one on a shot does to
the project, and what `setting` changes. Real PostgreSQL, requests as the app role."""

import asyncio
import json
import uuid

import pytest
from sqlalchemy import delete, select

from lightwake_domain import criteria, exchange
from lightwake_domain.assistant import findings
from lightwake_domain.auth import Actor, system_actor
from lightwake_domain.enums import LocationRole, Role, Setting
from lightwake_domain.errors import ConflictError, ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import Asset, AuditEntry, Location, Member, Place
from lightwake_domain.schemas import (
    ChangeIn,
    LocationIn,
    NewPlaceIn,
    NodeIn,
    PlaceIn,
    PlacePatch,
    ProjectIn,
    ProposalIn,
    SetShotLocationsIn,
    ShotIn,
    UsePlaceIn,
    UsePlaceOnShotsIn,
)
from lightwake_domain.services import canvas, comments, places, proposals, snapshots
from lightwake_domain.services import locations as loc_svc
from lightwake_domain.services import pending as pending_svc
from lightwake_domain.services import projects as projects_svc
from lightwake_domain.services.concurrency import StaleError
from lightwake_domain.testing import add_member


@pytest.fixture
async def team(engines, scope, owner):
    """A project with two shots; its members: the workspace owner, an editor who owns the places,
    another editor and a viewer. The `owner` fixture has no membership row, so it gets one."""
    boss = await add_member(engines[0], owner.workspace_id, owner.user_id, Role.OWNER)
    async with scope(boss) as s:
        slug = (await projects_svc.create_project(s, boss, ProjectIn(title="Film"))).slug
        await projects_svc.upsert_shots(
            s, boss, slug, [ShotIn(code="1.1", what="Uno"), ShotIn(code="1.2", what="Dos")]
        )
    ws = owner.workspace_id
    return {
        "slug": slug,
        "boss": boss,
        "ana": await add_member(engines[0], ws, "u-ana", Role.EDITOR),
        "bob": await add_member(engines[0], ws, "u-bob", Role.EDITOR),
        "eve": await add_member(engines[0], ws, "u-eve", Role.VIEWER),
    }


async def _create(scope, who: Actor, name: str = "Kitchen", **data) -> dict:
    async with scope(who) as s:
        return await places.create_place(s, who, PlaceIn(name=name, **data))


async def _use(scope, who: Actor, slug: str, code: str = "1.1", **data) -> dict:
    async with scope(who) as s:
        return await places.use_place_on_shot(s, who, slug, code, UsePlaceIn(**data))


async def _locations(scope, who: Actor, slug: str) -> list[dict]:
    async with scope(who) as s:
        return await loc_svc.list_locations(s, who, slug)


async def _list(scope, who: Actor) -> list[dict]:
    async with scope(who) as s:
        return await places.list_places(s, who)


def _at(location: dict) -> list[tuple[str, str]]:
    return [(x["code"], x["role"]) for x in location["shots"]]


async def test_a_place_does_not_exist_for_anybody_but_its_owner(engines, scope, team, stranger):
    place = await _create(scope, team["ana"])
    other = await add_member(engines[0], stranger.workspace_id, "u-ana-b", Role.OWNER)
    missing = str(uuid.uuid4())
    for who in (team["bob"], team["boss"], other):
        assert await _list(scope, who) == []
        for pid in (place["id"], missing):
            with pytest.raises(NotFoundError, match=r"^place not found$"):
                async with scope(who) as s:
                    await places.update_place(s, who, pid, PlacePatch(notes="mine now"))
            with pytest.raises(NotFoundError, match=r"^place not found$"):
                async with scope(who) as s:
                    await places.delete_place(s, who, pid)
    for who in (team["bob"], team["boss"]):
        with pytest.raises(NotFoundError, match=r"^place not found$"):
            await _use(scope, who, team["slug"], place_id=place["id"])
    assert await _locations(scope, team["boss"], team["slug"]) == []
    assert (await _list(scope, team["ana"]))[0]["notes"] is None
    # the same name is free for somebody else
    assert (await _create(scope, team["bob"]))["id"] != place["id"]


async def test_who_is_not_a_person_has_no_places(scope, team):
    system = system_actor(team["ana"].workspace_id)
    await _create(scope, team["ana"])
    assert await _list(scope, system) == []
    with pytest.raises(ForbiddenError):
        await _create(scope, system)


async def test_a_viewer_cannot_create_one_or_use_one_on_a_shot(engines, scope, team):
    with pytest.raises(ForbiddenError):
        await _create(scope, team["eve"])
    # somebody who owns a place but is only a viewer of this project
    vic = await add_member(
        engines[0],
        team["ana"].workspace_id,
        "u-vic",
        Role.EDITOR,
        project_role=Role.VIEWER,
    )
    place = await _create(scope, vic)
    with pytest.raises(ForbiddenError):
        await _use(scope, vic, team["slug"], place_id=place["id"])
    with pytest.raises(ForbiddenError):
        await _use(scope, vic, team["slug"], new=NewPlaceIn(name="Garage"))
    assert await _locations(scope, team["boss"], team["slug"]) == []
    assert [p["name"] for p in await _list(scope, vic)] == ["Kitchen"]


async def test_the_project_gets_a_copy_that_never_follows_the_place(scope, team):
    ana, slug = team["ana"], team["slug"]
    place = await _create(
        scope, ana, lat=43.4, lon=-3.8, notes="second floor", setting=Setting.EXTERIOR
    )
    loc = await _use(scope, ana, slug, place_id=place["id"])
    assert (loc["name"], loc["setting"], loc["lat"], loc["notes"]) == (
        "Kitchen",
        "exterior",
        43.4,
        "second floor",
    )
    assert (
        loc["public"] is True and loc["place_linked"] is True and _at(loc) == [("1.1", "primary")]
    )
    assert "place_id" not in loc
    # any member of the project sees the copy, and nothing about whose place it is
    (seen,) = await _locations(scope, team["bob"], slug)
    assert seen["notes"] == "second floor" and seen["place_linked"] is False

    async with scope(ana) as s:
        await places.update_place(
            s, ana, place["id"], PlacePatch(notes="changed", lat=None, lon=None)
        )
    assert (await _locations(scope, ana, slug))[0]["notes"] == "second floor"
    async with scope(ana) as s:
        await loc_svc.update_location(s, ana, slug, loc["id"], loc_svc.LocationPatch(notes="mine"))
    (mine,) = await _list(scope, ana)
    assert mine["notes"] == "changed" and mine["project_count"] == 1


async def test_a_retry_changes_nothing(scope, team):
    ana, slug = team["ana"], team["slug"]
    first = await _use(scope, ana, slug, new=NewPlaceIn(name="Kitchen"))
    again = await _use(scope, ana, slug, new=NewPlaceIn(name="KITCHEN", setting=Setting.EXTERIOR))
    by_id = await _use(scope, ana, slug, place_id=(await _list(scope, ana))[0]["id"])
    assert first["id"] == again["id"] == by_id["id"]
    assert by_id["setting"] == "interior" and _at(by_id) == [("1.1", "primary")]
    (place,) = await _list(scope, ana)
    assert place["setting"] == "interior" and place["project_count"] == 1
    assert len(await _locations(scope, ana, slug)) == 1


async def test_two_calls_at_once_make_one_location(scope, team):
    ana, slug = team["ana"], team["slug"]
    place = await _create(scope, ana)
    await asyncio.gather(
        _use(scope, ana, slug, "1.1", place_id=place["id"]),
        _use(scope, ana, slug, "1.2", place_id=place["id"]),
    )
    (loc,) = await _locations(scope, ana, slug)
    assert [x["code"] for x in loc["shots"]] == ["1.1", "1.2"]


async def test_a_location_with_the_same_name_is_linked_and_keeps_its_data(scope, team):
    ana, bob, slug = team["ana"], team["bob"], team["slug"]
    async with scope(ana) as s:
        await projects_svc.upsert_locations(
            s, ana, slug, [LocationIn(name="kitchen", notes="as it was")]
        )
    (before,) = await _locations(scope, ana, slug)
    place = await _create(scope, ana, "Kitchen", notes="from the place", access="ring twice")
    loc = await _use(scope, ana, slug, place_id=place["id"])
    assert loc["id"] == before["id"] and loc["updated_at"] == before["updated_at"]
    assert (loc["name"], loc["notes"], loc["access"], loc["setting"]) == (
        "kitchen",
        "as it was",
        None,
        None,
    )
    assert loc["place_linked"] is True
    # already linked to somebody's place: used, and the link stays with its first owner
    await _create(scope, bob, "Kitchen")
    theirs = await _use(scope, bob, slug, "1.2", new=NewPlaceIn(name="Kitchen"))
    assert theirs["id"] == before["id"] and theirs["place_linked"] is False
    assert (await _list(scope, bob))[0]["project_count"] == 0
    assert (await _locations(scope, ana, slug))[0]["place_linked"] is True


async def test_primary_keeps_the_old_one_as_plan_b_unless_replace(scope, team):
    ana, slug = team["ana"], team["slug"]

    async def at_shot() -> dict[str, list[tuple[str, str]]]:
        return {x["name"]: _at(x) for x in await _locations(scope, ana, slug)}

    await _use(scope, ana, slug, new=NewPlaceIn(name="A"))
    await _use(scope, ana, slug, new=NewPlaceIn(name="B"))
    assert await at_shot() == {"A": [("1.1", "alternative")], "B": [("1.1", "primary")]}
    for _ in range(2):  # a retry unlinks nothing else
        await _use(scope, ana, slug, new=NewPlaceIn(name="C"), replace=True)
        assert await at_shot() == {
            "A": [("1.1", "alternative")],
            "C": [("1.1", "primary")],
        }
    await _use(
        scope, ana, slug, new=NewPlaceIn(name="D"), role=LocationRole.ALTERNATIVE, replace=True
    )
    assert (await at_shot())["C"] == [("1.1", "primary")]
    assert (await at_shot())["D"] == [("1.1", "alternative")]


async def test_a_refused_use_leaves_nothing_behind(scope, team):
    ana, slug = team["ana"], team["slug"]
    with pytest.raises(NotFoundError):
        await _use(scope, ana, slug, "9.9", new=NewPlaceIn(name="Nowhere"))
    with pytest.raises(ValidationError):
        await _use(scope, ana, slug)
    assert await _list(scope, ana) == [] and await _locations(scope, ana, slug) == []


async def test_a_quick_place_takes_the_zone_the_locations_agree_on(scope, team):
    ana, slug = team["ana"], team["slug"]
    first = await _use(scope, ana, slug, new=NewPlaceIn(name="A"))
    assert (first["timezone"], first["lat"], first["lon"]) == ("Europe/Madrid", None, None)
    async with scope(ana) as s:
        await loc_svc.update_location(
            s, ana, slug, first["id"], loc_svc.LocationPatch(timezone="Atlantic/Canary")
        )
    assert (await _use(scope, ana, slug, new=NewPlaceIn(name="B")))["timezone"] == "Atlantic/Canary"
    async with scope(ana) as s:
        await projects_svc.upsert_locations(s, ana, slug, [LocationIn(name="C")])
    assert (await _use(scope, ana, slug, new=NewPlaceIn(name="D")))["timezone"] == "Europe/Madrid"


async def test_names_revisions_and_no_trace_for_the_rest_of_the_workspace(scope, team):
    ana = team["ana"]
    place = await _create(scope, ana, "Kitchen")
    await _create(scope, ana, "attic")
    assert [p["name"] for p in await _list(scope, ana)] == ["attic", "Kitchen"]
    with pytest.raises(ConflictError):
        await _create(scope, ana, "KITCHEN")
    with pytest.raises(ConflictError):
        async with scope(ana) as s:
            await places.update_place(s, ana, place["id"], PlacePatch(name="Attic"))
    with pytest.raises(ValidationError):
        async with scope(ana) as s:
            await places.update_place(s, ana, place["id"], PlacePatch(lat=1))
    with pytest.raises(StaleError) as stale:
        async with scope(ana) as s:
            await places.update_place(
                s,
                ana,
                place["id"],
                PlacePatch(notes="x", expected_updated_at="2020-01-01T00:00:00Z"),
            )
    assert set(stale.value.current) >= set(place)
    assert not {"owner_member_id", "shared", "workspace_id"} & set(stale.value.current)
    async with scope(team["boss"]) as s:
        entries = (await s.execute(select(AuditEntry.action))).scalars().all()
    assert not [a for a in entries if a.startswith("place")]


async def test_the_link_is_never_exported_and_survives_a_restore(scope, team):
    ana, slug = team["ana"], team["slug"]
    place = await _create(scope, ana, setting=Setting.EXTERIOR)
    loc = await _use(scope, ana, slug, place_id=place["id"])
    async with scope(ana) as s:
        doc = await exchange.export_project(s, ana, slug)
        v0 = exchange.to_v0(doc)
    assert place["id"] not in json.dumps([doc, v0]) and "place_id" not in json.dumps([doc, v0])
    assert doc["locations"][0]["setting"] == "exterior"

    boss = team["boss"]
    async with scope(boss) as s:
        snap = (await snapshots.take(s, boss, slug, "before")).id
    async with scope(boss) as s:
        await loc_svc.delete_location(s, boss, slug, loc["id"])
    async with scope(boss) as s:
        await snapshots.restore(s, boss, slug, snap)
    (back,) = await _locations(scope, ana, slug)
    assert (back["id"], back["setting"], back["place_linked"]) == (loc["id"], "exterior", True)

    # deleting the place leaves the copy; restoring afterwards does not bring the link back
    async with scope(ana) as s:
        result = await places.delete_place(s, ana, place["id"])
    assert result.to_dict()["cascade"] == {"locations_unlinked": 1}
    (kept,) = await _locations(scope, ana, slug)
    assert kept["place_linked"] is False and kept["setting"] == "exterior"
    async with scope(boss) as s:
        await snapshots.restore(s, boss, slug, snap)
        assert (await s.execute(select(Location.place_id))).scalar_one() is None


async def test_removing_the_member_removes_their_places_not_the_copies(engines, scope, team):
    ana, slug = team["ana"], team["slug"]
    await _use(scope, ana, slug, new=NewPlaceIn(name="Kitchen"))
    async with scope(team["boss"]) as s:
        await s.execute(delete(Member).where(Member.user_id == ana.user_id))
    async with scope(team["boss"]) as s:
        assert (await s.execute(select(Place))).first() is None
        (loc,) = await loc_svc.list_locations(s, team["boss"], slug)
    assert loc["name"] == "Kitchen" and loc["place_linked"] is False


async def test_setting_round_trips_and_says_when_a_shot_is_outdoors(scope, team):
    boss, slug = team["boss"], team["slug"]
    async with scope(boss) as s:
        await projects_svc.upsert_locations(
            s,
            boss,
            slug,
            [LocationIn(name="Set", setting="interior"), LocationIn(name="Old")],
        )
        await projects_svc.upsert_shots(
            s,
            boss,
            slug,
            [
                ShotIn(code="1.1", what="A walk in the street", locations=["Set"]),
                ShotIn(code="1.2", what="A walk", locations=["Old"]),
            ],
        )
        doc = await exchange.export_project(s, boss, slug)
        copy = await exchange.import_project(s, boss, doc)
        imported = await loc_svc.list_locations(s, boss, str(copy.id))
    assert {x["name"]: x["setting"] for x in imported} == {"Set": "interior", "Old": None}
    assert "setting" not in next(x for x in doc["locations"] if x["name"] == "Old")

    def outdoors(document: dict) -> list[str]:
        return [c for f in criteria.evaluate(document, ["light_with_time"]) for c in f["shots"]]

    assert outdoors(doc) == ["1.2"]  # what the location says wins over the words
    async with scope(boss) as s:
        await projects_svc.upsert_locations(
            s, boss, slug, [LocationIn(name="Set", setting="exterior")]
        )
        await projects_svc.upsert_shots(
            s, boss, slug, [ShotIn(code="1.1", what="Inside the kitchen")]
        )
        doc = await exchange.export_project(s, boss, slug)
    assert outdoors(doc) == ["1.1", "1.2"]
    # an indoor location needs no coordinates
    doc["locations"][1]["setting"] = "interior"
    named = [f.entity["name"] for f in findings._no_coords(doc)]
    assert named == [doc["locations"][0]["name"]]


async def _use_many(scope, who: Actor, slug: str, codes: list[str], **data) -> dict:
    async with scope(who) as s:
        return await places.use_place_on_shots(
            s, who, slug, codes, UsePlaceOnShotsIn(codes=codes, **data)
        )


async def _linked_entries(scope, who: Actor) -> list[str]:
    async with scope(who) as s:
        rows = await s.execute(
            select(AuditEntry.detail).where(AuditEntry.action == "location.shot_linked")
        )
        return [d["shot"] for d in rows.scalars()]


async def test_many_shots_get_one_location_one_entry_and_a_retry_adds_nothing(scope, team):
    ana, slug = team["ana"], team["slug"]
    for _ in range(2):
        loc = await _use_many(scope, ana, slug, ["1.1", "1.2"], new=NewPlaceIn(name="Kitchen"))
    assert _at(loc) == [("1.1", "primary"), ("1.2", "primary")]
    assert len(await _locations(scope, ana, slug)) == 1 and len(await _list(scope, ana)) == 1
    assert await _linked_entries(scope, ana) == ["1.1, 1.2"]

    # by location_id, which needs no place: somebody else's copy included
    other = await _use_many(scope, team["bob"], slug, ["1.2"], location_id=loc["id"])
    assert other["id"] == loc["id"] and await _list(scope, team["bob"]) == []
    await _use_many(scope, ana, slug, ["1.1", "1.2"], new=NewPlaceIn(name="Yard"), replace=True)
    by_name = {x["name"]: _at(x) for x in await _locations(scope, ana, slug)}
    assert by_name == {"Yard": [("1.1", "primary"), ("1.2", "primary")]}


async def test_an_unknown_code_or_a_bad_choice_changes_nothing(scope, team):
    ana, slug = team["ana"], team["slug"]
    with pytest.raises(NotFoundError, match="shot not found"):
        await _use_many(scope, ana, slug, ["1.1", "9.9"], new=NewPlaceIn(name="Kitchen"))
    with pytest.raises(NotFoundError, match="location not found"):
        await _use_many(scope, ana, slug, ["1.1"], location_id=uuid.uuid4())
    with pytest.raises(ValidationError, match="named twice"):
        await _use_many(scope, ana, slug, ["1.1", "01.1"], new=NewPlaceIn(name="Kitchen"))
    with pytest.raises(ValidationError):
        await _use_many(
            scope, ana, slug, ["1.1"], new=NewPlaceIn(name="x"), location_id=uuid.uuid4()
        )
    with pytest.raises(ForbiddenError):
        await _use_many(scope, team["eve"], slug, ["1.1"], location_id=uuid.uuid4())
    assert await _list(scope, ana) == [] and await _locations(scope, ana, slug) == []
    for codes in ([], ["1.1", "1.1"], [str(n) for n in range(501)]):
        with pytest.raises(ValueError):
            UsePlaceOnShotsIn(codes=codes, new=NewPlaceIn(name="x"))


async def test_pending_tells_no_site_from_no_coordinates(scope, team):
    boss, slug = team["boss"], team["slug"]
    async with scope(boss) as s:
        await projects_svc.upsert_locations(
            s,
            boss,
            slug,
            [
                LocationIn(name="Flat", setting="interior"),
                LocationIn(name="Pier", setting="exterior"),
                LocationIn(name="Unknown"),
                LocationIn(name="Cove", lat=43.4, lon=-3.8),
            ],
        )
        await projects_svc.upsert_shots(
            s,
            boss,
            slug,
            [
                ShotIn(code="1.1", locations=["Flat"]),
                ShotIn(code="1.2", locations=["Pier", "Unknown"]),
                ShotIn(code="1.3", locations=["Unknown", "Cove"]),
                ShotIn(code="1.4", locations=["Pier", "Flat"]),
                ShotIn(code="1.5", what="nowhere"),
            ],
        )
        out = await pending_svc.pending(s, boss, slug)
    assert out["no_site"] == ["1.5"] and out["no_coords"] == ["1.2"]
    assert {"to_check", "permits_not_requested", "no_frame", "not_shot"} <= set(out)


async def test_a_bulk_replace_is_undone_to_the_exact_links_and_order(scope, team):
    boss, ana, slug = team["boss"], team["ana"], team["slug"]
    async with scope(boss) as s:
        await projects_svc.upsert_shots(
            s,
            boss,
            slug,
            [
                ShotIn(code="1.1", locations=["Pier", "Cove"]),
                ShotIn(code="1.2", locations=["Flat"]),
                ShotIn(code="1.3", what="nowhere yet"),
            ],
        )

    async def links() -> dict[str, list[tuple[str, str]]]:
        async with scope(boss) as s:
            doc = await exchange.export_project(s, boss, slug)
        return {x["code"]: x["locations"] for x in doc["shots"]}

    original = await links()
    done = await _use_many(
        scope, ana, slug, ["1.1", "1.2", "1.3"], new=NewPlaceIn(name="Yard"), replace=True
    )
    assert [x["code"] for x in done["previous"]] == ["1.1", "1.2", "1.3"]
    assert [len(x["links"]) for x in done["previous"]] == [2, 1, 0]
    undo = SetShotLocationsIn(items=done["previous"], expected=done["current"])
    for changed in (["1.1", "1.2", "1.3"], []):  # a retry changes nothing
        async with scope(ana) as s:
            done_now = await places.set_shot_locations(s, ana, slug, undo)
            assert done_now == {"changed": changed, "dropped": [], "kept": []}
    assert await links() == original
    # the location the bulk call made stays, at no shot
    assert {x["name"]: _at(x) for x in await _locations(scope, ana, slug)}["Yard"] == []
    async with scope(ana) as s:
        entries = await s.execute(
            select(AuditEntry.detail).where(AuditEntry.action == "location.shot_links_set")
        )
        assert [d["shot"] for d in entries.scalars()] == ["1.1, 1.2, 1.3"]

    # somebody touches one shot after the next bulk call: nothing is overwritten
    done = await _use_many(scope, ana, slug, ["1.1", "1.2"], new=NewPlaceIn(name="Yard"))
    await _use(scope, boss, slug, "1.2", new=NewPlaceIn(name="Roof"), replace=True)
    touched = await links()
    stale = SetShotLocationsIn(items=done["previous"], expected=done["current"])
    with pytest.raises(StaleError) as err:
        async with scope(ana) as s:
            await places.set_shot_locations(s, ana, slug, stale)
    assert [x["code"] for x in err.value.current["items"]] == ["1.2"]
    assert await links() == touched

    for who, error in ((team["eve"], ForbiddenError),):
        with pytest.raises(error):
            async with scope(who) as s:
                await places.set_shot_locations(s, who, slug, undo)
    foreign = {"code": "1.1", "links": [{"location_id": str(uuid.uuid4()), "role": "primary"}]}
    with pytest.raises(NotFoundError):
        async with scope(ana) as s:
            await places.set_shot_locations(s, ana, slug, SetShotLocationsIn(items=[foreign]))
    foreign["links"][0]["role"] = "alternative"
    with pytest.raises(ValueError):
        SetShotLocationsIn(items=[foreign])


async def test_another_workspace_cannot_use_a_place(engines, scope, team, stranger):
    place = await _create(scope, team["ana"])
    other = await add_member(engines[0], stranger.workspace_id, "u-ana-b", Role.OWNER)
    async with scope(other) as s:
        slug = (await projects_svc.create_project(s, other, ProjectIn(title="Theirs"))).slug
        await projects_svc.upsert_shots(s, other, slug, [ShotIn(code="1.1", what="x")])
    with pytest.raises(NotFoundError, match="place not found"):
        await _use(scope, other, slug, place_id=place["id"])
    assert await _locations(scope, other, slug) == []


# ── «Undo» takes the copy back ──────────────────────────────────────────────


async def _put(scope, who: Actor, slug: str, codes: list[str], **data) -> dict:
    async with scope(who) as s:
        return await places.use_place_on_shots(
            s, who, slug, codes, UsePlaceOnShotsIn(codes=codes, **data)
        )


async def _undo(scope, who: Actor, slug: str, done: dict, drop: list[str] | None = None) -> dict:
    data = SetShotLocationsIn(
        items=done["previous"],
        expected=done["current"],
        drop=[done["id"]] if drop is None else drop,
    )
    async with scope(who) as s:
        return await places.set_shot_locations(s, who, slug, data)


def _kept(done: dict, reason: str) -> list[dict]:
    return [{"location_id": done["id"], "reason": reason}]


@pytest.mark.parametrize("role", [LocationRole.PRIMARY, LocationRole.ALTERNATIVE])
async def test_undo_removes_the_copy_and_keeps_the_place(scope, team, role):
    ana, bob, slug = team["ana"], team["bob"], team["slug"]
    place = await _create(scope, ana, notes="key under the mat", access="ring")
    done = await _put(scope, ana, slug, ["1.1", "1.2"], place_id=place["id"], role=role)
    assert done["created"] is True
    again = await _put(scope, ana, slug, ["1.1", "1.2"], place_id=place["id"], role=role)
    assert again["created"] is False

    out = await _undo(scope, ana, slug, done)
    assert out == {"changed": ["1.1", "1.2"], "dropped": [done["id"]], "kept": []}
    assert await _locations(scope, bob, slug) == []
    assert [(p["id"], p["project_count"]) for p in await _list(scope, ana)] == [(place["id"], 0)]
    # repeating it is not an error
    assert await _undo(scope, ana, slug, done) == {
        "changed": [],
        "dropped": [done["id"]],
        "kept": [],
    }


async def test_one_shot_says_it_created_and_undo_takes_a_new_place_back(scope, team):
    ana, slug = team["ana"], team["slug"]
    one = await _use(scope, ana, slug, new=NewPlaceIn(name="Kitchen"))
    assert one["created"] is True
    assert (await _use(scope, ana, slug, new=NewPlaceIn(name="Kitchen")))["created"] is False
    async with scope(ana) as s:
        out = await places.set_shot_locations(
            s,
            ana,
            slug,
            SetShotLocationsIn(items=[{"code": "1.1", "links": []}], drop=[one["id"]]),
        )
    assert out["dropped"] == [one["id"]]
    assert await _locations(scope, ana, slug) == []
    assert [p["name"] for p in await _list(scope, ana)] == ["Kitchen"]


async def test_undo_never_removes_a_location_that_was_already_there(scope, team):
    ana, bob, slug = team["ana"], team["bob"], team["slug"]
    async with scope(ana) as s:
        await projects_svc.upsert_locations(s, ana, slug, [LocationIn(name="Kitchen")])
    place = await _create(scope, ana)
    done = await _put(scope, ana, slug, ["1.1"], place_id=place["id"])  # adopted
    assert done["created"] is False
    assert (await _undo(scope, ana, slug, done))["kept"] == _kept(done, "not_created")

    # a copy somebody else made is not yours to take back either
    other = await _create(scope, bob, "Garage")
    theirs = await _put(scope, bob, slug, ["1.2"], place_id=other["id"])
    for who in (ana, team["boss"]):
        out = await _undo(scope, who, slug, theirs, drop=[theirs["id"]])
        assert out["kept"] == _kept(theirs, "not_created")
    assert {x["name"] for x in await _locations(scope, ana, slug)} == {"Kitchen", "Garage"}


async def test_undo_keeps_a_copy_somebody_edited(scope, team):
    ana, slug = team["ana"], team["slug"]
    done = await _put(scope, ana, slug, ["1.1"], new=NewPlaceIn(name="Kitchen"))
    async with scope(team["bob"]) as s:
        await loc_svc.update_location(
            s, team["bob"], slug, done["id"], loc_svc.LocationPatch(notes="bring a lamp")
        )
    assert (await _undo(scope, ana, slug, done))["kept"] == _kept(done, "edited")
    (loc,) = await _locations(scope, ana, slug)
    assert loc["notes"] == "bring a lamp" and loc["shots"] == []


async def test_undo_keeps_a_copy_used_on_another_shot(scope, team):
    ana, slug = team["ana"], team["slug"]
    done = await _put(scope, ana, slug, ["1.1"], new=NewPlaceIn(name="Kitchen"))
    await _put(scope, team["bob"], slug, ["1.2"], location_id=done["id"])
    assert (await _undo(scope, ana, slug, done))["kept"] == _kept(done, "linked")
    (loc,) = await _locations(scope, ana, slug)
    assert _at(loc) == [("1.2", "primary")]


async def _point_at(scope, who: Actor, slug: str, location_id: str, by: str) -> None:
    async with scope(who) as s:
        if by == "comment":
            await comments.create_thread(
                s, who, slug, anchor_kind="location", body="?", target_id=uuid.UUID(location_id)
            )
        elif by == "card":
            await canvas.place_nodes(s, who, slug, [NodeIn(kind="location", ref=location_id)])
        elif by == "photo":
            project = await s.scalar(select(Location.project_id))
            s.add(
                Asset(
                    workspace_id=who.workspace_id,
                    project_id=project,
                    kind="scouting_photo",
                    key="x",
                    exif={"scouting": {"location_id": location_id}},
                )
            )
        else:
            change = ChangeIn(op="update_location", data={"name": "Kitchen", "notes": "n"})
            await proposals.propose(s, who, slug, ProposalIn(request="r", changes=[change]))


@pytest.mark.parametrize("by", ["comment", "card", "photo", "proposal"])
async def test_undo_keeps_a_copy_something_points_at(scope, team, by):
    ana, slug = team["ana"], team["slug"]
    done = await _put(scope, ana, slug, ["1.1"], new=NewPlaceIn(name="Kitchen"))
    await _point_at(scope, ana, slug, done["id"], by)
    assert (await _undo(scope, ana, slug, done))["kept"] == _kept(done, "referenced")
    assert len(await _locations(scope, ana, slug)) == 1


async def test_who_may_not_edit_cannot_drop_and_a_stale_undo_drops_nothing(
    engines, scope, team, stranger
):
    ana, slug = team["ana"], team["slug"]
    done = await _put(scope, ana, slug, ["1.1"], new=NewPlaceIn(name="Kitchen"))
    other = await add_member(engines[0], stranger.workspace_id, "u-ana-b", Role.OWNER)
    with pytest.raises(ForbiddenError):
        await _undo(scope, team["eve"], slug, done)
    with pytest.raises(NotFoundError):
        await _undo(scope, other, slug, done)
    # from their own project the id is simply not there
    async with scope(other) as s:
        theirs = (await projects_svc.create_project(s, other, ProjectIn(title="Theirs"))).slug
        await projects_svc.upsert_shots(s, other, theirs, [ShotIn(code="1.1", what="x")])
    async with scope(other) as s:
        out = await places.set_shot_locations(
            s,
            other,
            theirs,
            SetShotLocationsIn(items=[{"code": "1.1", "links": []}], drop=[done["id"]]),
        )
    assert out["kept"] == []

    await _put(scope, team["bob"], slug, ["1.1"], new=NewPlaceIn(name="Yard"), replace=True)
    with pytest.raises(StaleError):
        await _undo(scope, ana, slug, done)
    assert {x["name"] for x in await _locations(scope, ana, slug)} == {"Kitchen", "Yard"}


# ── A site taken off its last shot leaves the project ──────────────────────


async def _unlink(scope, who: Actor, slug: str, location_id: str, code: str = "1.1") -> dict:
    async with scope(who) as s:
        return await loc_svc.unlink_shot(s, who, slug, location_id, code)


async def _back(scope, who: Actor, slug: str, done: dict) -> dict:
    """«Undo» as the web sends it: no `drop`, the removed copy comes back by itself."""
    data = SetShotLocationsIn(items=done["previous"], expected=done["current"])
    async with scope(who) as s:
        return await places.set_shot_locations(s, who, slug, data)


def _gone(location: dict) -> list[dict]:
    return [{"id": location["id"], "name": location["name"]}]


async def test_unlinking_the_last_shot_drops_the_copy_and_undo_brings_it_back(scope, team):
    ana, bob, slug = team["ana"], team["bob"], team["slug"]
    place = await _create(scope, ana, notes="key under the mat", lat=43.4, lon=-3.8)
    loc = await _use(scope, ana, slug, place_id=place["id"])
    await _use(scope, ana, slug, "1.2", place_id=place["id"])

    first = await _unlink(scope, ana, slug, loc["id"], "1.2")
    assert first["dropped_sites"] == []  # still at 1.1
    (mine,) = await _list(scope, ana)

    done = await _unlink(scope, ana, slug, loc["id"])
    assert done["dropped_sites"] == _gone(loc)
    assert await _locations(scope, bob, slug) == []
    assert await _list(scope, ana) == [{**mine, "project_count": 0}]  # «My sites» untouched
    with pytest.raises(NotFoundError):  # a retry finds nothing to do
        await _unlink(scope, ana, slug, loc["id"])

    assert (await _back(scope, ana, slug, done))["changed"] == ["1.1"]
    (again,) = await _locations(scope, ana, slug)
    for key in ("id", "name", "notes", "lat", "lon", "timezone", "place_linked"):
        assert again[key] == loc[key]
    assert _at(again) == [("1.1", "primary")]
    assert (await _back(scope, ana, slug, done))["changed"] == []  # a retry adds nothing
    assert len(await _locations(scope, ana, slug)) == 1
    # the restored copy is as good as the first one: it leaves again
    assert (await _unlink(scope, ana, slug, loc["id"]))["dropped_sites"] == _gone(loc)


async def test_two_unlinks_at_once_still_drop_the_copy(scope, team):
    ana, slug = team["ana"], team["slug"]
    done = await _put(scope, ana, slug, ["1.1", "1.2"], new=NewPlaceIn(name="Kitchen"))
    out = await asyncio.gather(
        _unlink(scope, ana, slug, done["id"], "1.1"),
        _unlink(scope, ana, slug, done["id"], "1.2"),
    )
    assert sorted(len(x["dropped_sites"]) for x in out) == [0, 1]
    assert await _locations(scope, ana, slug) == []


async def test_a_replaced_copy_leaves_and_undo_restores_order_and_roles(scope, team):
    ana, slug = team["ana"], team["slug"]
    old = await _put(scope, ana, slug, ["1.1", "1.2"], new=NewPlaceIn(name="Kitchen"))
    await _use(scope, ana, slug, new=NewPlaceIn(name="Cellar"), role=LocationRole.ALTERNATIVE)
    before = {x["name"]: _at(x) for x in await _locations(scope, ana, slug)}

    done = await _put(scope, ana, slug, ["1.1"], new=NewPlaceIn(name="Yard"), replace=True)
    assert done["dropped_sites"] == []  # the kitchen is still at 1.2
    done2 = await _put(scope, ana, slug, ["1.2"], new=NewPlaceIn(name="Yard"), replace=True)
    assert done2["dropped_sites"] == [{"id": old["id"], "name": "Kitchen"}]
    again = await _put(scope, ana, slug, ["1.2"], new=NewPlaceIn(name="Yard"), replace=True)
    assert again["dropped_sites"] == [] and again["previous"] == []

    await _back(scope, ana, slug, done2)
    await _undo(scope, ana, slug, done)  # this one had created the yard
    assert {x["name"]: _at(x) for x in await _locations(scope, ana, slug)} == before
    assert [x["id"] for x in await _locations(scope, ana, slug) if x["name"] == "Kitchen"] == [
        old["id"]
    ]


@pytest.mark.parametrize("by", ["comment", "card", "photo", "proposal"])
async def test_a_copy_something_points_at_stays(scope, team, by):
    ana, slug = team["ana"], team["slug"]
    loc = await _use(scope, ana, slug, new=NewPlaceIn(name="Kitchen"))
    await _point_at(scope, ana, slug, loc["id"], by)
    assert (await _unlink(scope, ana, slug, loc["id"]))["dropped_sites"] == []
    assert len(await _locations(scope, ana, slug)) == 1


@pytest.mark.parametrize("why", ["edited", "theirs", "adopted", "place_changed"])
async def test_a_copy_stays_when_in_doubt(scope, team, why):
    ana, bob, slug = team["ana"], team["bob"], team["slug"]
    place = await _create(scope, ana)
    if why == "adopted":
        async with scope(ana) as s:
            await projects_svc.upsert_locations(s, ana, slug, [LocationIn(name="Kitchen")])
    loc = await _use(scope, ana, slug, place_id=place["id"])
    if why == "edited":
        async with scope(bob) as s:
            await loc_svc.update_location(s, bob, slug, loc["id"], loc_svc.LocationPatch(notes="n"))
    if why == "place_changed":  # an undo could not copy it again as it was
        async with scope(ana) as s:
            await places.update_place(s, ana, place["id"], PlacePatch(notes="later"))
    who = bob if why == "theirs" else ana
    assert (await _unlink(scope, who, slug, loc["id"]))["dropped_sites"] == []
    assert len(await _locations(scope, ana, slug)) == 1


async def test_only_the_actors_own_removal_can_be_brought_back(scope, team):
    ana, bob, slug = team["ana"], team["bob"], team["slug"]
    loc = await _use(scope, ana, slug, new=NewPlaceIn(name="Kitchen"))
    done = await _unlink(scope, ana, slug, loc["id"])
    with pytest.raises(NotFoundError):
        await _back(scope, bob, slug, done)
    (place,) = await _list(scope, ana)
    async with scope(ana) as s:
        await places.update_place(s, ana, place["id"], PlacePatch(notes="private, later"))
    with pytest.raises(StaleError):
        await _back(scope, ana, slug, done)
    assert await _locations(scope, ana, slug) == []

    # a copy a person deleted outright does not come back through an undo
    other = await _put(scope, ana, slug, ["1.2"], new=NewPlaceIn(name="Yard"))
    async with scope(ana) as s:
        await loc_svc.delete_location(s, ana, slug, other["id"])
    with pytest.raises(NotFoundError):
        data = SetShotLocationsIn(items=other["current"])
        async with scope(ana) as s:
            await places.set_shot_locations(s, ana, slug, data)
