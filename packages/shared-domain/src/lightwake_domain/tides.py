# SPDX-License-Identifier: AGPL-3.0-or-later
"""Tide predictions for a shoot: provider parsing, local-day windows and the tide state. Pure,
no I/O, no clock.

Source: the Instituto Hidrográfico de la Marina (IHM), the Spanish navy's hydrographic office
that publishes the official tide tables (ADR-037). Its public `getmarea` service answers, with no
key, the predicted high and low waters of a port for one day. These are TABLE PREDICTIONS for a
port (astronomical tide), not a measurement and not the sea at the exact place of the shot: wind,
pressure and swell move the real water, so every figure here is shown as a prediction and
«compruébalo» stays the answer whenever there is no figure.

Rules shaped by the data:

- **Times are instants.** The service gives `HH:MM` per UTC day (checked against an independent
  model, see ADR-037). They are converted to the location's IANA zone with `zoneinfo`, never with
  a fixed offset, so a local day is 23, 24 or 25 hours long and the clock change cannot shift a
  tide (ADR-016).
- **Honest about what is unknown.** A day the service has no table for, or a port the app cannot
  resolve, is `None`, never a number. A height between two extremes is an approximation
  (cosine curve), labelled as such.
- **Heights are the table's own**: metres above the port's table datum, not mean sea level.
"""

from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
import math
import re
from typing import Any, Literal
import unicodedata
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from lightwake_domain import weather
from lightwake_domain.ai.transport import HttpRequest, ProviderError

PROVIDER = "ihm"
BASE_URL = "https://ideihm.covam.es/api-ihm/getmarea"
ATTRIBUTION = "Tide predictions © Instituto Hidrográfico de la Marina (ideihm.covam.es)"
ATTRIBUTION_URL = "https://ideihm.covam.es/"
#: What a figure is, in one phrase the interface can show next to it.
SOURCE_LABEL = "IHM tide table prediction (official, per port)"

#: A port further than this from the place is not «its» tide: no figure, just «compruébalo».
NEAREST_MAX_KM = 25.0
#: Two extremes further apart than this mean a hole in the data (a semi-diurnal tide is ~6 h 12).
MAX_GAP = timedelta(hours=9)

Kind = Literal["high", "low"]
_KINDS: dict[str, Kind] = {"pleamar": "high", "bajamar": "low"}


@dataclass(frozen=True)
class Station:
    id: str
    code: str
    name: str
    lat: float
    lon: float


@dataclass(frozen=True)
class Extreme:
    at: datetime  # UTC instant
    kind: Kind
    height_m: float


@dataclass(frozen=True)
class TideState:
    """Where the water is at one instant, between two predicted extremes."""

    state: Literal["rising", "falling"]
    height_m: float  # approximate: cosine between the neighbouring extremes
    previous: Extreme
    next: Extreme


# ── Requests ────────────────────────────────────────────────────────────────


def _request(params: dict[str, str], base_url: str, user_agent: str) -> HttpRequest:
    return HttpRequest(
        "GET",
        f"{base_url}?{urlencode(params)}",
        headers={"User-Agent": user_agent, "Accept": "application/json"},
        timeout_s=10.0,
    )


def build_ports_request(*, base_url: str = BASE_URL, user_agent: str) -> HttpRequest:
    return _request({"request": "getlist", "format": "json"}, base_url, user_agent)


def build_day_request(
    station_id: str, day: date, *, base_url: str = BASE_URL, user_agent: str
) -> HttpRequest:
    """One port, one UTC day: the service has no wider query."""
    params = {
        "request": "gettide",
        "id": station_id,
        "format": "json",
        "date": day.strftime("%Y%m%d"),
    }
    return _request(params, base_url, user_agent)


#: What the service says (as plain text, status 200) for a day outside its tables.
NO_DATA_MARKER = b"No existen datos"


def is_no_data(body: bytes) -> bool:
    return body.lstrip().startswith(NO_DATA_MARKER)


# ── Parsing ─────────────────────────────────────────────────────────────────


def _float(value: Any, what: str) -> float:
    try:
        number = float(value)
    except TypeError, ValueError:
        raise ProviderError("tide provider returned an unreadable number", field=what) from None
    if not math.isfinite(number):
        raise ProviderError("tide provider returned an unreadable number", field=what)
    return number


def parse_ports(body: Any) -> list[Station]:
    """The port list. Anything unreadable is a `ProviderError`; a port without coordinates is
    skipped (it cannot be matched by distance, but nothing else is lost)."""
    ports = body.get("estaciones", {}).get("puertos") if isinstance(body, dict) else None
    if not isinstance(ports, list) or not ports:
        raise ProviderError("tide provider returned no port list")
    out: list[Station] = []
    for raw in ports:
        if not isinstance(raw, dict) or not raw.get("id") or not raw.get("puerto"):
            raise ProviderError("tide provider returned a malformed port")
        try:
            lat, lon = _float(raw.get("lat"), "lat"), _float(raw.get("lon"), "lon")
        except ProviderError:
            continue
        out.append(
            Station(str(raw["id"]), str(raw.get("code") or ""), str(raw["puerto"]), lat, lon)
        )
    if not out:
        raise ProviderError("tide provider returned no usable port")
    return out


def ports_to_payload(ports: list[Station]) -> dict[str, Any]:
    return {
        "ports": [[p.id, p.code, p.name, p.lat, p.lon] for p in ports],
    }


def ports_from_payload(payload: dict[str, Any]) -> list[Station]:
    return [Station(i, c, n, float(la), float(lo)) for i, c, n, la, lo in payload["ports"]]


def parse_day(body: Any, *, station_id: str, day: date) -> list[Extreme]:
    """One UTC day of one port to extremes. The day and the port must be the ones asked for."""
    mareas = body.get("mareas") if isinstance(body, dict) else None
    if not isinstance(mareas, dict):
        raise ProviderError("tide provider returned an unreadable day")
    if str(mareas.get("id")) != station_id or mareas.get("fecha") != day.isoformat():
        raise ProviderError("tide provider answered another port or day")
    rows = (mareas.get("datos") or {}).get("marea")
    if not isinstance(rows, list):
        raise ProviderError("tide provider returned no tide list")
    out: list[Extreme] = []
    for row in rows:
        if not isinstance(row, dict):
            raise ProviderError("tide provider returned a malformed tide")
        kind = _KINDS.get(str(row.get("tipo", "")).lower())
        hour = re.fullmatch(r"([01]\d|2[0-3]):([0-5]\d)", str(row.get("hora", "")))
        if kind is None or hour is None:
            raise ProviderError("tide provider returned an unreadable tide")
        at = datetime(day.year, day.month, day.day, int(hour[1]), int(hour[2]), tzinfo=UTC)
        out.append(Extreme(at, kind, _float(row.get("altura"), "altura")))
    return sorted(out, key=lambda e: e.at)


def day_to_payload(extremes: list[Extreme]) -> dict[str, Any]:
    return {"extremes": [[e.at.isoformat(), e.kind, e.height_m] for e in extremes]}


def day_from_payload(payload: dict[str, Any]) -> list[Extreme]:
    return [
        Extreme(datetime.fromisoformat(at), kind, float(h)) for at, kind, h in payload["extremes"]
    ]


# ── Stations ────────────────────────────────────────────────────────────────


def _norm(text: str) -> str:
    plain = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"\s+", " ", plain).strip().casefold()


def match_assigned(name: str, ports: list[Station]) -> Station | None:
    """The port a user assigned (`Location.tide_station`) by id, code or name; `None` if unknown.
    Never a guess: a station the app cannot find must not silently become another port."""
    wanted = _norm(name)
    if not wanted:
        return None
    for p in ports:
        keys = {_norm(p.id), _norm(p.code), _norm(p.name), _norm(p.name.split("(")[0])}
        if wanted in keys:
            return p
    return None


def distance_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    p1, p2 = math.radians(lat1), math.radians(lat2)
    a = (
        math.sin((p2 - p1) / 2) ** 2
        + math.cos(p1) * math.cos(p2) * math.sin(math.radians(lon2 - lon1) / 2) ** 2
    )
    return 6371.0 * 2 * math.asin(math.sqrt(a))


def nearest(lat: float, lon: float, ports: list[Station]) -> tuple[Station, float] | None:
    """The closest port, only when it is close enough to speak for the place."""
    if not ports:
        return None
    best = min(ports, key=lambda p: distance_km(lat, lon, p.lat, p.lon))
    km = distance_km(lat, lon, best.lat, best.lon)
    return (best, km) if km <= NEAREST_MAX_KM else None


# ── Windows ─────────────────────────────────────────────────────────────────


def utc_days(start: datetime, end: datetime) -> list[date]:
    """The UTC days a half-open instant window touches (a local day spans two)."""
    first = start.astimezone(UTC).date()
    last = (end.astimezone(UTC) - timedelta(microseconds=1)).date()
    return [first + timedelta(days=i) for i in range((last - first).days + 1)]


def day_window(on: date, tz: str) -> tuple[datetime, datetime]:
    """The local day as two instants: 23, 24 or 25 hours long on a clock change."""
    return weather.local_day(on, tz)


def in_window(extremes: list[Extreme], start: datetime, end: datetime) -> list[Extreme]:
    return [e for e in sorted(extremes, key=lambda x: x.at) if start <= e.at < end]


def extreme_out(e: Extreme, tz: str) -> dict[str, Any]:
    local = e.at.astimezone(ZoneInfo(tz))
    return {
        "type": e.kind,
        "at": local.isoformat(),
        "time": f"{local:%H:%M}",
        "tz": local.tzname(),
        "height_m": round(e.height_m, 2),
    }


# ── State at an instant ─────────────────────────────────────────────────────


def state_at(extremes: list[Extreme], at: datetime) -> TideState | None:
    """Rising or falling at `at`, and the approximate height, from the two extremes around it.

    `None` when the instant is not between two extremes of the data, or they are too far apart
    to be neighbours (a hole in the tables): the app says «compruébalo» instead of extrapolating.
    """
    ordered = sorted(extremes, key=lambda e: e.at)
    before = [e for e in ordered if e.at <= at]
    after = [e for e in ordered if e.at > at]
    if not before or not after:
        return None
    prev, nxt = before[-1], after[0]
    span = nxt.at - prev.at
    if span > MAX_GAP or prev.kind == nxt.kind:
        return None
    phase = (at - prev.at) / span
    height = prev.height_m + (nxt.height_m - prev.height_m) * (1 - math.cos(math.pi * phase)) / 2
    return TideState("rising" if nxt.kind == "high" else "falling", height, prev, nxt)


def state_out(s: TideState, tz: str) -> dict[str, Any]:
    return {
        "state": s.state,
        "height_m": round(s.height_m, 2),
        "approximate": True,
        "previous": extreme_out(s.previous, tz),
        "next": extreme_out(s.next, tz),
    }


__all__ = [
    "ATTRIBUTION",
    "ATTRIBUTION_URL",
    "BASE_URL",
    "MAX_GAP",
    "NEAREST_MAX_KM",
    "PROVIDER",
    "SOURCE_LABEL",
    "Extreme",
    "Station",
    "TideState",
    "build_day_request",
    "build_ports_request",
    "day_from_payload",
    "day_to_payload",
    "day_window",
    "distance_km",
    "extreme_out",
    "in_window",
    "is_no_data",
    "match_assigned",
    "nearest",
    "parse_day",
    "parse_ports",
    "ports_from_payload",
    "ports_to_payload",
    "state_at",
    "state_out",
    "utc_days",
]
