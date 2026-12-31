# SPDX-License-Identifier: AGPL-3.0-or-later
"""A member's own places (ADR-057) and putting one at a shot. Thin over the services."""

from fastapi import APIRouter

from lightwake_api.deps import CurrentActor, Db
from lightwake_domain.schemas import (
    PlaceIn,
    PlacePatch,
    SetShotLocationsIn,
    UsePlaceIn,
    UsePlaceOnShotsIn,
)
from lightwake_domain.services import places as svc

router = APIRouter(prefix="/v1", tags=["places"])


@router.get("/places")
async def list_places(actor: CurrentActor, db: Db) -> list[dict]:
    """Your places only, by name."""
    return await svc.list_places(db, actor)


@router.post("/places", status_code=201)
async def create_place(data: PlaceIn, actor: CurrentActor, db: Db) -> dict:
    """A repeated name (any case) is a 409."""
    return await svc.create_place(db, actor, data)


@router.patch("/places/{place_id}")
async def update_place(place_id: str, data: PlacePatch, actor: CurrentActor, db: Db) -> dict:
    """Absent keeps, null clears. The copies in projects do not change."""
    return await svc.update_place(db, actor, place_id, data)


@router.delete("/places/{place_id}")
async def delete_place(place_id: str, actor: CurrentActor, db: Db) -> dict:
    """The copies in projects stay."""
    return (await svc.delete_place(db, actor, place_id)).to_dict()


# declared before the one-shot route, so `{code}` can never take «place» for a code
@router.put("/projects/{ref}/shots/place")
async def use_place_on_shots(
    ref: str, data: UsePlaceOnShotsIn, actor: CurrentActor, db: Db
) -> dict:
    """The same site for many shots, all or nothing (project editor or above)."""
    return await svc.use_place_on_shots(db, actor, ref, data.codes, data)


@router.put("/projects/{ref}/shots/locations")
async def set_shot_locations(
    ref: str, data: SetShotLocationsIn, actor: CurrentActor, db: Db
) -> dict:
    """Exact locations for some shots, all or nothing: undoes a bulk use."""
    return await svc.set_shot_locations(db, actor, ref, data)


@router.put("/projects/{ref}/shots/{code}/place")
async def use_place_on_shot(
    ref: str, code: str, data: UsePlaceIn, actor: CurrentActor, db: Db
) -> dict:
    """Put one of your places, or a new one, at a shot (project editor or above)."""
    return await svc.use_place_on_shot(db, actor, ref, code, data)
