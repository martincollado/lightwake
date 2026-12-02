# SPDX-License-Identifier: AGPL-3.0-or-later
"""The drone briefing of a place and a day, asked to Aerset (ADR-047). Pure, no I/O, no clock.

Aerset (a separate product) publishes `GET /v1/drones/briefing` for a studio's read-only API key
(`aek_…`, scope `drones:read`): the permit engine over the Spanish UAS catalogue, the UAS zones and
NOTAMs of that day, the forecast verdict and the nearest aerodromes, each with its source. Its
contract lives in Aerset's repository (`docs/api/briefing-de-dron.md`); this module reads the
fields Lightwake shows and nothing else.

Three rules:

- **Only coordinates and a date leave the instance.** The request carries `lat`, `lon` and `date`
  and the key, never a project, a location name, a person or the workspace. `height_m` and
  `environment` are not sent either: Aerset then assumes the 120 m ceiling and the URBAN
  environment, the side that demands more paperwork, and says so (`environment_assumed`).
- **Advice with its sources, never a permission.** The disclaimer and the sources travel with the
  data, and every place that shows a figure shows them too.
- **`sections` decides, never the length of a list.** A section that could not be consulted is
  `None`; an empty list in a section marked unavailable does not mean «nothing here».
"""

from collections.abc import Mapping
from datetime import date
from typing import Any, Final
from urllib.parse import urlencode

from lightwake_domain.ai.transport import HttpRequest, HttpResponse

PROVIDER: Final = "aerset"
PATH: Final = "/v1/drones/briefing"
#: Aerset's contract version this reader was written against (its `schema_version`).
SCHEMA_VERSION: Final = "2026-12-02"
#: How long a stored answer is shown as current. NOTAMs change within a day; every call spends
#: one briefing of the studio's monthly Aerset allowance, so a page view must not trigger one.
FRESH_HOURS: Final = 6
#: Aerset answers from yesterday up to a year ahead (`briefing.date_out_of_range` otherwise).
MAX_DAYS_AHEAD: Final = 365
TIMEOUT_S: Final = 20.0
SECTIONS: Final = ("requirements", "airspace", "weather", "aerodromes")
MAX_REQUIREMENTS: Final = 12
MAX_ZONES: Final = 12
MAX_CONCERNS: Final = 4

# Why there is no fresh briefing. Stable words the web and the assistant translate.
NOT_ENABLED: Final = "not_enabled"  # the integration is off, unconfigured or the network is off
NO_COORDINATES: Final = "no_coordinates"
PAST_DATE: Final = "past_date"
OUT_OF_RANGE: Final = "out_of_range"
NOT_CONSULTED: Final = "not_consulted"  # nothing stored and this person cannot spend the quota
KEY_REJECTED: Final = "key_rejected"  # 401 / 403
QUOTA_EXHAUSTED: Final = "quota_exhausted"  # 402
RATE_LIMITED: Final = "rate_limited"  # 429
UNAVAILABLE: Final = "unavailable"  # transport failure, 5xx, unreadable answer


def round_coord(value: float) -> float:
    """Four decimals (about 11 m): the precision sent and the cache key."""
    return round(float(value), 4)


def date_reason(on: date, today: date) -> str | None:
    """Why Aerset would refuse this date, before asking (it accepts yesterday to +365 days)."""
    if (today - on).days > 1:
        return PAST_DATE
    if (on - today).days > MAX_DAYS_AHEAD:
        return OUT_OF_RANGE
    return None


def build_request(base_url: str, api_key: str, lat: float, lon: float, on: date) -> HttpRequest:
    """The one request: GET with `lat`, `lon` and `date` in the query, the key in a header."""
    query = urlencode(
        {"lat": f"{round_coord(lat):.4f}", "lon": f"{round_coord(lon):.4f}", "date": on.isoformat()}
    )
    return HttpRequest(
        "GET",
        f"{base_url.rstrip('/')}{PATH}?{query}",
        headers={"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
        timeout_s=TIMEOUT_S,
    )


def refusal_reason(response: HttpResponse) -> str:
    """The state a non-2xx answer maps to (Aerset's documented errors)."""
    status = response.status
    if status in (401, 403):
        return KEY_REJECTED
    if status == 402:
        return QUOTA_EXHAUSTED
    if status == 429:
        return RATE_LIMITED
    if status == 422:
        return OUT_OF_RANGE
    return UNAVAILABLE


def _text(value: Any, limit: int = 300) -> str | None:
    if not isinstance(value, str) or not value.strip():
        return None
    value = value.strip()
    return value if len(value) <= limit else value[: limit - 1] + "…"


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float):
        return None
    return float(value)


def _map(value: Any) -> Mapping[str, Any]:
    return value if isinstance(value, Mapping) else {}


def _section(raw: Mapping[str, Any], name: str) -> dict[str, Any]:
    s = _map(_map(raw.get("sections")).get(name))
    present = isinstance(raw.get(name), Mapping)
    return {"available": bool(s.get("available")) and present, "reason": _text(s.get("reason"), 40)}


def _list(value: object) -> list[Any]:
    """A list from the provider, or nothing: a malformed field never raises."""
    return value if isinstance(value, list) else []


def _requirements(block: Mapping[str, Any] | None) -> list[dict[str, Any]] | None:
    if not isinstance(block, Mapping):
        return None
    out = []
    items = block.get("requirements")
    for r in _list(items):
        if not isinstance(r, Mapping) or not _text(r.get("title")):
            continue
        out.append(
            {
                "code": _text(r.get("code"), 60),
                "title": _text(r.get("title")),
                "authority": _text(r.get("authority"), 120),
                "lead_time_days": r.get("lead_time_days")
                if isinstance(r.get("lead_time_days"), int)
                else None,
                "deadline": _text(r.get("deadline"), 10),
                # `reachable` is False when the deadline has already passed for that date.
                "late": r.get("reachable") is False,
                "source_url": _text(r.get("source_url"), 500),
            }
        )
    # The ones with a deadline first (soonest first), then the standing ones, as Aerset lists them.
    out.sort(key=lambda r: (r["deadline"] is None, r["deadline"] or ""))
    return out[:MAX_REQUIREMENTS]


def _zones(raw: Mapping[str, Any]) -> list[str] | None:
    for name in ("airspace", "requirements"):
        block = raw.get(name)
        if isinstance(block, Mapping) and isinstance(block.get("zones"), list):
            names = [_text(z.get("name"), 120) for z in block["zones"] if isinstance(z, Mapping)]
            return list(dict.fromkeys(n for n in names if n))[:MAX_ZONES]
    return None


def _airspace(block: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(block, Mapping):
        return None
    freqs = [
        {
            "service": _text(f.get("service"), 20),
            "value": _text(f.get("value"), 20),
            "name": _text(f.get("name"), 80),
        }
        for f in _list(block.get("frequencies"))
        if isinstance(f, Mapping) and _text(f.get("value"), 20)
    ]
    notams = block.get("notams")
    return {
        "notams": len(notams) if isinstance(notams, list) else None,
        "frequencies": freqs[:4],
        "viewer_url": _text(block.get("viewer_url"), 500),
    }


def _weather(block: Mapping[str, Any] | None) -> dict[str, Any] | None:
    if not isinstance(block, Mapping):
        return None
    window = _map(block.get("window"))
    raw_concerns = window.get("concerns")
    concerns = [
        m for c in _list(raw_concerns) if isinstance(c, Mapping) and (m := _text(c.get("message")))
    ]
    return {"worst": _text(window.get("worst"), 20), "concerns": concerns[:MAX_CONCERNS]}


def _aerodrome(raw: Mapping[str, Any]) -> dict[str, Any] | None:
    block = raw.get("aerodromes")
    if isinstance(block, Mapping):
        items = block.get("aerodromes")
        for a in _list(items):
            if isinstance(a, Mapping) and _text(a.get("name")):
                return {
                    "name": _text(a.get("name"), 120),
                    "distance_km": _num(a.get("distance_km")),
                }
    req = raw.get("requirements")
    km = _num(req.get("nearest_aerodrome_km")) if isinstance(req, Mapping) else None
    return {"name": None, "distance_km": km} if km is not None else None


def view(raw: Mapping[str, Any]) -> dict[str, Any]:
    """What Lightwake keeps and shows of one 200 answer. Unknown fields are ignored."""
    quota = _map(raw.get("quota"))
    sources = _list(raw.get("sources"))
    req = raw.get("requirements")
    viewer = (_airspace(raw.get("airspace")) or {}).get("viewer_url") or (
        _text(req.get("viewer_url"), 500) if isinstance(req, Mapping) else None
    )
    return {
        "schema_version": _text(raw.get("schema_version"), 20),
        "date": _text(raw.get("date"), 10),
        "checked_at": _text(raw.get("checked_at"), 40),
        "height_m": raw.get("height_m") if isinstance(raw.get("height_m"), int) else None,
        "environment": _text(raw.get("environment"), 30),
        "environment_assumed": raw.get("environment_assumed") is not False,
        "sections": {name: _section(raw, name) for name in SECTIONS},
        "requirements": _requirements(req),
        "zones": _zones(raw),
        "airspace": _airspace(raw.get("airspace")),
        "weather": _weather(raw.get("weather")),
        "aerodrome": _aerodrome(raw),
        "sources": [s for s in (_text(x) for x in sources) if s][:6],
        "disclaimer": _text(raw.get("disclaimer"), 800),
        "viewer_url": viewer,
        "quota": {
            "used": quota.get("used") if isinstance(quota.get("used"), int) else None,
            "limit": quota.get("limit") if isinstance(quota.get("limit"), int) else None,
        },
    }


def any_available(v: Mapping[str, Any]) -> bool:
    return any(_map(s).get("available") for s in _map(v.get("sections")).values())


__all__ = [
    "FRESH_HOURS",
    "PROVIDER",
    "build_request",
    "date_reason",
    "refusal_reason",
    "round_coord",
    "view",
]
