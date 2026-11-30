# SPDX-License-Identifier: AGPL-3.0-or-later
"""Weather for a shoot: provider parsing, window aggregation and findings. Pure, no I/O, no clock.

The forecast is an INPUT to planning, never a decision and never a guarantee. Three rules shape
everything here:

- **Honest about what is unknown.** A value the provider did not publish is `None`, never 0. A
  day beyond the horizon has no forecast («sin previsión todavía»): nothing is extrapolated. A
  figure carries where it came from (`Provenance`: source, model, fetched_at, stale, confidence).
- **Provider values only are cached; summaries are computed on read.** The thresholds are per
  workspace, so the cache stores what Open-Meteo said and nothing derived from our settings.
- **Times are instants.** The provider is asked with `timeformat=unixtime` (UTC), so DST can
  never shift an hour; local days and shot windows are built with `zoneinfo` from the location's
  IANA zone, never a fixed offset (ADR-016). `now` is always injected.

Source and licence: Open-Meteo (https://open-meteo.com). The data is CC BY 4.0, so attribution is
required wherever it is shown (`ATTRIBUTION`). The free endpoint is for non-commercial use; this
project is open source and self-hosted, and each instance operator is responsible for their own
use (a commercial key and host can be configured, see `build_request`). The sun is NOT taken from
the provider: `sun.py` is the source of truth, the provider's sunrise/sunset is only a cross-check.

Model: requests carry no `models=`, which Open-Meteo calls `best_match` (its own automatic pick of
national and global models). We do not know which underlying model answered, and we say so.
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

PROVIDER = "open-meteo"
MODEL = "best_match"
BASE_URL = "https://api.open-meteo.com/v1/forecast"
ATTRIBUTION = "Weather data by Open-Meteo.com (CC BY 4.0)"
ATTRIBUTION_URL = "https://open-meteo.com/"

#: Days the provider forecasts, today included. A day at or past this is «no forecast yet».
HORIZON_DAYS = 16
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
        return self.hours[-1].at + timedelta(hours=1) if self.hours else None


_POINT_FIELDS = tuple(f.name for f in fields(HourlyPoint) if f.name != "at")


def forecast_to_payload(f: Forecast) -> dict[str, Any]:
    """JSON-able form, stored in the cache. Instants as epoch seconds."""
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
        model=payload.get("model", MODEL),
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


# ── Provider adapter: Open-Meteo ────────────────────────────────────────────


def build_request(
    lat_e2: int, lon_e2: int, *, base_url: str = BASE_URL, api_key: str | None = None
) -> HttpRequest:
    """GET for the full 16-day window of one grid cell. The query travels in the URL."""
    params = {
        "latitude": f"{lat_e2 * GRID_STEP_DEG:.2f}",
        "longitude": f"{lon_e2 * GRID_STEP_DEG:.2f}",
        "hourly": ",".join(HOURLY_VARIABLES),
        "daily": ",".join(DAILY_VARIABLES),
        "wind_speed_unit": "ms",
        "timeformat": "unixtime",
        "timezone": "GMT",
        "forecast_days": str(HORIZON_DAYS),
    }
    if api_key:
        params["apikey"] = api_key
    return HttpRequest("GET", f"{base_url}?{urlencode(params)}", timeout_s=10.0)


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
        provider=PROVIDER,
        model=MODEL,
        fetched_at=fetched_at,
        lat_e2=lat_e2,
        lon_e2=lon_e2,
        hours=points,
        sunrises=instants("sunrise"),
        sunsets=instants("sunset"),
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
    attribution: str = ATTRIBUTION

    def label(self) -> str:
        return f"{self.source} ({self.model}) {self.fetched_at.astimezone(UTC):%Y-%m-%dT%H:%MZ}"


def provenance_of(f: Forecast, now: datetime, thresholds: Thresholds) -> Provenance:
    age = max((now - f.fetched_at).total_seconds() / 3600, 0.0)
    return Provenance(
        source=f.provider,
        model=f.model,
        fetched_at=f.fetched_at,
        age_h=round(age, 2),
        stale=age > thresholds.stale_after_h,
    )


def is_fresh(f: Forecast, now: datetime, thresholds: Thresholds) -> bool:
    return (now - f.fetched_at) <= timedelta(hours=thresholds.cache_ttl_h)


def day_status(on: date, now: datetime, tz: str) -> DayStatus:
    """Horizon rule. Nothing beyond `HORIZON_DAYS` is ever extrapolated."""
    today = now.astimezone(ZoneInfo(tz)).date()
    ahead = (on - today).days
    if ahead < 0:
        return "past"
    if ahead >= HORIZON_DAYS:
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
    """Aggregates the provider hours overlapping [start, end). `None` when there are none.

    An hour stands for [at, at + 1 h). Precipitation is summed, wind and gusts take the maximum
    (the worst moment is what hurts a shot), visibility the minimum, cloud the mean.
    """
    one_hour = timedelta(hours=1)
    pts = [h for h in f.hours if h.at < end and h.at + one_hour > start]
    if not pts:
        return None
    precip = [h.precip_mm for h in pts if h.precip_mm is not None]
    codes = [h.weather_code for h in pts if h.weather_code is not None]
    covered = pts[0].at <= start and pts[-1].at + one_hour >= end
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
    }


__all__ = [
    "ATTRIBUTION",
    "ATTRIBUTION_URL",
    "BASE_URL",
    "FINDING_KEYS",
    "HORIZON_DAYS",
    "Finding",
    "Forecast",
    "HourlyPoint",
    "Provenance",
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
    "parse_open_meteo",
    "provenance_of",
    "shot_spans",
    "summarize_window",
    "sun_crosscheck",
    "thresholds_from_settings",
    "weather_findings",
]
