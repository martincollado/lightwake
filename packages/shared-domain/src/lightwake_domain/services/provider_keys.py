# SPDX-License-Identifier: AGPL-3.0-or-later
"""Per-workspace provider API keys (ADR-024), encrypted with a key derived from SECRETS_KEY.

- Fernet, with its key derived by HKDF-SHA256 from the instance secret and the workspace id, so a
  ciphertext copied to another workspace's row does not decrypt.
- Only the owner stores, lists or deletes keys. The clear key leaves this module only through
  `load_for_adapter`, which the generation and assistant wiring calls to build an adapter.
- Everything else (listing, audit, errors) sees the provider and the last four characters.
"""

import base64
from dataclasses import dataclass
from datetime import UTC, datetime
import uuid

from cryptography.fernet import Fernet, InvalidToken
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import byok
from lightwake_domain.auth import Actor
from lightwake_domain.errors import ConflictError, NotFoundError, ValidationError
from lightwake_domain.integrations import REGISTRY
from lightwake_domain.persistence.models import AuthUser, ProviderKey, WorkspaceIntegration
from lightwake_domain.services.common import audit

# Every integration of the registry with a secret field (ADR-047); the secret is stored under its id.
PROVIDERS = tuple(i.id for i in REGISTRY.values() if i.secret_field is not None)
_INFO = b"lightwake/provider-keys/v1"


@dataclass(frozen=True)
class ProviderKeyInfo:
    """What the rest of the system may know about a key."""

    provider: str
    last4: str
    updated_at: datetime | None
    # The BYOK notice accepted when the key was stored (lightwake_domain.byok); None on old keys.
    terms_version: str | None = None
    terms_accepted_at: datetime | None = None


def _fernet(secrets_key: str, workspace_id: uuid.UUID) -> Fernet:
    if not secrets_key:
        raise ValidationError("SECRETS_KEY is not configured")
    raw = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=workspace_id.bytes,
        info=_INFO,
    ).derive(secrets_key.encode())
    return Fernet(base64.urlsafe_b64encode(raw))


def encrypt(secrets_key: str, workspace_id: uuid.UUID, plaintext: str) -> bytes:
    return _fernet(secrets_key, workspace_id).encrypt(plaintext.encode())


def decrypt(secrets_key: str, workspace_id: uuid.UUID, ciphertext: bytes) -> str:
    try:
        return _fernet(secrets_key, workspace_id).decrypt(ciphertext).decode()
    except InvalidToken as exc:
        raise ValidationError("provider key cannot be decrypted with this SECRETS_KEY") from exc


def _check_provider(provider: str) -> None:
    if provider not in PROVIDERS:
        raise ValidationError("unknown provider", provider=provider)


def _info(row: ProviderKey) -> ProviderKeyInfo:
    return ProviderKeyInfo(
        provider=row.provider,
        last4=row.last4,
        updated_at=row.updated_at,
        terms_version=row.terms_version,
        terms_accepted_at=row.terms_accepted_at,
    )


async def _row(session: AsyncSession, actor: Actor, provider: str) -> ProviderKey | None:
    return (
        await session.execute(
            select(ProviderKey).where(
                ProviderKey.workspace_id == actor.workspace_id, ProviderKey.provider == provider
            )
        )
    ).scalar_one_or_none()


async def set_key(
    session: AsyncSession,
    actor: Actor,
    provider: str,
    api_key: str,
    *,
    secrets_key: str,
    accepted_terms_version: str | None = None,
) -> ProviderKeyInfo:
    """Stores or replaces the key. Owner only. `accepted_terms_version` must be the current BYOK
    notice (`lightwake_domain.byok`): who accepted it, when and which version is kept with the key
    and in the audit entry; without it nothing is stored (`byok_terms_required`)."""
    actor.admin()
    _check_provider(provider)
    terms = byok.require_accepted(accepted_terms_version)
    api_key = api_key.strip()
    if len(api_key) < 8:
        raise ValidationError("api key is too short")
    ciphertext = encrypt(secrets_key, actor.workspace_id, api_key)
    row = await _row(session, actor, provider)
    if row is None:
        row = ProviderKey(
            workspace_id=actor.workspace_id,
            provider=provider,
            ciphertext=ciphertext,
            last4=api_key[-4:],
        )
        session.add(row)
    else:
        row.ciphertext = ciphertext
        row.last4 = api_key[-4:]
    row.terms_version = terms
    row.terms_accepted_at = datetime.now(UTC)
    # Only a person with a login row can be pointed at (an MCP key or a service identity has none);
    # the audit entry below always names the actor.
    known = await session.scalar(select(AuthUser.id).where(AuthUser.id == actor.user_id))
    row.terms_accepted_by = known
    await session.flush()
    await session.refresh(row)
    audit(session, actor, "provider_key.set", provider, last4=api_key[-4:], terms_version=terms)
    return _info(row)


async def list_keys(session: AsyncSession, actor: Actor) -> list[ProviderKeyInfo]:
    """Provider and last four characters. Owner only."""
    actor.admin()
    rows = await session.execute(
        select(ProviderKey)
        .where(ProviderKey.workspace_id == actor.workspace_id)
        .order_by(ProviderKey.provider)
    )
    return [_info(r) for r in rows.scalars()]


async def switched_off(session: AsyncSession, actor: Actor) -> set[str]:
    """Integrations the owner switched off on purpose (ADR-047): the key stays stored but no
    adapter may be built from it. No row, or no explicit choice, is not off."""
    rows = await session.execute(
        select(WorkspaceIntegration.integration_id).where(
            WorkspaceIntegration.workspace_id == actor.workspace_id,
            WorkspaceIntegration.enabled.is_(False),
        )
    )
    return set(rows.scalars())


async def providers_with_keys(session: AsyncSession, actor: Actor) -> list[str]:
    """Which providers have a key, names only, for any member (the settings screen shows the state)."""
    actor.read()
    rows = await session.execute(
        select(ProviderKey.provider)
        .where(ProviderKey.workspace_id == actor.workspace_id)
        .order_by(ProviderKey.provider)
    )
    return list(rows.scalars())


async def configured_providers(session: AsyncSession, actor: Actor) -> list[str]:
    """Which providers have a key, for any member who can generate (editor and above)."""
    actor.write()
    rows = await session.execute(
        select(ProviderKey.provider)
        .where(ProviderKey.workspace_id == actor.workspace_id)
        .order_by(ProviderKey.provider)
    )
    off = await switched_off(session, actor)
    return [p for p in rows.scalars() if p not in off]


async def delete_key(session: AsyncSession, actor: Actor, provider: str) -> None:
    actor.admin()
    _check_provider(provider)
    row = await _row(session, actor, provider)
    if row is None:
        raise NotFoundError("no key stored for this provider", provider=provider)
    await session.delete(row)
    audit(session, actor, "provider_key.deleted", provider)


async def load_for_adapter(
    session: AsyncSession,
    actor: Actor,
    provider: str,
    *,
    secrets_key: str,
    honour_switch: bool = True,
) -> str:
    """The clear key, to build an adapter. Refused (409) while the owner has the integration
    switched off, unless `honour_switch=False` (the owner's connection test). Editors and above act through approved generations
    and the canvas assistant, so they may trigger a call, but never read the key itself: this
    function is not exposed by the API or the MCP."""
    actor.write()
    _check_provider(provider)
    if honour_switch and provider in await switched_off(session, actor):
        raise ConflictError("this integration is switched off in this workspace", provider=provider)
    row = await _row(session, actor, provider)
    if row is None:
        raise NotFoundError("no key stored for this provider", provider=provider)
    return decrypt(secrets_key, actor.workspace_id, row.ciphertext)
