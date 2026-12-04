# SPDX-License-Identifier: AGPL-3.0-or-later
"""Weather for a shoot: provider parsing, window aggregation and findings. Pure, no I/O, no clock.

The forecast is an INPUT to planning, never a decision and never a guarantee. Three rules shape
everything here:

- **Honest about what is unknown.** A value the provider did not publish is `None`, never 0. A
  day beyond the horizon has no forecast («sin previsión todavía»): nothing is extrapolated. A
  figure carries where it came from (`Provenance`: source, model, fetched_at, stale, confidence).
- **Provider values only are cached; summaries are computed on read.** The thresholds are per
  workspace, so the cache stores what the provider said and nothing derived from our settings.
- **Times are instants.** Provider times are read as UTC instants, so DST can never shift an
  hour; local days and shot windows are built with `zoneinfo` from the location's IANA zone,
  never a fixed offset (ADR-016). `now` is always injected.

Providers (`PROVIDERS`): the instance picks one (`resolve_provider`). Each forecast carries the
provider that answered it, and its credit, horizon and model come from that provider's spec, never
from a module default, so a forecast is always credited to whoever made it.

- **MET Norway** (`MET_NORWAY`, the default): Locationforecast 2.0, data under CC BY 4.0 and
  NLOD, free for commercial use too. Every request identifies the instance with a `User-Agent`
  (its terms ban generic or fake ones). Hourly steps for about the first 60 hours, then 6-hour
  steps to about nine days. A 6-hour step is kept as ONE point that lasts six hours (`step_h`),
  never split into invented hours, and a window served by such steps is marked coarse (shown as
  low confidence). No visibility, no sunrise or sunset, and outside the Nordic area no gusts and
  no chance of rain: those stay `None`.
- **Open-Meteo** (`OPEN_METEO`): CC BY 4.0 data, but the free host is for non-commercial use;
  an instance with a commercial key or its own server can use it instead.

The sun is NOT taken from the provider: `sun.py` is the source of truth, a provider's
sunrise/sunset (only Open-Meteo gives one) is only a cross-check.
"""

from collections.abc import Iterable, Mapping
from dataclasses import dataclass, fields
from datetime import UTC, date, datetime, time, timedelta
import math
from typing import Any, Literal, TypedDict
from urllib.parse import urlencode
from zoneinfo import ZoneInfo

from lightwake_domain import sun
from lightwake_domain.ai.transport import HttpRequest, ProviderError


@dataclass(frozen=True)
class ProviderSpec:
    """One forecast provider: what is stored, where it is asked, how it is credited.

    `id` is the value of `weather_cache.provider` and of `Forecast.provider`; `integration` is
    the registry id (ADR-047) of its card on Ajustes → Integraciones.
    """

    id: str
    integration: str
    name: str
    model: str
    base_url: str
    attribution: str
    attribution_url: str
    #: Days it forecasts, today included. A day at or past this is «no forecast yet».
    horizon_days: int
    #: A forecast younger than this is never asked again, whatever the workspace's cache TTL
    #: and even when forced: MET Norway forbids repeating a request before its `Expires`.
    min_refetch_h: float = 0.0


MET_NORWAY = ProviderSpec(
    id="met-norway",
    integration="metno",
    name="MET Norway",
    model="locationforecast-2.0",
    # `complete`, not `compact`: only it has the low, mid and high cloud layers the light needs
    base_url="https://api.met.no/weatherapi/locationforecast/2.0/complete",
    attribution="Based on data from MET Norway (CC BY 4.0)",
    attribution_url="https://api.met.no/doc/License",
    horizon_days=9,  # «up to nine days into the future»; the last day often ends at noon
    min_refetch_h=1.0,  # its `Expires` is about 30 minutes ahead; an hour keeps clear of it
)

#: Open-Meteo's own automatic pick of national and global models (no `models=` in the request).
#: We do not know which underlying model answered, and we say so.
OPEN_METEO = ProviderSpec(
    id="open-meteo",
    integration="openmeteo",
    name="Open-Meteo",
    model="best_match",
    base_url="https://api.open-meteo.com/v1/forecast",
    attribution="Weather data by Open-Meteo.com (CC BY 4.0)",
    attribution_url="https://open-meteo.com/",
    horizon_days=16,
)

#: How an instance that sets no `WEATHER_USER_AGENT` names itself to the provider. MET Norway
#: refuses generic agents and asks each site for its own name and contact: an operator should set
#: theirs (a site, a repository or a non-personal address), never a person's private email.
DEFAULT_USER_AGENT = "Lightwake-selfhosted/1 (+https://github.com/martincollado/lightwake)"

PROVIDERS: dict[str, ProviderSpec] = {p.id: p for p in (MET_NORWAY, OPEN_METEO)}
#: The provider of an instance that sets nothing.
DEFAULT_PROVIDER = MET_NORWAY
#: The longest horizon of any provider: how many shoot days a page lists at most.
MAX_HORIZON_DAYS = max(p.horizon_days for p in PROVIDERS.values())


def provider_spec(provider_id: str) -> ProviderSpec:
    """The spec of a stored provider id. `KeyError` for one this code does not know."""
    return PROVIDERS[provider_id]


def resolve_provider(
    name: str | None, *, base_url: str | None = None, api_key: str | None = None
) -> ProviderSpec:
    """The instance's provider from its settings (`WEATHER_PROVIDER`: `metno` or `openmeteo`).

    Unset means MET Norway, except on an instance that set a key or a host: before MET Norway
    existed those could only be Open-Meteo's, so that instance keeps Open-Meteo and an upgrade
    never changes its source. A host for MET Norway (a proxy) needs `WEATHER_PROVIDER=metno`.
    """
    by_integration = {p.integration: p for p in PROVIDERS.values()}
    if name:
        try:
            return by_integration[name.strip().lower()]
        except KeyError:
            raise ValueError(f"unknown weather provider {name!r}") from None
    if api_key or base_url:
        return OPEN_METEO
    return DEFAULT_PROVIDER


#: Past this many days ahead the forecast is marked low confidence (it is indicative only).
LOW_CONFIDENCE_AFTER_DAYS = 7
#: Cache key resolution: 0.01 degrees (about 1.1 km), finer than the provider's own grid.
GRID_STEP_DEG = 0.01

HOURLY_VARIABLES = (
    "temperature_2m",
    "precipitation_probability",
    "precipitation",
    "cloud_cover",
    "cloud_cover_low",
    "cloud_cover_mid",
    "cloud_cover_high",
    "wind_speed_10m",
    "wind_gusts_10m",
    "visibility",
    "weather_code",
)
DAILY_VARIABLES = ("sunrise", "sunset")

Level = Literal["ok", "caution", "warn"]
Severity = Literal["info", "warn", "error"]


# ── Thresholds (per workspace: `workspaces.settings["weather_thresholds"]`) ────────────


@dataclass(frozen=True)
class Thresholds:
    """Deterministic limits behind every finding. GENERIC and OPERATIONAL, not legal and not
    your aircraft: a heavy drone tolerates more wind than a sub-250 g one, and the manufacturer's
    figure is the one that counts. Overridable per workspace; see `thresholds_from_settings`.
    """

    rain_prob_caution_pct: float = 40.0
    rain_prob_limit_pct: float = 70.0
    rain_mm_caution: float = 1.0  # total over the window
    wind_caution_ms: float = 8.0  # drone: consumer multirotors resist about 10-12 m/s
    wind_limit_ms: float = 11.0
    gust_caution_ms: float = 10.0
    gust_limit_ms: float = 12.0
    wind_sound_caution_ms: float = 5.0  # microphones: wind noise gets hard to clean up
    visibility_caution_m: float = 5000.0
    visibility_limit_m: float = 1500.0
    cloud_overcast_pct: float = 80.0  # window mean: flat, grey light
    cloud_low_golden_pct: float = 60.0  # low cloud on the horizon eats sunrise/sunset light
    cloud_high_golden_pct: float = 70.0  # high cloud: colour or flat light, look at the sky
    temp_cold_c: float = 0.0  # batteries lose capacity
    temp_hot_c: float = 40.0
    stale_after_h: float = 6.0  # past this a forecast is shown as out of date
    cache_ttl_h: float = 3.0  # fresher than this is served without asking the provider again


def thresholds_from_settings(raw: Mapping[str, Any] | None) -> Thresholds:
    """Reads `workspaces.settings["weather_thresholds"]`. Unknown or non-numeric keys are
    ignored (a typo must not break the page; it just keeps the default)."""
    if not raw:
        return Thresholds()
    known = {f.name for f in fields(Thresholds)}
    clean: dict[str, float] = {}
    for key, value in raw.items():
        if (
            key in known
            and isinstance(value, int | float)
            and not isinstance(value, bool)
            and math.isfinite(value)
            and value >= (-50 if key.startswith("temp_") else 0)
        ):
            clean[key] = float(value)
    return Thresholds(**clean)


# ── Data ────────────────────────────────────────────────────────────────────


@dataclass(frozen=True)
class HourlyPoint:
    """One provider hour starting at `at` (UTC). Any value may be unknown (`None`)."""

    at: datetime
    temperature_c: float | None = None
    precip_prob_pct: float | None = None
    precip_mm: float | None = None
    cloud_pct: float | None = None
    cloud_low_pct: float | None = None
    cloud_mid_pct: float | None = None
    cloud_high_pct: float | None = None
    wind_ms: float | None = None
    gust_ms: float | None = None
    visibility_m: float | None = None
    weather_code: int | None = None
    #: Hours this point stands for: 1, or 6 for MET Norway's medium range. Never split.
    step_h: int = 1

    @property
    def end(self) -> datetime:
        return self.at + timedelta(hours=self.step_h)


@dataclass(frozen=True)
class Forecast:
    """What the provider said for one grid point: the unit that is cached."""

    provider: str
    model: str
    fetched_at: datetime
    lat_e2: int
    lon_e2: int
    hours: tuple[HourlyPoint, ...]
    sunrises: tuple[datetime, ...] = ()
    sunsets: tuple[datetime, ...] = ()

    @property
    def first(self) -> datetime | None:
        return self.hours[0].at if self.hours else None

    @property
    def last_end(self) -> datetime | None:
        return self.hours[-1].end if self.hours else None


_POINT_FIELDS = tuple(f.name for f in fields(HourlyPoint) if f.name != "at")


def forecast_to_payload(f: Forecast) -> dict[str, Any]:
    """JSON-able form, stored in the cache. Instants as epoch seconds. A row from before a field
    was added has the wrong length and reads as a miss (`forecast_from_payload` raises)."""
    return {
        "model": f.model,
        "hours": [
            [int(h.at.timestamp()), *[getattr(h, name) for name in _POINT_FIELDS]] for h in f.hours
        ],
        "sunrises": [int(s.timestamp()) for s in f.sunrises],
        "sunsets": [int(s.timestamp()) for s in f.sunsets],
    }


def forecast_from_payload(
    payload: Mapping[str, Any], *, provider: str, fetched_at: datetime, lat_e2: int, lon_e2: int
) -> Forecast:
    hours = tuple(
        HourlyPoint(
            datetime.fromtimestamp(row[0], UTC), **dict(zip(_POINT_FIELDS, row[1:], strict=True))
        )
        for row in payload["hours"]
    )
    return Forecast(
        provider=provider,
        model=payload["model"],
        fetched_at=fetched_at,
        lat_e2=lat_e2,
        lon_e2=lon_e2,
        hours=hours,
        sunrises=tuple(datetime.fromtimestamp(s, UTC) for s in payload.get("sunrises", [])),
        sunsets=tuple(datetime.fromtimestamp(s, UTC) for s in payload.get("sunsets", [])),
    )


def grid_key(lat: float, lon: float) -> tuple[int, int]:
    """Rounded grid cell: the cache key AND the coordinate actually sent to the provider."""
    return round(lat / GRID_STEP_DEG), round(lon / GRID_STEP_DEG)


# ── Provider adapters ───────────────────────────────────────────────────────


def build_request(
    spec: ProviderSpec,
    lat_e2: int,
    lon_e2: int,
    *,
    user_agent: str,
    base_url: str | None = None,
    api_key: str | None = None,
) -> HttpRequest:
    """GET for the whole horizon of one grid cell. The query travels in the URL; the key, only
    Open-Meteo's commercial one, too (its API has no header for it). MET Norway never gets a key.
    """
    url = base_url or spec.base_url
    lat, lon = f"{lat_e2 * GRID_STEP_DEG:.2f}", f"{lon_e2 * GRID_STEP_DEG:.2f}"
    headers = {"User-Agent": user_agent, "Accept": "application/json"}
    if spec.id == MET_NORWAY.id:
        query = urlencode({"lat": lat, "lon": lon})
        return HttpRequest("GET", f"{url}?{query}", headers, timeout_s=10.0)
    params = {
        "latitude": lat,
        "longitude": lon,
        "hourly": ",".join(HOURLY_VARIABLES),
        "daily": ",".join(DAILY_VARIABLES),
        "wind_speed_unit": "ms",
        "timeformat": "unixtime",
        "timezone": "GMT",
        "forecast_days": str(spec.horizon_days),
    }
    if api_key:
        params["apikey"] = api_key
    return HttpRequest("GET", f"{url}?{urlencode(params)}", headers, timeout_s=10.0)


def parse(
    spec: ProviderSpec, body: Any, *, lat_e2: int, lon_e2: int, fetched_at: datetime
) -> Forecast:
    """Provider JSON to a `Forecast`, with the parser of `spec`."""
    parser = parse_met_norway if spec.id == MET_NORWAY.id else parse_open_meteo
    return parser(body, lat_e2=lat_e2, lon_e2=lon_e2, fetched_at=fetched_at)


def _num(value: Any) -> float | None:
    if isinstance(value, bool) or not isinstance(value, int | float) or not math.isfinite(value):
        return None
    return float(value)


def parse_open_meteo(body: Any, *, lat_e2: int, lon_e2: int, fetched_at: datetime) -> Forecast:
    """Provider JSON to a `Forecast`. Anything unreadable is a `ProviderError`, never a guess."""
    if not isinstance(body, dict) or body.get("error"):
        raise ProviderError("weather provider returned an error", reason=str(body)[:200])
    hourly = body.get("hourly")
    times = hourly.get("time") if isinstance(hourly, dict) else None
    if not isinstance(hourly, dict) or not isinstance(times, list) or not times:
        raise ProviderError("weather provider returned no hourly series")
    columns: dict[str, list[Any]] = {}
    for name in HOURLY_VARIABLES:
        column = hourly.get(name)
        if column is None:
            column = [None] * len(times)  # not published for this point: unknown, not zero
        if not isinstance(column, list) or len(column) != len(times):
            raise ProviderError("weather provider returned a malformed series", variable=name)
        columns[name] = column

    def at(i: int) -> datetime:
        stamp = times[i]
        if isinstance(stamp, bool) or not isinstance(stamp, int | float):
            raise ProviderError("weather provider returned an unreadable timestamp")
        return datetime.fromtimestamp(stamp, UTC)

    def opt_int(value: Any) -> int | None:
        number = _num(value)
        return None if number is None else int(number)

    points = tuple(
        HourlyPoint(
            at=at(i),
            temperature_c=_num(columns["temperature_2m"][i]),
            precip_prob_pct=_num(columns["precipitation_probability"][i]),
            precip_mm=_num(columns["precipitation"][i]),
            cloud_pct=_num(columns["cloud_cover"][i]),
            cloud_low_pct=_num(columns["cloud_cover_low"][i]),
            cloud_mid_pct=_num(columns["cloud_cover_mid"][i]),
            cloud_high_pct=_num(columns["cloud_cover_high"][i]),
            wind_ms=_num(columns["wind_speed_10m"][i]),
            gust_ms=_num(columns["wind_gusts_10m"][i]),
            visibility_m=_num(columns["visibility"][i]),
            weather_code=opt_int(columns["weather_code"][i]),
        )
        for i in range(len(times))
    )
    daily = body.get("daily") if isinstance(body.get("daily"), dict) else {}

    def instants(name: str) -> tuple[datetime, ...]:
        return tuple(
            datetime.fromtimestamp(v, UTC)
            for v in (daily.get(name) or [])
            if isinstance(v, int | float) and not isinstance(v, bool)
        )

    return Forecast(
        provider=OPEN_METEO.id,
        model=OPEN_METEO.model,
        fetched_at=fetched_at,
        lat_e2=lat_e2,
        lon_e2=lon_e2,
        hours=points,
        sunrises=instants("sunrise"),
        sunsets=instants("sunset"),
    )


#: MET Norway `symbol_code` (without `_day`/`_night`/`_polartwilight`) to the WMO weather code
#: the rest of the app reads (Open-Meteo's set). Sleet has no WMO code of its own: it is read as
#: snow of the same strength, the rougher of the two for a shoot. An unknown symbol is `None`.
MET_SYMBOL_WMO: dict[str, int] = {
    "clearsky": 0,
    "fair": 1,
    "partlycloudy": 2,
    "cloudy": 3,
    "fog": 45,
    "lightrainshowers": 80,
    "rainshowers": 81,
    "heavyrainshowers": 82,
    "lightrain": 61,
    "rain": 63,
    "heavyrain": 65,
    "lightsleetshowers": 85,
    "sleetshowers": 85,
    "heavysleetshowers": 86,
    "lightsleet": 71,
    "sleet": 73,
    "heavysleet": 75,
    "lightsnowshowers": 85,
    "snowshowers": 85,
    "heavysnowshowers": 86,
    "lightsnow": 71,
    "snow": 73,
    "heavysnow": 75,
}


def _mapping(value: Any) -> dict[str, Any]:
    """A nested object of the answer, or an empty one when it is missing or not an object: a value
    of the wrong shape is unknown, never a crash."""
    return value if isinstance(value, dict) else {}


def _met_code(summary: Any) -> int | None:
    symbol = summary.get("symbol_code") if isinstance(summary, dict) else None
    if not isinstance(symbol, str):
        return None
    base = symbol.split("_", 1)[0]
    if "thunder" in base:
        return 95
    return MET_SYMBOL_WMO.get(base)


def parse_met_norway(body: Any, *, lat_e2: int, lon_e2: int, fetched_at: datetime) -> Forecast:
    """Locationforecast 2.0 (compact or complete) to a `Forecast`.

    Each time step takes its instant values and its next period: `next_1_hours` where there is
    one (the short range), else `next_6_hours`, which makes a point of `step_h=6`. A step with no
    period at all (the last one) is dropped: there is nothing to say what it covers.
    """
    props = body.get("properties") if isinstance(body, dict) else None
    series = props.get("timeseries") if isinstance(props, dict) else None
    if not isinstance(series, list) or not series:
        raise ProviderError("weather provider returned no time series")
    points: list[HourlyPoint] = []
    for step in series:
        if not isinstance(step, dict) or not isinstance(step.get("data"), dict):
            raise ProviderError("weather provider returned a malformed time step")
        try:
            at = datetime.fromisoformat(str(step["time"]).replace("Z", "+00:00")).astimezone(UTC)
        except KeyError, ValueError:
            raise ProviderError("weather provider returned an unreadable timestamp") from None
        data = step["data"]
        instant = _mapping(_mapping(data.get("instant")).get("details"))
        period, hours = data.get("next_1_hours"), 1
        if not isinstance(period, dict):
            period, hours = data.get("next_6_hours"), 6
        if not isinstance(period, dict):
            continue
        details = _mapping(period.get("details"))
        points.append(
            HourlyPoint(
                at=at,
                temperature_c=_num(instant.get("air_temperature")),
                precip_prob_pct=_num(details.get("probability_of_precipitation")),
                precip_mm=_num(details.get("precipitation_amount")),
                cloud_pct=_num(instant.get("cloud_area_fraction")),
                cloud_low_pct=_num(instant.get("cloud_area_fraction_low")),
                cloud_mid_pct=_num(instant.get("cloud_area_fraction_medium")),
                cloud_high_pct=_num(instant.get("cloud_area_fraction_high")),
                wind_ms=_num(instant.get("wind_speed")),
                gust_ms=_num(instant.get("wind_speed_of_gust")),
                visibility_m=None,  # MET Norway publishes none (fog is an area fraction)
                weather_code=_met_code(period.get("summary")),
                step_h=hours,
            )
        )
    if not points:
        raise ProviderError("weather provider returned no time series")
    points.sort(key=lambda h: h.at)
    return Forecast(
        provider=MET_NORWAY.id,
        model=MET_NORWAY.model,
        fetched_at=fetched_at,
        lat_e2=lat_e2,
        lon_e2=lon_e2,
        hours=tuple(points),
    )


# ── Provenance, horizon, freshness ──────────────────────────────────────────

DayStatus = Literal["ok", "low_confidence", "beyond_horizon", "past"]


@dataclass(frozen=True)
class Provenance:
    """Where a figure came from. Attached to every summary, so nothing is shown anonymous."""

    source: str
    model: str
    fetched_at: datetime
    age_h: float
    stale: bool
    attribution: str
    attribution_url: str

    def label(self) -> str:
        return f"{self.source} ({self.model}) {self.fetched_at.astimezone(UTC):%Y-%m-%dT%H:%MZ}"


def provenance_of(f: Forecast, now: datetime, thresholds: Thresholds) -> Provenance:
    age = max((now - f.fetched_at).total_seconds() / 3600, 0.0)
    spec = provider_spec(f.provider)
    return Provenance(
        source=f.provider,
        model=f.model,
        fetched_at=f.fetched_at,
        age_h=round(age, 2),
        stale=age > thresholds.stale_after_h,
        attribution=spec.attribution,
        attribution_url=spec.attribution_url,
    )


def is_fresh(f: Forecast, now: datetime, thresholds: Thresholds) -> bool:
    return (now - f.fetched_at) <= timedelta(hours=thresholds.cache_ttl_h) or too_soon(f, now)


def too_soon(f: Forecast, now: datetime) -> bool:
    """Asking the provider again for this cell now would break its terms (`min_refetch_h`)."""
    return (now - f.fetched_at) < timedelta(hours=provider_spec(f.provider).min_refetch_h)


def day_status(on: date, now: datetime, tz: str, horizon_days: int) -> DayStatus:
    """Horizon rule (the provider's `horizon_days`). Nothing beyond it is ever extrapolated."""
    today = now.astimezone(ZoneInfo(tz)).date()
    ahead = (on - today).days
    if ahead < 0:
        return "past"
    if ahead >= horizon_days:
        return "beyond_horizon"
    if ahead > LOW_CONFIDENCE_AFTER_DAYS:
        return "low_confidence"
    return "ok"


def local_day(on: date, tz: str) -> tuple[datetime, datetime]:
    zone = ZoneInfo(tz)
    return (
        datetime.combine(on, time(0, 0), tzinfo=zone),
        datetime.combine(on + timedelta(days=1), time(0, 0), tzinfo=zone),
    )


# ── Window summary ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class WindowSummary:
    """Figures over a time window. `None` = the provider had nothing for it (unknown)."""

    start: datetime
    end: datetime
    hours: int  # provider hours that overlap the window
    cloud_mean_pct: float | None
    cloud_low_mean_pct: float | None
    cloud_mid_mean_pct: float | None
    cloud_high_mean_pct: float | None
    precip_prob_max_pct: float | None
    precip_mm_total: float | None
    wind_max_ms: float | None
    gust_max_ms: float | None
    visibility_min_m: float | None
    temp_min_c: float | None
    temp_max_c: float | None
    weather_code_worst: int | None  # highest WMO code in the window (higher is rougher)
    partial: bool  # the provider series does not cover the whole window
    #: Some of it comes from steps longer than an hour (MET Norway's 6-hour medium range): the
    #: figures are of those whole steps, so the window is shown as low confidence.
    coarse: bool = False


def _mean(values: Iterable[float | None]) -> float | None:
    got = [v for v in values if v is not None]
    return round(sum(got) / len(got), 1) if got else None


def _max(values: Iterable[float | None]) -> float | None:
    got = [v for v in values if v is not None]
    return max(got) if got else None


def _min(values: Iterable[float | None]) -> float | None:
    got = [v for v in values if v is not None]
    return min(got) if got else None


def summarize_window(f: Forecast, start: datetime, end: datetime) -> WindowSummary | None:
    """Aggregates the provider points overlapping [start, end). `None` when there are none.

    A point stands for [at, at + step_h). Precipitation is summed, wind and gusts take the maximum
    (the worst moment is what hurts a shot), visibility the minimum, cloud the mean. A longer
    step that only touches the window counts whole: its rain is not divided by a guess.
    """
    pts = [h for h in f.hours if h.at < end and h.end > start]
    if not pts:
        return None
    precip = [h.precip_mm for h in pts if h.precip_mm is not None]
    codes = [h.weather_code for h in pts if h.weather_code is not None]
    covered = pts[0].at <= start and pts[-1].end >= end
    return WindowSummary(
        start=start,
        end=end,
        hours=len(pts),
        cloud_mean_pct=_mean(h.cloud_pct for h in pts),
        cloud_low_mean_pct=_mean(h.cloud_low_pct for h in pts),
        cloud_mid_mean_pct=_mean(h.cloud_mid_pct for h in pts),
        cloud_high_mean_pct=_mean(h.cloud_high_pct for h in pts),
        precip_prob_max_pct=_max(h.precip_prob_pct for h in pts),
        precip_mm_total=round(sum(precip), 2) if precip else None,
        wind_max_ms=_max(h.wind_ms for h in pts),
        gust_max_ms=_max(h.gust_ms for h in pts),
        visibility_min_m=_min(h.visibility_m for h in pts),
        temp_min_c=_min(h.temperature_c for h in pts),
        temp_max_c=_max(h.temperature_c for h in pts),
        weather_code_worst=max(codes) if codes else None,
        partial=not covered,
        coarse=any(h.step_h > 1 for h in pts),
    )


class Finding(TypedDict):
    severity: Severity
    title_key: str
    params: dict[str, Any]
    figure: float
    unit: str
    source: str


FINDING_KEYS = (
    "weather.finding.cloud_overcast",
    "weather.finding.cloud_low_golden",
    "weather.finding.cloud_high_golden",
    "weather.finding.rain_prob",
    "weather.finding.rain_amount",
    "weather.finding.wind",
    "weather.finding.gusts",
    "weather.finding.wind_sound",
    "weather.finding.visibility",
    "weather.finding.cold",
    "weather.finding.heat",
)

#: Light kinds of `sun.py` windows where low/high cloud changes the light of the shot.
LIGHT_KINDS = frozenset({"golden", "blue", "low"})


def weather_findings(
    summary: WindowSummary | None,
    provenance: Provenance,
    thresholds: Thresholds | None = None,
    *,
    light_kind: str | None = None,
) -> list[Finding]:
    """Findings for a window, deterministic and explained: each one names the figure and the
    threshold it crossed. Missing data produces no finding (silence is not «all clear»: the
    card says what is unknown). `light_kind` is the sun window the shot wants (golden, blue,
    low, day...), which is what makes cloud layers matter. The assistant calls this.

    Severities follow the criteria engine: warn for a caution, error for a limit.
    """
    if summary is None:
        return []
    t = thresholds or Thresholds()
    src = provenance.label()
    out: list[Finding] = []

    def add(sev: Severity, key: str, figure: float, unit: str, **params: Any) -> None:
        out.append(
            {
                "severity": sev,
                "title_key": f"weather.finding.{key}",
                "params": {"figure": figure, "unit": unit, **params},
                "figure": figure,
                "unit": unit,
                "source": src,
            }
        )

    def graded(
        key: str,
        value: float | None,
        caution: float,
        limit: float,
        unit: str,
        *,
        below: bool = False,
    ) -> None:
        if value is None:
            return
        hit = (lambda v, th: v <= th) if below else (lambda v, th: v >= th)
        if hit(value, limit):
            add("error", key, value, unit, threshold=limit)
        elif hit(value, caution):
            add("warn", key, value, unit, threshold=caution)

    in_light = light_kind in LIGHT_KINDS
    low, high = summary.cloud_low_mean_pct, summary.cloud_high_mean_pct
    if in_light and low is not None and low >= t.cloud_low_golden_pct:
        add(
            "warn", "cloud_low_golden", low, "%", threshold=t.cloud_low_golden_pct, light=light_kind
        )
    if in_light and high is not None and high >= t.cloud_high_golden_pct:
        add(
            "info",
            "cloud_high_golden",
            high,
            "%",
            threshold=t.cloud_high_golden_pct,
            light=light_kind,
        )
    if (
        summary.cloud_mean_pct is not None
        and summary.cloud_mean_pct >= t.cloud_overcast_pct
        and not (
            in_light
            and summary.cloud_low_mean_pct is not None
            and summary.cloud_low_mean_pct >= t.cloud_low_golden_pct
        )
    ):
        add("info", "cloud_overcast", summary.cloud_mean_pct, "%", threshold=t.cloud_overcast_pct)
    graded(
        "rain_prob",
        summary.precip_prob_max_pct,
        t.rain_prob_caution_pct,
        t.rain_prob_limit_pct,
        "%",
    )
    if summary.precip_mm_total is not None and summary.precip_mm_total >= t.rain_mm_caution:
        add("warn", "rain_amount", summary.precip_mm_total, "mm", threshold=t.rain_mm_caution)
    graded("wind", summary.wind_max_ms, t.wind_caution_ms, t.wind_limit_ms, "m/s")
    graded("gusts", summary.gust_max_ms, t.gust_caution_ms, t.gust_limit_ms, "m/s")
    if summary.wind_max_ms is not None and summary.wind_max_ms >= t.wind_sound_caution_ms:
        add("info", "wind_sound", summary.wind_max_ms, "m/s", threshold=t.wind_sound_caution_ms)
    graded(
        "visibility",
        summary.visibility_min_m,
        t.visibility_caution_m,
        t.visibility_limit_m,
        "m",
        below=True,
    )
    if summary.temp_min_c is not None and summary.temp_min_c <= t.temp_cold_c:
        add("warn", "cold", summary.temp_min_c, "°C", threshold=t.temp_cold_c)
    if summary.temp_max_c is not None and summary.temp_max_c >= t.temp_hot_c:
        add("warn", "heat", summary.temp_max_c, "°C", threshold=t.temp_hot_c)
    return out


def level_of(findings: Iterable[Finding]) -> Level:
    sevs = {f["severity"] for f in findings}
    if "error" in sevs:
        return "warn"
    if "warn" in sevs:
        return "caution"
    return "ok"


# ── Shot windows (what light a shot wants, from the structured `window.light`) ──

_LIGHT_ALIASES = {
    "before_sunrise": "before_sunrise",
    "antes_del_sol": "before_sunrise",
    "blue_hour_morning": "blue_am",
    "hora_azul_manana": "blue_am",
    "golden_hour_morning": "golden_am",
    "hora_dorada_manana": "golden_am",
    "day": "day",
    "dia": "day",
    "golden_hour_evening": "golden_pm",
    "hora_dorada_tarde": "golden_pm",
    "blue_hour_evening": "blue_pm",
    "hora_azul_tarde": "blue_pm",
    "night": "night",
    "noche": "night",
    "any": "any",
    "cualquiera": "any",
}


@dataclass(frozen=True)
class Span:
    kind: str  # sun.py kind: golden, blue, low, day, night, or "daylight" / "any" for fallbacks
    start: datetime
    end: datetime


def _norm(token: object) -> str:
    return (
        str(token)
        .strip()
        .lower()
        .replace(" ", "_")
        .replace("á", "a")
        .replace("ñ", "n")
        .replace("í", "i")
        .replace("ú", "u")
        .replace("é", "e")
        .replace("ó", "o")
    )


def shot_spans(
    window: Mapping[str, Any] | None, on: date, lat: float, lon: float, tz: str
) -> tuple[Literal["shot_window", "daylight"], list[Span]]:
    """The time spans a shot wants on `on`, from its structured window, else the daylight.

    `basis` says which: `shot_window` when the shot declares the light it wants and we could
    map it, `daylight` when it declares nothing (sunrise to sunset, shown as such: shots carry
    no clock time and one is never implied). The sun comes from `sun.py`.
    """
    day = sun.solar_day(on, lat, lon, tz)
    noon = day.noon
    spans: list[Span] = []
    wanted = {
        _LIGHT_ALIASES[k]
        for k in (_norm(x) for x in ((window or {}).get("light") or []))
        if k in _LIGHT_ALIASES
    }
    start_of_day, end_of_day = local_day(on, tz)
    for w in day.windows:
        morning = w.start < noon
        if (
            (w.kind == "golden" and wanted & {"golden_am" if morning else "golden_pm"})
            or (w.kind == "blue" and wanted & {"blue_am" if morning else "blue_pm"})
            or (w.kind in {"day", "low"} and "day" in wanted)
            or (w.kind == "night" and "night" in wanted)
        ):
            spans.append(Span(w.kind, w.start, w.end))
        if (
            "before_sunrise" in wanted
            and morning
            and day.sunrise is not None
            and w.kind in {"night", "blue", "golden"}
            and w.start < day.sunrise
        ):
            spans.append(Span(w.kind, w.start, min(w.end, day.sunrise)))
    if "any" in wanted:
        return "shot_window", [Span("any", start_of_day, end_of_day)]
    if spans:
        return "shot_window", _merge(spans)
    if day.sunrise and day.sunset:
        return "daylight", [Span("daylight", day.sunrise, day.sunset)]
    return "daylight", [Span("daylight", start_of_day, end_of_day)]


def _merge(spans: list[Span]) -> list[Span]:
    spans = sorted(spans, key=lambda s: s.start)
    out: list[Span] = [spans[0]]
    for s in spans[1:]:
        last = out[-1]
        if s.start <= last.end and s.kind == last.kind:
            out[-1] = Span(last.kind, last.start, max(last.end, s.end))
        else:
            out.append(s)
    return out


# ── Sun cross-check (provider vs ours; ours is the truth) ───────────────────


def sun_crosscheck(f: Forecast, on: date, tz: str, ours: sun.SolarDay) -> dict[str, Any]:
    """Provider sunrise/sunset for the local date next to ours, with the gap in minutes."""
    zone = ZoneInfo(tz)

    def pick(instants: tuple[datetime, ...]) -> datetime | None:
        return next((i for i in instants if i.astimezone(zone).date() == on), None)

    def gap(theirs: datetime | None, mine: datetime | None) -> float | None:
        if theirs is None or mine is None:
            return None
        return round((theirs - mine).total_seconds() / 60, 1)

    pr, ps = pick(f.sunrises), pick(f.sunsets)
    return {
        "provider_sunrise": pr.isoformat() if pr else None,
        "provider_sunset": ps.isoformat() if ps else None,
        "sunrise_gap_min": gap(pr, ours.sunrise),
        "sunset_gap_min": gap(ps, ours.sunset),
    }


def summary_to_dict(s: WindowSummary | None) -> dict[str, Any] | None:
    if s is None:
        return None
    return {
        "start": s.start.isoformat(),
        "end": s.end.isoformat(),
        "hours": s.hours,
        "partial": s.partial,
        "coarse": s.coarse,
        "cloud_pct": s.cloud_mean_pct,
        "cloud_low_pct": s.cloud_low_mean_pct,
        "cloud_mid_pct": s.cloud_mid_mean_pct,
        "cloud_high_pct": s.cloud_high_mean_pct,
        "precip_prob_pct": s.precip_prob_max_pct,
        "precip_mm": s.precip_mm_total,
        "wind_ms": s.wind_max_ms,
        "gust_ms": s.gust_max_ms,
        "visibility_m": s.visibility_min_m,
        "temp_min_c": s.temp_min_c,
        "temp_max_c": s.temp_max_c,
        "weather_code": s.weather_code_worst,
    }


def provenance_to_dict(p: Provenance) -> dict[str, Any]:
    return {
        "source": p.source,
        "model": p.model,
        "fetched_at": p.fetched_at.isoformat(),
        "age_h": p.age_h,
        "stale": p.stale,
        "attribution": p.attribution,
        "attribution_url": p.attribution_url,
    }


__all__ = [
    "DEFAULT_PROVIDER",
    "DEFAULT_USER_AGENT",
    "FINDING_KEYS",
    "MAX_HORIZON_DAYS",
    "MET_NORWAY",
    "OPEN_METEO",
    "PROVIDERS",
    "Finding",
    "Forecast",
    "HourlyPoint",
    "Provenance",
    "ProviderSpec",
    "Span",
    "Thresholds",
    "WindowSummary",
    "build_request",
    "day_status",
    "forecast_from_payload",
    "forecast_to_payload",
    "grid_key",
    "is_fresh",
    "level_of",
    "local_day",
    "parse",
    "parse_met_norway",
    "parse_open_meteo",
    "provenance_of",
    "provider_spec",
    "resolve_provider",
    "shot_spans",
    "summarize_window",
    "sun_crosscheck",
    "thresholds_from_settings",
    "too_soon",
    "weather_findings",
]
