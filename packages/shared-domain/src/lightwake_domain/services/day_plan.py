# SPDX-License-Identifier: AGPL-3.0-or-later
"""Day plan (M6) and progress import. The rules live in `lightwake_domain.day_plan` (pure).

The plan is computed on every read and stores nothing: sun, proposed times and conflicts are
never rows. The progress import is the one write here: shoot status is factual crew data, so it
is applied directly, after a snapshot, with an audit entry, and it only ever moves shots forward.
"""

from collections.abc import Mapping
from dataclasses import asdict
from datetime import UTC, date, datetime, timedelta
from typing import Any
import uuid
from zoneinfo import ZoneInfo

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import day_plan as rules
from lightwake_domain import gear as gear_rules
from lightwake_domain import live, sun, tides
from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role
from lightwake_domain.errors import ValidationError
from lightwake_domain.persistence.models import (
    Location,
    Part,
    Permit,
    Person,
    Project,
    Shot,
    ShotLocation,
    ShotPermit,
    ShotPerson,
)
from lightwake_domain.services import gear as gear_svc
from lightwake_domain.services import snapshots
from lightwake_domain.services import tides as tides_svc
from lightwake_domain.services import weather as weather_svc
from lightwake_domain.services.common import audit, get_project, shot_code

PROGRESS_FORMATS = ("lightwake-progress/2",)
MAX_CHIPS = 90


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def chip_dates(project: Project, shots: list[Shot]) -> list[date]:
    """The shoot range plus every day a shot names. Not capped by the forecast horizon."""
    days: set[date] = set()
    start = project.shoot_from or project.shoot_to
    end = project.shoot_to or project.shoot_from
    if start and end and end >= start:
        days.update(
            start + timedelta(days=i) for i in range(min((end - start).days + 1, MAX_CHIPS))
        )
    for s in shots:
        days.update(rules.declared_dates(s.window))
    return sorted(days)[:MAX_CHIPS]


def default_date(chips: list[date], today: date) -> date:
    """The first shoot day not yet past, else the last one, else today."""
    return next((d for d in chips if d >= today), chips[-1] if chips else today)


def _primary(links: list[ShotLocation]) -> uuid.UUID | None:
    if not links:
        return None
    ordered = sorted(links, key=lambda k: (k.role != "primary", k.order))
    return ordered[0].location_id


def _photo_fields(s: Shot) -> dict[str, Any] | None:
    fields = {
        "orientation": s.orientation,
        "takes_target": s.takes_target,
        "delivery_target": s.delivery_target,
        "delivery": s.delivery,
    }
    return fields if any(v is not None for v in fields.values()) else None


async def day_plan(
    session: AsyncSession,
    actor: Actor,
    ref: str | uuid.UUID,
    source: weather_svc.WeatherSource,
    *,
    on: date | None = None,
    now: datetime | None = None,
    tide_source: tides_svc.TideSource | None = None,
) -> dict[str, Any]:
    now = now or datetime.now(UTC)
    project = await get_project(session, actor, ref)
    rows = (
        await session.execute(
            select(Shot, Part.order)
            .join(Part, Part.id == Shot.part_id)
            .where(Shot.project_id == project.id)
            .order_by(Part.order, Shot.order)
        )
    ).all()
    all_shots = [r[0] for r in rows]
    chips = chip_dates(project, all_shots)
    today = now.astimezone(ZoneInfo(project.timezone)).date()
    day = on or default_date(chips, today)

    shot_ids = [s.id for s in all_shots]
    links = (
        list(
            (
                await session.execute(
                    select(ShotLocation).where(ShotLocation.shot_id.in_(shot_ids))
                )
            ).scalars()
        )
        if shot_ids
        else []
    )
    locations = {
        loc.id: loc
        for loc in (
            await session.execute(select(Location).where(Location.project_id == project.id))
        ).scalars()
    }
    permit_rows = (
        (
            await session.execute(
                select(ShotPermit.shot_id, Permit)
                .join(Permit, Permit.id == ShotPermit.permit_id)
                .where(ShotPermit.shot_id.in_(shot_ids))
            )
        ).all()
        if shot_ids
        else []
    )
    person_rows = (
        (
            await session.execute(
                select(ShotPerson.shot_id, Person)
                .join(Person, Person.id == ShotPerson.person_id)
                .where(ShotPerson.shot_id.in_(shot_ids))
            )
        ).all()
        if shot_ids
        else []
    )

    suns: dict[uuid.UUID, sun.SolarDay] = {}
    for loc in locations.values():
        if loc.lat is not None and loc.lon is not None:
            suns[loc.id] = sun.solar_day(day, float(loc.lat), float(loc.lon), loc.timezone)

    items: list[rules.Item] = []
    meta: dict[str, dict[str, Any]] = {}
    for shot, part_order in rows:
        scope = rules.scope_on(shot.window, day)
        if scope is None or shot.shoot_status == "discarded":
            continue
        code = shot_code(part_order, shot.order)
        loc_id = _primary([k for k in links if k.shot_id == shot.id])
        loc = locations.get(loc_id) if loc_id else None
        coords = loc is not None and loc.lat is not None and loc.lon is not None
        sd = suns.get(loc.id) if loc else None
        placement = rules.place(
            shot.window,
            day,
            float(loc.lat) if loc and coords else None,
            float(loc.lon) if loc and coords else None,
            loc.timezone if loc else None,
            sd.noon if sd else None,
        )
        permits = tuple(
            rules.PermitFact(p.entity, p.status, p.on_date)
            for sid, p in permit_rows
            if sid == shot.id
        )
        persons = tuple(
            rules.PersonFact(p.name, p.role, p.image_release)
            for sid, p in person_rows
            if sid == shot.id
        )
        items.append(
            rules.Item(
                code=code,
                order=(part_order, shot.order),
                location_id=str(loc.id) if loc else None,
                location_name=loc.name if loc else "",
                placement=placement,
                shoot_status=shot.shoot_status,
                reality_status=shot.reality_status,
                tide=rules.tide_condition(shot.window),
                permits=permits,
                persons=persons,
                located=loc is not None,
                interior=loc is not None and loc.setting == "interior",
            )
        )
        meta[code] = {"shot": shot, "scope": scope}

    ordered = rules.order_items(items)
    visits = rules.build_visits(ordered)
    conflicts = rules.detect_conflicts(ordered, day)

    # Gear (ADR-031): conflicts and the checklist cover the shots still pending, like the rest.
    gear_by_shot = await gear_svc.gear_by_shot_ids(
        session, actor.workspace_id, [meta[i.code]["shot"].id for i in ordered]
    )
    pending = [i for i in ordered if i.shoot_status == "pending"]
    pending_gear = {i.code: gear_by_shot.get(meta[i.code]["shot"].id, []) for i in pending}
    if any(pending_gear.values()):
        drone_permit_shots = {sid for sid, p in permit_rows if p.kind == "drone"}
        conflicts = [
            *conflicts,
            *gear_rules.gear_conflicts(
                [
                    gear_rules.ShotGearFacts(
                        i.code,
                        tuple(gear_svc.item_facts(g) for g in pending_gear[i.code]),
                        meta[i.code]["shot"].id in drone_permit_shots,
                    )
                    for i in pending
                    if pending_gear[i.code]
                ],
                await gear_svc.documents_facts(session, actor),
                day,
            ),
        ]
    gear_checklist = gear_svc.checklist_payload(
        gear_svc.unique_items(g for i in pending for g in pending_gear[i.code]),
        [i.code for i in pending if pending_gear[i.code]],
        day,
    )

    wx = await weather_svc.project_weather(session, actor, project.id, source, on=day, now=now)
    blocks = {b["location"]["id"]: b for b in (wx["days"][0]["locations"] if wx["days"] else [])}
    # Credit whoever's data is shown: a block with a forecast names its own provider, which a
    # cache-only source (MCP) would otherwise leave uncredited.
    shown = next((b for b in blocks.values() if b.get("provenance")), None)
    shown_credit = {k: (shown or wx)[k] for k in ("source_name", "attribution", "attribution_url")}

    def shot_weather(loc_id: str | None, code: str) -> dict[str, Any] | None:
        block = blocks.get(loc_id) if loc_id else None
        entry = next((s for s in (block or {}).get("shots", []) if s["code"] == code), None)
        win = entry["windows"][0] if entry and entry["windows"] else None
        return {"level": win["level"], "summary": win["summary"]} if win else None

    # Tides (ADR-037): only for places of shots that ask for one, and only the cache or the
    # source the caller wired. «tide» stays the condition the shot asks for; `tide_forecast` is the
    # prediction (or the honest «compruébalo» status) next to it.
    tide_src = tide_source or tides_svc.TideSource()
    tide_on = await tides_svc.provider_enabled(session, actor)
    tide_places: dict[str, dict[str, Any]] = {}
    tide_shots: dict[str, dict[str, Any]] = {}
    for i in ordered:
        lid = i.location_id
        loc = locations.get(uuid.UUID(lid)) if lid else None
        if not i.tide or lid is None or loc is None:
            continue
        if not tide_on:
            tide_shots[i.code] = {"status": "unconfigured"}
            continue
        if lid not in tide_places:
            tide_places[lid] = await tides_svc.location_tides(session, tide_src, loc, day, day, now)
        at = i.placement.start or (i.placement.spans[0].start if i.placement.spans else None)
        tide_shots[i.code] = (
            await tides_svc.tide_at(session, tide_src, loc, at, now)
            if at is not None
            else {"status": "no_time", "source": tides_svc.source_out()}
        )

    shots_out = []
    for i in ordered:
        s = meta[i.code]["shot"]
        pl = i.placement
        shots_out.append(
            {
                "code": i.code,
                "what": s.what,
                "site": s.site,
                "scope": meta[i.code]["scope"],
                "location_id": i.location_id,
                "location_name": i.location_name or None,
                "state": pl.state,
                "proposed_at": _iso(pl.start),
                "light_kind": pl.kind,
                "spans": [
                    {"kind": x.kind, "start": x.start.isoformat(), "end": x.end.isoformat()}
                    for x in pl.spans
                ],
                "reality": {"status": s.reality_status, "note": s.reality_note},
                "shoot_status": s.shoot_status,
                "essential": bool(s.essential),
                # photo-only fields (ADR-007), null on a video project where they are never stored
                "photo": _photo_fields(s),
                "tide": {"status": "check", "condition": i.tide} if i.tide else None,
                "tide_forecast": tide_shots.get(i.code),
                "permits": [
                    {"entity": p.entity, "status": p.status, "on_date": _iso_d(p.on_date)}
                    for p in i.permits
                ],
                "persons": [asdict(p) for p in i.persons],
                "weather": shot_weather(i.location_id, i.code),
                "gear": [
                    {
                        "id": str(g.id),
                        "name": g.name,
                        "category": g.category,
                        "status": g.status,
                        "summary": gear_svc.item_out(g, private=False)["summary"],
                    }
                    for g in gear_by_shot.get(s.id, [])
                ],
            }
        )

    # places in order of first appearance: stable output, and a tie goes to where the day starts
    place_ids = [lid for lid in dict.fromkeys(i.location_id for i in ordered) if lid]
    locs_out: dict[str, dict[str, Any]] = {}
    for lid in place_ids:
        loc = locations[uuid.UUID(lid)]
        sd = suns.get(loc.id)
        locs_out[lid] = {
            "id": lid,
            "name": loc.name,
            "lat": float(loc.lat) if loc.lat is not None else None,
            "lon": float(loc.lon) if loc.lon is not None else None,
            "timezone": loc.timezone,
            "sun": None
            if sd is None
            else {
                "sunrise": _iso(sd.sunrise),
                "sunset": _iso(sd.sunset),
                "windows": [
                    {"kind": w.kind, "start": w.start.isoformat(), "end": w.end.isoformat()}
                    for w in sd.windows
                ],
            },
            "weather": blocks.get(lid),
        }

    with_sun = [lid for lid in place_ids if suns.get(uuid.UUID(lid)) is not None]
    lead = max(
        with_sun, key=lambda lid: sum(1 for i in ordered if i.location_id == lid), default=None
    )
    lead_day = suns.get(uuid.UUID(lead)) if lead else None
    return {
        "project": project.slug,
        "date": day.isoformat(),
        "timezone": project.timezone,
        "status": "ok" if ordered else "no_shots",
        "dates": [
            {
                "date": d.isoformat(),
                "shots": sum(
                    1
                    for s in all_shots
                    if rules.scope_on(s.window, d) in {"dated", "weekday"}
                    and s.shoot_status != "discarded"
                ),
            }
            for d in chips
        ],
        "rule": {
            "time": "proposed",
            "membership": "dates, else weekdays, else open: a candidate on any date",
            "sun_thresholds": "default",
        },
        "sun": None
        if lead is None or lead_day is None
        else {
            "location_id": lead,
            "sunrise": _iso(lead_day.sunrise),
            "sunset": _iso(lead_day.sunset),
        },
        "locations": locs_out,
        "visits": [
            {
                "location_id": v.location_id,
                "location_name": v.location_name or None,
                "start": _iso(v.start),
                "codes": list(v.codes),
            }
            for v in visits
        ],
        "shots": shots_out,
        "essentials": essentials_summary(shots_out),
        "conflicts": [asdict(c) for c in conflicts],
        "gear_checklist": gear_checklist,
        "people": _people(ordered),
        "permits": _permits(ordered),
        "tide": {"status": "check"},
        "tides": tide_places,
        "tides_attribution": tides.ATTRIBUTION,
        "network_enabled": wx["network_enabled"],
        "attribution": shown_credit["attribution"],
        "attribution_url": shown_credit["attribution_url"],
        "weather_source_name": shown_credit["source_name"],
        "horizon_days": wx["horizon_days"],
    }


def essentials_summary(shots: list[dict[str, Any]]) -> dict[str, Any]:
    """How the day's essential shots stand: `total` of them, how many are `shot` (done) and the
    codes still `pending`, in the order of the plan. A discarded shot is not counted (it is not
    in a day plan at all), so «X of Y» never waits for a shot that will not be made."""
    essential = [s for s in shots if s.get("essential") and s.get("shoot_status") != "discarded"]
    return {
        "total": len(essential),
        "shot": sum(1 for s in essential if s.get("shoot_status") == "shot"),
        "pending": [s["code"] for s in essential if s.get("shoot_status") == "pending"],
    }


def _iso_d(value: date | None) -> str | None:
    return value.isoformat() if value else None


def _people(ordered: list[rules.Item]) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for i in ordered:
        for p in i.persons:
            e = seen.setdefault(p.name, {**asdict(p), "shots": []})
            e["shots"].append(i.code)
    return list(seen.values())


def _permits(ordered: list[rules.Item]) -> list[dict[str, Any]]:
    seen: dict[str, dict[str, Any]] = {}
    for i in ordered:
        for p in i.permits:
            e = seen.setdefault(
                p.entity,
                {"entity": p.entity, "status": p.status, "on_date": _iso_d(p.on_date), "shots": []},
            )
            e["shots"].append(i.code)
    return list(seen.values())


# ── Progress import ─────────────────────────────────────────────────────────


def parse_progress(payload: Mapping[str, Any], project: Project) -> list[str]:
    """Validates the file the guide exports; returns the visible codes it marks as done.

    The format carries the project's identity, because «1.1» exists in every project: a file
    without it, or with another project's, is refused.
    """
    fmt = payload.get("format")
    if fmt not in PROGRESS_FORMATS:
        raise ValidationError("unsupported progress format", format=str(fmt))
    ident = payload.get("project")
    if not isinstance(ident, Mapping) or not ident.get("slug"):
        raise ValidationError("the progress file does not say which project it is from")
    if ident.get("slug") != project.slug or (
        ident.get("id") and str(ident["id"]) != str(project.id)
    ):
        raise ValidationError(
            "the progress file belongs to another project", slug=ident.get("slug")
        )
    raw = payload.get("shot")
    if not isinstance(raw, list) or not all(isinstance(c, str) for c in raw):
        raise ValidationError("shot must be a list of codes")
    return list(dict.fromkeys(raw))


async def import_progress(
    session: AsyncSession, actor: Actor, ref: str | uuid.UUID, payload: Mapping[str, Any]
) -> dict[str, Any]:
    """Marks the listed shots as shot. Additive and idempotent; all or nothing.

    Never moves a shot backwards (a second phone's file must not undo the first) and leaves
    discarded shots alone. A second import of the same file changes nothing: no snapshot, no
    audit entry. Otherwise the project is snapshotted first, then updated, then audited.
    """
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    codes = parse_progress(payload, project)
    rows = (
        await session.execute(
            select(Shot, Part.order)
            .join(Part, Part.id == Shot.part_id)
            .where(Shot.project_id == project.id)
        )
    ).all()
    by_code = {shot_code(po, s.order): s for s, po in rows}
    unknown = [c for c in codes if c not in by_code]
    if unknown:
        raise ValidationError(
            "the progress file names shots this project does not have", codes=",".join(unknown)
        )
    todo = [c for c in codes if by_code[c].shoot_status == "pending"]
    done = [c for c in codes if by_code[c].shoot_status == "shot"]
    skipped = [c for c in codes if by_code[c].shoot_status == "discarded"]
    snapshot_id: str | None = None
    if todo:
        snap = await snapshots.take(session, actor, str(project.id), "before guide progress import")
        snapshot_id = str(snap.id)
        for c in todo:
            by_code[c].shoot_status = "shot"
        audit(
            session,
            actor,
            "guide.progress_imported",
            project.slug,
            applied=len(todo),
            unchanged=len(done),
            skipped=len(skipped),
            codes=",".join(todo),
            snapshot=snapshot_id,
        )
        await session.flush()
        await live.emit(
            session, project.id, live.SHOTS, todo and [by_code[c].id for c in todo], actor
        )
    return {
        "format": payload["format"],
        "project": project.slug,
        "applied": todo,
        "unchanged": done,
        "skipped_discarded": skipped,
        "snapshot_id": snapshot_id,
    }
