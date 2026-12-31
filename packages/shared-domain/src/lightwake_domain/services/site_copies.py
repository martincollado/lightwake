# SPDX-License-Identifier: AGPL-3.0-or-later
"""The project copies of a member's own places (ADR-057): when one may leave the project, and the
links of shots to locations. Apart so that `locations` and `places` can both use it.

A copy leaves only if the actor made it from one of their own places and nobody has done anything
with it since. When in doubt it stays. The place itself («My sites») is never touched.
"""

from datetime import datetime
import json
from typing import Any
import uuid

from sqlalchemy import Text, cast, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.auth import Actor
from lightwake_domain.enums import LocationRole, ProposalStatus
from lightwake_domain.persistence.models import (
    Asset,
    AuditEntry,
    CanvasNode,
    CommentThread,
    Location,
    Place,
    Project,
    Proposal,
    ShotLocation,
)
from lightwake_domain.services import access
from lightwake_domain.services.common import audit

#: what a project location copies from the place it is made from
COPIED = (
    "name",
    "setting",
    "map_query",
    "lat",
    "lon",
    "timezone",
    "access",
    "tide_station",
    "notes",
)


async def links(
    session: AsyncSession, shot_ids: list[uuid.UUID]
) -> dict[uuid.UUID, list[uuid.UUID]]:
    """The location ids of each shot, in order."""
    out: dict[uuid.UUID, list[uuid.UUID]] = {shot_id: [] for shot_id in shot_ids}
    rows = await session.execute(
        select(ShotLocation.shot_id, ShotLocation.location_id)
        .where(ShotLocation.shot_id.in_(shot_ids))
        .order_by(ShotLocation.order, ShotLocation.location_id)
    )
    for shot_id, location_id in rows:
        out[shot_id].append(location_id)
    return out


def role_at(position: int) -> LocationRole:
    return LocationRole.PRIMARY if position == 0 else LocationRole.ALTERNATIVE


def shot_links(code: str, location_ids: list[uuid.UUID]) -> dict[str, Any]:
    out = [{"location_id": str(x), "role": role_at(i)} for i, x in enumerate(location_ids)]
    return {"code": code, "links": out}


async def drop_unused(
    session: AsyncSession, actor: Actor, project: Project, location_ids: list[uuid.UUID]
) -> list[dict[str, str]]:
    """After a person takes sites off shots: removes those that are now copies nobody uses, and
    says which. Unlike the explicit `drop` of an undo, the copy must also still equal its place,
    because an undo re-creates it from there. The caller holds the project row lock."""
    out = []
    for location_id in location_ids:
        loc = await session.get(Location, location_id, populate_existing=True)
        if loc is None or not await _matches_place(session, loc):
            continue
        name = loc.name
        if await drop(session, actor, project, location_id) is None:
            out.append({"id": str(location_id), "name": name})
    return out


async def _matches_place(session: AsyncSession, loc: Location) -> bool:
    if loc.place_id is None or not loc.public or loc.external_key is not None:
        return False
    place = await session.get(Place, loc.place_id, populate_existing=True)
    return place is not None and all(getattr(loc, k) == getattr(place, k) for k in COPIED)


async def removal(
    session: AsyncSession, actor: Actor, project: Project, location_id: uuid.UUID
) -> tuple[str, datetime] | None:
    """Name and moment of `drop` having removed this location from this project for this actor."""
    entries = await session.execute(
        select(AuditEntry.actor, AuditEntry.detail, AuditEntry.at)
        .where(
            AuditEntry.workspace_id == actor.workspace_id,
            AuditEntry.action == "location.deleted",
            AuditEntry.target == project.slug,
            AuditEntry.detail["location_id"].astext == str(location_id),
        )
        .order_by(AuditEntry.at.desc())
    )
    for who, detail, at in entries:
        if who.split(":", 1)[-1] == actor.user_id:
            return detail["names"], at
    return None


async def drop(
    session: AsyncSession, actor: Actor, project: Project, location_id: uuid.UUID
) -> str | None:
    """Removes the copy the actor made from one of their places, if nobody has done anything with
    it. None = the project has no such location now; else why it stays. When in doubt it stays."""
    # locked first: a new link or card waits on this row, so what is counted below stays true
    loc = (
        await session.execute(
            select(Location)
            .where(Location.id == location_id, Location.project_id == project.id)
            .with_for_update()
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()
    if loc is None:
        return None
    if not await _copied_by(session, actor, loc):
        return "not_created"
    if loc.updated_at != loc.created_at:
        return "edited"
    if await session.scalar(
        select(func.count()).select_from(ShotLocation).where(ShotLocation.location_id == loc.id)
    ):
        return "linked"
    if await _referenced(session, project, loc):
        return "referenced"
    name = loc.name
    await session.delete(loc)
    await session.flush()
    # the id is what lets «Undo» bring this very copy back (`removal`)
    audit(session, actor, "location.deleted", project.slug, names=name, location_id=location_id)
    await live.emit(session, project.id, live.LOCATIONS, None, actor)
    return None


async def _copied_by(session: AsyncSession, actor: Actor, loc: Location) -> bool:
    """True when the actor made this location by copying one of their own places. `place_id` alone
    does not say so (a location that already existed gets it too): the audit entry does."""
    owner = await access.member_id(session, actor)
    if owner is None or loc.place_id is None:
        return False
    mine = await session.scalar(
        select(Place.id).where(
            Place.id == loc.place_id,
            Place.workspace_id == actor.workspace_id,
            Place.owner_member_id == owner,
        )
    )
    if mine is None:
        return False
    made_by = await session.scalars(
        select(AuditEntry.actor).where(
            AuditEntry.workspace_id == actor.workspace_id,
            AuditEntry.action == "location.created",
            AuditEntry.detail["location_id"].astext == str(loc.id),
        )
    )
    return any(who.split(":", 1)[-1] == actor.user_id for who in made_by)


async def _referenced(session: AsyncSession, project: Project, loc: Location) -> bool:
    """Anything but a shot that points at the location: a canvas card, a comment thread (archived
    ones too), a scouting photo, or a pending proposal that names it."""
    if await session.scalar(
        select(func.count()).select_from(CanvasNode).where(CanvasNode.location_id == loc.id)
    ):
        return True
    if await session.scalar(
        select(func.count())
        .select_from(CommentThread)
        .where(
            CommentThread.project_id == project.id,
            CommentThread.anchor_kind == "location",
            CommentThread.target_id == loc.id,
        )
    ):
        return True
    if await session.scalar(
        select(func.count())
        .select_from(Asset)
        .where(
            Asset.project_id == project.id,
            func.strpos(cast(Asset.exif, Text), str(loc.id)) > 0,
        )
    ):
        return True
    proposals = await session.scalars(
        select(Proposal.changes).where(
            Proposal.project_id == project.id, Proposal.status == ProposalStatus.PENDING
        )
    )
    quoted = json.dumps(loc.name, ensure_ascii=False)
    return any(quoted in json.dumps(changes, ensure_ascii=False) for changes in proposals)
