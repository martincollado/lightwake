# SPDX-License-Identifier: AGPL-3.0-or-later
"""The shooting guide for the export screen (E16): the themes on offer, a synchronous render with
the chosen options, and what the exported guide carries. The API, the MCP and the worker all go
through here (ADR-003); none of them builds a guide on its own."""

from datetime import date
from typing import Any
import uuid

from sqlalchemy.ext.asyncio import AsyncSession
import structlog

from lightwake_domain import exchange, guide
from lightwake_domain.auth import Actor
from lightwake_domain.persistence.models import Asset
from lightwake_domain.services import briefs, tides, weather
from lightwake_domain.services import derivatives as derivatives_svc
from lightwake_domain.services import settings as settings_svc
from lightwake_domain.services.common import get_project
from lightwake_domain.storage import Storage

log = structlog.get_logger()

# What the swatches of a theme show: the page, the card, the text and the accent.
SWATCH_KEYS = ("night", "paper", "ink", "accent")


def _swatch(palette: dict[str, Any]) -> dict[str, str]:
    return {k: str(palette[k]) for k in SWATCH_KEYS}


def themes_for(project_theme: dict[str, Any] | None) -> dict[str, Any]:
    """The presets, plus the project's own palette first when it has one."""
    out: list[dict[str, Any]] = []
    if project_theme:
        palette = guide.resolve_theme(None, project_theme)
        out.append(
            {
                "id": guide.PROJECT_THEME_ID,
                "label": {"es": "Del proyecto", "en": "Project's own"},
                "scheme": "light",
                "colors": _swatch(palette),
            }
        )
    for theme_id, preset in guide.GUIDE_THEMES.items():
        palette = guide.resolve_theme(theme_id, None)
        out.append(
            {
                "id": theme_id,
                "label": preset["label"],
                "scheme": preset["scheme"],
                "colors": _swatch(palette),
            }
        )
    return {"default": out[0]["id"], "themes": out}


async def list_themes(session: AsyncSession, actor: Actor, ref: str) -> dict[str, Any]:
    project = await get_project(session, actor, ref)
    return themes_for(project.guide_theme)


async def collect_frames(
    session: AsyncSession, storage: Storage, doc: dict[str, Any]
) -> dict[str, tuple[bytes, str]]:
    """The frame image of each shot that has one, by shot code. A frame whose file cannot be read
    (no media storage served on a dev machine, an object that was never uploaded) is left out, so
    the card shows the guide's own «no frame» placeholder instead of the whole guide failing."""
    frames: dict[str, tuple[bytes, str]] = {}
    for shot in doc["shots"]:
        ref = shot.get("frame")
        if not ref:
            continue
        asset = await session.get(Asset, uuid.UUID(str(ref["asset"])))
        if asset is None or asset.storage != "object":
            continue
        try:
            frames[shot["code"]] = await derivatives_svc.guide_image(session, storage, asset)
        except Exception as exc:
            log.warning("guide.frame_unreadable", shot=shot["code"], error=type(exc).__name__)
    return frames


def contents(data: dict[str, Any]) -> dict[str, Any]:
    """«Qué lleva»: what the guide built from `data` carries, as numbers the screen words itself.
    Computed from the same data the template renders, so it can never promise more than the file
    holds."""
    shots = data["shots"]
    credits = data.get("credits") or {}
    return {
        "shots": len(shots),
        "framed": sum(1 for s in shots if s.get("img")),
        "unframed": sum(1 for s in shots if not s.get("img")),
        "sun_dates": len({d["date"] for s in shots for d in s.get("sun") or []}),
        "weather": len(data.get("weather") or []),
        "tides": len(data.get("tides") or []),
        "voice": len(data.get("voice") or []),
        "moments": len(data.get("moments") or []),
        "sounds": len(data.get("sounds") or []),
        "permits": len(data.get("permits") or []),
        "before": len(data.get("before") or []),
        "credits": len(credits.get("texts") or []) + len(credits.get("music") or []),
        "brief": bool(data.get("brief")),
        "is_photo": bool(data.get("is_photo")),
    }


async def render(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    storage: Storage,
    *,
    dates: list[date] | None = None,
    shots: list[str] | None = None,
    theme: str | None = None,
) -> tuple[str, dict[str, Any]]:
    """Renders the guide now, in memory (no export row, no job). Returns the HTML and `contents`.
    Without dates it uses the project's shoot start, if any."""
    project = await get_project(session, actor, ref)
    doc = await exchange.export_project(session, actor, ref)
    frames = await collect_frames(session, storage, doc)
    lists: dict[str, list[str]] = {}
    done: dict[str, list[str]] = {}
    for item in doc["checklists"]:
        lists.setdefault(item["list"], []).append(item["text"])
        if item["done"]:
            done.setdefault(item["list"], []).append(item["text"])
    chosen = list(dates or []) or ([project.shoot_from] if project.shoot_from else [])
    thresholds = await settings_svc.load_thresholds(session, actor.workspace_id)
    # Forecast snapshots come from the cache only: rendering never reaches a provider.
    forecast = (
        await weather.guide_snapshot_for_project(session, actor, project, chosen)
        if chosen
        else None
    )
    tide_snapshot = (
        await tides.guide_snapshot_for_project(session, actor, project, chosen) if chosen else None
    )
    data = guide.build_guide_data(
        doc,
        brief=await briefs.get_brief(session, actor, project.slug),
        frames=frames,
        sun_dates=chosen,
        checklists=lists,
        checklist_done=done,
        guide_id=uuid.uuid4().hex,
        shots=shots or None,
        thresholds=thresholds,
        forecast=forecast,
        tides=tide_snapshot,
        theme=theme,
    )
    return guide.render_guide(data), contents(data)


__all__ = ["collect_frames", "contents", "list_themes", "render", "themes_for"]
