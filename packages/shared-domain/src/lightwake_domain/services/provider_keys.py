# SPDX-License-Identifier: AGPL-3.0-or-later
"""Per-workspace provider API keys (ADR-024), encrypted with a key derived from SECRETS_KEY.

- Fernet, with its key derived by HKDF-SHA256 from the instance secret and the workspace id, so a
  ciphertext copied to another workspace's row does not decrypt.
- Only the owner stores, lists or deletes keys. The clear key leaves this module only through
  `load_for_adapter`, which the generation and assistant wiring calls to build an adapter.
- Everything else (listing, audit, errors) sees the provider and the last four characters (`****` for a
  short key).
- Rotation: `SECRETS_KEY_PREVIOUS` keeps old ciphertexts readable (`Keyring`); new ones are always
  written with the current key, and `reencrypt` moves the old ones over.
"""

import base64
from dataclasses import dataclass, field
from datetime import UTC, datetime
import uuid

from cryptography.fernet import Fernet, InvalidToken, MultiFernet
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.kdf.hkdf import HKDF
from pydantic import SecretStr
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import byok
from lightwake_domain.auth import Actor
from lightwake_domain.errors import ConflictError, NotFoundError, ValidationError
from lightwake_domain.integrations import REGISTRY
from lightwake_domain.logsafe import last4 as _last4
from lightwake_domain.logsafe import register_secret
from lightwake_domain.persistence.models import AuthUser, ProviderKey, WorkspaceIntegration
from lightwake_domain.services.common import audit

# Every integration of the registry with a secret field (ADR-047); the secret is stored under its id.
PROVIDERS = tuple(i.id for i in REGISTRY.values() if i.secret_field is not None)
_INFO = b"lightwake/provider-keys/v1"
#: shortest key accepted. Every provider of the registry issues keys well above it (the shortest
#: is 32 characters), so this only stops typos and placeholders.
MIN_KEY_LENGTH = 16


@dataclass(frozen=True)
class ProviderKeyInfo:
    """What the rest of the system may know about a key."""

    provider: str
    last4: str
    updated_at: datetime | None
    # The BYOK notice accepted when the key was stored (lightwake_domain.byok); None on old keys.
    terms_version: str | None = None
    terms_accepted_at: datetime | None = None


@dataclass(frozen=True)
class Keyring:
    """The instance secret and, while it is being rotated, the one it replaces.

    Encrypts with `current`, decrypts with either. A plain `str` is accepted wherever a keyring is
    (no rotation then), so existing callers keep working."""

    current: str = field(repr=False)
    previous: str = field(default="", repr=False)

    def __str__(self) -> str:
        return "Keyring(***)"


SecretsKey = str | SecretStr | Keyring


def _keyring(secrets_key: SecretsKey) -> Keyring:
    if isinstance(secrets_key, Keyring):
        return secrets_key
    if isinstance(secrets_key, SecretStr):  # a Settings field handed over as it is
        return Keyring(secrets_key.get_secret_value())
    return Keyring(secrets_key)


def _derive(secret: str, workspace_id: uuid.UUID) -> Fernet:
    raw = HKDF(
        algorithm=hashes.SHA256(),
        length=32,
        salt=workspace_id.bytes,
        info=_INFO,
    ).derive(secret.encode())
    return Fernet(base64.urlsafe_b64encode(raw))


def _fernet(secrets_key: SecretsKey, workspace_id: uuid.UUID) -> Fernet:
    """The current key's Fernet (the one that encrypts)."""
    ring = _keyring(secrets_key)
    if not ring.current:
        raise ValidationError("SECRETS_KEY is not configured")
    return _derive(ring.current, workspace_id)


def _multi(secrets_key: SecretsKey, workspace_id: uuid.UUID) -> MultiFernet:
    ring = _keyring(secrets_key)
    first = _fernet(ring, workspace_id)
    rest = [_derive(ring.previous, workspace_id)] if ring.previous else []
    return MultiFernet([first, *rest])


def encrypt(secrets_key: SecretsKey, workspace_id: uuid.UUID, plaintext: str) -> bytes:
    return _fernet(secrets_key, workspace_id).encrypt(plaintext.encode())


def decrypt(secrets_key: SecretsKey, workspace_id: uuid.UUID, ciphertext: bytes) -> str:
    try:
        return _multi(secrets_key, workspace_id).decrypt(ciphertext).decode()
    except InvalidToken as exc:
        raise ValidationError("provider key cannot be decrypted with this SECRETS_KEY") from exc


def reencrypt(secrets_key: SecretsKey, workspace_id: uuid.UUID, ciphertext: bytes) -> bytes | None:
    """The ciphertext under the CURRENT key, or None when it already is (idempotent: running a
    rotation twice changes nothing the second time). Raises ValidationError when neither key opens
    it. lightwake-cloud uses this for its own encrypted columns."""
    try:
        _fernet(secrets_key, workspace_id).decrypt(ciphertext)
    except InvalidToken:
        pass
    else:
        return None
    try:
        return _multi(secrets_key, workspace_id).rotate(ciphertext)
    except InvalidToken as exc:
        raise ValidationError("ciphertext cannot be decrypted with either key") from exc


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
    secrets_key: SecretsKey,
    accepted_terms_version: str | None = None,
) -> ProviderKeyInfo:
    """Stores or replaces the key. Owner only. `accepted_terms_version` must be the current BYOK
    notice (`lightwake_domain.byok`): who accepted it, when and which version is kept with the key
    and in the audit entry; without it nothing is stored (`byok_terms_required`)."""
    actor.admin()
    _check_provider(provider)
    terms = byok.require_accepted(accepted_terms_version)
    api_key = api_key.strip()
    if len(api_key) < MIN_KEY_LENGTH:
        raise ValidationError("api key is too short", minimum=MIN_KEY_LENGTH)
    ending = _last4(api_key)
    ciphertext = encrypt(secrets_key, actor.workspace_id, api_key)
    row = await _row(session, actor, provider)
    if row is None:
        row = ProviderKey(
            workspace_id=actor.workspace_id,
            provider=provider,
            ciphertext=ciphertext,
            last4=ending,
        )
        session.add(row)
    else:
        row.ciphertext = ciphertext
        row.last4 = ending
    row.terms_version = terms
    row.terms_accepted_at = datetime.now(UTC)
    # Only a person with a login row can be pointed at (an MCP key or a service identity has none);
    # the audit entry below always names the actor.
    known = await session.scalar(select(AuthUser.id).where(AuthUser.id == actor.user_id))
    row.terms_accepted_by = known
    await session.flush()
    await session.refresh(row)
    audit(session, actor, "provider_key.set", provider, last4=ending, terms_version=terms)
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
    secrets_key: SecretsKey,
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
    key = decrypt(secrets_key, actor.workspace_id, row.ciphertext)
    # only what came out of `decrypt` is registered (never a submitted string): a log line or an
    # error that echoes the stored key is then censored by value
    register_secret(key)
    return key


@dataclass(frozen=True)
class RotationReport:
    rotated: int = 0
    already_current: int = 0
    failed: int = 0  # neither key opens them: left untouched

    def __add__(self, other: RotationReport) -> RotationReport:
        return RotationReport(
            self.rotated + other.rotated,
            self.already_current + other.already_current,
            self.failed + other.failed,
        )


async def rotate_workspace(
    session: AsyncSession, workspace_id: uuid.UUID, secrets_key: SecretsKey
) -> RotationReport:
    """Re-encrypts every key of one workspace under the current SECRETS_KEY. Idempotent: rows that
    already use it are not touched. Run it inside `workspace_scope` (RLS applies). A row that
    neither key opens is counted and left as it is, never deleted."""
    rows = (
        (await session.execute(select(ProviderKey).where(ProviderKey.workspace_id == workspace_id)))
        .scalars()
        .all()
    )
    report = RotationReport()
    for row in rows:
        try:
            fresh = reencrypt(secrets_key, workspace_id, bytes(row.ciphertext))
        except ValidationError:
            report += RotationReport(failed=1)
            continue
        if fresh is None:
            report += RotationReport(already_current=1)
        else:
            # `updated_at` is when the owner pasted the key (the web shows it): not touched
            # only if nobody replaced the key since it was read: an owner pasting a new key
            # meanwhile wins, and its (already current) ciphertext is not overwritten
            done = await session.execute(
                update(ProviderKey)
                .where(ProviderKey.id == row.id, ProviderKey.ciphertext == bytes(row.ciphertext))
                .values(ciphertext=fresh, updated_at=ProviderKey.updated_at)
                .returning(ProviderKey.id)
            )
            if done.first() is not None:
                report += RotationReport(rotated=1)
            else:
                report += RotationReport(already_current=1)  # replaced meanwhile: skipped
    session.expire_all()  # the rewrites bypassed the loaded rows
    return report
