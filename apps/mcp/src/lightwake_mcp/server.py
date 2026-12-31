# SPDX-License-Identifier: AGPL-3.0-or-later
"""The FastMCP server: thin tools over the domain services (ADR-003).

No business logic lives here. Each tool opens a workspace scope as the app role (RLS), calls a
service and serialises the result. Domain errors become tool errors with `code: message`.
"""

import asyncio
import base64
import binascii
from collections.abc import AsyncGenerator, Callable
from contextlib import asynccontextmanager
from datetime import date
from decimal import Decimal
from typing import Any
import uuid

from fastmcp import FastMCP
from fastmcp.exceptions import ToolError
from fastmcp.server.middleware import Middleware, MiddlewareContext
from pydantic import ValidationError as PydanticValidationError
from pydantic_core import to_jsonable_python
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from lightwake_domain import audit_events, exchange, guide
from lightwake_domain import criteria as criteria_mod
from lightwake_domain import sun as sun_mod
from lightwake_domain.agent_presence import BeaconPublisher
from lightwake_domain.ai.endpoints import VertexConfig
from lightwake_domain.ai.specs_researchers import default_researcher
from lightwake_domain.ai.transport import Transport, no_network
from lightwake_domain.auth import Actor
from lightwake_domain.canvas_layout import LayoutMode, Within
from lightwake_domain.db import workspace_scope
from lightwake_domain.enums import (
    AssetKind,
    ChecklistKind,
    GenerationKind,
    Role,
)
from lightwake_domain.errors import (
    ConflictError,
    DomainError,
    EntitlementDeniedError,
    NotFoundError,
    ValidationError,
)
from lightwake_domain.extensions.protocols import MCP
from lightwake_domain.persistence.models import Asset, Part
from lightwake_domain.references import http as references_http
from lightwake_domain.schemas import (
    ChangeIn,
    DocumentIn,
    EdgeIn,
    GearAssignIn,
    GearEnrichIn,
    GearItemIn,
    GearModelProposalIn,
    LocationIn,
    MarkerIn,
    MixSpanIn,
    NodeIn,
    PartIn,
    PermitIn,
    PersonIn,
    ProjectIn,
    ProjectPatch,
    ProposalIn,
    RealityIn,
    ShotIn,
    SoundCueIn,
    VoiceBlockIn,
    cover_of,
)
from lightwake_domain.services import assets as assets_svc
from lightwake_domain.services import audio as audio_svc
from lightwake_domain.services import briefs as briefs_svc
from lightwake_domain.services import canvas as canvas_svc
from lightwake_domain.services import cine as cine_svc
from lightwake_domain.services import day_plan as day_plan_svc
from lightwake_domain.services import (
    entitlements,
    exports,
    generations,
    guide_export,
    media,
    preparation,
    project_deletion,
    proposals,
    runner_packages,
    search,
    snapshots,
)
from lightwake_domain.services import gear as gear_svc
from lightwake_domain.services import gear_models as gear_models_svc
from lightwake_domain.services import locations as locations_svc
from lightwake_domain.services import notes as notes_svc
from lightwake_domain.services import pending as pending_svc
from lightwake_domain.services import projects as svc
from lightwake_domain.services import settings as settings_svc
from lightwake_domain.services import studio as studio_svc
from lightwake_domain.services import tides as tides_svc
from lightwake_domain.services import weather as weather_svc
from lightwake_domain.services.audio import MixSettingsIn, MusicPieceIn, VoiceTakeIn
from lightwake_domain.services.common import get_project, shot_code
from lightwake_domain.services.provider_keys import SecretsKey
from lightwake_domain.storage import Storage
from lightwake_mcp.presence import AgentPresence, request_actor
from lightwake_mcp.scopes import (
    ADMIN_ONLY,
    READ_ONLY,
    WRITES,
    ScopeGuard,
    capped_actor,
    request_scopes,
)
from lightwake_mcp.tools import Ctx, register_all


def _tool_error(exc: DomainError) -> ToolError:
    text = f"{exc.code}: {exc}"
    if isinstance(exc, EntitlementDeniedError):  # a plan or edition limit, not a failure
        text += " (a higher plan lifts this)" if exc.upgradable else " (no plan lifts this)"
    return ToolError(text)


async def _audit_refusal(exc: DomainError) -> None:
    """A tool refused for permission, quota or budget: a sampled security event (the HTTP answer is
    a 200 with a tool error, so the request middleware cannot see it)."""
    if (refusal := audit_events.refusal_for(exc)) is not None:
        action, detail = refusal
        info = audit_events.current_request()
        await audit_events.record_sampled(
            action,
            f"{info.actor_id if info else '-'}|{exc.code}",
            category="security",
            outcome="denied",
            metadata={"transport": "mcp", **detail},
        )


class DomainErrors(Middleware):
    """Maps domain (and input validation) errors to clear tool errors."""

    async def on_call_tool(self, context: MiddlewareContext, call_next: Any) -> Any:
        try:
            return await call_next(context)
        except ToolError as exc:
            cause = exc.__cause__
            if isinstance(cause, DomainError):
                await _audit_refusal(cause)
                raise _tool_error(cause) from cause
            raise
        except DomainError as exc:
            await _audit_refusal(exc)
            raise _tool_error(exc) from exc
        except PydanticValidationError as exc:
            raise ToolError(f"validation_error: {exc}") from exc


class McpEntitlement(Middleware):
    """Asks the edition whether this workspace may use the MCP server at all (`MCP` capability) on
    every tool call. The decision is `services.entitlements`'; this only finds the workspace.
    Listing tools and the OAuth consent stay open, so a client can connect and read the reason."""

    async def on_call_tool(self, context: MiddlewareContext, call_next: Any) -> Any:
        await entitlements.require_capability(_actor().workspace_id, MCP)
        return await call_next(context)


def _dump(obj: Any, **extra: Any) -> dict[str, Any]:
    data = {c.key: getattr(obj, c.key) for c in obj.__table__.columns}
    data.pop("place_id", None)  # a member's private place: never sent to anyone
    if "cover_asset_id" in data:  # a project: the cover as the URLs the API serves
        data["cover"] = cover_of(data["cover_asset_id"])
    data.update(extra)
    return to_jsonable_python(data)


async def dump(session: AsyncSession, obj: Any, **extra: Any) -> dict[str, Any]:
    """Refreshes first: server-side defaults (updated_at) are expired after a flush."""
    await session.refresh(obj)
    return _dump(obj, **extra)


async def dump_all(session: AsyncSession, objs: list[Any]) -> list[dict[str, Any]]:
    return [await dump(session, o) for o in objs]


def _actor() -> Actor:
    actor = request_actor()  # the agent on it also carries the MCP session id
    if actor is None:
        raise ToolError("unauthorized: no authenticated actor")
    return actor


#: The local E5 model for the query side of `cine_search` (None = lexical only). Tests swap it.
CINE_EMBEDDER: Callable[[], cine_svc.TextEmbedder | None] = cine_svc.query_embedder

MAX_FRAME_BYTES = 10 * 1024 * 1024  # decoded; a frame is a thumbnail-sized storyboard image


def build_server(
    app_factory: async_sessionmaker[AsyncSession],
    storage: Storage | None = None,
    network_enabled: bool = False,
    managed_providers: frozenset[str] = frozenset(),
    research_model: str | None = None,
    vertex: VertexConfig | None = None,
    auto_snapshots_keep: int = snapshots.DEFAULT_AUTO_KEEP,
    transport: Transport = no_network,
    references_network_enabled: bool = False,
    references_user_agent: str = references_http.USER_AGENT,
    secrets_key: SecretsKey = "",
    gear_photo_network_enabled: bool = False,
) -> FastMCP:
    # ADR-052: beacons need an engine of their own (autocommit); a factory without one just has none
    bind = getattr(app_factory, "kw", {}).get("bind")
    presence_middleware = (
        [AgentPresence(app_factory, BeaconPublisher(bind))] if isinstance(bind, AsyncEngine) else []
    )
    mcp = FastMCP(
        "lightwake",
        instructions=(
            "Shoot-planning platform. Projects are addressed by slug or id; shots by code "
            "('1.1'). The upsert_*, set_mix, add_cues, add_checklist_items and add_frame writes are batch "
            "and idempotent; register_external_generation and snapshot are not (each call records "
            "one). "
            "Prefer view_project for full context. Never invent reality: coordinates, permits, "
            "hours; leave them unset or mark the shot to_check with a note. "
            "Build order: create_project, upsert_parts, upsert_locations, upsert_permits, "
            "upsert_shots (link locations and permits by name), set_reality, upsert_people, "
            "upsert_voice_blocks, add_cues, add_frame (+ register_external_generation), snapshot, "
            "enqueue_export kind 'guide', then list_exports until it is done. For video, upsert_music "
            "and set_mix after the voice and cues (view_audio shows the result and the take ids). "
            "search finds text in a project; day_plan proposes a shooting day; cine_search answers "
            "craft questions from an open-licence cinematography corpus, with citations. Gear: "
            "list_gear, view_gear, gear_catalog, gear_alerts, gear_checklist and drone_check read the "
            "workspace catalogue; upsert_gear creates or updates pieces (idempotent). Gear can be "
            "assigned to a shot directly (set_shot_gear replaces, add_gear_to_shot adds; add_gear_to_shots for many) "
            "or left "
            "for the owner to accept (propose_gear); kits, papers and maintenance have their own "
            "tools. Never invent specs, serials or registrations. Spec sheets: list_gear_models "
            "shows the instance's catalogue; propose_gear_model leaves a sheet you researched, every "
            "field with its source URL (prefer the manufacturer's own page; omit what you cannot "
            "verify); review_gear_model accepts one only when the owner asked you to and never with "
            "accept_unofficial_regulatory unless they said so. "
            "Takes and montage: list_takes, update_takes (batch), set_montage_order, prepare_conform. "
            "Delivery: request_dossier, create_share (the token is shown once; private projects "
            "are refused). Deletes are idempotent (deleted: false when already gone): delete_shots, "
            "delete_parts, delete_locations, delete_permits, delete_people, delete_documents and "
            "delete_voice_takes (by take id; the chosen take passes to the latest remaining one, "
            "files and spend records stay) exist. For the mix, view_audio's mix_check warns of a "
            "silent start or end; cover_with_music and trim_to_content fix it. "
            "AI SPEND: budget_generation and budget_frame_batch only ESTIMATE and record a "
            "budgeted generation; approving or running it is the owner's explicit yes in the app "
            "and cannot be done here. Never spend without it; enrich_gear_model likewise only "
            "BUDGETS the app's paid search."
        ),
        middleware=[DomainErrors(), ScopeGuard(), McpEntitlement(), *presence_middleware],
    )

    @asynccontextmanager
    async def scoped() -> AsyncGenerator[tuple[AsyncSession, Actor]]:
        actor = capped_actor(_actor(), request_scopes())
        async with workspace_scope(app_factory, actor.workspace_id) as session:
            yield session, actor

    async def shots_out(session: AsyncSession, shots: list[Any]) -> list[dict[str, Any]]:
        orders = {p.id: p.order for p in (await session.execute(select(Part))).scalars()}
        return [await dump(session, x, code=shot_code(orders[x.part_id], x.order)) for x in shots]

    # ── Read ────────────────────────────────────────────────────────────────

    @mcp.tool(tags=READ_ONLY)
    async def list_projects() -> list[dict[str, Any]]:
        """List the projects of the workspace, most recently updated first."""
        async with scoped() as (s, a):
            return [
                to_jsonable_python(
                    {
                        k: getattr(p, k)
                        for k in (
                            "id",
                            "slug",
                            "title",
                            "subtitle",
                            "kind",
                            "privacy",
                            "status",
                            "current_stage",
                            "angle",
                            "cover_asset_id",
                        )
                    }
                    | {"cover": cover_of(p.cover_asset_id)}
                )
                for p in await svc.list_projects(s, a)
            ]

    @mcp.tool(tags=READ_ONLY)
    async def view_project(project: str) -> dict[str, Any]:
        """The whole project in the exchange format (parts, shots, voice, locations, permits...)."""
        async with scoped() as (s, a):
            return await exchange.export_project(s, a, project)

    @mcp.tool(tags=READ_ONLY)
    async def view_shot(project: str, code: str, sun_date: date | None = None) -> dict[str, Any]:
        """One shot with its locations, permits, voice block and, optionally, the sun that day."""
        async with scoped() as (s, a):
            doc = await exchange.export_project(s, a, project)
            thresholds = await settings_svc.load_thresholds(s, a.workspace_id)
        shot = next((x for x in doc["shots"] if x["code"] == code), None)
        if shot is None:
            raise NotFoundError("shot not found", code=code)
        locs = [x for x in doc["locations"] if x["name"] in shot["locations"]]
        out: dict[str, Any] = {
            "shot": shot,
            "locations": locs,
            "permits": [x for x in doc["permits"] if x["entity"] in shot["permits"]],
            "voice_block": next(
                (b for b in doc["voice_blocks"] if b["code"] == shot["voice_block"]), None
            ),
            "gear": shot.get("gear", []),
        }
        if sun_date and locs and locs[0]["lat"] is not None and locs[0]["lon"] is not None:
            out["sun"] = _solar(locs[0], sun_date, thresholds)
        return out

    @mcp.tool(tags=READ_ONLY)
    async def pending(project: str) -> dict[str, Any]:
        """What is left to resolve: shots to check, with no location (`no_site`), without
        coordinates (indoor locations never need them) or frame, permits unasked."""
        async with scoped() as (s, a):
            out = await pending_svc.pending(s, a, project)
        return {
            "to_check": out["to_check"],
            "no_site": out["no_site"],
            "without_coordinates": out["no_coords"],
            "permits_not_requested": out["permits_not_requested"],
            "without_frame": out["no_frame"],
        }

    @mcp.tool(tags=READ_ONLY)
    async def sun(project: str, location: str, on: date) -> dict[str, Any]:
        """Sunrise, sunset, noon and light windows for a named location of the project."""
        async with scoped() as (s, a):
            doc = await exchange.export_project(s, a, project)
            thresholds = await settings_svc.load_thresholds(s, a.workspace_id)
        loc = next((x for x in doc["locations"] if x["name"].lower() == location.lower()), None)
        if loc is None:
            raise NotFoundError("location not found", name=location)
        if loc["lat"] is None or loc["lon"] is None:
            raise ValidationError("location has no coordinates; check them first", name=location)
        return _solar(loc, on, thresholds)

    # ── Write ───────────────────────────────────────────────────────────────

    @mcp.tool(tags=WRITES)
    async def create_project(data: ProjectIn) -> dict[str, Any]:
        """Create a project. Returns its id and slug."""
        async with scoped() as (s, a):
            project = await svc.create_project(s, a, data)
            await settings_svc.apply_templates(s, a, project.id)
            return await dump(s, project)

    @mcp.tool(tags=WRITES)
    async def update_project(project: str, patch: ProjectPatch) -> dict[str, Any]:
        """Update fields of a project (only the ones sent). The frame style is
        `frame_style_preset`: cinematic, wireframe, comic, charcoal, watercolor, or custom to use
        `frame_style` as written; it is added to every frame prompt of the project."""
        async with scoped() as (s, a):
            return await dump(s, await svc.update_project(s, a, project, patch))

    @mcp.tool(tags=WRITES)
    async def set_project_narrator(project: str, narrator_id: uuid.UUID | None) -> dict[str, Any]:
        """Set who narrates the whole project (video only), or clear it with narrator_id=null.
        It applies to every block and cue without a narrator of its own, new ones too, and writes
        nothing on them: the cue's narrator, else the block's, else this one. Set a narrator on a
        block (upsert_voice_blocks `narrator_id`) only where it differs. A block's `author` is who
        wrote the text and is never touched. Narrator ids are in view_audio `narrators`; view_audio
        and studio_view show `voice_narrator` and `narrator_source` (cue, block, project).
        Idempotent; an archived narrator cannot be picked."""
        async with scoped() as (s, a):
            row, narrator = await svc.set_default_narrator(s, a, project, narrator_id)
            return to_jsonable_python(
                {"project": row.slug, "default_narrator": narrator, "updated_at": row.updated_at}
            )

    @mcp.tool(tags=WRITES)
    async def set_project_cover(project: str, asset_id: uuid.UUID | None) -> dict[str, Any]:
        """Set the project's cover (the image on its card in the projects list), or clear it with
        asset_id=null. The image must already be used by the project: a storyboard frame of one of
        its shots (any version), a reference of the library or one of its scouting photos. Find
        asset ids in `view_project` / `view_shot` (the active frame of each shot has an `asset`) or
        in what `add_frame` returned, in `list_references` (each has its `asset`) and in the
        `list_scouting_photos` (each photo has its asset id).
        Returns the project with `cover` (asset_id and the served image URLs)."""
        async with scoped() as (s, a):
            p = await get_project(s, a, project, Role.EDITOR)
            return await dump(s, await svc.set_project_cover(s, a, p, asset_id))

    @mcp.tool(tags=WRITES)
    async def upsert_documents(project: str, documents: list[DocumentIn]) -> list[dict[str, Any]]:
        """Create or update documents (script, rhythm map, notes...), keyed by kind and title."""
        async with scoped() as (s, a):
            return await dump_all(s, await svc.upsert_documents(s, a, project, documents))

    @mcp.tool(tags=WRITES)
    async def upsert_parts(project: str, parts: list[PartIn]) -> list[dict[str, Any]]:
        """Create or update parts, keyed by order (or external_key)."""
        async with scoped() as (s, a):
            return await dump_all(s, await svc.upsert_parts(s, a, project, parts))

    @mcp.tool(tags=WRITES)
    async def upsert_shots(project: str, shots: list[ShotIn]) -> list[dict[str, Any]]:
        """Create or update shots, keyed by external_key or code ('1.1'). Idempotent, batch."""
        async with scoped() as (s, a):
            return await shots_out(s, await svc.upsert_shots(s, a, project, shots))

    @mcp.tool(tags=WRITES)
    async def move_shots(project: str, order: list[str]) -> dict[str, Any]:
        """Reorder shots by listing codes in the new order; codes are renumbered."""
        async with scoped() as (s, a):
            await svc.move_shots(s, a, project, order)
            return {"moved": len(order)}

    @mcp.tool(tags=WRITES)
    async def upsert_locations(project: str, locations: list[LocationIn]) -> list[dict[str, Any]]:
        """Create or update locations, keyed by name (or external_key). It cannot rename one:
        use update_location for that."""
        async with scoped() as (s, a):
            return await dump_all(s, await svc.upsert_locations(s, a, project, locations))

    @mcp.tool(tags=WRITES)
    async def update_location(
        project: str, location: str, patch: locations_svc.LocationPatch
    ) -> dict[str, Any]:
        """Change ONE existing location, found by id, slug or exact name. This is the only way to
        RENAME a location (upsert_locations is keyed by name, so a new name would create a second
        place): send `name` and the slug follows; a name the project already uses is a conflict.
        Only the fields sent change; an explicit null clears an optional one (map_query, lat and
        lon together, access, tide_station, notes), but name, timezone and public cannot be
        cleared. Optional expected_updated_at (the `updated_at` you read) refuses the write with
        a stale conflict if someone changed the place since. Needs the project editor role."""
        async with scoped() as (s, a):
            return await locations_svc.update_location_by_any_key(s, a, project, location, patch)

    @mcp.tool(tags=WRITES)
    async def upsert_permits(project: str, permits: list[PermitIn]) -> list[dict[str, Any]]:
        """Create or update permits, keyed by entity. `requested_on` (when it was asked for) is
        stamped with today on moving to `requested` unless you send it; never guess a date."""
        async with scoped() as (s, a):
            return await dump_all(s, await svc.upsert_permits(s, a, project, permits))

    @mcp.tool(tags=WRITES)
    async def set_reality(project: str, code: str, reality: RealityIn) -> dict[str, Any]:
        """Set the reality of a shot: status (safe, permit, to_check, changed), note and checked_on.
        Replaces all three, so send them together. Unverified means to_check with the question."""
        async with scoped() as (s, a):
            shot = await svc.set_reality(s, a, project, code, reality)
            return (await shots_out(s, [shot]))[0]

    @mcp.tool(tags=WRITES)
    async def add_voice_take(project: str, block: str, take: VoiceTakeIn) -> dict[str, Any]:
        """Attach an uploaded recording (asset kind voice, see register_asset) to a voice block
        ('V3') as a take, with the voice name and its duration in seconds. The first take of a
        block becomes active; activate true switches to this one, false keeps it as an
        alternative. Idempotent per block and asset. Video only."""
        async with scoped() as (s, a):
            return await dump(s, await audio_svc.add_voice_take(s, a, project, block, take))

    @mcp.tool(tags=WRITES)
    async def upsert_voice_blocks(project: str, blocks: list[VoiceBlockIn]) -> list[dict[str, Any]]:
        """Create or update voice blocks, keyed by code ('V1')."""
        async with scoped() as (s, a):
            return await dump_all(s, await svc.upsert_voice_blocks(s, a, project, blocks))

    @mcp.tool(tags=WRITES)
    async def add_cues(project: str, cues: list[SoundCueIn]) -> list[dict[str, Any]]:
        """Add or update sound cues (ambience, effects) with their times, keyed by kind, name and
        start_s, so repeating a call adds nothing."""
        async with scoped() as (s, a):
            return await dump_all(s, await svc.add_cues(s, a, project, cues))

    @mcp.tool(tags=WRITES)
    async def upsert_markers(project: str, markers: list[MarkerIn]) -> list[dict[str, Any]]:
        """Create or update timeline markers, keyed by time_s and name. Highlighted ones with a
        long_text become the guide's «how it breathes» moments."""
        async with scoped() as (s, a):
            return await dump_all(s, await svc.upsert_markers(s, a, project, markers))

    @mcp.tool(tags=WRITES)
    async def upsert_mix_spans(project: str, spans: list[MixSpanIn]) -> list[dict[str, Any]]:
        """Create or update stretches with no music, real sound only or silence, keyed by kind
        and times. The guide draws the real-sound and silence ones on its timeline."""
        async with scoped() as (s, a):
            return await dump_all(s, await svc.upsert_mix_spans(s, a, project, spans))

    @mcp.tool(tags=WRITES)
    async def add_checklist_items(
        project: str | None, kind: ChecklistKind, texts: list[str]
    ) -> list[dict[str, Any]]:
        """Add items to a checklist (before_leaving, sounds, permits); texts already on the list
        are kept, not duplicated. Project None is the workspace template."""
        async with scoped() as (s, a):
            return await dump_all(s, await svc.add_checklist_items(s, a, project, kind, texts))

    @mcp.tool(tags=WRITES)
    async def set_checklist_done(
        project: str, kind: ChecklistKind, texts: list[str], done: bool = True
    ) -> list[dict[str, Any]]:
        """Tick (or with done=false untick) lines of a project checklist, named by their exact
        text. All or none: an unknown text changes nothing. Idempotent."""
        async with scoped() as (s, a):
            return await preparation.tick_checklist(s, a, project, kind, texts, done)

    @mcp.tool(tags=WRITES)
    async def upsert_people(project: str, people: list[PersonIn]) -> list[dict[str, Any]]:
        """Create or update people (cast, crew, contacts), keyed by name. Set project_level false
        for a workspace contact reused across projects. `image_release`: set it only to what the
        owner told you."""
        async with scoped() as (s, a):
            return await dump_all(s, await svc.upsert_people(s, a, project, people))

    @mcp.tool(tags=READ_ONLY)
    async def list_people(project: str) -> list[dict[str, Any]]:
        """People of the project plus the workspace contacts."""
        async with scoped() as (s, a):
            return await dump_all(s, await media.list_people(s, a, project))

    @mcp.tool(tags=WRITES)
    async def add_frame(
        project: str,
        code: str,
        image_base64: str,
        mime: str = "image/png",
        activate: bool | None = None,
        generation_id: uuid.UUID | None = None,
    ) -> dict[str, Any]:
        """Attach an image (base64, png/jpeg/webp, max 10 MB) as a new frame version of a shot.
        The first version is active; pass activate=true to switch. Same image twice is a no-op.
        Pass generation_id from register_external_generation to keep cost and provenance."""
        if storage is None:
            raise ToolError("storage_unavailable: this server has no storage configured")
        try:
            data = base64.b64decode(image_base64, validate=True)
        except (binascii.Error, ValueError) as exc:
            raise ValidationError("image_base64 is not valid base64") from exc
        if len(data) > MAX_FRAME_BYTES:
            raise ValidationError("image too large", max_bytes=MAX_FRAME_BYTES)
        async with scoped() as (s, a):
            frame = await media.add_frame_image(
                s,
                a,
                storage,
                project,
                code,
                data,
                mime,
                activate=activate,
                generation_id=generation_id,
            )
            return await dump(s, frame, code=code)

    @mcp.tool(name="search", tags=READ_ONLY)
    async def search_text(
        project: str, text: str, types: list[str] | None = None, limit: int = 20
    ) -> dict[str, Any]:
        """Find text (at least 2 characters, case-insensitive) in a project: shots (what, text,
        sound, light), locations, people, documents, voice blocks and the workspace's references
        (title, source, note, tags). Hits are typed with id, code (shot '1.1', voice 'V2') or
        title, the matching field and a snippet. `types` narrows it; `limit` is per type (max 20)."""
        async with scoped() as (s, a):
            return await search.search_project(s, a, project, text, types=types, limit=limit)

    @mcp.tool(tags=READ_ONLY)
    async def cine_search(query: str, limit: int = 8, lang: str | None = None) -> dict[str, Any]:
        """Search the cinematography knowledge corpus: open-licence texts (Wikipedia, Wikibooks, open
        docs) on shots and framing, lenses, light and golden/blue hour, camera movement, continuity
        and the axis, editing, location sound, colour and drones; official drone regulation (EU
        2019/947 and 2019/945, Spanish Real Decreto 517/2024, AESA and EASA guidance); and the
        caller's OWN private notes (source kind "note", never anyone else's; only with a personal
        login or user token: the shared instance key belongs to no one and sees no notes). Hybrid: keywords
        (Spanish and English stemming) fused with a local multilingual embedding, plus a third leg
        with the query's craft terms translated to English by a glossary (`translated`), so a
        Spanish question also reaches English-only sources. Each hit has `text`, `section` and a
        `source` with title, author, licence, licence URL and permalink: cite them when you use a
        passage (CC BY-SA travels with quoted text; legal texts are informative consolidations,
        the official journal is authentic). `mode` "lexical" means the embedding model is not
        installed. `lang` filters to es or en; `limit` max 20."""
        embedder = await asyncio.to_thread(CINE_EMBEDDER)  # first call loads the model
        async with scoped() as (s, a):
            return await cine_svc.search(s, a, query, limit=limit, lang=lang, embedder=embedder)

    @mcp.tool(tags=READ_ONLY)
    async def day_plan(project: str, on: date | None = None) -> dict[str, Any]:
        """Plan a shooting day: the shots that fit that date in proposed order with sun slots,
        weather (or the honest «offline»/«unavailable»), permits, people and conflicts. Nothing
        is stored. Default date: the next shoot day. Each shot says whether it is `essential`,
        and `essentials` counts the day's essential shots (`total`), how many are `shot` and the
        codes still `pending`."""
        # a fresh source per call: its memo lives as long as the object
        async with scoped() as (s, a):
            return to_jsonable_python(
                await day_plan_svc.day_plan(s, a, project, weather_svc.WeatherSource(), on=on)
            )

    @mcp.tool(tags=READ_ONLY)
    async def view_audio(project: str) -> dict[str, Any]:
        """The audio timeline of a video project (voice placement, takes with ids, cues, music
        segments, mix, spans, «sounds to record»), computed on read."""
        async with scoped() as (s, a):
            return to_jsonable_python(await audio_svc.timeline(s, a, project))

    @mcp.tool(tags=WRITES)
    async def upsert_music(project: str, pieces: list[MusicPieceIn]) -> list[dict[str, Any]]:
        """Create or update music pieces (keyed by name) and their segments (keyed by start_s on
        the timeline; source_start_s/source_end_s are the in/out in the piece, with gain and
        fades). The audio file is either source (a URL kept as a link) or asset_id (an uploaded
        file of kind music, see register_asset); license and lufs describe that file. A new piece
        becomes the active one. Idempotent; never deletes segments you leave out. Video only."""
        async with scoped() as (s, a):
            out = []
            for piece, segments in await audio_svc.upsert_music(s, a, project, pieces):
                asset = await s.get(Asset, piece.asset_id) if piece.asset_id else None
                out.append(
                    {
                        **await dump(s, piece),
                        "source": asset.key if asset and asset.storage == "external" else None,
                        "asset_id": str(asset.id) if asset else None,
                        "license": asset.license if asset else None,
                        "lufs": str(asset.lufs) if asset and asset.lufs is not None else None,
                        "segments": await dump_all(s, segments),
                    }
                )
            return to_jsonable_python(out)

    @mcp.tool(tags=WRITES)
    async def set_mix(project: str, settings: MixSettingsIn) -> dict[str, Any]:
        """Set mix settings (only the fields sent change): voice_lufs target, duck_db depth,
        ramp_before_s (attack) and ramp_after_s (release), out ramps, limiter, mix_lufs and
        true_peak_db. Idempotent. Stretches with no music go through upsert_mix_spans."""
        async with scoped() as (s, a):
            return await dump(s, await audio_svc.set_mix(s, a, project, settings))

    @mcp.tool(tags=WRITES)
    async def activate_frame(project: str, code: str, version: int) -> dict[str, Any]:
        """Make one frame version of a shot the active one (versions are listed by view_project)."""
        async with scoped() as (s, a):
            return await dump(
                s, await media.activate_frame(s, a, project, code, version), code=code
            )

    @mcp.tool(tags=WRITES)
    async def activate_take(project: str, block: str, take_id: uuid.UUID) -> dict[str, Any]:
        """Make one voice take the active one of its block ('V1'), or the chosen one of a cue when
        `block` is a cue code ('V7.2'); take ids come from view_audio or studio_view."""
        async with scoped() as (s, a):
            if "." in block:
                await studio_svc.choose_take(s, a, project, block, take_id)
                return to_jsonable_python(await studio_svc.studio_view(s, a, project))
            return await dump(s, await audio_svc.set_active_take(s, a, project, block, take_id))

    # ── Voice studio (ADR-029) ──────────────────────────────────────────────

    @mcp.tool(tags=READ_ONLY)
    async def studio_view(project: str) -> dict[str, Any]:
        """The voice studio of a video project: blocks cut into cues (codes 'V7.2'), their takes with
        ids, measured windows, placement and state, the director's vision. Computed on read."""
        async with scoped() as (s, a):
            return to_jsonable_python(await studio_svc.studio_view(s, a, project))

    @mcp.tool(tags=WRITES)
    async def split_voice_cue(project: str, block: str, position: int) -> dict[str, Any]:
        """Cut the cue of block ('V7') that contains the char offset `position` (between words) in
        two. Idempotent: a cut that already exists at that position changes nothing."""
        async with scoped() as (s, a):
            view = await studio_svc.studio_view(s, a, project)
            row = next((b for b in view["blocks"] if b["code"] == block), None)
            if row is None or not any(c["text_start"] == position > 0 for c in row["cues"]):
                await studio_svc.split_cue(s, a, project, block, position)
                view = await studio_svc.studio_view(s, a, project)
            return to_jsonable_python(view)

    @mcp.tool(tags=WRITES)
    async def set_voice_cue(project: str, cue: str, patch: studio_svc.CuePatchIn) -> dict[str, Any]:
        """Fix a cue ('V7.2'): tc_in_s / tc_out_s (absolute project seconds; null resets to the
        estimate), speaker, direction, marks. Only the fields sent change; repeating is a no-op."""
        async with scoped() as (s, a):
            await studio_svc.update_cue(s, a, project, cue, patch)
            return to_jsonable_python(await studio_svc.studio_view(s, a, project))

    @mcp.tool(tags=WRITES)
    async def request_retake(
        project: str, cue: str, take_id: uuid.UUID, text: str
    ) -> dict[str, Any]:
        """Ask for another take of a cue ('V7.2'): the note goes on the take just heard (take_id)
        and the request on the cue; the next recorded take receives it as its direction."""
        async with scoped() as (s, a):
            await studio_svc.request_retake(s, a, project, cue, take_id, text)
            return to_jsonable_python(await studio_svc.studio_view(s, a, project))

    @mcp.tool(tags=WRITES)
    async def choose_take(project: str, cue: str, take_id: uuid.UUID) -> dict[str, Any]:
        """Choose the take that counts for a cue ('V7.2'); take ids come from studio_view."""
        async with scoped() as (s, a):
            await studio_svc.choose_take(s, a, project, cue, take_id)
            return to_jsonable_python(await studio_svc.studio_view(s, a, project))

    @mcp.tool(tags=WRITES)
    async def set_voice_direction(project: str, body_md: str) -> dict[str, Any]:
        """Set the director's vision of the voice (markdown), one document per project."""
        async with scoped() as (s, a):
            await studio_svc.set_vision(s, a, project, body_md)
            return to_jsonable_python(await studio_svc.studio_view(s, a, project))

    @mcp.tool(tags=ADMIN_ONLY)
    async def restore_snapshot(project: str, snapshot_id: uuid.UUID) -> dict[str, Any]:
        """Restore a snapshot (owner only). The present is snapshotted first (undo_snapshot), so it can be undone.
        Rows come back with their original ids: frames with all their versions and the active one,
        stock uses, client feedback, take links, sound-cue anchors, the project's people and
        their shot links, canvas nodes. Files are never copied: a frame version whose asset row
        no longer exists is skipped and listed in report. Snapshots taken before format 2 restore
        the old way (content only, new ids)."""
        async with scoped() as (s, a):
            result = await snapshots.restore(s, a, project, snapshot_id)
            return {
                "restored": str(snapshot_id),
                "undo_snapshot": str(result.before.id),
                "report": result.report.to_dict(),
            }

    @mcp.tool(tags=ADMIN_ONLY)
    async def delete_project(project: str, confirm_title: str) -> dict[str, Any]:
        """Delete a project and everything in it, its files included (owner only, irreversible).
        confirm_title must equal the project's title. Refused while a paid generation is running.
        What it spent still counts in its month. To put it away instead, update_project with
        status 'archived'."""
        async with scoped() as (s, a):
            await project_deletion.delete_project(s, a, project, confirm_title)
            return {"deleted": project}

    # ── Canvas ──────────────────────────────────────────────────────────────

    @mcp.tool(tags=WRITES)
    async def place_on_canvas(
        project: str,
        nodes: list[NodeIn],
        edges: list[EdgeIn] | None = None,
        canvas: str | None = None,
    ) -> dict[str, Any]:
        """Place nodes (pointing at domain rows by ref, or free notes) and edges between node ids.

        A hand-drawn `sketch` node carries `content` = {v: 1, h, title, strokes: [{c, w, p, t?}]} and,
        optionally, `paper` (paper, ivory, blue or grey), `texts` [{x, y, s, c, t}] and `style`
        (classic, notebook or slate; left out, it follows the board's theme): `c` is an ink token
        name (fg, destructive, info, ok, violet or warn), `w` the pen width, `p` a flat list of
        x, y, pressure integers (x 0..1000, pressure 0..100) in a space 1000 wide and `h` high,
        and `t` the tool (pencil, marker, highlighter or shape; left out, the pen). A shape is an
        even line through its points and the only stroke meant to close.
        View it back with `view_canvas`; the drawing itself is made on the web."""
        async with scoped() as (s, a):
            placed = await canvas_svc.place_nodes(s, a, project, nodes, canvas_name=canvas)
            if edges:
                await canvas_svc.add_edges(s, a, project, edges, canvas_name=canvas)
            return {"nodes": await dump_all(s, placed), "edges": len(edges or [])}

    @mcp.tool(tags=WRITES)
    async def layout_canvas(
        project: str,
        mode: LayoutMode = LayoutMode.PARTS,
        canvas: str | None = None,
        node_ids: list[uuid.UUID] | None = None,
        within: Within = Within.CODE,
    ) -> dict[str, Any]:
        """Auto-layout the canvas without overlaps. mode: parts (a column per part), time (the
        chain, in rows), sites (shots under their location), grid (compact), selection (only
        node_ids, placed in free space), kinds (a framed column per node kind) or tags (a framed
        column per tag: a node goes to its first tag, untagged ones last; tag them with
        tag_canvas_nodes). within orders each kinds/tags column: code, time or as_is. Otherwise
        notes, references, permits and places go next to the shot they link to; the rest goes in
        a strip below the board."""
        async with scoped() as (s, a):
            return {
                "laid_out": await canvas_svc.layout_canvas(
                    s, a, project, mode, canvas, node_ids, within
                )
            }

    @mcp.tool(tags=WRITES)
    async def tag_canvas_nodes(
        project: str,
        node_ids: list[uuid.UUID],
        add: list[str] | None = None,
        remove: list[str] | None = None,
    ) -> dict[str, Any]:
        """Adds and removes free tags on canvas nodes (ids from view_canvas). Tags are board
        organisation only: lower case, the ones a node had keep their order and new ones go last
        (layout_canvas mode=tags groups a node by its first tag). Idempotent."""
        async with scoped() as (s, a):
            return {"changed": await canvas_svc.tag_nodes(s, a, project, node_ids, add, remove)}

    @mcp.tool(tags=READ_ONLY)
    async def view_canvas(project: str, canvas: str | None = None) -> dict[str, Any]:
        """The canvas with its nodes and edges."""
        async with scoped() as (s, a):
            return to_jsonable_python(await canvas_svc.view_canvas(s, a, project, canvas))

    # ── Gear catalogue (ADR-031) ────────────────────────────────────────────

    @mcp.tool(tags=READ_ONLY)
    async def list_gear(
        category: str | None = None, status: str | None = None, q: str | None = None
    ) -> list[dict[str, Any]]:
        """The workspace's gear pieces, optionally filtered by category, status or text."""
        async with scoped() as (s, a):
            return to_jsonable_python(
                await gear_svc.list_items(s, a, category=category, status=status, q=q)
            )

    @mcp.tool(tags=READ_ONLY)
    async def view_gear(item_id: uuid.UUID) -> dict[str, Any]:
        """One piece with its kits, the shots it is assigned to, its log, papers and alerts."""
        async with scoped() as (s, a):
            return to_jsonable_python(await gear_svc.get_item(s, a, item_id))

    @mcp.tool(tags=READ_ONLY)
    async def gear_alerts() -> list[dict[str, Any]]:
        """What needs attention in the catalogue today: service, firmware, cycles, papers."""
        async with scoped() as (s, a):
            return to_jsonable_python(await gear_svc.alerts(s, a, date.today()))

    @mcp.tool(tags=READ_ONLY)
    async def gear_checklist(project: str, on: date | None = None) -> dict[str, Any]:
        """The «before leaving» lines for the gear of the pending shots of a date (default: every
        pending shot of the project)."""
        async with scoped() as (s, a):
            return to_jsonable_python(await gear_svc.checklist(s, a, project, on))

    @mcp.tool(tags=READ_ONLY)
    async def drone_check(project: str, code: str, on: date | None = None) -> dict[str, Any]:
        """The open-category regime of each drone of a shot, gear conflicts at that date and the
        papers that count. It names a regime and never grants permission: zones stay to check."""
        async with scoped() as (s, a):
            return to_jsonable_python(await gear_svc.drone_check(s, a, project, code, on))

    @mcp.tool(tags=READ_ONLY)
    async def gear_catalog(q: str = "", category: str | None = None) -> list[dict[str, Any]]:
        """The built-in catalogue of known models (to create a piece from, not the user's gear)."""
        async with scoped() as (_, a):
            return to_jsonable_python(gear_svc.catalog_search(a, q, category))

    @mcp.tool(tags=WRITES)
    async def upsert_gear(items: list[GearItemIn]) -> list[dict[str, Any]]:
        """Create or update gear pieces. Idempotent: keyed by external_key, else by (category,
        serial_number) when a serial is given, else a new piece. Never invent specs or serials."""
        async with scoped() as (s, a):
            out = []
            for item in await gear_svc.upsert_items(s, a, items):
                await s.refresh(item)
                out.append(gear_svc.item_out(item))
            return to_jsonable_python(out)

    @mcp.tool(tags=WRITES)
    async def propose_gear(
        project: str,
        code: str,
        items: list[str] | None = None,
        kit: str | None = None,
        why: str = "",
    ) -> dict[str, Any]:
        """Propose gear for a shot: pieces by id or exact name and/or a kit by id or name. Nothing
        is assigned until the owner accepts the proposal."""
        change = ChangeIn(
            op="assign_gear",
            data=GearAssignIn(code=code, items=items or [], kit=kit).model_dump(),
            why=why,
        )
        data = ProposalIn(request=why or f"Gear for shot {code}", summary=why, changes=[change])
        async with scoped() as (s, a):
            return await dump(s, await proposals.propose(s, a, project, data, origin="mcp"))

    @mcp.tool(tags=READ_ONLY)
    async def list_gear_models(status: str | None = None) -> list[dict[str, Any]]:
        """The instance's spec sheets (status proposed, accepted or rejected), each field with its
        source, whether that source is official, and its confidence."""
        async with scoped() as (s, a):
            return to_jsonable_python(
                [
                    gear_models_svc.model_out(m)
                    for m in await gear_models_svc.list_models(s, a, status)
                ]
            )

    @mcp.tool(tags=WRITES)
    async def propose_gear_model(proposal: GearModelProposalIn) -> dict[str, Any]:
        """Leave a proposed spec sheet you researched with your own connectors: brand, model,
        category and fields {name: {value, source_url, confidence}}. Nothing is spent in the app and
        nothing is accepted: the owner reviews it field by field. Weight, MTOM and class need an
        official source, or the owner must accept them explicitly. Idempotent per brand + model.
        Never guess a value."""
        async with scoped() as (s, a):
            return to_jsonable_python(
                gear_models_svc.model_out(await gear_models_svc.propose_from_mcp(s, a, proposal))
            )

    @mcp.tool(tags=WRITES)
    async def enrich_gear_model(query: str, category: str | None = None) -> dict[str, Any]:
        """Ask the app's own AI search for a model's spec sheet. It first looks in the seed and the
        instance's catalogue (free: returned as `found`); otherwise it only BUDGETS a paid search
        and returns its estimate. The owner approves it in the web; nothing runs or is spent here."""
        data = GearEnrichIn(query=query, category=category)
        async with scoped() as (s, a):
            try:
                out = await gear_models_svc.request_enrichment(
                    s,
                    a,
                    data,
                    make_researcher=lambda provider, key: default_researcher(
                        provider, key, no_network, gemini_model=research_model
                    ),
                    network_enabled=network_enabled,
                    managed_providers=managed_providers,
                    research_model=research_model,
                )
            except ConflictError as exc:
                if "reason" not in exc.context:
                    raise
                return {"found": [], "unavailable": True, "reason": str(exc.context["reason"])}
            if out["found"]:
                return to_jsonable_python({"found": out["found"]})
            return to_jsonable_python(
                {
                    "found": [],
                    "generation": gear_models_svc.generation_out(out["generation"]),
                    "estimate": out["estimate"],
                    "provider": out["provider"],
                    "note": "Budgeted only. The owner approves it in the web before anything runs.",
                }
            )

    # ── Proposals and versions ──────────────────────────────────────────────

    @mcp.tool(tags=WRITES)
    async def propose(project: str, proposal: ProposalIn) -> dict[str, Any]:
        """Propose changes (no domain row is written); the owner accepts them on the canvas."""
        async with scoped() as (s, a):
            return await dump(s, await proposals.propose(s, a, project, proposal, origin="mcp"))

    @mcp.tool(tags=WRITES)
    async def accept_proposal(
        project: str, proposal_id: uuid.UUID, only: list[int] | None = None
    ) -> dict[str, Any]:
        """Accept a proposal (all changes, or just the listed indexes). Takes a snapshot first."""
        async with scoped() as (s, a):
            return await dump(s, await proposals.accept(s, a, project, proposal_id, only))

    @mcp.tool(tags=WRITES)
    async def discard_proposal(project: str, proposal_id: uuid.UUID) -> dict[str, Any]:
        """Discard a pending proposal and its ghost nodes."""
        async with scoped() as (s, a):
            return await dump(s, await proposals.discard(s, a, project, proposal_id))

    @mcp.tool(tags=READ_ONLY)
    async def list_proposals(project: str) -> list[dict[str, Any]]:
        """Pending proposals of a project."""
        async with scoped() as (s, a):
            return await dump_all(s, await proposals.list_pending(s, a, project))

    @mcp.tool(tags=WRITES)
    async def snapshot(project: str, label: str) -> dict[str, Any]:
        """Take a labelled snapshot of the whole project."""
        async with scoped() as (s, a):
            snap = await snapshots.take(s, a, project, label, created_by="ai")
            return {"id": str(snap.id), "label": snap.label}

    @mcp.tool(tags=READ_ONLY)
    async def list_snapshots(project: str) -> list[dict[str, Any]]:
        """Snapshots of a project (without their data)."""
        async with scoped() as (s, a):
            return [
                to_jsonable_python(
                    {k: getattr(x, k) for k in ("id", "label", "created_by", "created_at")}
                )
                for x in await snapshots.list_snapshots(s, a, project)
            ]

    @mcp.tool(tags=WRITES)
    async def import_v0(data: dict[str, Any]) -> dict[str, Any]:
        """Import a hand-made planos.json (v0) as a new project."""
        async with scoped() as (s, a):
            p = await exchange.import_v0(s, a, data)
            return {"id": str(p.id), "slug": p.slug, "title": p.title}

    @mcp.tool(tags=WRITES)
    async def generate_guide(
        project: str, dry_run: bool = True, theme: str | None = None
    ) -> dict[str, Any]:
        """Default (dry_run true): renders the guide in memory to check it builds and returns its
        size, writing nothing. With dry_run false it queues the real guide export, exactly as
        enqueue_export with kind 'guide' does; poll list_exports for the file."""
        async with scoped() as (s, a):
            if not dry_run:
                export, job = await exports.request_export(s, a, project, "guide", theme=theme)
                await s.refresh(export)
                return {
                    "dry_run": False,
                    "export_id": str(export.id),
                    "job_id": str(job.id),
                    "kind": export.kind,
                    "status": export.status,
                }
            doc = await exchange.export_project(s, a, project)
            brief = await briefs_svc.get_brief(s, a, project)
        html = guide.render_guide(guide.build_guide_data(doc, brief=brief, theme=theme))
        return {
            "dry_run": True,
            "bytes": len(html.encode()),
            "shots": len(doc["shots"]),
            "note": "Nothing was queued. Call again with dry_run false to export the guide.",
        }

    @mcp.tool(tags=WRITES)
    async def prepare_resolve_package(project: str) -> dict[str, Any]:
        """Freeze the project into a package for the local runner (DaVinci Resolve animatic).
        Returns the package id and the runner command; source paths are never returned.
        Each call creates a new package version. Needs shots with start and end times."""
        async with scoped() as (s, a):
            export = await runner_packages.create_package(s, a, project)
            manifest = export.params["manifest"]
            return {
                "package_id": str(export.id),
                "version": manifest["version"],
                "shots": len(manifest["shots"]),
                "command": f"lightwake-local resolve --package {export.id}",
                "note": (
                    "Run it on the Mac that has Resolve, after `lightwake-local login` (the package "
                    "page shows the exact uvx command for this instance, docs/runner.md). It is a "
                    "dry run until you add --execute."
                ),
            }

    @mcp.tool(tags=READ_ONLY)
    async def tides(
        project: str, location: str, start: date, end: date, locale: str | None = None
    ) -> dict[str, Any]:
        """Predicted high and low tides of a location of the project for each local day, from the
        IHM official tide tables (nearest Spanish port, a table prediction and not a measurement:
        say so). Reads the cache the worker warms; when there is no stored figure the status is
        'unconfigured', 'unavailable' or 'no_data', check_it is true and the message asks you to
        check the tide table. Never invent tide times or heights."""
        async with scoped() as (s, a):
            return await tides_svc.tides(s, a, project, location, start, end, locale or "es")

    @mcp.tool(tags=READ_ONLY)
    async def list_criteria(locale: str | None = None) -> list[dict[str, str]]:
        """The director criteria active in the workspace (key, name, explanation), localised.
        evaluate_criteria runs them over a project."""
        async with scoped() as (s, a):
            loc = locale if locale in criteria_mod.MESSAGES else "es"
            return await criteria_mod.active_criteria(s, a, loc)

    @mcp.tool(tags=WRITES)
    async def register_asset(
        project: str,
        kind: AssetKind,
        storage_key: str | None = None,
        url: str | None = None,
        mime: str | None = None,
        original_name: str | None = None,
        retry: bool = False,
    ) -> dict[str, Any]:
        """Register a media file for a project. Give storage_key (already in the instance storage,
        with its mime) or an https url (the worker downloads and keeps a copy; the instance must
        list the host). Idempotent: the same key, or the same url and kind, never makes a second
        asset. A url returns status 'queued' with a job_id until the worker has fetched it; call
        again later to get the asset. If the download failed (for example the host is not in the
        worker's DOWNLOAD_ALLOWED_HOSTS under "asset"), the answer is status 'failed' with the
        error; pass retry=True to queue it again once that is fixed."""
        async with scoped() as (s, a):
            if storage is None:
                raise ToolError("storage_unavailable: this server has no storage configured")
            asset, job = await assets_svc.register_asset(
                s, a, storage, project, kind,
                storage_key=storage_key, url=url, mime=mime, original_name=original_name,
                retry=retry,
            )  # fmt: skip
            if asset is not None:
                return {"status": "registered", "asset": await dump(s, asset)}
            assert job is not None
            if job.status == "failed":
                return {"status": "failed", "job_id": str(job.id), "error": job.error}
            return {
                "status": "queued",
                "job_id": str(job.id),
                "note": "the worker downloads it only if the host is listed for 'asset' in "
                "DOWNLOAD_ALLOWED_HOSTS",
            }

    @mcp.tool(tags=WRITES)
    async def promote_note(
        project: str, node_id: uuid.UUID, part: str | None = None
    ) -> dict[str, Any]:
        """Promote a free canvas note into a new shot at the end of an existing part (part is its
        number, e.g. '1'; omitted: the last part). The note's text, without its Markdown marks,
        becomes the shot's `what`, reality is to_check, and the node now points at the shot.
        Repeating it on a promoted node returns the same shot."""
        async with scoped() as (s, a):
            shot = await notes_svc.promote_note(s, a, project, node_id, part)
            return (await shots_out(s, [shot]))[0]

    # ── Criteria, generations and exports ───────────────────────────────────

    @mcp.tool(tags=READ_ONLY)
    async def evaluate_criteria(project: str, locale: str | None = None) -> dict[str, Any]:
        """Director criteria findings for the project (and the active criteria, localised)."""
        async with scoped() as (s, a):
            return to_jsonable_python(await criteria_mod.evaluate_project(s, a, project, locale))

    @mcp.tool(tags=WRITES)
    async def register_external_generation(
        kind: GenerationKind,
        provider: str,
        external_ids: dict[str, Any],
        cost: Decimal | None = None,
        project: str | None = None,
        target: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
        model: str | None = None,
        cost_unit: str = "USD",
    ) -> dict[str, Any]:
        """Record a generation you made with your own connectors (already spent; counts to the month)."""
        async with scoped() as (s, a):
            gen = await generations.register_external(
                s,
                a,
                kind=kind,
                provider=provider,
                cost=cost,
                external_ids=external_ids,
                target=target,
                params=params,
                model=model,
                project_ref=project,
                cost_unit=cost_unit,
            )
            return await dump(s, gen)

    @mcp.tool(tags=WRITES)
    async def enqueue_export(
        project: str,
        kind: str,
        dates: list[date] | None = None,
        shots: list[str] | None = None,
        theme: str | None = None,
    ) -> dict[str, Any]:
        """Queue an export for the worker: kind 'guide' (optional sun dates, optional shot codes
        to narrow it, optional theme id from list_guide_themes) or 'project_json'. Poll
        list_exports for its status and asset."""
        async with scoped() as (s, a):
            export, job = await exports.request_export(s, a, project, kind, dates, shots, theme)
            await s.refresh(export)
            return {
                "export_id": str(export.id),
                "job_id": str(job.id),
                "kind": export.kind,
                "status": export.status,
            }

    @mcp.tool(tags=READ_ONLY)
    async def list_guide_themes(project: str) -> dict[str, Any]:
        """The themes the shooting guide can be exported with (pass an id as `theme` to
        enqueue_export): the presets and, first, the project's own palette if it has one."""
        async with scoped() as (s, a):
            return await guide_export.list_themes(s, a, project)

    @mcp.tool(tags=READ_ONLY)
    async def list_exports(project: str) -> list[dict[str, Any]]:
        """Exports of the project, newest first: status (pending, running, done, failed), error
        and, once done, the asset id; the API serves the file at /v1/assets/<asset_id>."""
        async with scoped() as (s, a):
            return [
                to_jsonable_python(
                    {
                        "id": e.id,
                        "kind": e.kind,
                        "status": e.status,
                        "error": e.error,
                        "asset_id": e.asset_id,
                        "download": f"/v1/assets/{e.asset_id}" if e.asset_id else None,
                        "created_at": e.created_at,
                    }
                )
                for e in await exports.list_exports(s, a, project)
            ]

    register_all(
        Ctx(
            mcp=mcp,
            scoped=scoped,
            dump=dump,
            dump_all=dump_all,
            storage=storage,
            network_enabled=network_enabled,
            vertex=vertex,
            auto_snapshots_keep=auto_snapshots_keep,
            transport=transport,
            references_network_enabled=references_network_enabled,
            references_user_agent=references_user_agent,
            secrets_key=secrets_key,
            gear_photo_network_enabled=gear_photo_network_enabled,
        )
    )
    return mcp


def _solar(
    loc: dict[str, Any], on: date, thresholds: sun_mod.Thresholds | None = None
) -> dict[str, Any]:
    day = sun_mod.solar_day(on, float(loc["lat"]), float(loc["lon"]), loc["timezone"], thresholds)
    return to_jsonable_python(
        {
            "location": loc["name"],
            "date": day.date,
            "timezone": day.timezone,
            "sunrise": day.sunrise,
            "sunrise_azimuth": day.sunrise_azimuth,
            "sunset": day.sunset,
            "sunset_azimuth": day.sunset_azimuth,
            "noon": day.noon,
            "noon_elevation": day.noon_elevation,
            "state": day.state,
            "windows": [{"kind": w.kind, "start": w.start, "end": w.end} for w in day.windows],
        }
    )
