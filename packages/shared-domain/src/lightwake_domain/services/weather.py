# SPDX-License-Identifier: AGPL-3.0-or-later
"""Forecasts for the shoot: cache, provider calls behind an injected transport, and the views.

Nothing here opens a socket by itself. The provider call goes through a `Transport` (the pattern
of `ai/transport.py`); the default `WeatherSource` refuses (`no_network`) and has the network
switched off, so a caller that wires nothing gets the honest answer `offline`, never a guess.
The API and the worker inject the real httpx transport.

The cache (`weather_cache`) is instance-level and holds provider values only. Summaries and
findings are computed here on every read, from the workspace's own thresholds.
"""

from dataclasses import dataclass, field
from datetime import UTC, date, datetime, timedelta
from typing import Any
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.dialects.postgresql import insert
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import sun, weather
from lightwake_domain.ai.transport import ProviderError, Transport, no_network
from lightwake_domain.auth import Actor
from lightwake_domain.errors import NotFoundError
from lightwake_domain.persistence.models import (
    Location,
    Part,
    Project,
    Shot,
    ShotLocation,
    WeatherCache,
    Workspace,
)
from lightwake_domain.services import access
from lightwake_domain.services.common import get_project, shot_code

UNITS = {"temperature": "°C", "wind": "m/s", "precipitation": "mm", "visibility": "m", "cloud": "%"}


@dataclass
class RequestMemo:
    """What one request (or one job) already learned, so a page never asks twice.

    One answer per grid cell, and once the provider has failed no further call is attempted: a
    provider that is down must not cost a timeout per location and day inside a page render.
    """

    answers: dict[tuple[int, int], Lookup] = field(default_factory=dict)
    provider_down: bool = False


@dataclass(frozen=True)
class WeatherSource:
    """How to reach the provider. The defaults are the safe ones: no network.

    Build one per request or job: its `memo` lives as long as the source does.
    """

    transport: Transport = no_network
    network_enabled: bool = False
    base_url: str = weather.BASE_URL
    api_key: str | None = None
    memo: RequestMemo = field(default_factory=RequestMemo)


@dataclass(frozen=True)
class Lookup:
    forecast: weather.Forecast | None
    reason: str | None  # None | "offline" | "unavailable": why a fresh forecast is missing


def _now() -> datetime:
    return datetime.now(UTC)


# ── Cache ───────────────────────────────────────────────────────────────────


async def read_cache(
    session: AsyncSession, lat_e2: int, lon_e2: int, provider: str = weather.PROVIDER
) -> weather.Forecast | None:
    row = (
        await session.execute(
            select(WeatherCache).where(
                WeatherCache.provider == provider,
                WeatherCache.lat_e2 == lat_e2,
                WeatherCache.lon_e2 == lon_e2,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return None
    try:
        return weather.forecast_from_payload(
            row.payload,
            provider=row.provider,
            fetched_at=row.fetched_at,
            lat_e2=lat_e2,
            lon_e2=lon_e2,
        )
    except KeyError, TypeError, ValueError:
        return None  # a corrupt row is a miss: the cache is recomputable


async def write_cache(session: AsyncSession, f: weather.Forecast) -> None:
    values = {
        "provider": f.provider,
        "lat_e2": f.lat_e2,
        "lon_e2": f.lon_e2,
        "fetched_at": f.fetched_at,
        "model": f.model,
        "payload": weather.forecast_to_payload(f),
    }
    stmt = insert(WeatherCache).values(**values)
    await session.execute(
        stmt.on_conflict_do_update(
            index_elements=["provider", "lat_e2", "lon_e2"],
            set_={k: v for k, v in values.items() if k not in {"provider", "lat_e2", "lon_e2"}}
            | {"updated_at": datetime.now(UTC)},
        )
    )


async def fetch_forecast(
    source: WeatherSource, lat_e2: int, lon_e2: int, now: datetime
) -> weather.Forecast:
    """One provider call. Raises `ProviderError` (never carrying the URL or the key)."""
    req = weather.build_request(lat_e2, lon_e2, base_url=source.base_url, api_key=source.api_key)
    try:
        response = await source.transport(req)
    except ProviderError as exc:
        raise ProviderError("weather provider unavailable") from exc
    if not response.ok:
        raise ProviderError("weather provider answered an error", status=response.status)
    return weather.parse_open_meteo(response.json(), lat_e2=lat_e2, lon_e2=lon_e2, fetched_at=now)


async def lookup(
    session: AsyncSession,
    source: WeatherSource,
    lat: float,
    lon: float,
    thresholds: weather.Thresholds,
    now: datetime,
    *,
    force: bool = False,
) -> Lookup:
    """Fresh cache, else the provider (when allowed), else whatever stale cache there is."""
    cell = weather.grid_key(lat, lon)
    if not force and cell in source.memo.answers:
        return source.memo.answers[cell]
    answer = await _lookup(session, source, cell, thresholds, now, force)
    source.memo.answers[cell] = answer
    return answer


async def _lookup(
    session: AsyncSession,
    source: WeatherSource,
    cell: tuple[int, int],
    thresholds: weather.Thresholds,
    now: datetime,
    force: bool,
) -> Lookup:
    lat_e2, lon_e2 = cell
    cached = await read_cache(session, lat_e2, lon_e2)
    if cached and not force and weather.is_fresh(cached, now, thresholds):
        return Lookup(cached, None)
    if not source.network_enabled:
        return Lookup(cached, "offline")
    if source.memo.provider_down:
        return Lookup(cached, "unavailable")
    try:
        fresh = await fetch_forecast(source, lat_e2, lon_e2, now)
    except ProviderError:
        source.memo.provider_down = True
        return Lookup(cached, "unavailable")
    await write_cache(session, fresh)
    return Lookup(fresh, None)


async def thresholds_for(session: AsyncSession, actor: Actor) -> weather.Thresholds:
    actor.read()
    raw = (
        await session.execute(select(Workspace.settings).where(Workspace.id == actor.workspace_id))
    ).scalar_one_or_none()
    return weather.thresholds_from_settings((raw or {}).get("weather_thresholds"))


# ── Views ───────────────────────────────────────────────────────────────────


def _span_dict(span: weather.Span) -> dict[str, Any]:
    return {"kind": span.kind, "start": span.start.isoformat(), "end": span.end.isoformat()}


def _findings_out(items: list[weather.Finding]) -> list[dict[str, Any]]:
    return [dict(f) for f in items]


def _hours_out(f: weather.Forecast, start: datetime, end: datetime) -> list[dict[str, Any]]:
    one = timedelta(hours=1)
    return [
        {
            "at": h.at.isoformat(),
            "temperature_c": h.temperature_c,
            "precip_prob_pct": h.precip_prob_pct,
            "precip_mm": h.precip_mm,
            "cloud_pct": h.cloud_pct,
            "cloud_low_pct": h.cloud_low_pct,
            "cloud_mid_pct": h.cloud_mid_pct,
            "cloud_high_pct": h.cloud_high_pct,
            "wind_ms": h.wind_ms,
            "gust_ms": h.gust_ms,
            "visibility_m": h.visibility_m,
            "weather_code": h.weather_code,
        }
        for h in f.hours
        if h.at < end and h.at + one > start
    ]


def _location_out(loc: Location) -> dict[str, Any]:
    return {
        "id": str(loc.id),
        "name": loc.name,
        "lat": float(loc.lat) if loc.lat is not None else None,
        "lon": float(loc.lon) if loc.lon is not None else None,
        "timezone": loc.timezone,
    }


async def _shots_by_location(session: AsyncSession, project: Project) -> dict[uuid.UUID, list]:
    rows = (
        await session.execute(
            select(Shot, Part.order, ShotLocation.location_id)
            .join(Part, Part.id == Shot.part_id)
            .join(ShotLocation, ShotLocation.shot_id == Shot.id)
            .where(Shot.project_id == project.id)
            .order_by(Part.order, Shot.order)
        )
    ).all()
    out: dict[uuid.UUID, list] = {}
    for shot, part_order, location_id in rows:
        out.setdefault(location_id, []).append((shot_code(part_order, shot.order), shot))
    return out


def location_block(
    loc: Location,
    on: date,
    shots: list,
    result: Lookup | None,
    status_hint: str | None,
    thresholds: weather.Thresholds,
    now: datetime,
    *,
    with_hours: bool,
) -> dict[str, Any]:
    """One location on one day. `status_hint` is a status decided before any lookup."""
    block: dict[str, Any] = {
        "location": _location_out(loc),
        "date": on.isoformat(),
        "status": status_hint or "unavailable",
        "confidence": None,
        "stale": None,
        "provenance": None,
        "attribution": weather.ATTRIBUTION,
        "day": None,
        "shots": [],
    }
    if status_hint is not None or result is None:
        return block
    forecast = result.forecast
    if forecast is None:
        block["status"] = result.reason or "unavailable"
        return block
    assert loc.lat is not None and loc.lon is not None
    lat, lon, tz = float(loc.lat), float(loc.lon), loc.timezone
    day_start, day_end = weather.local_day(on, tz)
    day_summary = weather.summarize_window(forecast, day_start, day_end)
    prov = weather.provenance_of(forecast, now, thresholds)
    block["provenance"] = weather.provenance_to_dict(prov)
    block["stale"] = prov.stale
    if day_summary is None:
        block["status"] = "unavailable"  # the cached series does not reach this day
        return block
    block["status"] = "ok"
    block["confidence"] = "low" if weather.day_status(on, now, tz) == "low_confidence" else "normal"
    block["reason"] = result.reason  # a refresh that failed: the data shown is the older cache
    findings = weather.weather_findings(day_summary, prov, thresholds, light_kind="day")
    ours = sun.solar_day(on, lat, lon, tz)
    block["day"] = {
        "summary": weather.summary_to_dict(day_summary),
        "findings": _findings_out(findings),
        "level": weather.level_of(findings),
        "sun_check": weather.sun_crosscheck(forecast, on, tz, ours),
        "hours": _hours_out(forecast, day_start, day_end) if with_hours else None,
    }
    for code, shot in shots:
        basis, spans = weather.shot_spans(shot.window, on, lat, lon, tz)
        windows = []
        for span in spans:
            summary = weather.summarize_window(forecast, span.start, span.end)
            found = weather.weather_findings(summary, prov, thresholds, light_kind=span.kind)
            windows.append(
                {
                    **_span_dict(span),
                    "summary": weather.summary_to_dict(summary),
                    "findings": _findings_out(found),
                    "level": weather.level_of(found),
                }
            )
        block["shots"].append({"code": code, "basis": basis, "windows": windows})
    return block


def _pre_status(loc: Location, on: date, now: datetime) -> str | None:
    """Statuses that need no lookup at all: no coordinates, a past day, beyond the horizon."""
    if loc.lat is None or loc.lon is None:
        return "no_coordinates"
    state = weather.day_status(on, now, loc.timezone)
    if state == "past":
        return "past"
    if state == "beyond_horizon":
        return "no_forecast_yet"
    return None


async def _block_for(
    session: AsyncSession,
    source: WeatherSource,
    loc: Location,
    on: date,
    shots: list,
    thresholds: weather.Thresholds,
    now: datetime,
    *,
    with_hours: bool,
) -> dict[str, Any]:
    hint = _pre_status(loc, on, now)
    result = None
    if hint is None:
        assert loc.lat is not None and loc.lon is not None
        result = await lookup(session, source, float(loc.lat), float(loc.lon), thresholds, now)
    return location_block(loc, on, shots, result, hint, thresholds, now, with_hours=with_hours)


def shoot_dates(project: Project) -> list[date]:
    """The project's shoot days (at most the provider horizon). Empty when none are set."""
    start = project.shoot_from or project.shoot_to
    end = project.shoot_to or project.shoot_from
    if start is None or end is None or end < start:
        return []
    days = min((end - start).days + 1, weather.HORIZON_DAYS)
    return [start + timedelta(days=i) for i in range(days)]


async def project_weather(
    session: AsyncSession,
    actor: Actor,
    ref: str | uuid.UUID,
    source: WeatherSource,
    *,
    on: date | None = None,
    next_only: bool = False,
    now: datetime | None = None,
) -> dict[str, Any]:
    """All the project's locations on the requested day, or on its shoot days.

    `next_only` narrows the shoot days to the first one not yet past (the last one when they all
    are): what a card on the overview needs without dragging a whole shoot's worth of data.
    """
    now = now or _now()
    project = await get_project(session, actor, ref)
    thresholds = await thresholds_for(session, actor)
    all_days = shoot_dates(project)
    today = now.astimezone(ZoneInfo(project.timezone)).date()
    next_day = next((d for d in all_days if d >= today), all_days[-1] if all_days else None)
    dates = [on] if on else ([next_day] if next_only and next_day else all_days)
    locations = (
        (
            await session.execute(
                select(Location).where(Location.project_id == project.id).order_by(Location.name)
            )
        )
        .scalars()
        .all()
    )
    by_location = await _shots_by_location(session, project)
    days = []
    for d in dates:
        blocks = [
            await _block_for(
                session,
                source,
                loc,
                d,
                by_location.get(loc.id, []),
                thresholds,
                now,
                with_hours=False,
            )
            for loc in locations
        ]
        days.append({"date": d.isoformat(), "locations": blocks})
    return {
        "project": project.slug,
        "status": "ok" if dates else "no_dates",
        "shoot_from": project.shoot_from.isoformat() if project.shoot_from else None,
        "shoot_to": project.shoot_to.isoformat() if project.shoot_to else None,
        "next_day": next_day.isoformat() if next_day else None,
        "network_enabled": source.network_enabled,
        "attribution": weather.ATTRIBUTION,
        "units": UNITS,
        "horizon_days": weather.HORIZON_DAYS,
        "days": days,
    }


async def location_weather(
    session: AsyncSession,
    actor: Actor,
    ref: str | uuid.UUID,
    location_id: uuid.UUID,
    source: WeatherSource,
    *,
    on: date | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """One location on one day (default: the first shoot day not yet past, else today)."""
    now = now or _now()
    project = await get_project(session, actor, ref)
    loc = (
        await session.execute(
            select(Location).where(Location.id == location_id, Location.project_id == project.id)
        )
    ).scalar_one_or_none()
    if loc is None:
        raise NotFoundError("location not found", id=str(location_id))
    thresholds = await thresholds_for(session, actor)
    today = now.astimezone(ZoneInfo(loc.timezone)).date()
    day = on or next((d for d in shoot_dates(project) if d >= today), today)
    shots = (await _shots_by_location(session, project)).get(loc.id, [])
    block = await _block_for(session, source, loc, day, shots, thresholds, now, with_hours=True)
    return {
        **block,
        "network_enabled": source.network_enabled,
        "units": UNITS,
        "horizon_days": weather.HORIZON_DAYS,
    }


# ── Refresh (the worker job) ────────────────────────────────────────────────


async def refresh_forecasts(
    session: AsyncSession,
    actor: Actor,
    source: WeatherSource,
    *,
    project_ref: str | None = None,
    now: datetime | None = None,
) -> dict[str, Any]:
    """Refetches the stale forecasts of locations whose project shoots in the next 16 days.

    Calls the provider only when the network is on, once per distinct grid cell, and only for
    cells whose cache is older than the TTL. Never schedules itself: whoever runs it (the API
    on demand, an external scheduler through the API) decides when.
    """
    now = now or _now()
    thresholds = await thresholds_for(session, actor)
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
    horizon_end = today + timedelta(days=weather.HORIZON_DAYS - 1)
    due = [
        p
        for p in projects
        if (d := shoot_dates(p)) and d[-1] >= today - timedelta(days=1) and d[0] <= horizon_end
    ]
    cells: dict[tuple[int, int], tuple[float, float]] = {}
    for project in due:
        for loc in (
            (await session.execute(select(Location).where(Location.project_id == project.id)))
            .scalars()
            .all()
        ):
            if loc.lat is not None and loc.lon is not None:
                cells.setdefault(
                    weather.grid_key(float(loc.lat), float(loc.lon)),
                    (float(loc.lat), float(loc.lon)),
                )
    result = {"projects": len(due), "cells": len(cells), "fetched": 0, "fresh": 0, "failed": 0}
    if not source.network_enabled:
        return {**result, "status": "offline"}
    for lat, lon in cells.values():
        got = await lookup(session, source, lat, lon, thresholds, now)
        if got.reason == "unavailable":
            result["failed"] += 1
        elif got.forecast is not None and got.forecast.fetched_at >= now:
            result["fetched"] += 1
        else:
            result["fresh"] += 1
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
    """location name -> ISO date -> the cached forecast for that day, whatever its age.

    Days with no cache are simply absent (the guide says «no forecast stored»), and days
    beyond the horizon are marked so, never extrapolated.
    """
    now = now or _now()
    thresholds = await thresholds_for(session, actor)
    out: dict[str, dict[str, dict[str, Any]]] = {}
    for loc in locations:
        if loc.lat is None or loc.lon is None:
            continue
        cached = await read_cache(session, *weather.grid_key(float(loc.lat), float(loc.lon)))
        for d in dates:
            entry: dict[str, Any] | None = None
            state = weather.day_status(d, now, loc.timezone)
            if state == "beyond_horizon":
                entry = {"status": "no_forecast_yet"}
            elif state != "past" and cached is not None:
                start, end = weather.local_day(d, loc.timezone)
                summary = weather.summarize_window(cached, start, end)
                if summary is not None:
                    prov = weather.provenance_of(cached, now, thresholds)
                    found = weather.weather_findings(summary, prov, thresholds, light_kind="day")
                    entry = {
                        "status": "ok",
                        "confidence": "low" if state == "low_confidence" else "normal",
                        "stale": prov.stale,
                        "fetched_at": prov.fetched_at.isoformat(),
                        "source": prov.source,
                        "summary": weather.summary_to_dict(summary),
                        "findings": [
                            {k: f[k] for k in ("severity", "title_key", "params")} for f in found
                        ],
                    }
            if entry is not None:
                out.setdefault(loc.name, {})[d.isoformat()] = entry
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
