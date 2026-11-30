# SPDX-License-Identifier: AGPL-3.0-or-later
"""Per-row location writes the web uses: create, patch (rename included), delete with the
automatic snapshot, and link or unlink a shot keeping «first is primary, the rest plan B».
Real PostgreSQL through the app role (RLS on)."""

from dataclasses import replace
from decimal import Decimal

import pytest

from lightwake_domain.enums import LocationRole, Role
from lightwake_domain.errors import ConflictError, ForbiddenError, NotFoundError, ValidationError
from lightwake_domain.schemas import LocationIn, PartIn, ProjectIn, ShotIn
from lightwake_domain.services import locations as svc
from lightwake_domain.services import projects as projects_svc


async def _seed(s, owner):
    p = await projects_svc.create_project(s, owner, ProjectIn(title="Sitios"))
    await projects_svc.upsert_parts(s, owner, p.slug, [PartIn(order=1, name="Uno")])
    await projects_svc.upsert_shots(
        s,
        owner,
        p.slug,
        [
            ShotIn(code="1.1", what="A", locations=["Plaza", "Muelle"]),
            ShotIn(code="1.2", what="B"),
        ],
    )
    return p.slug


def _roles(loc: dict) -> dict[str, str]:
    return {s["code"]: s["role"] for s in loc["shots"]}


async def test_create_returns_the_sheet_and_rejects_a_repeated_name(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        made = await svc.create_location(
            s, owner, slug, LocationIn(name="Faro", lat=Decimal("43.77"), lon=Decimal("-3.79"))
        )
        assert made["name"] == "Faro"
        assert made["reality"] == "to_check"  # nothing is known until somebody checks a shot
        assert made["lat"] == pytest.approx(43.77)
        assert made["timezone"] == "Europe/Madrid"
        with pytest.raises(ConflictError):
            await svc.create_location(s, owner, slug, LocationIn(name="Faro"))


async def test_create_validates_pair_and_timezone(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        with pytest.raises(ValidationError):
            await svc.create_location(s, owner, slug, LocationIn(name="Mitad", lat=Decimal("43")))
        with pytest.raises(ValidationError):
            await svc.create_location(s, owner, slug, LocationIn(name="Tz", timezone="Mars/Base"))


async def test_patch_renames_by_id_and_keeps_the_shots(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        plaza = await svc.get_location(s, owner, slug, "plaza")
        out = await svc.update_location(
            s, owner, slug, plaza["id"], svc.LocationPatch(name="Plaza Nueva", access="Libre")
        )
        assert out["id"] == plaza["id"]
        assert out["slug"] == "plaza-nueva"
        assert out["access"] == "Libre"
        assert [x["code"] for x in out["shots"]] == ["1.1"]
        names = [x["name"] for x in await svc.list_locations(s, owner, slug)]
        assert sorted(names) == ["Muelle", "Plaza Nueva"]  # renamed, not duplicated


async def test_patch_absent_keeps_null_clears_and_checks(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        loc = await svc.create_location(
            s,
            owner,
            slug,
            LocationIn(name="Faro", lat=Decimal("43.7"), lon=Decimal("-3.8"), notes="x"),
        )
        out = await svc.update_location(s, owner, slug, loc["id"], svc.LocationPatch(public=False))
        assert out["notes"] == "x" and out["lat"] is not None and out["public"] is False
        out = await svc.update_location(
            s, owner, slug, loc["id"], svc.LocationPatch(notes=None, lat=None, lon=None)
        )
        assert out["notes"] is None and out["lat"] is None and out["lon"] is None
        with pytest.raises(ValidationError):  # only one of the pair
            await svc.update_location(
                s, owner, slug, loc["id"], svc.LocationPatch(lat=Decimal("1"))
            )
        with pytest.raises(ValidationError):
            await svc.update_location(s, owner, slug, loc["id"], svc.LocationPatch(name=None))
        with pytest.raises(ConflictError):  # another place already has this name
            await svc.update_location(s, owner, slug, loc["id"], svc.LocationPatch(name="Plaza"))
        with pytest.raises(ValidationError):
            await svc.update_location(
                s, owner, slug, loc["id"], svc.LocationPatch(timezone="Nope/Zone")
            )


async def test_link_primary_demotes_the_first_and_unlink_promotes(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        faro = await svc.create_location(s, owner, slug, LocationIn(name="Faro"))
        out = await svc.link_shot(s, owner, slug, faro["id"], "1.1", LocationRole.PRIMARY)
        assert _roles(out) == {"1.1": "primary"}
        plaza = await svc.get_location(s, owner, slug, "plaza")
        assert _roles(plaza) == {"1.1": "alternative"}  # moved to plan B
        out = await svc.unlink_shot(s, owner, slug, faro["id"], "1.1")
        assert out["shots"] == []
        plaza = await svc.get_location(s, owner, slug, "plaza")
        assert _roles(plaza) == {"1.1": "primary"}  # promoted again


async def test_link_alternative_on_a_shot_without_places_is_primary_and_relink_moves(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        faro = await svc.create_location(s, owner, slug, LocationIn(name="Faro"))
        out = await svc.link_shot(s, owner, slug, faro["id"], "1.2", LocationRole.ALTERNATIVE)
        assert _roles(out) == {"1.2": "primary"}
        out = await svc.link_shot(s, owner, slug, faro["id"], "1.1", LocationRole.ALTERNATIVE)
        assert _roles(out) == {"1.2": "primary", "1.1": "alternative"}
        again = await svc.link_shot(s, owner, slug, faro["id"], "1.1", LocationRole.PRIMARY)
        assert _roles(again)["1.1"] == "primary"  # same link moved, no duplicate
        assert len(again["shots"]) == 2


async def test_unlink_a_shot_that_is_not_there_and_unknown_shot(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        faro = await svc.create_location(s, owner, slug, LocationIn(name="Faro"))
        with pytest.raises(NotFoundError):
            await svc.unlink_shot(s, owner, slug, faro["id"], "1.1")
        with pytest.raises(NotFoundError):
            await svc.link_shot(s, owner, slug, faro["id"], "9.9")
        with pytest.raises(NotFoundError):
            await svc.link_shot(s, owner, slug, "nope", "1.1")


async def test_delete_takes_a_snapshot_and_detaches(scope, owner):
    async with scope(owner) as s:
        slug = await _seed(s, owner)
        result = await svc.delete_location(s, owner, slug, "plaza")
        assert result.snapshot_id is not None
        assert result.cascade["shots_detached"] == 1
        left = await svc.list_locations(s, owner, slug)
        assert [x["name"] for x in left] == ["Muelle"]
        assert _roles(left[0]) == {"1.1": "primary"}  # the remaining place is the primary now


async def test_viewer_cannot_write_and_a_stranger_sees_nothing(scope, owner, stranger):
    viewer = replace(owner, role=Role.VIEWER)
    async with scope(owner) as s:
        slug = await _seed(s, owner)
    async with scope(viewer) as s:
        with pytest.raises(ForbiddenError):
            await svc.create_location(s, viewer, slug, LocationIn(name="Faro"))
        with pytest.raises(ForbiddenError):
            await svc.delete_location(s, viewer, slug, "plaza")
        with pytest.raises(ForbiddenError):
            await svc.link_shot(s, viewer, slug, "plaza", "1.2")
    async with scope(stranger) as s:
        with pytest.raises(NotFoundError):
            await svc.update_location(s, stranger, slug, "plaza", svc.LocationPatch(public=False))
