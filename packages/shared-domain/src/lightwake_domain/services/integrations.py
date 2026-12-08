# SPDX-License-Identifier: AGPL-3.0-or-later
"""Per-workspace state of the integrations of the registry (ADR-047).

- The registry (`lightwake_domain.integrations`) says what exists; this module says what THIS
  workspace has: the switch and the non-secret settings (`workspace_integrations`) and whether a
  credential is stored (`provider_keys`, encrypted, see `services.provider_keys`).
- Only the owner switches, configures or stores credentials. Any member may read the state, and
  only the owner sees the last four characters of a key. The credential is never returned.
- Switching off keeps the stored key, idle; removing the key is a separate action.
- The code asks `active_capabilities` / `require_capability`, never for a provider by name.
- The caller passes what only the API layer knows: `managed` (integrations the instance serves,
  Vertex or LiteLLM), `idle` (integrations the instance lists but does not use, such as the
  forecast provider it does not ask) and `networks` (the instance-wide outgoing-call switches
  that are on).
"""

from collections.abc import Collection
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.ai.endpoints import kinds_served
from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role
from lightwake_domain.errors import (
    ConflictError,
    NotFoundError,
    ValidationError,
    VertexManagedError,
)
from lightwake_domain.integrations import (
    KIND_CAPABILITY,
    REGISTRY,
    CredentialField,
    FieldKind,
    Integration,
    Network,
    Origin,
)
from lightwake_domain.persistence.models import ProviderKey, WorkspaceIntegration
from lightwake_domain.services import provider_keys
from lightwake_domain.services.common import audit
from lightwake_domain.services.provider_keys import SecretsKey

Registry = dict[str, Integration]


@dataclass(frozen=True)
class IntegrationState:
    """What the settings screen and the capability check may know. Never the credential."""

    id: str
    category: str
    capabilities: tuple[str, ...]
    fields: tuple[CredentialField, ...]
    origin: str  # Origin: who serves it in this workspace
    available: bool  # a real client exists
    enabled: bool  # the switch, as it stands (default applied)
    configured: bool  # the credential and the required settings are in (or the instance serves it)
    active: bool  # available and enabled and configured: the code may use it
    network: str  # Network: which instance switch gates its calls
    config: dict[str, str]
    last4: str | None  # owner only
    updated_at: datetime | None
    # The BYOK notice accepted when the credential was stored (owner only); None: never accepted.
    terms_version: str | None = None
    terms_accepted_at: datetime | None = None
    # The last connection test (result code, provider's HTTP status, when); None: never tested
    # since the credential was stored.
    last_test_result: str | None = None
    last_test_status: int | None = None
    last_tested_at: datetime | None = None
    # False when the instance lists it but uses another one for the same job (the forecast
    # provider it does not ask): then it is neither enabled nor active.
    in_use: bool = True
    # Capabilities the instance serves although the workspace keeps its own credential for the
    # rest (ElevenLabs voice through LiteLLM, ADR-053): "Lo pone tu instancia" for these only.
    instance_capabilities: tuple[str, ...] = ()


def _registry(registry: Registry | None) -> Registry:
    return REGISTRY if registry is None else registry


def _integration(registry: Registry | None, integration_id: str) -> Integration:
    found = _registry(registry).get(integration_id)
    if found is None:
        raise NotFoundError("unknown integration", integration=integration_id)
    return found


def _origin(i: Integration, managed: Collection[str]) -> Origin:
    """The instance serves it when it says so (`managed`) or when nobody else can (instance-only
    integrations such as the weather forecast, which has no workspace credential at all)."""
    if Origin.INSTANCE in i.origins and (i.id in managed or Origin.WORKSPACE not in i.origins):
        return Origin.INSTANCE
    return Origin.WORKSPACE


def _check_config(i: Integration, config: dict[str, Any]) -> dict[str, str]:
    """Non-secret settings only: known names, strings, http(s) for URLs."""
    fields = {f.name: f for f in i.config_fields}
    clean: dict[str, str] = {}
    for name, value in config.items():
        field = fields.get(name)
        if field is None:
            raise ValidationError("unknown setting", integration=i.id, setting=name)
        if value is None or value == "":
            continue
        if not isinstance(value, str) or len(value) > 500:
            raise ValidationError("setting must be a short string", setting=name)
        value = value.strip()
        if field.kind is FieldKind.URL and not value.startswith(("https://", "http://")):
            raise ValidationError("setting must be an http(s) URL", setting=name)
        clean[name] = value
    return clean


async def _keys(session: AsyncSession, actor: Actor) -> dict[str, ProviderKey]:
    rows = await session.execute(
        select(ProviderKey).where(ProviderKey.workspace_id == actor.workspace_id)
    )
    return {r.provider: r for r in rows.scalars()}


async def _rows(session: AsyncSession, actor: Actor) -> dict[str, WorkspaceIntegration]:
    rows = await session.execute(
        select(WorkspaceIntegration).where(WorkspaceIntegration.workspace_id == actor.workspace_id)
    )
    return {r.integration_id: r for r in rows.scalars()}


def _state(
    i: Integration,
    row: WorkspaceIntegration | None,
    key: ProviderKey | None,
    managed: Collection[str],
    *,
    owner: bool,
    idle: Collection[str] = (),
) -> IntegrationState:
    origin = _origin(i, managed)
    config = dict(row.config) if row else {}
    if origin is Origin.INSTANCE:
        enabled = True  # the instance serves it: not the workspace's to switch
    elif row is not None and row.enabled is not None:
        enabled = row.enabled
    else:  # no explicit choice yet: a stored key counts as on (how keys worked before ADR-047)
        enabled = key is not None and i.on_by_default
    in_use = i.id not in idle
    enabled = enabled and i.available and in_use
    if origin is Origin.INSTANCE:
        configured = True
    else:
        has_secret = i.secret_field is None or key is not None
        configured = has_secret and all(f.name in config for f in i.config_fields if f.required)
    updated = [t for t in (row.updated_at if row else None, key.updated_at if key else None) if t]
    capabilities = i.capabilities | (
        i.instance_capabilities if origin is Origin.INSTANCE else frozenset()
    )
    return IntegrationState(
        id=i.id,
        category=i.category.value,
        capabilities=tuple(sorted(capabilities)),
        fields=i.fields,
        origin=origin.value,
        available=i.available,
        enabled=enabled,
        configured=configured,
        active=i.available and enabled and configured,
        in_use=in_use,
        network=i.network.value,
        config=config,
        last4=key.last4 if key is not None and owner else None,
        updated_at=max(updated) if updated else None,
        terms_version=key.terms_version if key is not None and owner else None,
        terms_accepted_at=key.terms_accepted_at if key is not None and owner else None,
        last_test_result=row.last_test_result if row else None,
        last_test_status=row.last_test_status if row else None,
        last_tested_at=row.last_tested_at if row else None,
        instance_capabilities=tuple(
            sorted(KIND_CAPABILITY[k] for k in kinds_served(managed, i.id) if k in KIND_CAPABILITY)
        )
        if origin is Origin.WORKSPACE
        else (),
    )


async def list_integrations(
    session: AsyncSession,
    actor: Actor,
    *,
    managed: Collection[str] = (),
    idle: Collection[str] = (),
    registry: Registry | None = None,
) -> list[IntegrationState]:
    """Every integration with this workspace's state. Any member; the key ending is owner only."""
    actor.read()
    keys, rows = await _keys(session, actor), await _rows(session, actor)
    owner = actor.role is Role.OWNER
    return [
        _state(i, rows.get(i.id), keys.get(i.id), managed, owner=owner, idle=idle)
        for i in _registry(registry).values()
    ]


async def get_integration(
    session: AsyncSession,
    actor: Actor,
    integration_id: str,
    *,
    managed: Collection[str] = (),
    idle: Collection[str] = (),
    registry: Registry | None = None,
) -> IntegrationState:
    i = _integration(registry, integration_id)
    return next(
        s
        for s in await list_integrations(
            session, actor, managed=managed, idle=idle, registry={i.id: i}
        )
        if s.id == i.id
    )


async def _upsert(session: AsyncSession, actor: Actor, i: Integration) -> WorkspaceIntegration:
    """The row; created with no explicit choice (`enabled` NULL), so touching the settings never
    decides the switch."""
    row = (await _rows(session, actor)).get(i.id)
    if row is None:
        row = WorkspaceIntegration(
            workspace_id=actor.workspace_id, integration_id=i.id, enabled=None, config={}
        )
        session.add(row)
        await session.flush()
    return row


async def set_enabled(
    session: AsyncSession,
    actor: Actor,
    integration_id: str,
    enabled: bool,
    *,
    managed: Collection[str] = (),
    registry: Registry | None = None,
) -> IntegrationState:
    """The switch. Owner only. Off keeps the key stored; an integration with no client yet cannot
    be switched on."""
    actor.admin()
    i = _integration(registry, integration_id)
    if enabled and not i.available:
        raise ConflictError("this integration is not available yet", integration=i.id)
    if _origin(i, managed) is Origin.INSTANCE and not enabled:
        raise ConflictError("the instance serves this integration", integration=i.id)
    key = (await _keys(session, actor)).get(i.id)
    row = await _upsert(session, actor, i)
    if row.enabled is not enabled:  # an explicit choice, even when it matches the default
        row.enabled = enabled
        audit(session, actor, "integration.enabled" if enabled else "integration.disabled", i.id)
    await session.flush()
    await session.refresh(row)
    return _state(i, row, key, managed, owner=True)


async def set_config(
    session: AsyncSession,
    actor: Actor,
    integration_id: str,
    config: dict[str, Any],
    *,
    managed: Collection[str] = (),
    registry: Registry | None = None,
) -> IntegrationState:
    """Replaces the non-secret settings (secrets go through `set_credential`). Owner only."""
    actor.admin()
    i = _integration(registry, integration_id)
    clean = _check_config(i, config)
    key = (await _keys(session, actor)).get(i.id)
    row = await _upsert(session, actor, i)
    row.config = clean
    await session.flush()
    await session.refresh(row)
    audit(session, actor, "integration.configured", i.id, settings=",".join(sorted(clean)))
    return _state(i, row, key, managed, owner=True)


async def set_credential(
    session: AsyncSession,
    actor: Actor,
    integration_id: str,
    secret: str,
    *,
    secrets_key: SecretsKey,
    accepted_terms_version: str | None = None,
    managed: Collection[str] = (),
    registry: Registry | None = None,
) -> IntegrationState:
    """Stores or replaces the credential, encrypted. Owner only. The answer never carries it.
    Needs the current BYOK notice accepted (`accepted_terms_version`, see `provider_keys.set_key`)."""
    actor.admin()
    i = _integration(registry, integration_id)
    if i.secret_field is None:
        raise ValidationError("this integration takes no credential", integration=i.id)
    if _origin(i, managed) is Origin.INSTANCE:
        raise VertexManagedError("the instance serves this integration", provider=i.id)
    await provider_keys.set_key(
        session,
        actor,
        i.id,
        secret,
        secrets_key=secrets_key,
        accepted_terms_version=accepted_terms_version,
    )
    await _forget_test(session, actor, i)  # a new key has not been tested yet
    return await get_integration(session, actor, i.id, managed=managed, registry=registry)


async def delete_credential(
    session: AsyncSession,
    actor: Actor,
    integration_id: str,
    *,
    managed: Collection[str] = (),
    registry: Registry | None = None,
) -> IntegrationState:
    """Removes the stored credential (the switch stays as it is). Owner only."""
    actor.admin()
    i = _integration(registry, integration_id)
    if _origin(i, managed) is Origin.INSTANCE:
        raise VertexManagedError("the instance serves this integration", provider=i.id)
    await provider_keys.delete_key(session, actor, i.id)
    await _forget_test(session, actor, i)
    return await get_integration(session, actor, i.id, managed=managed, registry=registry)


async def _forget_test(session: AsyncSession, actor: Actor, i: Integration) -> None:
    row = (await _rows(session, actor)).get(i.id)
    if row is not None and row.last_test_result is not None:
        row.last_test_result = row.last_test_status = row.last_tested_at = None
        await session.flush()


async def record_test(
    session: AsyncSession,
    actor: Actor,
    integration_id: str,
    result: str,
    status: int | None,
    *,
    managed: Collection[str] = (),
    registry: Registry | None = None,
) -> IntegrationState:
    """Keeps the outcome of a connection test of the stored credential (or of the instance's
    identity). Owner only. Touching the row never decides the switch (`enabled` stays as it is)."""
    actor.admin()
    i = _integration(registry, integration_id)
    key = (await _keys(session, actor)).get(i.id)
    row = await _upsert(session, actor, i)
    row.last_test_result = result[:40]
    row.last_test_status = status
    row.last_tested_at = datetime.now(UTC)
    await session.flush()
    await session.refresh(row)
    return _state(i, row, key, managed, owner=True)


async def active_capabilities(
    session: AsyncSession,
    actor: Actor,
    *,
    managed: Collection[str] = (),
    idle: Collection[str] = (),
    networks: Collection[Network] | None = None,
    registry: Registry | None = None,
) -> frozenset[str]:
    """What this workspace can do right now: the capabilities of every active integration whose
    instance-wide network switch is on. `networks=None` ignores the instance switches (the screen
    that explains them asks both questions apart)."""
    caps: set[str] = set()
    for s, i in zip(
        await list_integrations(session, actor, managed=managed, idle=idle, registry=registry),
        _registry(registry).values(),
        strict=True,
    ):
        if networks is not None and i.network is not Network.NONE and i.network not in networks:
            continue
        # what the instance serves in part works with no key and with the switch off (ADR-053)
        caps |= set(s.instance_capabilities)
        if not s.active:
            continue
        caps |= i.capabilities
        if s.origin == Origin.INSTANCE.value:
            caps |= i.instance_capabilities
    return frozenset(caps)


async def require_capability(
    session: AsyncSession,
    actor: Actor,
    capability: str,
    *,
    managed: Collection[str] = (),
    idle: Collection[str] = (),
    networks: Collection[Network] | None = None,
    registry: Registry | None = None,
) -> None:
    """409 `conflict` when no active integration gives `capability` in this workspace."""
    have = await active_capabilities(
        session, actor, managed=managed, idle=idle, networks=networks, registry=registry
    )
    if capability not in have:
        raise ConflictError("no active integration gives this capability", capability=capability)


async def is_switched_off(
    session: AsyncSession, actor: Actor, integration_id: str, *, registry: Registry | None = None
) -> bool:
    """True only when the owner switched this integration off explicitly (a row says so)."""
    if integration_id not in _registry(registry):
        return False
    row = (await _rows(session, actor)).get(integration_id)
    return row is not None and row.enabled is False  # NULL: no choice yet, not off
