# SPDX-License-Identifier: AGPL-3.0-or-later
"""AI generations: BUDGET ONLY (services.generations).

Approving and running a generation spends money, and the rule is that nothing is paid for without
the owner's explicit yes: those two actions stay in the app (the owner presses them) and are not
exposed here. These tools estimate, record the estimate and report status.
"""

from typing import Any
import uuid

from fastmcp.exceptions import ToolError
from pydantic_core import to_jsonable_python

from lightwake_domain.ai.endpoints import GeminiEndpoint, gemini_endpoint
from lightwake_domain.ai.gemini_models import VERTEX_IMAGE_MODEL
from lightwake_domain.ai.generators import (
    ElevenLabs,
    ElevenLabsMusic,
    ElevenLabsSfx,
    GeminiImage,
    Generator,
    LyriaMusic,
)
from lightwake_domain.ai.transport import no_network
from lightwake_domain.errors import ValidationError
from lightwake_domain.services import generations as gen_svc
from lightwake_domain.services.common import get_project
from lightwake_mcp.scopes import READ_ONLY, WRITES
from lightwake_mcp.tools import Ctx

NO_SPEND = (
    "Budgeted only: nothing was sent to a provider and nothing was spent. The owner approves and "
    "runs it in the app."
)
AUDIO_TAGS_REMOVED = (
    "This voice model reads [audio tags] aloud, so they were removed from the text before it was "
    "priced and will not be performed. Budget it with model_id eleven_v4 or eleven_v3 to keep them."
)


def _gen(g: Any) -> dict[str, Any]:
    return {
        "id": str(g.id),
        "project_id": str(g.project_id) if g.project_id else None,
        "provider": g.provider,
        "model": g.model,
        "kind": g.kind,
        "target": g.target,
        "status": g.status,
        "estimated_cost": float(g.estimated_cost) if g.estimated_cost is not None else None,
        "actual_cost": float(g.actual_cost) if g.actual_cost is not None else None,
        "cost_unit": g.cost_unit,
        "approved_at": g.approved_at.isoformat() if g.approved_at else None,
        "error": g.error,
    }


def register(ctx: Ctx) -> None:
    mcp, scoped = ctx.mcp, ctx.scoped

    def estimator(provider: str, kind: str) -> Generator:
        """An estimate-only generator: empty key, no network (it can price, never call)."""
        if (provider, kind) == ("gemini", "image"):
            return GeminiImage(
                "",
                no_network,
                model=VERTEX_IMAGE_MODEL if ctx.vertex else GeminiImage.DEFAULT_MODEL,
                endpoint=gemini_endpoint(None, ctx.vertex),
            )
        if (provider, kind) == ("elevenlabs", "voice"):
            return ElevenLabs("", no_network)
        if (provider, kind) == ("elevenlabs", "music"):
            return ElevenLabsMusic("", no_network)
        if (provider, kind) == ("elevenlabs", "sfx"):
            return ElevenLabsSfx("", no_network)
        if (provider, kind) == ("gemini", "music"):
            if ctx.vertex is None:
                raise ValidationError("Lyria needs the Vertex AI backend on this instance")
            return LyriaMusic(no_network, GeminiEndpoint(vertex=ctx.vertex))
        raise ValidationError(
            "no generator for this provider and kind", provider=provider, kind=kind
        )

    @mcp.tool(tags=WRITES)
    async def budget_generation(
        project: str,
        kind: str,
        provider: str,
        target: dict[str, Any] | None = None,
        params: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Estimate ONE paid generation and record it as `budgeted` (kind image with provider
        gemini: params {prompt, aspect_ratio, n}; kind voice with provider elevenlabs: params
        {text, voice_id, model_id?} where model_id is eleven_multilingual_v2 (default; it reads
        [audio tags] aloud, so they are removed and `audio_tags_removed` says so), eleven_v3 or
        eleven_v4 (both perform tags such as [warmly]); kind music with provider gemini (Lyria on Vertex): params {prompt,
        negative_prompt?}, one fixed ~30 s clip, US English prompt; kind music with provider
        elevenlabs: params {prompt, music_length_ms 3000-600000, force_instrumental?}; kind sfx with
        provider elevenlabs: params {text, duration_seconds 0.5-30, prompt_influence?} and target
        {cue_id}). An image whose target is a shot ({shot: "1.1"}) gets the project's frame
        style added after its prompt (once; send only the shot's part). Returns the generation id
        and `estimated_cost`. This only BUDGETS: it
        does not send anything to a provider, spends nothing and there is no approve or run tool
        here, because approving AI spend is the owner's explicit yes in the app. Each call records a
        new generation (not idempotent). Poll generation_status."""
        adapter = estimator(provider, kind)
        async with scoped() as (s, a):
            gen = await gen_svc.budget(
                s,
                a,
                kind,
                target or {},
                params or {},
                adapter,
                project_ref=project,
            )
            await s.refresh(gen)
            out: dict[str, Any] = {"generation": _gen(gen), "note": NO_SPEND}
            if adapter.estimate(params or {}).detail.get("audio_tags_removed"):
                out["warning"] = AUDIO_TAGS_REMOVED
            return out

    @mcp.tool(tags=WRITES)
    async def budget_frame_batch(
        project: str,
        shots: list[str],
        reference_asset_ids: list[uuid.UUID] | None = None,
        provider: str = "gemini",
        aspect_ratio: str = "16:9",
    ) -> dict[str, Any]:
        """Estimate one image per shot ('1.1', ...) in a single batch (max 24 shots, up to 3 style
        reference asset ids) and record each as `budgeted`. Returns the batch id, the estimate per
        image and the total. BUDGET ONLY: nothing is sent or spent, and approving or running the
        batch is the owner's explicit yes in the app (not available here). Each call budgets a new
        batch (not idempotent)."""
        async with scoped() as (s, a):
            members = await gen_svc.budget_batch(
                s,
                a,
                project,
                shots,
                estimator(provider, "image"),
                reference_asset_ids,
                aspect_ratio,
            )
            return {**_batch(members), "note": NO_SPEND}

    @mcp.tool(tags=READ_ONLY)
    async def generation_status(generation_id: uuid.UUID) -> dict[str, Any]:
        """One generation: status (budgeted, approved, running, completed, failed, discarded),
        estimated and actual cost, error and approval time."""
        async with scoped() as (s, a):
            return _gen(await gen_svc.get_generation(s, a, generation_id))

    @mcp.tool(tags=READ_ONLY)
    async def batch_status(project: str, batch_id: uuid.UUID) -> dict[str, Any]:
        """A frame batch: counts per status, estimated total and each member generation."""
        async with scoped() as (s, a):
            return _batch(await gen_svc.get_batch(s, a, batch_id, project))

    @mcp.tool(tags=READ_ONLY)
    async def list_generations(project: str, status: str | None = None) -> list[dict[str, Any]]:
        """The generations recorded for a project (budgeted, approved, completed...), newest first;
        `status` narrows them."""
        async with scoped() as (s, a):
            row = await get_project(s, a, project)
            return [
                _gen(g)
                for g in await gen_svc.list_generations(s, a, status)
                if g.project_id == row.id
            ]


def _batch(members: list[Any]) -> dict[str, Any]:
    if not members:
        raise ToolError("not_found: batch not found")
    counts: dict[str, int] = {}
    total = 0.0
    for g in members:
        counts[g.status] = counts.get(g.status, 0) + 1
        if g.status != "discarded":
            total += float(g.estimated_cost or 0)
    first = members[0]
    return to_jsonable_python(
        {
            "batch_id": first.target.get("batch_id"),
            "count": len(members),
            "provider": first.provider,
            "model": first.model,
            "unit": first.cost_unit,
            "per_image": float(first.estimated_cost) if first.estimated_cost is not None else None,
            "estimated_total": total,
            "counts": counts,
            "items": [_gen(g) for g in members],
        }
    )
