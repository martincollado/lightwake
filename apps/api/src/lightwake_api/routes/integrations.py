# SPDX-License-Identifier: AGPL-3.0-or-later
"""Integrations (ADR-047): list, switch on or off, settings and credential, per workspace.

Any member reads the state; only the owner changes it. The credential goes in on PUT and never
comes back: the answers say only whether it is configured (and, to the owner, its last four
characters). The older `/settings/provider-keys` routes keep working while the web migrates.
"""

from typing import Any

from fastapi import APIRouter
from pydantic import BaseModel, Field

from lightwake_api import ratelimit
from lightwake_api.deps import CurrentActor, Db
from lightwake_api.providers import (
    AppSettings,
    TransportDep,
    connection_check,
)
from lightwake_api.settings import Settings
from lightwake_domain import byok, logsafe
from lightwake_domain.byok import BYOK_TERMS_VERSION
from lightwake_domain.errors import (
    ConflictError,
    DomainError,
    ValidationError,
    VertexManagedError,
)
from lightwake_domain.integrations import Network, Origin
from lightwake_domain.services import integrations as svc
from lightwake_domain.services import provider_keys

router = APIRouter(prefix="/v1", tags=["integrations"])


class StateIn(BaseModel):
    enabled: bool


class ConfigIn(BaseModel):
    config: dict[str, Any] = Field(default_factory=dict)


class CredentialIn(BaseModel):
    secret: str
    # The BYOK notice the owner ticked (lightwake_domain.byok.BYOK_TERMS_VERSION); required.
    accepted_terms_version: str | None = None


class TestIn(BaseModel):
    # A key just pasted: tested first and stored only when the provider accepts it. Without it, the
    # stored credential (or the instance's identity) is tested and the outcome is kept.
    secret: str | None = None
    # Required with `secret` (a pasted key is stored when accepted); not with a test of the stored one.
    accepted_terms_version: str | None = None


def _managed(settings: Settings) -> frozenset[str]:
    return settings.managed_providers


def networks(settings: Settings) -> frozenset[Network]:
    on = set()
    if settings.ai_network_enabled:
        on.add(Network.AI)
    if settings.references_network_enabled:
        on.add(Network.REFERENCES)
    if settings.drones_network_enabled:
        on.add(Network.DRONES)
    if settings.weather_network_enabled:
        on.add(Network.WEATHER)
    return frozenset(on)


def _plan(integration_id: str, settings: Settings) -> str | None:
    """How the instance pays for what it serves without a credential: Open-Meteo runs on its free,
    non-commercial host unless a commercial key is configured; MET Norway is free for any use."""
    if integration_id == "openmeteo":
        return "commercial" if settings.weather_api_key else "free"
    if integration_id == "metno":
        return "free_any_use"
    return None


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
        "in_use": s.in_use,  # False: the instance lists it and uses another one (the forecast)
        # served by the instance although the workspace keeps its key for the rest (ElevenLabs voice)
        "instance_capabilities": list(s.instance_capabilities),
        # the instance-wide switch can still silence an active integration; the screen says so
        "network_allowed": network is Network.NONE or network in networks(settings),
        "plan": _plan(s.id, settings),
        "config": s.config,
        "last4": s.last4,
        "updated_at": s.updated_at.isoformat() if s.updated_at else None,
        "terms_version": s.terms_version,  # owner only: the notice accepted with the credential
        "terms_accepted_at": s.terms_accepted_at.isoformat() if s.terms_accepted_at else None,
        "terms_current": BYOK_TERMS_VERSION,
        "last_test": (
            {
                "result": s.last_test_result,
                "status": s.last_test_status,
                "at": s.last_tested_at.isoformat() if s.last_tested_at else None,
            }
            if s.last_test_result
            else None
        ),
    }


@router.get("/integrations")
async def list_integrations(actor: CurrentActor, db: Db, settings: AppSettings) -> list[dict]:
    states = await svc.list_integrations(
        db, actor, managed=_managed(settings), idle=settings.idle_integrations
    )
    return [_out(s, settings) for s in states]


@router.get("/integrations/capabilities")
async def list_capabilities(actor: CurrentActor, db: Db, settings: AppSettings) -> dict:
    """What this workspace can do right now (active integrations, instance network switches on)."""
    caps = await svc.active_capabilities(
        db,
        actor,
        managed=_managed(settings),
        idle=settings.idle_integrations,
        networks=networks(settings),
    )
    return {"capabilities": sorted(caps)}


@router.get("/integrations/{integration_id}")
async def get_integration(
    integration_id: str, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    s = await svc.get_integration(
        db, actor, integration_id, managed=_managed(settings), idle=settings.idle_integrations
    )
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
    actor.admin()  # before the limiter: somebody who may not do this cannot spend the budget
    byok.require_accepted(data.accepted_terms_version)  # nor can a request without the notice
    ratelimit.hit("credential_write", str(actor.workspace_id))
    s = await svc.set_credential(
        db,
        actor,
        integration_id,
        data.secret,
        secrets_key=settings.keyring,
        accepted_terms_version=data.accepted_terms_version,
        managed=_managed(settings),
    )
    return _out(s, settings)


@router.delete("/integrations/{integration_id}/credential")
async def delete_credential(
    integration_id: str, actor: CurrentActor, db: Db, settings: AppSettings
) -> dict:
    s = await svc.delete_credential(db, actor, integration_id, managed=_managed(settings))
    return _out(s, settings)


@router.post("/integrations/{integration_id}/test")
async def test_connection(
    integration_id: str,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    transport: TransportDep,
    data: TestIn | None = None,
) -> dict:
    """«Probar conexión» (Pen E96c-f). One free read-only call: nothing is generated or billed.
    Owner only. With `secret`, the pasted key is checked BEFORE it is stored: accepted, it is stored
    encrypted, the integration is switched on and the outcome kept; refused or unanswered, nothing
    is stored (the stored key, if any, stays). Without it, the stored credential (or, when the
    instance serves it, the app's identity) is tested and the outcome kept. With the instance
    network off nothing leaves and the answer is `network_off`. The key never comes back."""
    actor.admin()  # before the limiter: somebody who may not do this cannot spend the budget
    candidate = data.secret.strip() if data and data.secret is not None else None
    if candidate is not None and len(candidate) < provider_keys.MIN_KEY_LENGTH:
        # refused before it costs anything: an empty or short key does not spend the test budget
        raise ValidationError("api key is too short", minimum=provider_keys.MIN_KEY_LENGTH)
    managed = _managed(settings)
    s = await svc.get_integration(
        db, actor, integration_id, managed=managed, idle=settings.idle_integrations
    )
    if not s.available:
        raise ConflictError("this integration is not available yet", integration=s.id)
    if s.id in settings.refused_providers - managed:  # Claude on a Vertex instance
        raise VertexManagedError("this provider is not used on this instance", provider=s.id)
    instance = s.origin == Origin.INSTANCE.value
    if candidate is not None and instance:
        raise VertexManagedError("the instance serves this integration", provider=s.id)
    if candidate is not None:
        byok.require_accepted(data.accepted_terms_version if data else None)  # before any call
    # One attempt, counted once, after every refusal that costs nothing (role, empty or short key,
    # missing notice, unavailable, refused, instance-served). A pasted key that works is stored by
    # the service below, which does not go through the credential_write limiter again. 429 before
    # any call.
    ratelimit.hit("credential_test", str(actor.workspace_id))
    if candidate is not None:
        try:
            # the candidate is masked in this request only (whatever happens in the block, the
            # storing included): a submitted string is never added to the process-wide registry
            # (it would rewrite other tenants' text)
            with logsafe.scoped_secret(candidate):
                result, status = await connection_check(settings, s.id, candidate, transport)
                saved = result == "ok"
                if saved:
                    await svc.set_credential(
                        db,
                        actor,
                        s.id,
                        candidate,
                        secrets_key=settings.keyring,
                        accepted_terms_version=data.accepted_terms_version if data else None,
                        managed=managed,
                    )
                    if not s.enabled:
                        await svc.set_enabled(db, actor, s.id, True, managed=managed)
                    s = await svc.record_test(db, actor, s.id, result, status, managed=managed)
        except DomainError:
            raise
        except Exception as exc:  # whatever the transport says, the candidate stays out of it
            raise RuntimeError(
                logsafe.redact(f"{type(exc).__name__}: {exc}", also=(candidate,))
            ) from None
        return {
            "result": result,
            "status": status,
            "saved": saved,
            "integration": _out(s, settings),
        }
    if instance:
        result, status = await connection_check(settings, s.id, None, transport)
    else:
        key = await provider_keys.load_for_adapter(
            db, actor, s.id, secrets_key=settings.keyring, honour_switch=False
        )
        result, status = await connection_check(settings, s.id, key, transport)
    if result != "network_off":  # nothing was tried: keep the last real outcome
        s = await svc.record_test(db, actor, s.id, result, status, managed=managed)
    return {"result": result, "status": status, "saved": False, "integration": _out(s, settings)}
