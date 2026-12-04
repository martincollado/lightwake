# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tides for the shoot: cache, provider calls behind an injected transport, and the views.

The source is the IHM tide-table service (ADR-037, `lightwake_domain.tides`). Like the weather
service, nothing here opens a socket by itself: the call goes through a `Transport`, and the
default `TideSource` refuses and has the network off, so a caller that wires nothing reads the
cache only. Without a cached figure the answer is the honest «compruébalo» (`unconfigured`);
a provider that fails is `unavailable`, never an exception and never a made-up figure.

The cache (`tide_cache`) is instance-level and holds the provider's own values: one row per port
and UTC day (a published table does not change, so a row stays valid for weeks), plus the port
list. Local days, extremes in local time and the state at a shot's time are computed on read.
"""

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any, Literal
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import func, select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import tides as model
from lightwake_domain.ai.transport import ProviderError, Transport, no_network
from lightwake_domain.auth import Actor
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.messages import t
from lightwake_domain.persistence.models import Location, Project, TideCache, Workspace
from lightwake_domain.services import access
from lightwake_domain.services import locations as locations_svc
from lightwake_domain.services import weather as weather_svc
from lightwake_domain.services.common import get_project

MAX_DAYS = 31
#: Shoot days ahead whose tides `refresh_tides` keeps warm (the tide tables reach much further;
#: this only bounds the background work to the days a crew is preparing).
REFRESH_DAYS = 16
#: A cached day or port list is refetched after this (the provider publishes yearly tables).
CACHE_TTL = timedelta(days=30)
#: The port list lives in the same table as one more row.
PORTS_STATION = "*"
PORTS_DAY = date(2000, 1, 1)
#: The only provider wired. A workspace can leave it unset (the instance default) or name it.
SUPPORTED_PROVIDERS = frozenset({model.PROVIDER})
DEFAULT_USER_AGENT = "lightwake/0.1 (self-hosted tide lookup)"

Reason = Literal["offline", "unavailable", "no_data"]


@dataclass
class RequestMemo:
    """What one request (or job) already learned: the provider is never asked twice, and once it
    has failed no further call is attempted."""

    days: dict[tuple[str, date], list[model.Extreme] | None] = field(default_factory=dict)
    ports: list[model.Station] | None = None
    provider_down: bool = False


@dataclass(frozen=True)
class TideSource:
    """How to reach the provider. The defaults are the safe ones: no network, cache only."""

    transport: Transport = no_network
    network_enabled: bool = False
    base_url: str = model.BASE_URL
    user_agent: str = DEFAULT_USER_AGENT
    memo: RequestMemo = field(default_factory=RequestMemo)


def _now() -> datetime:
    return datetime.now(UTC)


# ── Cache ───────────────────────────────────────────────────────────────────


async def _read(session: AsyncSession, station: str, day: date) -> TideCache | None:
    return (
        await session.execute(
            select(TideCache).where(
                TideCache.provider == model.PROVIDER,
                TideCache.station == station,
                TideCache.day == day,
            )
        )
    ).scalar_one_or_none()


async def _write(
    session: AsyncSession, station: str, day: date, payload: dict[str, Any], now: datetime
) -> None:
    values = {
        "provider": model.PROVIDER,
        "station": station,
        "day": day,
        "fetched_at": now,
        "payload": payload,
    }
    stmt = insert(TideCache).values(**values)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=["provider", "station", "day"],
            set_={"fetched_at": now, "payload": payload, "updated_at": datetime.now(UTC)},
        )
    )


async def _fetch(source: TideSource, request: Any) -> Any:
    try:
        response = await source.transport(request)
    except ProviderError as exc:
        raise ProviderError("tide provider unavailable") from exc
    if not response.ok:
        raise ProviderError("tide provider answered an error", status=response.status)
    return response


# ── Lookups ─────────────────────────────────────────────────────────────────


async def get_ports(
    session: AsyncSession, source: TideSource, now: datetime
) -> tuple[list[model.Station] | None, Reason | None]:
    """The port list: fresh cache, else the provider (when allowed), else whatever cache there
    is (the list of ports is static, so an old copy is still right)."""
    if source.memo.ports is not None:
        return source.memo.ports, None
    row = await _read(session, PORTS_STATION, PORTS_DAY)
    cached: list[model.Station] | None = None
    if row is not None:
        try:
            cached = model.ports_from_payload(row.payload)
        except KeyError, TypeError, ValueError:
            cached = None  # a corrupt row is a miss: the cache is recomputable
    if cached and row is not None and now - row.fetched_at < CACHE_TTL:
        source.memo.ports = cached
        return cached, None
    if not source.network_enabled:
        return cached, None if cached else "offline"
    if source.memo.provider_down:
        return cached, None if cached else "unavailable"
    try:
        response = await _fetch(
            source,
            model.build_ports_request(base_url=source.base_url, user_agent=source.user_agent),
        )
        ports = model.parse_ports(response.json())
    except ProviderError:
        source.memo.provider_down = True
        return cached, None if cached else "unavailable"
    await _write(session, PORTS_STATION, PORTS_DAY, model.ports_to_payload(ports), now)
    source.memo.ports = ports
    return ports, None


async def get_day(
    session: AsyncSession, source: TideSource, station_id: str, day: date, now: datetime
) -> tuple[list[model.Extreme] | None, Reason | None]:
    """One port, one UTC day. `(None, reason)` when there is no figure and why."""
    key = (station_id, day)
    if key in source.memo.days:
        got = source.memo.days[key]
        return got, None if got is not None else "no_data"
    row = await _read(session, station_id, day)
    cached: list[model.Extreme] | None = None
    if row is not None:
        try:
            cached = model.day_from_payload(row.payload)
        except KeyError, TypeError, ValueError:
            cached = None
    if cached is not None and row is not None and now - row.fetched_at < CACHE_TTL:
        source.memo.days[key] = cached
        return cached, None
    reason: Reason
    if not source.network_enabled:
        reason = "offline"
    elif source.memo.provider_down:
        reason = "unavailable"
    else:
        try:
            response = await _fetch(
                source,
                model.build_day_request(
                    station_id, day, base_url=source.base_url, user_agent=source.user_agent
                ),
            )
            if model.is_no_data(response.body):
                source.memo.days[key] = None
                return None, "no_data"
            fresh = model.parse_day(response.json(), station_id=station_id, day=day)
        except ProviderError:
            source.memo.provider_down = True
            reason = "unavailable"
        else:
            await _write(session, station_id, day, model.day_to_payload(fresh), now)
            source.memo.days[key] = fresh
            return fresh, None
    if cached is not None:  # an old table is still the table: serve it
        source.memo.days[key] = cached
        return cached, None
    return None, reason


@dataclass(frozen=True)
class Resolved:
    station: model.Station | None
    km: float | None
    match: str | None  # "assigned" | "nearest"
    problem: str | None  # why there is no station


async def resolve(
    session: AsyncSession, source: TideSource, loc: Location, now: datetime
) -> Resolved:
    ports, reason = await get_ports(session, source, now)
    if ports is None:
        return Resolved(None, None, None, reason)
    if loc.tide_station:
        found = model.match_assigned(loc.tide_station, ports)
        if found is None:
            return Resolved(None, None, None, "unknown_station")
        km = (
            model.distance_km(float(loc.lat), float(loc.lon), found.lat, found.lon)
            if loc.lat is not None and loc.lon is not None
            else None
        )
        return Resolved(found, km, "assigned", None)
    if loc.lat is None or loc.lon is None:
        return Resolved(None, None, None, "no_coordinates")
    near = model.nearest(float(loc.lat), float(loc.lon), ports)
    if near is None:
        return Resolved(None, None, None, "no_port_nearby")
    return Resolved(near[0], near[1], "nearest", None)


def _station_out(r: Resolved) -> dict[str, Any] | None:
    if r.station is None:
        return None
    return {
        "id": r.station.id,
        "name": r.station.name,
        "match": r.match,
        "distance_km": round(r.km, 1) if r.km is not None else None,
    }


def source_out() -> dict[str, Any]:
    return {
        "provider": model.PROVIDER,
        "label": model.SOURCE_LABEL,
        "kind": "prediction",
        "official": True,
        "attribution": model.ATTRIBUTION,
        "heights": "metres above the port's table datum, not mean sea level",
    }


_PROBLEM_STATUS = {
    "offline": "unconfigured",
    "unavailable": "unavailable",
    "no_data": "no_data",
    "unknown_station": "unknown_station",
    "no_coordinates": "no_coordinates",
    "no_port_nearby": "no_port_nearby",
}


async def _collect(
    session: AsyncSession,
    source: TideSource,
    station: model.Station,
    days: Iterable[date],
    now: datetime,
) -> tuple[dict[date, list[model.Extreme]], Reason | None]:
    got: dict[date, list[model.Extreme]] = {}
    reason: Reason | None = None
    for d in sorted(set(days)):
        extremes, why = await get_day(session, source, station.id, d, now)
        if extremes is None:
            reason = reason or why
        else:
            got[d] = extremes
    return got, reason


async def location_tides(
    session: AsyncSession,
    source: TideSource,
    loc: Location,
    start: date,
    end: date,
    now: datetime,
) -> dict[str, Any]:
    """The extremes of a location for each LOCAL day from `start` to `end`.

    `status` is `ok` when at least one day has a figure; a day whose tables are incomplete is
    `no_data` and carries no extremes. Every other status means no figure at all.
    """
    resolved = await resolve(session, source, loc, now)
    out: dict[str, Any] = {
        "status": _PROBLEM_STATUS.get(resolved.problem or "", "unconfigured"),
        "station": _station_out(resolved),
        "source": source_out(),
        "timezone": loc.timezone,
        "days": [],
    }
    if resolved.station is None:
        return out
    windows = {
        start + timedelta(days=i): model.day_window(start + timedelta(days=i), loc.timezone)
        for i in range((end - start).days + 1)
    }
    needed = {d for w in windows.values() for d in model.utc_days(*w)}
    got, reason = await _collect(session, source, resolved.station, needed, now)
    flat = [e for ex in got.values() for e in ex]
    for d, (s, e) in windows.items():
        ok = all(x in got for x in model.utc_days(s, e))
        extremes = model.in_window(flat, s, e) if ok else []
        out["days"].append(
            {
                "date": d.isoformat(),
                "status": "ok" if ok else "no_data",
                "extremes": [model.extreme_out(x, loc.timezone) for x in extremes],
            }
        )
    if any(d["status"] == "ok" for d in out["days"]):
        out["status"] = "ok"
    else:
        out["status"] = _PROBLEM_STATUS.get(reason or "no_data", "no_data")
    return out


async def tide_at(
    session: AsyncSession,
    source: TideSource,
    loc: Location,
    at: datetime,
    now: datetime,
) -> dict[str, Any]:
    """Rising or falling, and the approximate height, at one instant (a shot's planned time)."""
    resolved = await resolve(session, source, loc, now)
    out: dict[str, Any] = {
        "status": _PROBLEM_STATUS.get(resolved.problem or "", "unconfigured"),
        "station": _station_out(resolved),
        "source": source_out(),
    }
    if resolved.station is None:
        return out
    day = at.astimezone(UTC).date()
    got, reason = await _collect(
        session,
        source,
        resolved.station,
        [day - timedelta(days=1), day, day + timedelta(days=1)],
        now,
    )
    state = model.state_at([e for ex in got.values() for e in ex], at)
    if state is None:
        return {**out, "status": _PROBLEM_STATUS.get(reason or "no_data", "no_data")}
    return {**out, "status": "ok", **model.state_out(state, loc.timezone)}


# ── Workspace switch ────────────────────────────────────────────────────────


async def provider_enabled(session: AsyncSession, actor: Actor) -> bool:
    """The workspace's `tides.provider`: unset means the instance's source, `ihm` names it, and
    any other value is a provider this version does not have (so: «compruébalo»)."""
    ws = await session.get(Workspace, actor.workspace_id)
    stored = ((ws.settings if ws else None) or {}).get("tide_source") or {}
    provider = stored.get("provider") if isinstance(stored, dict) else None
    return provider is None or provider in SUPPORTED_PROVIDERS


# ── The MCP tool and API view ───────────────────────────────────────────────


async def tides(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    location: str,
    start: date,
    end: date,
    locale: str = "es",
    source: TideSource | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    actor.read()
    if end < start:
        raise ValidationError("end is before start", start=str(start), end=str(end))
    if (end - start).days >= MAX_DAYS:
        raise ValidationError("range too long", max_days=MAX_DAYS)
    project = await get_project(session, actor, ref)
    loc = (
        await session.execute(
            select(Location).where(
                Location.project_id == project.id,
                func.lower(Location.name) == location.lower(),
            )
        )
    ).scalar_one_or_none()
    if loc is None:
        raise NotFoundError("location not found", name=location)
    return await _view(session, actor, loc, start, end, locale, source, now)


async def location_tides_view(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    key: str,
    on: date | None = None,
    locale: str = "es",
    source: TideSource | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """The same answer as the MCP tool for ONE local day of a location named by id or slug (the
    site sheet). `on` defaults to today in the place's zone. Nothing is invented: every state that
    is not `ok` says «compruébalo» through `check_it` and `message`."""
    actor.read()
    found = await locations_svc.get_location(session, actor, ref, key)
    loc = await session.get(Location, uuid.UUID(found["id"]))
    if loc is None:  # pragma: no cover - the row was just listed
        raise NotFoundError("location not found", key=key)
    now = now or _now()
    if on is None:
        try:
            on = now.astimezone(ZoneInfo(loc.timezone)).date()
        except ZoneInfoNotFoundError as exc:
            raise ValidationError("unknown timezone", timezone=loc.timezone) from exc
    out = await _view(session, actor, loc, on, on, locale, source, now)
    return {"date": on.isoformat(), **out}


async def _view(
    session: AsyncSession,
    actor: Actor,
    loc: Location,
    start: date,
    end: date,
    locale: str,
    source: TideSource | None,
    now: datetime | None,
) -> dict[str, Any]:
    now = now or _now()
    base: dict[str, Any] = {
        "location": loc.name,
        "tide_station": loc.tide_station,
        "from": start.isoformat(),
        "to": end.isoformat(),
    }
    params = {"place": loc.name, "start": start.isoformat(), "end": end.isoformat()}
    if not await provider_enabled(session, actor):
        data: dict[str, Any] = {"status": "unconfigured", "days": [], "source": None}
    else:
        data = await location_tides(session, source or TideSource(), loc, start, end, now)
    status = data["status"]
    out = {**base, **data, "check_it": status != "ok", "timezone": loc.timezone}
    if status == "ok":
        out["is_prediction"] = True
        st = data["station"]
        out["message"] = t(
            locale,
            "tides.ok",
            station=st["name"],
            note=t(locale, "tides.nearest", km=st["distance_km"])
            if st["match"] == "nearest"
            else "",
        ).strip()
    else:
        out["message"] = t(locale, f"tides.{status}", **params)
        out.pop("days", None)
        out.pop("source", None)
    return out


# ── Refresh (the worker job) ────────────────────────────────────────────────


async def refresh_tides(
    session: AsyncSession,
    actor: Actor,
    source: TideSource,
    *,
    project_ref: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Warms the cache for the shoot days of the projects shooting in the next 16 days.

    Only calls the provider when the network is on, and only for the port-days not cached. Never
    schedules itself: whoever runs it (an external scheduler through the API) decides when.
    """
    now = now or _now()
    result = {"projects": 0, "locations": 0, "days": 0, "failed": 0}
    if not source.network_enabled or not await provider_enabled(session, actor):
        return {**result, "status": "offline"}
    if project_ref is not None:
        projects = [await get_project(session, actor, project_ref)]
    else:
        actor.read()
        projects = list(
            (
                await session.execute(
                    select(Project).where(
                        Project.workspace_id == actor.workspace_id,
                        access.project_filter(actor, Project.id),
                    )
                )
            )
            .scalars()
            .all()
        )
    today = now.date()
    horizon_end = today + timedelta(days=REFRESH_DAYS - 1)
    for project in projects:
        dates = [
            d
            for d in weather_svc.shoot_dates(project)
            if today - timedelta(days=1) <= d <= horizon_end
        ]
        if not dates:
            continue
        result["projects"] += 1
        locations = (
            (await session.execute(select(Location).where(Location.project_id == project.id)))
            .scalars()
            .all()
        )
        for loc in locations:
            resolved = await resolve(session, source, loc, now)
            if resolved.station is None:
                if resolved.problem in ("offline", "unavailable"):
                    result["failed"] += 1
                continue
            result["locations"] += 1
            for d in dates:
                needed = model.utc_days(*model.day_window(d, loc.timezone))
                got, _ = await _collect(session, source, resolved.station, needed, now)
                result["days"] += len(got)
                result["failed"] += len(set(needed)) - len(got)
    return {**result, "status": "ok" if not result["failed"] else "partial"}


# ── The guide snapshot (cache only: the guide never reaches the network) ────


async def guide_snapshot(
    session: AsyncSession,
    actor: Actor,
    locations: list[Location],
    dates: list[date],
    *,
    now: datetime | None = None,
) -> dict[str, dict[str, dict[str, Any]]]:
    """location name -> ISO date -> the cached extremes of that local day.

    Only days with a figure appear: the guide says «compruébalo» for the rest. It reads the
    cache and nothing else (a fresh `TideSource` has the network off).
    """
    now = now or _now()
    out: dict[str, dict[str, dict[str, Any]]] = {}
    if not await provider_enabled(session, actor):
        return out
    source = TideSource()
    for loc in locations:
        for d in dates:
            block = await location_tides(session, source, loc, d, d, now)
            day = block["days"][0] if block["days"] else None
            if block["status"] == "ok" and day and day["status"] == "ok" and day["extremes"]:
                out.setdefault(loc.name, {})[d.isoformat()] = {
                    "extremes": day["extremes"],
                    "station": block["station"],
                    "source": block["source"]["label"],
                    "attribution": block["source"]["attribution"],
                }
    return out


async def guide_snapshot_for_project(
    session: AsyncSession,
    actor: Actor,
    project: Project,
    dates: list[date],
    *,
    now: datetime | None = None,
) -> dict[str, dict[str, dict[str, Any]]]:
    """`guide_snapshot` over all the project's locations: what the exports call."""
    locations = list(
        (await session.execute(select(Location).where(Location.project_id == project.id)))
        .scalars()
        .all()
    )
    return await guide_snapshot(session, actor, locations, dates, now=now)


__all__ = [
    "TideSource",
    "guide_snapshot",
    "guide_snapshot_for_project",
    "location_tides",
    "location_tides_view",
    "provider_enabled",
    "refresh_tides",
    "resolve",
    "tide_at",
    "tides",
]
