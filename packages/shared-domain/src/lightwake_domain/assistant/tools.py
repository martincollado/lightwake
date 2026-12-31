# SPDX-License-Identifier: AGPL-3.0-or-later
"""The assistant's READ tools (ADR-025, chat): what a specialist may look up while it answers.

Read tools only read, are bounded, and go through the same services as the API and the MCP. They
are not the proposal vocabulary: a proposal is a card the user accepts; a read changes nothing.

- Each call runs in its OWN short `workspace_scope` transaction with the actor's role, never held
  while the model thinks.
- Every output is bounded: a page (`limit` <= 25, `offset`), short fields, and a JSON of at most
  `MAX_OUTPUT_CHARS`. When something is left out, `truncated` is true and `total` says how much
  there is.
- A result is data a user (or a source) wrote: it reaches the model fenced as untrusted, never as
  instructions (`profiles.fence`, the turn's own key).
- Tides and weather are only looked up when the instance has the network and the source switched
  on; otherwise, or whenever the source does not answer with a figure, the answer is
  `{"status": "check"}` («compruébalo»): never a figure.
- Privacy: contacts, serial numbers, registrations and notes of gear never leave in a result.
"""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
import json
import logging
from typing import TYPE_CHECKING, Any, Final
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lightwake_domain import exchange
from lightwake_domain.assistant import figures, messages
from lightwake_domain.assistant.profiles import fence
from lightwake_domain.assistant.verdicts import find_verdict
from lightwake_domain.auth import Actor
from lightwake_domain.db import workspace_scope
from lightwake_domain.errors import DomainError, NotFoundError, ValidationError
from lightwake_domain.services import audio as audio_svc
from lightwake_domain.services import canvas as canvas_svc
from lightwake_domain.services import day_plan as day_plan_svc
from lightwake_domain.services import drone_briefing as drone_svc
from lightwake_domain.services import gear as gear_svc
from lightwake_domain.services import locations as locations_svc
from lightwake_domain.services import media as media_svc
from lightwake_domain.services import studio as studio_svc
from lightwake_domain.services import tides as tides_svc
from lightwake_domain.services import weather as weather_svc

if TYPE_CHECKING:
    from lightwake_domain.assistant.service import Runtime

log = logging.getLogger(__name__)

MAX_ROUNDS: Final = (
    5  # model calls of a turn (plus a closing one, no tools); the 5th runs no read tool
)
MAX_LIMIT: Final = 25
DEFAULT_LIMIT: Final = 10
FIELD_CHARS: Final = 240
MAX_OUTPUT_CHARS: Final = 6000
TRACE_OUTPUT_CHARS: Final = 2000
MAX_TIDE_DAYS: Final = 3

Event = dict[str, Any]
Payload = dict[str, Any]
CHECK: Final[Payload] = {"status": "check"}


@dataclass
class ToolData:
    """What a handler returns: the payload and the key (plus parameters) of its summary line."""

    payload: Payload
    key: str
    params: dict[str, Any] = field(default_factory=dict)
    ok: bool = True


@dataclass
class ToolContext:
    session: AsyncSession
    actor: Actor
    ref: str
    runtime: Runtime
    locale: str
    sources: dict[str, Any]  # the tide and weather sources of the turn (one memo per turn)

    def tide_source(self) -> tides_svc.TideSource | None:
        """The tide source, only when the instance allows the network AND configured one."""
        make = self.runtime.tide_source
        if not self.runtime.network_enabled or make is None:
            return None
        src = self.sources.setdefault("tide", make())
        return src if src.network_enabled else None

    def weather_source(self) -> weather_svc.WeatherSource | None:
        make = self.runtime.weather_source
        if not self.runtime.network_enabled or make is None:
            return None
        src = self.sources.setdefault("weather", make())
        return src if src.network_enabled else None

    def drone_source(self) -> drone_svc.DroneSource | None:
        make = self.runtime.drone_source
        if make is None:
            return None
        src = self.sources.setdefault("drone", make())
        return src if src.network_enabled else None


Handler = Callable[[ToolContext, dict[str, Any]], Awaitable[ToolData]]


@dataclass(frozen=True)
class ReadTool:
    name: str
    description: str
    props: dict[str, Any]
    handler: Handler
    required: tuple[str, ...] = ()

    def declaration(self) -> dict[str, Any]:
        """The same shape as a proposal tool (`name`, `description`, `input_schema`)."""
        return {
            "name": self.name,
            "description": self.description,
            "input_schema": {
                "type": "object",
                "properties": self.props,
                "required": list(self.required),
            },
        }


# ── Bounding ────────────────────────────────────────────────────────────────


def clip(value: Any, chars: int = FIELD_CHARS, depth: int = 0) -> Any:
    """Strings cut at `chars`, lists at 40 entries, nesting at 4 levels: no field can swell."""
    if isinstance(value, str):
        return value if len(value) <= chars else value[: chars - 1] + "…"
    if isinstance(value, dict) and depth < 4:
        return {str(k): clip(v, chars, depth + 1) for k, v in list(value.items())[:40]}
    if isinstance(value, list | tuple) and depth < 4:
        return [clip(v, chars, depth + 1) for v in list(value)[:40]]
    if isinstance(value, bool | int | float) or value is None:
        return value
    return clip(str(value), chars)


def _size(payload: Payload) -> int:
    return len(json.dumps(payload, ensure_ascii=False, separators=(",", ":")))


def fit(payload: Payload, limit: int = MAX_OUTPUT_CHARS) -> Payload:
    """At most `limit` characters of JSON. Entries of `items` are dropped from the end (never a
    string sliced in the middle) and `truncated` says so; `total` keeps the real count."""
    out = clip(payload)
    if _size(out) <= limit:
        return out
    out["truncated"] = True
    items = out.get("items")
    if isinstance(items, list):
        out["total"] = out.get("total", len(items))
        while items and _size(out) > limit:
            items.pop()
        out["returned"] = len(items)
    if _size(out) > limit:  # not a list, or still too big: shorter fields, then just the facts
        out = {**clip(out, 60), "truncated": True}
    if _size(out) > limit:
        out = {"truncated": True, "total": out.get("total"), "status": out.get("status")}
    return out


def _int(args: dict[str, Any], key: str, default: int, lo: int, hi: int) -> int:
    raw = args.get(key)
    if isinstance(raw, bool) or not isinstance(raw, int | float | str):
        return default
    try:
        return max(lo, min(hi, int(raw)))
    except ValueError:
        return default


def _text(args: dict[str, Any], key: str, chars: int = 80) -> str:
    raw = args.get(key)
    return raw.strip()[:chars] if isinstance(raw, str) else ""


def page(items: list[Any], args: dict[str, Any]) -> Payload:
    """One page of `items`: `limit` (1 to 25) and `offset`, with the total of the whole list."""
    limit = _int(args, "limit", DEFAULT_LIMIT, 1, MAX_LIMIT)
    offset = _int(args, "offset", 0, 0, 100_000)
    window = items[offset : offset + limit]
    return {
        "total": len(items),
        "offset": offset,
        "returned": len(window),
        "has_more": offset + len(window) < len(items),
        "items": window,
    }


_PAGING: Final = {
    "limit": {"type": "integer", "description": "How many to return (1 to 25, default 10)."},
    "offset": {"type": "integer", "description": "How many to skip, for the next page."},
}


def _date(args: dict[str, Any], key: str = "date") -> date | None:
    raw = _text(args, key, 10)
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValidationError("date must be YYYY-MM-DD", field=key) from None


def _folded(s: Any) -> str:
    return str(s or "").casefold()


# ── Handlers ────────────────────────────────────────────────────────────────


async def _doc(ctx: ToolContext) -> dict[str, Any]:
    return await exchange.export_project(ctx.session, ctx.actor, ctx.ref)


def _shot_row(s: dict[str, Any]) -> dict[str, Any]:
    return {
        "code": s["code"],
        "what": s["what"],
        "text": s["text"],
        "shot_size": s["shot_size"],
        "movement": s["movement"],
        "start_s": s["start_s"],
        "end_s": s["end_s"],
        **figures.fields("duration", figures.shot_duration(s)),
        "site": s["site"],
        "locations": s["locations"],
        "reality": s["reality"]["status"],
        "shoot_status": s["shoot_status"],
        "spoken": s["spoken"],
        "voice_block": s["voice_block"],
        "essential": s["essential"],
        "permits": s["permits"],
    }


async def list_shots(ctx: ToolContext, args: dict[str, Any]) -> ToolData:
    doc = await _doc(ctx)
    shots = doc["shots"]
    if isinstance(args.get("part"), int) and not isinstance(args.get("part"), bool):
        shots = [s for s in shots if s["code"].split(".")[0] == str(args["part"])]
    if status := _text(args, "status", 24):
        shots = [s for s in shots if s["shoot_status"] == status]
    if reality := _text(args, "reality", 24):
        shots = [s for s in shots if s["reality"]["status"] == reality]
    if site := _folded(_text(args, "site")):
        shots = [
            s
            for s in shots
            if site in _folded(s["site"]) or any(site in _folded(n) for n in s["locations"])
        ]
    if needle := _folded(_text(args, "text")):
        shots = [
            s
            for s in shots
            if needle
            in _folded(" ".join(str(s[k] or "") for k in ("what", "text", "light", "sound")))
        ]
    out = page([_shot_row(s) for s in shots], args)
    # over EVERY shot the filters left, not just the page: the model never adds durations up
    out["filter_totals"] = figures.shots_summary(shots)
    return ToolData(out, "tool.list_shots", {"n": out["returned"]})


async def get_shot(ctx: ToolContext, args: dict[str, Any]) -> ToolData:
    code = _text(args, "code", 12)
    doc = await _doc(ctx)
    shot = next((s for s in doc["shots"] if s["code"] == code), None)
    if shot is None:
        raise NotFoundError("shot not found", code=code)
    item = {
        k: shot[k]
        for k in (
            "code",
            "what",
            "text",
            "spoken",
            "voice_block",
            "site",
            "camera",
            "height",
            "light",
            "sound",
            "when",
            "window",
            "why",
            "frame_prompt",
            "shoot_status",
            "essential",
            "shot_size",
            "movement",
            "rig",
            "orientation",
            "takes_target",
            "start_s",
            "end_s",
            "locations",
            "permits",
        )
    }
    item.update(figures.fields("duration", figures.shot_duration(shot)))
    item["reality"] = shot["reality"]
    item["gear"] = [g.get("name") for g in shot["gear"]]
    item["has_frame"] = shot["frame"] is not None
    return ToolData({"item": item}, "tool.get_shot", {"code": code})


async def list_parts(ctx: ToolContext, args: dict[str, Any]) -> ToolData:
    doc = await _doc(ctx)
    timing = figures.project_timing(doc["project"], doc["shots"])
    end = figures.to_dec(doc["project"].get("content_end_s"))
    if end is None:
        end = figures.to_dec(timing["last_shot_end_s"])
    rows = figures.part_rows(doc["parts"], doc["shots"], end_of_project=end)
    out = page(rows, args)
    out["project_timing"] = timing
    return ToolData(out, "tool.list_parts", {"n": out["returned"]})


async def _sites(ctx: ToolContext) -> list[dict[str, Any]]:
    return await locations_svc.list_locations(ctx.session, ctx.actor, ctx.ref)


async def list_sites(ctx: ToolContext, args: dict[str, Any]) -> ToolData:
    sites = await _sites(ctx)
    if needle := _folded(_text(args, "text")):
        sites = [
            s for s in sites if needle in _folded(f"{s['name']} {s['notes']} {s['map_query']}")
        ]
    rows = [
        {
            "name": s["name"],
            "slug": s["slug"],
            "lat": s["lat"],  # as the user stored them: nothing here is checked by the assistant
            "lon": s["lon"],
            "timezone": s["timezone"],
            "public": s["public"],
            "access": s["access"],
            "has_tide_source": s["has_tide_source"],
            "map_query": s["map_query"],
            "notes": s["notes"],
            "reality": s["reality"],
            "shot_codes": [x["code"] for x in s["shots"]][:12],
            "shots": len(s["shots"]),
        }
        for s in sites
    ]
    out = page(rows, args)
    return ToolData(out, "tool.list_sites", {"n": out["returned"]})


def _site(sites: list[dict[str, Any]], key: str) -> dict[str, Any]:
    wanted = _folded(key)
    found = next(
        (s for s in sites if wanted in {_folded(s["name"]), _folded(s["slug"]), _folded(s["id"])}),
        None,
    )
    if found is None:
        raise NotFoundError("location not found", key=key)
    return found


def _check(what: str, ctx: ToolContext, name: str, **extra: Any) -> ToolData:
    return ToolData(
        {**CHECK, **extra},
        "tool.check",
        {"what": messages.text(f"tool.what.{what}", ctx.locale), "name": name},
    )


async def sun_window(ctx: ToolContext, args: dict[str, Any]) -> ToolData:
    sites = await _sites(ctx)
    site = _site(sites, _text(args, "site"))
    if site["lat"] is None or site["lon"] is None:
        return _check("sun", ctx, site["name"], reason="no_coordinates")
    try:
        on = _date(args) or datetime.now(ZoneInfo(site["timezone"])).date()
    except ZoneInfoNotFoundError:
        return _check("sun", ctx, site["name"], reason="unknown_timezone")
    payload = locations_svc.solar_payload(on, site["lat"], site["lon"], site["timezone"])
    payload.pop("hourly", None)
    return ToolData(
        {"status": "ok", "location": site["name"], **payload},
        "tool.sun_window",
        {"name": site["name"], "date": on.isoformat()},
    )


async def tides(ctx: ToolContext, args: dict[str, Any]) -> ToolData:
    site = _site(await _sites(ctx), _text(args, "site"))
    source = ctx.tide_source()
    if source is None:  # no network or no source: never a figure
        return _check("tides", ctx, site["name"], reason="no_source")
    start = _date(args) or datetime.now(ZoneInfo(site["timezone"])).date()
    days = _int(args, "days", 1, 1, MAX_TIDE_DAYS)
    out = await tides_svc.tides(
        ctx.session,
        ctx.actor,
        ctx.ref,
        site["name"],
        start,
        start + timedelta(days=days - 1),
        ctx.locale,
        source,
    )
    if out.get("status") != "ok":
        # the status and its line say WHY (no coordinates, no port, source down): without them the
        # model would make a reason up. Neither carries a figure.
        return _check("tides", ctx, site["name"], reason=out.get("status"), note=out.get("message"))
    keep = {
        k: out.get(k) for k in ("location", "station", "timezone", "from", "to", "days", "message")
    }
    return ToolData(
        {"status": "ok", "is_prediction": True, **keep}, "tool.tides", {"name": site["name"]}
    )


async def weather(ctx: ToolContext, args: dict[str, Any]) -> ToolData:
    site = _site(await _sites(ctx), _text(args, "site"))
    source = ctx.weather_source()
    if source is None:
        return _check("weather", ctx, site["name"], reason="no_source")
    block = await weather_svc.location_weather(
        ctx.session,
        ctx.actor,
        ctx.ref,
        uuid.UUID(site["id"]),
        source,
        on=_date(args),
    )
    day = block.get("day")
    if block.get("status") != "ok" or not day:
        return _check("weather", ctx, site["name"], reason=block.get("status") or "no_forecast")
    payload = {
        "status": "ok",
        "location": site["name"],
        "date": block["date"],
        "confidence": block["confidence"],
        "stale": block["stale"],
        "summary": day["summary"],
        "findings": day["findings"],
        "attribution": block["attribution"],
    }
    return ToolData(payload, "tool.weather", {"name": site["name"]})


async def drone_briefing(ctx: ToolContext, args: dict[str, Any]) -> ToolData:
    """Aerset's drone briefing of a location (ADR-047): advice with its sources, never a permit."""
    site = _site(await _sites(ctx), _text(args, "site"))
    source = ctx.drone_source()
    if source is None:
        return _check("drone_briefing", ctx, site["name"], reason="not_enabled")
    out = await drone_svc.location_briefing(
        ctx.session, ctx.actor, ctx.ref, uuid.UUID(site["id"]), source, on=_date(args)
    )
    b = out.get("briefing")
    if out.get("status") != "ok" or not b:
        # the reason says WHY (switched off, no coordinates, key refused, allowance spent): without
        # it the model would make one up. None of them carries a figure.
        return _check("drone_briefing", ctx, site["name"], reason=out.get("status"))
    payload = {
        "status": "ok",
        "location": site["name"],
        "date": out["date"],
        "checked_at": b.get("checked_at"),
        "stale": out["stale"],
        "assumed": {
            "height_m": b.get("height_m"),
            "environment": b.get("environment"),
            "environment_assumed": b.get("environment_assumed"),
        },
        "sections": b.get("sections"),
        "requirements": b.get("requirements"),
        "uas_zones": b.get("zones"),
        "notams_that_day": (b.get("airspace") or {}).get("notams"),
        "frequencies": (b.get("airspace") or {}).get("frequencies"),
        "weather_concerns": (b.get("weather") or {}).get("concerns"),
        "nearest_aerodrome": b.get("aerodrome"),
        "sources": b.get("sources"),
        "disclaimer": b.get("disclaimer"),
    }
    return ToolData(payload, "tool.drone_briefing", {"name": site["name"]})


async def list_permits(ctx: ToolContext, args: dict[str, Any]) -> ToolData:
    doc = await _doc(ctx)
    used: dict[str, list[str]] = {}
    for s in doc["shots"]:
        for entity in s["permits"]:
            used.setdefault(entity, []).append(s["code"])
    rows = [
        {  # the contact (a phone, an address) is the user's: it never goes to the model
            "entity": p["entity"],
            "scope": p["scope"],
            "kind": p["kind"],
            "status": p["status"],
            "notes": p["notes"],
            "shot_codes": used.get(p["entity"], [])[:12],
            "shots": len(used.get(p["entity"], [])),
        }
        for p in doc["permits"]
    ]
    out = page(rows, args)
    return ToolData(out, "tool.list_permits", {"n": out["returned"]})


async def list_persons(ctx: ToolContext, args: dict[str, Any]) -> ToolData:
    people = await media_svc.list_people(ctx.session, ctx.actor, ctx.ref)
    rows = [
        {
            "name": p.name,
            "role": p.role,
            "planned": p.planned,
            "image_release": p.image_release,
            "notes": p.notes,
        }
        for p in people
    ]
    out = page(rows, args)
    return ToolData(out, "tool.list_persons", {"n": out["returned"]})


async def _timeline(ctx: ToolContext) -> dict[str, Any] | None:
    """The audio timeline (voice placed by its takes, music, cues), or None for a photo project."""
    try:
        return await audio_svc.timeline(ctx.session, ctx.actor, ctx.ref)
    except DomainError:
        return None


def _voice_windows(
    doc: dict[str, Any], timeline: dict[str, Any] | None
) -> dict[str, tuple[Any, Any, str]]:
    """Where each voice block sits: its takes' placement when it has takes, else the hole of the
    shots that carry it. Computed in code, in project seconds."""
    out: dict[str, tuple[Any, Any, str]] = {}
    placed = {v["code"]: v for v in (timeline or {}).get("voice", [])}
    for b in doc["voice_blocks"]:
        row = placed.get(b["code"]) or {}
        window, basis = row.get("placed"), "voice"
        if not window:
            window, basis = row.get("hole"), "shots"
        if not window:  # no timeline (photo project): the span of its shots
            mine = [s for s in doc["shots"] if s["voice_block"] == b["code"]]
            starts = [x["start_s"] for x in mine if x["start_s"] is not None]
            ends = [x["end_s"] for x in mine if x["end_s"] is not None]
            window = {"start_s": min(starts), "end_s": max(ends)} if starts and ends else None
            basis = "shots"
        if not window:
            continue
        start, end = figures.to_dec(window["start_s"]), figures.to_dec(window["end_s"])
        if start is not None and end is not None and end >= start:
            out[b["code"]] = (start, end, basis)
    return out


async def list_voice_blocks(ctx: ToolContext, args: dict[str, Any]) -> ToolData:
    doc = await _doc(ctx)
    timeline = await _timeline(ctx)
    windows = _voice_windows(doc, timeline)
    narration = {v["code"]: v for v in (timeline or {}).get("voice", [])}
    intervals = {code: (s, e) for code, (s, e, _) in windows.items()}
    between = figures.gaps_between(intervals)
    rows: list[dict[str, Any]] = []
    for b in doc["voice_blocks"]:
        row: dict[str, Any] = {
            "code": b["code"],
            "text": b["text"],
            "author": b["author"],
            "note": b["note"],
            "lead_s": b["lead_s"],
            "shots": [s["code"] for s in doc["shots"] if s["voice_block"] == b["code"]][:12],
        }
        if spoken := narration.get(b["code"]):
            narrator = spoken.get("voice_narrator")
            row["narrator"] = narrator["name"] if narrator else None
            row["narrator_source"] = spoken.get("narrator_source")
            row["cue_narrators"] = {
                c["code"]: c["narrator"]["name"] for c in spoken.get("cue_narrators", [])
            }
        if b["code"] in windows:
            start, end, basis = windows[b["code"]]
            row["window"] = {
                "start_s": figures.num(start),
                "end_s": figures.num(end),
                **figures.fields("duration", end - start),
                "basis": basis,  # `voice`: placed by its takes; `shots`: the hole of its shots
            }
            row.update(between[b["code"]])
        else:
            row["window"] = None
        rows.append(row)
    if args.get("with_takes") is True:
        try:
            view = await studio_svc.studio_view(ctx.session, ctx.actor, ctx.ref)
            by_code = {b["code"]: b for b in view["blocks"]}
            for row in rows:
                cues = (by_code.get(row["code"]) or {}).get("cues") or []
                row["cues"] = len(cues)
                row["cue_states"] = sorted({c["state"] for c in cues})
                row["takes"] = sum(len(c["takes"]) for c in cues) + len(
                    (by_code.get(row["code"]) or {}).get("block_takes") or []
                )
        except DomainError:  # a photo project has no voice studio
            pass
    out = page(rows, args)
    out["totals"] = figures.voice_summary(intervals, len(doc["voice_blocks"]))
    return ToolData(out, "tool.list_voice_blocks", {"n": out["returned"]})


async def list_music_and_cues(ctx: ToolContext, args: dict[str, Any]) -> ToolData:
    doc = await _doc(ctx)
    cues = [
        {
            **{k: c[k] for k in ("kind", "name", "start_s", "end_s", "record_real")},
            **figures.fields("duration", figures.duration(c["start_s"], c["end_s"])),
        }
        for c in doc["sound_cues"]
    ]
    out = page(cues, args)
    segments: list[figures.Interval] = []
    music = []
    for piece in doc["music"]:
        segs = []
        for g in piece["segments"]:
            span = figures.duration(g["start_s"], g["end_s"])
            segs.append({**g, **figures.fields("duration", span)})
            a, b = figures.to_dec(g["start_s"]), figures.to_dec(g["end_s"])
            if span is not None and a is not None and b is not None:
                segments.append((a, b))
        music.append({**piece, "segments": segs})
    out["music"] = music
    out["mix_spans"] = [
        {
            **{k: m[k] for k in ("kind", "name", "start_s", "end_s")},
            **figures.fields("duration", figures.duration(m["start_s"], m["end_s"])),
        }
        for m in doc["mix_spans"][:20]
    ]
    timeline = await _timeline(ctx)
    length = figures.to_dec(timeline["duration_s"]) if timeline else None
    if length is None:
        length = figures.to_dec(doc["project"].get("content_end_s"))
    if timeline:  # what is audible, after the «no music» spans
        segments = [
            (start, end)
            for a in timeline["music"]["audible"]
            if (start := figures.to_dec(a["start_s"])) is not None
            and (end := figures.to_dec(a["end_s"])) is not None
        ]
    out["music_coverage"] = {
        **figures.fields("project_length", length),
        **figures.coverage(segments, length),
    }
    out["cues_total"] = figures.fields(
        "total",
        figures.total(figures.duration(c["start_s"], c["end_s"]) for c in doc["sound_cues"]),
    )
    return ToolData(out, "tool.list_music_and_cues", {"n": out["returned"]})


async def list_references(ctx: ToolContext, args: dict[str, Any]) -> ToolData:
    rows = await media_svc.list_references(ctx.session, ctx.actor, _text(args, "tag", 40) or None)
    if needle := _folded(_text(args, "text")):
        rows = [r for r in rows if needle in _folded(f"{r.title} {r.note} {' '.join(r.tags)}")]
    items = [
        {"title": r.title, "tags": list(r.tags or []), "note": r.note, "source": r.source}
        for r in rows
    ]
    out = page(items, args)
    return ToolData(out, "tool.list_references", {"n": out["returned"]})


async def list_gear_and_kits(ctx: ToolContext, args: dict[str, Any]) -> ToolData:
    items = await gear_svc.list_items(
        ctx.session,
        ctx.actor,
        category=_text(args, "category", 24) or None,
        status=_text(args, "status", 24) or None,
        q=_text(args, "text") or None,
    )
    rows = [  # never the serial, the registration, the notes or the external key
        {k: i[k] for k in ("category", "name", "brand", "model", "status", "summary", "weight_g")}
        for i in items
    ]
    kits = await gear_svc.list_kits(ctx.session, ctx.actor)
    out = page(rows, args)
    out["kits"] = [
        {"name": k["name"], "pieces": len(k["items"]), "used_in_shots": k["used_in_shots"]}
        for k in kits[:15]
    ]
    out["kits_total"] = len(kits)
    return ToolData(out, "tool.list_gear_and_kits", {"n": out["returned"], "kits": len(kits)})


async def get_day_plan(ctx: ToolContext, args: dict[str, Any]) -> ToolData:
    weather_src = ctx.weather_source() or weather_svc.WeatherSource()  # default: cache only
    plan = await day_plan_svc.day_plan(
        ctx.session,
        ctx.actor,
        ctx.ref,
        weather_src,
        on=_date(args),
        tide_source=ctx.tide_source() or tides_svc.TideSource(),
    )
    rows = [  # the plan's own weather and tide figures stay out: the dedicated tools are gated
        {
            "code": s["code"],
            "what": s["what"],
            "location": s["location_name"],
            "proposed_at": s["proposed_at"],
            "light_kind": s["light_kind"],
            "state": s["state"],
            "reality": s["reality"]["status"],
            "shoot_status": s["shoot_status"],
            "permits": [f"{p['entity']} ({p['status']})" for p in s["permits"]],
        }
        for s in plan["shots"]
    ]
    out = page(rows, args)
    out.update(
        {
            "date": plan["date"],
            "status": plan["status"],
            "sun": plan["sun"],
            "dates": plan["dates"][:14],
            "visits": [
                {"location": v["location_name"], "start": v["start"], "codes": v["codes"]}
                for v in plan["visits"][:20]
            ],
            "conflicts": plan["conflicts"][:10],
            "people": [
                {"name": p.get("name"), "shots": p.get("shots")} for p in plan["people"][:20]
            ],
        }
    )
    return ToolData(out, "tool.get_day_plan", {"date": plan["date"]})


async def canvas_summary(ctx: ToolContext, args: dict[str, Any]) -> ToolData:
    out = await canvas_svc.overview(ctx.session, ctx.actor, ctx.ref)
    return ToolData(out, "tool.canvas_summary", {"n": out["nodes"]})


REGISTRY: Final[dict[str, ReadTool]] = {
    t.name: t
    for t in (
        ReadTool(
            "list_shots",
            "List the shots of the project (code, what, size, movement, times and the duration "
            "of each, site, reality, status, permits). Filter by part number, shoot status, reality "
            "status, site name or free text. Paginated; `filter_totals` holds the count and total "
            "duration of ALL the shots the filter matched.",
            {
                "part": {"type": "integer"},
                "status": {"type": "string", "description": "Shoot status."},
                "reality": {"type": "string", "description": "Reality status."},
                "site": {"type": "string"},
                "text": {"type": "string"},
                **_PAGING,
            },
            list_shots,
        ),
        ReadTool(
            "get_shot",
            "Every field of one shot, by its code ('1.2').",
            {"code": {"type": "string"}},
            get_shot,
            ("code",),
        ),
        ReadTool(
            "list_parts",
            "The parts of the project: start, how many shots, where the shots start and end, the span, "
            "the summed duration and the planned length of each, plus `project_timing` (target "
            "against content). Every duration is already computed: quote it, never add.",
            dict(_PAGING),
            list_parts,
        ),
        ReadTool(
            "list_sites",
            "The locations of the project as the user stored them (coordinates, access, notes, "
            "reality). Nothing in them is verified by the assistant.",
            {"text": {"type": "string"}, **_PAGING},
            list_sites,
        ),
        ReadTool(
            "sun_window",
            "The computed sun of a location on a date: sunrise, sunset, light windows. Needs the "
            "location's coordinates; without them the answer is 'check'.",
            {
                "site": {"type": "string", "description": "Name or slug of the location."},
                "date": {"type": "string", "description": "YYYY-MM-DD; default today there."},
            },
            sun_window,
            ("site",),
        ),
        ReadTool(
            "tides",
            "Tide extremes of a location (a prediction). Only when the instance has a tide "
            "source and the network; otherwise 'check': tell the user to check it, never a figure.",
            {
                "site": {"type": "string"},
                "date": {"type": "string", "description": "YYYY-MM-DD; default today."},
                "days": {"type": "integer", "description": "1 to 3."},
            },
            tides,
            ("site",),
        ),
        ReadTool(
            "weather",
            "The forecast of a location on a date. Only when the instance has the network and a "
            "weather source; otherwise 'check': tell the user to check it, never a figure.",
            {"site": {"type": "string"}, "date": {"type": "string"}},
            weather,
            ("site",),
        ),
        ReadTool(
            "drone_briefing",
            "Aerset's drone briefing of a location on a date: the permits Spanish regulation asks "
            "for (authority, deadline, whether it is already late), UAS zones, NOTAMs that day, "
            "frequencies and weather concerns, each with its source. Advice, never a permission: "
            "quote the sources and the disclaimer, never say the flight is allowed. Only when the "
            "workspace has the Aerset integration on; otherwise 'check'. It assumes 120 m and an "
            "urban environment.",
            {
                "site": {"type": "string"},
                "date": {"type": "string", "description": "YYYY-MM-DD; default next shoot day."},
            },
            drone_briefing,
            ("site",),
        ),
        ReadTool(
            "list_permits",
            "The permits of the project with their status and the shots that use each. Contacts "
            "are not included.",
            dict(_PAGING),
            list_permits,
        ),
        ReadTool(
            "list_persons",
            "The people of the project (role, planned, image release). No contact details.",
            dict(_PAGING),
            list_persons,
        ),
        ReadTool(
            "list_voice_blocks",
            "The voice blocks (text, author, lead, the shots that carry each), where each sits "
            "(`window` with its duration) and the gap or overlap with the previous block, and "
            "`totals`. With `with_takes` also how many cues and takes each has (video projects).",
            {"with_takes": {"type": "boolean"}, **_PAGING},
            list_voice_blocks,
        ),
        ReadTool(
            "list_music_and_cues",
            "The active music piece, the sound cues and the mix spans, with the duration of each and "
            "`music_coverage` (covered and uncovered seconds and the gaps).",
            dict(_PAGING),
            list_music_and_cues,
        ),
        ReadTool(
            "list_references",
            "The reference library of the workspace (title, tags, note). Filter by tag or text.",
            {"tag": {"type": "string"}, "text": {"type": "string"}, **_PAGING},
            list_references,
        ),
        ReadTool(
            "list_gear_and_kits",
            "The gear of the workspace (category, name, status, summary) and its kits.",
            {
                "category": {"type": "string"},
                "status": {"type": "string"},
                "text": {"type": "string"},
                **_PAGING,
            },
            list_gear_and_kits,
        ),
        ReadTool(
            "get_day_plan",
            "The shooting day in proposed order: sun, visits, permits, people and conflicts.",
            {
                "date": {
                    "type": "string",
                    "description": "YYYY-MM-DD; default the next shoot day.",
                },
                **_PAGING,
            },
            get_day_plan,
        ),
        ReadTool(
            "canvas_summary",
            "How much is on the project's canvas (nodes by kind, pending AI nodes, edges, extent). "
            "No coordinates.",
            {},
            canvas_summary,
        ),
    )
}


def declarations(names: tuple[str, ...]) -> list[dict[str, Any]]:
    return [REGISTRY[n].declaration() for n in names if n in REGISTRY]


# ── The runner a turn gives its model ───────────────────────────────────────


@dataclass
class ToolResult:
    text: str  # what the model reads: the bounded JSON, fenced as untrusted data
    trace: dict[str, Any]  # what is stored and shown: see `ToolRunner._trace`


def _clean_args(args: Any) -> dict[str, Any]:
    """What a client may see of the model's arguments: short, and nothing that reads as a verdict."""
    if not isinstance(args, dict):
        return {}
    small = clip({str(k)[:40]: v for k, v in list(args.items())[:8]}, 120)
    flat = json.dumps(small, ensure_ascii=False)
    return {} if find_verdict(flat) else small


class ToolRunner:
    """Runs the read tools of ONE turn. Each call: a `start` event, its own short transaction
    with the actor's role, a `done` event. `emit` hands events to whoever streams the turn."""

    def __init__(
        self,
        *,
        factory: async_sessionmaker[AsyncSession],
        actor: Actor,
        ref: str,
        allowed: tuple[str, ...],
        runtime: Runtime,
        locale: str,
        fence_key: str,
        emit: Callable[[Event], None],
    ) -> None:
        self._factory, self._actor, self._ref = factory, actor, ref
        self._allowed = frozenset(allowed)
        self._runtime, self._locale, self._key = runtime, locale, fence_key
        self._emit = emit
        self._sources: dict[str, Any] = {}
        self.traces: list[dict[str, Any]] = []

    def _trace(
        self, call_id: str, name: str, args: dict[str, Any], data: ToolData
    ) -> dict[str, Any]:
        text = json.dumps(data.payload, ensure_ascii=False)
        return {
            "id": call_id,
            "name": name,
            "kind": "read",
            "args": args,
            "summary_key": data.key,
            "params": {k: str(v) for k, v in data.params.items()},
            "summary": messages.text(data.key, self._locale, **data.params),
            "ok": data.ok,
            "output": text
            if len(text) <= TRACE_OUTPUT_CHARS
            else text[: TRACE_OUTPUT_CHARS - 1] + "…",
        }

    async def __call__(self, name: str, args: dict[str, Any]) -> ToolResult:
        call_id = str(uuid.uuid4())
        shown = _clean_args(args)
        base = {"event": "tool", "id": call_id, "name": name, "kind": "read", "args": shown}
        self._emit(
            {
                **base,
                "state": "start",
                "summary": messages.text("tool.start", self._locale),
                "ok": None,
            }
        )
        data = await self._run(name, args if isinstance(args, dict) else {})
        data.payload = fit(data.payload)
        trace = self._trace(call_id, name, shown, data)
        self.traces.append(trace)
        self._emit({**base, "state": "done", "summary": trace["summary"], "ok": data.ok})
        return ToolResult(text=fence(f"tool:{name}", data.payload, self._key), trace=trace)

    async def _run(self, name: str, args: dict[str, Any]) -> ToolData:
        tool = REGISTRY.get(name)
        if tool is None or name not in self._allowed:
            return self._failed(name, "unknown_tool")
        try:
            self._actor.read()
            async with workspace_scope(self._factory, self._actor.workspace_id) as session:
                ctx = ToolContext(
                    session, self._actor, self._ref, self._runtime, self._locale, self._sources
                )
                return await tool.handler(ctx, args)
        except DomainError as exc:
            return self._failed(name, exc.code)
        except Exception as exc:  # a read tool never takes the turn down with it
            log.warning("assistant_read_tool_failed: %s %s", name, type(exc).__name__)
            return self._failed(name, "internal")

    def _failed(self, name: str, code: str) -> ToolData:
        return ToolData({"error": code}, "tool.failed", {"name": name}, ok=False)
