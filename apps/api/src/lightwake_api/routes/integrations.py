# SPDX-License-Identifier: AGPL-3.0-or-later
"""Integrations (ADR-047): list, switch on or off, settings and credential, per workspace.

Any member reads the state; only the owner changes it. The credential goes in on PUT and never
comes back: the answers say only whether it is configured (and, to the owner, its last four
characters). The older `/settings/provider-keys` routes keep working while the web migrates.
"""

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from lightwake_api.deps import CurrentActor, Db
from lightwake_api.providers import AppSettings
from lightwake_api.settings import Settings
from lightwake_domain.integrations import Network
from lightwake_domain.services import integrations as svc

router = APIRouter(prefix="/v1", tags=["integrations"])


class StateIn(BaseModel):
    enabled: bool


class ConfigIn(BaseModel):
    config: dict[str, Any] = Field(default_factory=dict)


class CredentialIn(BaseModel):
    secret: str


def _managed(settings: Settings) -> frozenset[str]:
    return settings.managed_providers


def _networks(settings: Settings) -> frozenset[Network]:
    on = set()
    if settings.ai_network_enabled:
        on.add(Network.AI)
    if settings.references_network_enabled:
        on.add(Network.REFERENCES)
    return frozenset(on)


def _out(s: svc.IntegrationState, settings: Settings) -> dict[str, Any]:
    network = Network(s.network)
    return {
        "id": s.id,
        "category": s.category,
        "capabilities": list(s.capabilities),
        "fields": [
            {"name": f.name, "kind": f.kind.value, "required": f.required} for f in s.fields
        ],
        "origin": s.origin,  # workspace: its own credential; instance: "Lo pone tu instancia"
        "available": s.available,
        "enabled": s.enabled,
        "configured": s.configured,
        "active": s.active,
        # the instance-wide switch can still silence an active integration; the screen says so
        "network_allowed": network is Network.NONE or network in _networks(settings),
        "config": s.config,
        "last4": s.last4,
        "updated_at": s.updated_at.isoformat() if s.updated_at else None,
    }


@router.get("/integrations")
async def list_integrations(actor: CurrentActor, db: Db, settings: AppSettings) -> list[dict]:
    states = await svc.list_integrations(db, actor, managed=_managed(settings))
    return [_out(s, settings) for s in states]


@router.get("/integrations/capabilities")
async def list_capabilities(actor: CurrentActor, db: Db, settings: AppSettings) -> dict:
    """What this workspace can do right now (active integrations, instance network switches on)."""
    caps = await svc.active_capabilities(
        db, actor, managed=_managed(settings), networks=_networks(settings)
    )
    return {"capabilities": sorted(caps)}


@router.get("/integrations/{integration_id}")
async def get_integration(
    integration_id: str, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    s = await svc.get_integration(db, actor, integration_id, managed=_managed(settings))
    return _out(s, settings)


@router.put("/integrations/{integration_id}/state")
async def put_state(
    integration_id: str, data: StateIn, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    s = await svc.set_enabled(db, actor, integration_id, data.enabled, managed=_managed(settings))
    return _out(s, settings)


@router.put("/integrations/{integration_id}/config")
async def put_config(
    integration_id: str, data: ConfigIn, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    s = await svc.set_config(db, actor, integration_id, data.config, managed=_managed(settings))
    return _out(s, settings)


@router.put("/integrations/{integration_id}/credential")
async def put_credential(
    integration_id: str, data: CredentialIn, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    s = await svc.set_credential(
        db,
        actor,
        integration_id,
        data.secret,
        secrets_key=settings.secrets_key,
        managed=_managed(settings),
    )
    return _out(s, settings)


@router.delete("/integrations/{integration_id}/credential")
async def delete_credential(
    integration_id: str, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    s = await svc.delete_credential(db, actor, integration_id, managed=_managed(settings))
    return _out(s, settings)
