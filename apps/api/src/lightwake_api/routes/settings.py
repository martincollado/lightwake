# SPDX-License-Identifier: AGPL-3.0-or-later
"""E20 · Settings: workspace sections (owner writes) and the caller's own MCP tokens.

Paths are literal (never `/settings/{section}`) so they cannot shadow
`PUT /v1/settings/monthly-cap`, which stays in `spend.py`. `GET /v1/settings` includes the cap
for convenience; it is not written here.
"""

from typing import Any
import uuid

from fastapi import APIRouter
from pydantic import BaseModel

from lightwake_api.deps import CurrentActor, Db
from lightwake_api.providers import AppSettings
from lightwake_api.routes.ai import backend_info
from lightwake_domain import integrations
from lightwake_domain.enums import ChecklistKind
from lightwake_domain.persistence.models import McpToken
from lightwake_domain.services import mcp_tokens, provider_keys, spend
from lightwake_domain.services import settings as svc

_GENERATORS = frozenset(
    i.id
    for cap in (integrations.IMAGE, integrations.TTS, integrations.SFX, integrations.MUSIC)
    for i in integrations.providers_of(cap)
)

router = APIRouter(prefix="/v1", tags=["settings"])


@router.get("/settings")
async def get_settings(actor: CurrentActor, db: Db, settings: AppSettings) -> dict[str, Any]:
    cap = await spend.get_cap(db, actor)
    keys = await provider_keys.providers_with_keys(db, actor)
    return {
        **await svc.get_all(db, actor),
        "monthly_cap_usd": float(cap) if cap is not None else None,
        # ADR-038 §2: what is in force (a policy left unset depends on how many people there are)
        # and whether the caller may commit spend at all.
        "spend_policy_effective": await spend.policy_for(db, actor),
        "can_spend": await spend.may_spend(db, actor),
        "specialists": list(svc.SPECIALISTS),
        # E20b: whether this instance lets AI calls leave, and which providers have a key (names
        # only, for every member; the owner reads the key endings from /settings/provider-keys).
        "ai_network_enabled": settings.ai_network_enabled,
        "provider_keys": keys,
        # Who can run a generation right now, by the rule `key_for` applies when one runs: the
        # instance serves it (Vertex), or the workspace keeps a key the owner has not switched off.
        # Only providers that generate media count: an LLM-only key is not "ready to generate".
        "generation_providers": sorted(
            (
                set(settings.managed_providers)
                | (set(keys) - await provider_keys.switched_off(db, actor))
            )
            & _GENERATORS
        ),
        # ADR-033: Claude and Gemini through Vertex AI have no key; the screen shows where they run.
        "ai_backend": backend_info(settings),
    }


@router.put("/settings/checklists")
async def put_checklists(data: svc.ChecklistTemplates, actor: CurrentActor, db: Db) -> Any:
    return await svc.put_section(db, actor, "checklists", data.model_dump())


@router.put("/settings/sun")
async def put_sun(data: svc.SunSettings, actor: CurrentActor, db: Db) -> Any:
    return await svc.put_section(db, actor, "sun", data.model_dump())


@router.put("/settings/tides")
async def put_tides(data: svc.TideSettings, actor: CurrentActor, db: Db) -> Any:
    return await svc.put_section(db, actor, "tides", data.model_dump())


@router.put("/settings/spend-policy")
async def put_spend_policy(data: svc.SpendPolicy, actor: CurrentActor, db: Db) -> Any:
    """Who may approve spend (ADR-038 §2): owner_only, per_user_cap (with the limits) or open."""
    return await svc.put_section(db, actor, "spend_policy", data.model_dump())


@router.put("/settings/assistant")
async def put_assistant(data: svc.AssistantCaps, actor: CurrentActor, db: Db) -> Any:
    return await svc.put_section(db, actor, "assistant", data.model_dump())


@router.put("/settings/assistant-enabled")
async def put_assistant_enabled(data: svc.AssistantSwitch, actor: CurrentActor, db: Db) -> Any:
    return await svc.put_section(db, actor, "assistant_enabled", data.model_dump())


@router.put("/settings/assistant-price")
async def put_assistant_price(data: svc.AssistantPrice, actor: CurrentActor, db: Db) -> Any:
    return await svc.put_section(db, actor, "assistant_price", data.model_dump())


@router.put("/settings/weather")
async def put_weather(data: svc.WeatherSettings, actor: CurrentActor, db: Db) -> Any:
    return await svc.put_section(db, actor, "weather", data.model_dump())


class ApplyIn(BaseModel):
    lists: list[ChecklistKind] | None = None


@router.post("/projects/{ref}/checklists/apply-template")
async def apply_template(
    ref: str, actor: CurrentActor, db: Db, data: ApplyIn | None = None
) -> dict[str, Any]:
    """Adds the template lines the project does not have yet. Idempotent."""
    added = await svc.apply_templates(db, actor, ref, data.lists if data else None)
    return {"added": added}


# ── MCP tokens (the caller's own) ───────────────────────────────────────────


class TokenIn(BaseModel):
    name: str


def _token(row: McpToken) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "name": row.name,
        "prefix": row.prefix,
        "created_at": row.created_at.isoformat(),
        "last_used_at": row.last_used_at.isoformat() if row.last_used_at else None,
    }


@router.get("/settings/mcp-tokens")
async def list_tokens(actor: CurrentActor, db: Db) -> list[dict[str, Any]]:
    return [_token(row) for row in await mcp_tokens.list_own(db, actor)]


@router.post("/settings/mcp-tokens", status_code=201)
async def create_token(data: TokenIn, actor: CurrentActor, db: Db) -> dict[str, Any]:
    """The clear `token` is in this answer only; it cannot be read again."""
    row, token = await mcp_tokens.create(db, actor, data.name)
    return {**_token(row), "token": token}


@router.delete("/settings/mcp-tokens/{token_id}", status_code=204)
async def revoke_token(token_id: uuid.UUID, actor: CurrentActor, db: Db) -> None:
    await mcp_tokens.revoke(db, actor, token_id)
