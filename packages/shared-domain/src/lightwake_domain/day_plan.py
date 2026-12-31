# SPDX-License-Identifier: AGPL-3.0-or-later
"""The plan of a shoot day: which shots belong to it, in what order, and what clashes. Pure.

No I/O and no clock. The service (`services/day_plan.py`) loads the rows and calls these.

Shots carry no clock time and none is invented. The rules below are the whole contract:

**Membership.** A shot is on a date when its structured `window.dates` (or `fechas`) lists it.
With no dates declared it is a candidate on any date, narrowed by `window.weekdays`
(or `dias_semana`, Monday = 0) when declared. `dates` wins over `weekdays`. A shot that
declares neither is `open`: a candidate on any date, which the plan says and never presents as
scheduled.

**Placement.** The slot is *proposed* from the light the shot wants (`window.light`) at its
primary location, with `weather.shot_spans`. Only scarce light fixes a time: golden hour, blue
hour, night, before sunrise. The proposed time is the start of the earliest such span.
`day` and `any` (and no window at all) are `daylight`: no clock time, sorted at solar noon so
they sit between the morning and the evening windows. A shot with no location or without
coordinates is `no_sun`: no time, sorted last. Every proposed time is a proposal, never data.

**Order.** (UTC instant of the sort time, location name, part order, shot order). Consecutive
shots at the same location form one visit; the order of visits is the travel order. No travel
duration is invented.

**Conflicts.** Only for shots still pending: two shots at different places whose proposed spans
(the first scarce one each) overlap in the same kind of light; a permit that is not granted (or not needed) or is
dated for another day; a reality state that is not checked; a release missing for a person who
appears; a tide condition (always «check it», there is no tide source); and a place whose sun
cannot be computed.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from typing import Any, Literal

from lightwake_domain import weather

Scope = Literal["dated", "weekday", "open"]
State = Literal["proposed", "daylight", "no_sun"]

SCARCE_KINDS = frozenset({"golden", "blue", "night"})
PERMIT_OK = frozenset({"granted", "not_needed"})
RELEASE_OK = frozenset({"granted", "not_needed"})
_DATES_KEYS = ("dates", "fechas")
_WEEKDAYS_KEYS = ("weekdays", "dias_semana")
_TIDE_KEYS = ("tide", "marea")


# ── Membership ──────────────────────────────────────────────────────────────


def _first(window: Mapping[str, Any] | None, keys: tuple[str, ...]) -> Any:
    return next(((window or {})[k] for k in keys if (window or {}).get(k) is not None), None)


def declared_dates(window: Mapping[str, Any] | None) -> list[date]:
    out: list[date] = []
    raw = _first(window, _DATES_KEYS)
    for v in raw if isinstance(raw, list) else []:
        try:
            out.append(date.fromisoformat(str(v)[:10]))
        except ValueError:
            continue
    return out


def declared_weekdays(window: Mapping[str, Any] | None) -> list[int]:
    raw = _first(window, _WEEKDAYS_KEYS)
    return [v for v in (raw if isinstance(raw, list) else []) if isinstance(v, int) and 0 <= v <= 6]


def scope_on(window: Mapping[str, Any] | None, on: date) -> Scope | None:
    """How the shot belongs to `on`; `None` when it does not."""
    dates = declared_dates(window)
    if dates:
        return "dated" if on in dates else None
    weekdays = declared_weekdays(window)
    if weekdays:
        return "weekday" if on.weekday() in weekdays else None
    return "open"


def tide_condition(window: Mapping[str, Any] | None) -> str | None:
    """The tide condition a shot asks for, as text. Never a figure: there is no tide source."""
    raw = _first(window, _TIDE_KEYS)
    if raw in (None, "", False):
        return None
    if isinstance(raw, Mapping):
        raw = raw.get("condition") or raw.get("kind") or "tide"
    return str(raw)


# ── Placement ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Placement:
    state: State
    start: datetime | None  # the proposed time; None unless `state == "proposed"`
    sort_at: datetime | None  # None for `no_sun`
    kind: str | None  # the light kind of the proposal (golden, blue, night)
    spans: tuple[weather.Span, ...] = ()
    scarce: tuple[weather.Span, ...] = ()  # the proposed span only: what conflicts compare


def place(
    window: Mapping[str, Any] | None,
    on: date,
    lat: float | None,
    lon: float | None,
    tz: str | None,
    noon: datetime | None,
) -> Placement:
    """The proposed placement of a shot on `on`. `noon` is the solar noon of its location."""
    if lat is None or lon is None or tz is None or noon is None:
        return Placement("no_sun", None, None, None)
    _, spans = weather.shot_spans(window, on, lat, lon, tz)
    day_start, _ = weather.local_day(on, tz)
    # A night span that opens at local midnight is the dead of night, not a slot to propose.
    scarce = [
        s
        for s in spans
        if s.kind in SCARCE_KINDS and not (s.kind == "night" and s.start <= day_start)
    ]
    if not scarce:
        return Placement("daylight", None, noon, None, tuple(spans))
    first = min(scarce, key=lambda s: s.start)
    return Placement("proposed", first.start, first.start, first.kind, tuple(spans), (first,))


# ── Items, order, visits ────────────────────────────────────────────────────


@dataclass(frozen=True)
class PermitFact:
    entity: str
    status: str
    on_date: date | None = None


@dataclass(frozen=True)
class PersonFact:
    name: str
    role: str
    image_release: str


@dataclass(frozen=True)
class Item:
    """One shot of the day with everything the rules need (built by the service)."""

    code: str
    order: tuple[int, int]  # (part order, shot order)
    location_id: str | None
    location_name: str
    placement: Placement
    shoot_status: str = "pending"
    reality_status: str = "to_check"
    tide: str | None = None
    permits: tuple[PermitFact, ...] = ()
    persons: tuple[PersonFact, ...] = ()
    located: bool = True  # False: no location at all (vs. a location without coordinates)
    interior: bool = False  # an indoor location needs no coordinates


def sort_key(item: Item) -> tuple[bool, float, str, tuple[int, int]]:
    at = item.placement.sort_at
    return (at is None, at.timestamp() if at else 0.0, item.location_name, item.order)


def order_items(items: Sequence[Item]) -> list[Item]:
    return sorted(items, key=sort_key)


@dataclass(frozen=True)
class Visit:
    location_id: str | None
    location_name: str
    start: datetime | None  # the earliest proposed time of the visit, if any
    codes: tuple[str, ...]


def build_visits(ordered: Sequence[Item]) -> list[Visit]:
    """Consecutive shots at the same location are one visit: the travel order."""
    visits: list[Visit] = []
    for item in ordered:
        last = visits[-1] if visits else None
        if last is not None and last.location_id == item.location_id and item.location_id:
            visits[-1] = Visit(
                last.location_id,
                last.location_name,
                last.start or item.placement.start,
                (*last.codes, item.code),
            )
        else:
            visits.append(
                Visit(item.location_id, item.location_name, item.placement.start, (item.code,))
            )
    return visits


# ── Conflicts ───────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class Conflict:
    id: str
    kind: str
    severity: Literal["error", "warn", "note"]
    shots: tuple[str, ...]
    params: dict[str, str] = field(default_factory=dict)


def _overlap(a: weather.Span, b: weather.Span) -> tuple[datetime, datetime] | None:
    start, end = max(a.start, b.start), min(a.end, b.end)
    return (start, end) if start < end else None


def detect_conflicts(ordered: Sequence[Item], on: date) -> list[Conflict]:
    """Conflicts among the pending shots of the day, in a stable order."""
    pending = [i for i in ordered if i.shoot_status == "pending"]
    out: list[Conflict] = []
    for n, a in enumerate(pending):
        for b in pending[n + 1 :]:
            if not a.location_id or not b.location_id or a.location_id == b.location_id:
                continue
            for sa in a.placement.scarce:
                hit = next(
                    (
                        (sb, o)
                        for sb in b.placement.scarce
                        if sb.kind == sa.kind and (o := _overlap(sa, sb))
                    ),
                    None,
                )
                if hit:
                    out.append(
                        Conflict(
                            f"same_window.{a.code}.{b.code}",
                            "same_window",
                            "warn",
                            (a.code, b.code),
                            {
                                "window": sa.kind,
                                "start": hit[1][0].isoformat(),
                                "end": hit[1][1].isoformat(),
                                "place_a": a.location_name,
                                "place_b": b.location_name,
                            },
                        )
                    )
                    break
    for i in pending:
        if i.reality_status == "to_check":
            out.append(Conflict(f"reality.{i.code}", "reality_to_check", "warn", (i.code,)))
        elif i.reality_status == "changed":
            out.append(Conflict(f"reality.{i.code}", "reality_changed", "warn", (i.code,)))
        for p in i.permits:
            if p.status not in PERMIT_OK:
                out.append(
                    Conflict(
                        f"permit.{i.code}.{p.entity}",
                        "permit_denied" if p.status == "denied" else "permit_not_granted",
                        "error" if p.status == "denied" else "warn",
                        (i.code,),
                        {"entity": p.entity, "status": p.status},
                    )
                )
            elif p.on_date is not None and p.on_date != on:
                out.append(
                    Conflict(
                        f"permit_date.{i.code}.{p.entity}",
                        "permit_other_date",
                        "warn",
                        (i.code,),
                        {"entity": p.entity, "on": p.on_date.isoformat()},
                    )
                )
        for person in i.persons:
            if person.role == "character" and person.image_release not in RELEASE_OK:
                out.append(
                    Conflict(
                        f"release.{i.code}.{person.name}",
                        "release_missing",
                        "warn",
                        (i.code,),
                        {"person": person.name, "status": person.image_release},
                    )
                )
        if i.tide:
            out.append(
                Conflict(f"tide.{i.code}", "tide_check", "note", (i.code,), {"condition": i.tide})
            )
        if i.placement.state == "no_sun" and not (i.located and i.interior):
            out.append(
                Conflict(
                    f"sun.{i.code}",
                    "no_coordinates" if i.located else "no_location",
                    "note",
                    (i.code,),
                    {"place": i.location_name},
                )
            )
    return out
