# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Normativa de dron (Aerset)» of a location (ADR-047, lightwake-private-history#49).

Asks Aerset's drone briefing from the server, through an injected `Transport` (the pattern of
`services.weather`): nothing here opens a socket. Only when the workspace has the `aerset`
integration switched on and the instance has `DRONES_NETWORK_ENABLED`; only the location's
coordinates and a date travel (`drone_briefing.build_request`).

Every answer spends one briefing of the studio's monthly Aerset allowance, so:

- the answer is kept per workspace (`drone_briefings`) and shown as current for
  `drone_briefing.FRESH_HOURS`; a page view inside that window costs nothing;
- only someone who can edit spends it (an editor opens the sheet, or presses «Actualizar»); a
  viewer reads what is stored, or is told nobody has consulted it yet (`not_consulted`);
- nothing refreshes in the background, and a failed or refused answer is never stored.
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import drone_briefing as db_
from lightwake_domain.ai.transport import ProviderError, Transport, no_network
from lightwake_domain.auth import Actor, rank
from lightwake_domain.enums import Role
from lightwake_domain.errors import NotFoundError
from lightwake_domain.integrations import DRONES_BRIEFING, Network
from lightwake_domain.persistence.models import DroneBriefing, Location
from lightwake_domain.services import access, integrations, provider_keys
from lightwake_domain.services.common import get_project
from lightwake_domain.services.provider_keys import SecretsKey
from lightwake_domain.services.weather import shoot_dates

INTEGRATION = "aerset"


@dataclass(frozen=True)
class DroneSource:
    """How to reach Aerset. The defaults are the safe ones: no network."""

    transport: Transport = no_network
    network_enabled: bool = False
    base_url: str = "https://api.aerset.com"
    secrets_key: SecretsKey = ""
    managed: Collection[str] = ()


def _now() -> datetime:
    return datetime.now(UTC)


async def enabled(session: AsyncSession, actor: Actor, source: DroneSource) -> bool:
    """The workspace has the capability AND the instance lets it leave."""
    networks = {Network.DRONES} if source.network_enabled else set()
    caps = await integrations.active_capabilities(
        session, actor, managed=source.managed, networks=networks
    )
    return DRONES_BRIEFING in caps


async def _stored(
    session: AsyncSession, actor: Actor, lat_e4: int, lon_e4: int, on: date
) -> DroneBriefing | None:
    return (
        await session.execute(
            select(DroneBriefing).where(
                DroneBriefing.workspace_id == actor.workspace_id,
                DroneBriefing.lat_e4 == lat_e4,
                DroneBriefing.lon_e4 == lon_e4,
                DroneBriefing.on_date == on,
            )
        )
    ).scalar_one_or_none()


async def _store(
    session: AsyncSession,
    actor: Actor,
    lat_e4: int,
    lon_e4: int,
    on: date,
    view: dict[str, Any],
    now: datetime,
) -> None:
    values = {
        "id": uuid.uuid4(),
        "workspace_id": actor.workspace_id,
        "lat_e4": lat_e4,
        "lon_e4": lon_e4,
        "on_date": on,
        "fetched_at": now,
        "payload": view,
    }
    stmt = insert(DroneBriefing).values(**values)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=["workspace_id", "lat_e4", "lon_e4", "on_date"],
            set_={"fetched_at": now, "payload": view, "updated_at": now},
        )
    )


async def ask_aerset(
    session: AsyncSession, actor: Actor, source: DroneSource, lat: float, lon: float, on: date
) -> tuple[str, dict[str, Any] | None]:
    """One call to Aerset: (`"ok"`, view) or (reason, None). Never raises for the provider."""
    key = await provider_keys.load_for_adapter(
        session, actor, INTEGRATION, secrets_key=source.secrets_key
    )
    request = db_.build_request(source.base_url, key, lat, lon, on)
    try:
        response = await source.transport(request)
    except ProviderError:
        return db_.UNAVAILABLE, None
    if not response.ok:
        return db_.refusal_reason(response), None
    try:
        raw = response.json()
    except ProviderError:
        return db_.UNAVAILABLE, None
    if not isinstance(raw, dict):
        return db_.UNAVAILABLE, None
    view = db_.view(raw)
    if not db_.any_available(view):
        return db_.UNAVAILABLE, None
    return "ok", view


def _out(
    status: str,
    *,
    loc: Location | None = None,
    day: date | None = None,
    default_today: bool = False,
    can_refresh: bool = False,
    row: DroneBriefing | None = None,
    view: dict[str, Any] | None = None,
    fetched_at: datetime | None = None,
    stale: bool = False,
) -> dict[str, Any]:
    stamp = fetched_at or (row.fetched_at if row else None)
    return {
        "status": status,
        "location": loc.name if loc else None,
        "date": day.isoformat() if day else None,
        # no shoot date and none asked: the briefing is for today, and the sheet says so
        "date_is_today_default": default_today,
        "can_refresh": can_refresh,
        "stale": stale,
        "fetched_at": stamp.isoformat() if stamp else None,
        "briefing": view if view is not None else (row.payload if row else None),
    }


async def location_briefing(
    session: AsyncSession,
    actor: Actor,
    ref: str | uuid.UUID,
    location_id: uuid.UUID,
    source: DroneSource,
    *,
    on: date | None = None,
    refresh: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """The briefing of one location on one day (default: the next shoot day, else today)."""
    actor.read()
    now = now or _now()
    # Refreshing spends the studio's allowance: a write of the PROJECT (ADR-038 §1), so a project
    # viewer is refused even when they edit the workspace.
    project = await get_project(session, actor, ref, Role.EDITOR if refresh else Role.VIEWER)
    loc = (
        await session.execute(
            select(Location).where(Location.id == location_id, Location.project_id == project.id)
        )
    ).scalar_one_or_none()
    if loc is None:
        raise NotFoundError("location not found", id=str(location_id))
    if not await enabled(session, actor, source):
        return _out(db_.NOT_ENABLED, loc=loc)
    if loc.lat is None or loc.lon is None:
        return _out(db_.NO_COORDINATES, loc=loc)

    today = now.astimezone(ZoneInfo(loc.timezone)).date()
    upcoming = next((d for d in shoot_dates(project) if d >= today), None)
    day = on or upcoming or today
    default_today = on is None and upcoming is None
    if reason := db_.date_reason(day, today):
        return _out(reason, loc=loc, day=day, default_today=default_today)

    lat, lon = db_.round_coord(float(loc.lat)), db_.round_coord(float(loc.lon))
    lat_e4, lon_e4 = round(lat * 10_000), round(lon * 10_000)
    effective = await access.project_role(session, actor, project.id)
    can_spend = effective is not None and rank(effective) >= rank(Role.EDITOR)
    row = await _stored(session, actor, lat_e4, lon_e4, day)
    fresh = row is not None and now - row.fetched_at < timedelta(hours=db_.FRESH_HOURS)
    common: dict[str, Any] = {
        "loc": loc,
        "day": day,
        "default_today": default_today,
        "can_refresh": can_spend,
    }

    if row is not None and fresh and not refresh:
        return _out("ok", row=row, **common)
    if not can_spend:
        # a viewer never spends the studio's allowance: what is stored, or «not consulted yet»
        if row is not None:
            return _out("ok", row=row, stale=True, **common)
        return _out(db_.NOT_CONSULTED, **common)

    status, view = await ask_aerset(session, actor, source, lat, lon, day)
    if status != "ok" or view is None:
        return _out(status, **common)
    await _store(session, actor, lat_e4, lon_e4, day, view, now)
    return _out("ok", view=view, fetched_at=now, **common)
