# SPDX-License-Identifier: AGPL-3.0-or-later
"""Search across providers and save a result into the library (ADR-026).

Network only through the injected Transport and only when `network_enabled`; the workspace's own
library always searches. Saving re-resolves the result by provider and id, so a URL sent by the
browser is never fetched.
"""

from dataclasses import dataclass
import time
import uuid

from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession
import structlog

from lightwake_domain import live
from lightwake_domain.ai.transport import ProviderError, Transport
from lightwake_domain.auth import Actor
from lightwake_domain.enums import AssetKind, Storage
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.models import Asset, Reference
from lightwake_domain.references import http
from lightwake_domain.references.adapters import Adapter, Pexels, Unsplash, Wikimedia
from lightwake_domain.references.models import (
    COLORS,
    ORIENTATIONS,
    License,
    ProviderBlockedError,
    ReferenceResult,
    ReferencesOfflineError,
    SearchPage,
)
from lightwake_domain.services import access, media, provider_keys
from lightwake_domain.services.common import audit, get_project, get_shot_by_code
from lightwake_domain.services.provider_keys import SecretsKey
from lightwake_domain.storage import Storage as Store

log = structlog.get_logger()

LIBRARY = "library"
REMOTE = ("wikimedia", "pexels", "unsplash")
KEYED = {"pexels", "unsplash"}


# A provider that answered with an anti-bot wall stays «blocked» in the provider list for a while,
# so the UI does not look healthy right after a blocked search. It is a per-process memory of the
# last blocked call (monotonic clock, one entry per provider): it is not shared between replicas,
# not persisted, and can only be learned by calling, never by asking. A successful search clears it.
BLOCKED_TTL_S = 600.0
_blocked_until: dict[str, float] = {}


def _mark_blocked(provider: str) -> None:
    _blocked_until[provider] = time.monotonic() + BLOCKED_TTL_S


def _clear_blocked(provider: str) -> None:
    _blocked_until.pop(provider, None)


def is_recently_blocked(provider: str) -> bool:
    until = _blocked_until.get(provider)
    if until is None:
        return False
    if time.monotonic() >= until:
        del _blocked_until[provider]
        return False
    return True


@dataclass(frozen=True)
class ProviderStatus:
    provider: str
    needs_key: bool
    # ok | needs_key | offline | blocked
    status: str


@dataclass(frozen=True)
class SaveOutcome:
    reference: Reference
    asset: Asset
    stored: str  # copy | link | existing
    created: bool


async def providers_status(
    session: AsyncSession, actor: Actor, *, network_enabled: bool
) -> list[ProviderStatus]:
    actor.write()
    keyed = set(await provider_keys.configured_providers(session, actor))
    out = [ProviderStatus(LIBRARY, False, "ok")]
    for name in REMOTE:
        needs = name in KEYED
        if not network_enabled:
            status = "offline"
        elif needs and name not in keyed:
            status = "needs_key"
        elif is_recently_blocked(name):
            status = "blocked"
        else:
            status = "ok"
        out.append(ProviderStatus(name, needs, status))
    return out


async def _adapter(
    session: AsyncSession,
    actor: Actor,
    provider: str,
    transport: Transport,
    *,
    secrets_key: SecretsKey,
    network_enabled: bool,
    user_agent: str,
) -> Adapter | Unsplash:
    if provider not in REMOTE:
        raise ValidationError("unknown provider", provider=provider)
    if not network_enabled:
        raise ReferencesOfflineError("reference search network is disabled", provider=provider)
    if provider == "wikimedia":
        return Wikimedia(transport, user_agent)
    if provider not in await provider_keys.configured_providers(session, actor):
        raise ValidationError("no key stored for this provider", provider=provider)
    key = await provider_keys.load_for_adapter(session, actor, provider, secrets_key=secrets_key)
    if provider == "pexels":
        return Pexels(transport, key, user_agent)
    return Unsplash(transport, key, user_agent)


def _check_filters(orientation: str | None, color: str | None) -> None:
    if orientation and orientation not in ORIENTATIONS:
        raise ValidationError("unknown orientation", orientation=orientation)
    if color and color not in COLORS:
        raise ValidationError("unknown colour", color=color)


def _license_text(license_: License) -> str:
    return f"{license_.name} — {license_.url}" if license_.url else license_.name


async def _search_library(session: AsyncSession, actor: Actor, q: str, page: int) -> SearchPage:
    per = 20
    stmt = select(Reference, Asset).join(Asset, Asset.id == Reference.asset_id)
    stmt = stmt.where(access.project_filter(actor, Asset.project_id, workspace_level=True))
    for hidden in await access.hidden_project_tags(session, actor):
        stmt = stmt.where(~Reference.tags.contains([hidden]))
    term = q.strip()
    if term:
        like = f"%{term}%"
        stmt = stmt.where(
            or_(
                Reference.title.ilike(like),
                Reference.note.ilike(like),
                Reference.tags.contains([term.lower()]),
            )
        )
    stmt = stmt.order_by(Reference.created_at.desc()).offset((page - 1) * per).limit(per + 1)
    rows = (await session.execute(stmt)).all()
    items = [
        ReferenceResult(
            provider=LIBRARY,
            id=str(ref.id),
            title=ref.title,
            thumb_url=None,
            preview_url=None,
            width=asset.width,
            height=asset.height,
            author="",
            author_url=None,
            license=License("other", asset.license or "", None),
            source_url=ref.source or "",
            attribution=ref.note or "",
            store_policy="existing",
            asset_id=asset.id,
            tags=list(ref.tags or []),
        )
        for ref, asset in rows[:per]
    ]
    return SearchPage(LIBRARY, "ok", items, page=page, has_more=len(rows) > per)


async def search(
    session: AsyncSession,
    actor: Actor,
    transport: Transport,
    *,
    provider: str,
    q: str,
    page: int = 1,
    orientation: str | None = None,
    color: str | None = None,
    secrets_key: SecretsKey = "",
    network_enabled: bool = False,
    user_agent: str = http.USER_AGENT,
) -> SearchPage:
    actor.write()
    _check_filters(orientation, color)
    if page < 1:
        raise ValidationError("page starts at 1")
    if provider == LIBRARY:
        return await _search_library(session, actor, q, page)
    if provider not in REMOTE:
        raise ValidationError("unknown provider", provider=provider)
    if not q.strip():
        raise ValidationError("empty query")
    if not network_enabled:
        return SearchPage(provider, "offline", page=page)
    adapter = await _adapter(
        session,
        actor,
        provider,
        transport,
        secrets_key=secrets_key,
        network_enabled=network_enabled,
        user_agent=user_agent,
    )
    try:
        found = await adapter.search(q.strip(), page=page, orientation=orientation, color=color)
    except ProviderBlockedError:
        _mark_blocked(provider)
        log.warning("references.provider_blocked", provider=provider)
        return SearchPage(provider, "blocked", page=page)
    _clear_blocked(provider)
    return found


def _clean_tags(tags: list[str]) -> list[str]:
    return [t.strip().lower() for t in tags if t.strip()]


async def _shot_tags(
    session: AsyncSession, actor: Actor, shot: str | None, project: str | None
) -> list[str]:
    # a project named in the call is resolved even without a shot: one the actor does not see does
    # not exist (ADR-038), and a reference is never tagged with the name of a project they cannot
    # see. Tagging is a note on the library, so seeing the project is enough (no editor needed).
    p = await get_project(session, actor, project) if project else None
    if not shot:
        return [f"project:{p.slug}"] if p else []
    shot = shot.strip()
    if p:
        await get_shot_by_code(session, p, shot)  # NotFound / validation if it is not a shot
        return [f"shot:{shot}", f"project:{p.slug}"]
    return [f"shot:{shot}"]


async def _announce(
    session: AsyncSession, actor: Actor, project: str | None, ref: Reference
) -> None:
    """The library is the workspace's; a reference saved or tagged for a project tells that
    project's viewers."""
    if project:
        found = await get_project(session, actor, project)
        audit(session, actor, "reference.attached", f"{found.slug}/{ref.id}")
        await live.emit(session, found.id, live.REFERENCES, [ref.id], actor)


def _add_tags(ref: Reference, tags: list[str]) -> None:
    current = list(ref.tags or [])
    ref.tags = current + [t for t in tags if t not in current]


async def save_result(
    session: AsyncSession,
    actor: Actor,
    storage: Store,
    transport: Transport,
    *,
    provider: str,
    result_id: str,
    shot: str | None = None,
    project: str | None = None,
    tags: list[str] | None = None,
    secrets_key: SecretsKey = "",
    network_enabled: bool = False,
    user_agent: str = http.USER_AGENT,
) -> SaveOutcome:
    """Library: downloads (copy) or keeps the link (Unsplash). `shot` adds `shot:<code>`."""
    actor.write()
    extra = _clean_tags(tags or []) + await _shot_tags(session, actor, shot, project)

    if provider == LIBRARY:
        try:
            ref_id = uuid.UUID(result_id)
        except ValueError as exc:
            raise ValidationError("invalid reference id") from exc
        ref = await session.get(Reference, ref_id)
        if ref is None:
            raise NotFoundError("reference not found")
        asset = await session.get(Asset, ref.asset_id)
        assert asset is not None
        _add_tags(ref, extra)
        await session.flush()
        audit(session, actor, "reference.tagged", str(ref.id), tags=",".join(extra))
        await _announce(session, actor, project, ref)
        return SaveOutcome(ref, asset, "existing", False)

    adapter = await _adapter(
        session,
        actor,
        provider,
        transport,
        secrets_key=secrets_key,
        network_enabled=network_enabled,
        user_agent=user_agent,
    )
    try:
        result = await adapter.get(result_id)
    except ProviderBlockedError:
        _mark_blocked(provider)
        raise
    if not result.source_url:
        raise ValidationError("provider gave no source page", provider=provider)

    existing = (
        (await session.execute(select(Reference).where(Reference.source == result.source_url)))
        .scalars()
        .first()
    )
    if existing is not None:
        asset = await session.get(Asset, existing.asset_id)
        assert asset is not None
        _add_tags(existing, [provider, *extra])
        await session.flush()
        audit(session, actor, "reference.tagged", str(existing.id), tags=",".join(extra))
        await _announce(session, actor, project, existing)
        return SaveOutcome(existing, asset, "existing", False)

    if result.store_policy == "link":
        if not result.download_url:
            raise ValidationError("provider gave no image link", provider=provider)
        asset = Asset(
            workspace_id=actor.workspace_id,
            kind=AssetKind.REFERENCE,
            storage=Storage.EXTERNAL,
            key=result.download_url,
            mime="image/jpeg",
            width=result.width,
            height=result.height,
            origin="uploaded",
            license=_license_text(result.license),
            original_name=result.title[:300] or None,
        )
        session.add(asset)
        await session.flush()
        stored = "link"
        if isinstance(adapter, Unsplash) and result.track_url:
            try:
                await adapter.track_download(result.track_url)
            except ProviderError:
                # The ping must not lose the save; it is only reported to the logs.
                log.warning("references.unsplash_download_ping_failed", result_id=result_id)
    else:
        if not result.download_url:
            raise ValidationError("provider gave no image", provider=provider)
        try:
            data, mime = await http.download(
                transport, provider, result.download_url, adapter.hosts, user_agent
            )
        except ProviderBlockedError:
            _mark_blocked(provider)
            raise
        asset = await media.store_asset(
            session,
            actor,
            storage,
            data,
            kind=AssetKind.REFERENCE,
            mime=mime,
            original_name=result.title[:300] or None,
        )
        asset.license = _license_text(result.license)
        stored = "copy"

    ref = await media.add_reference(
        session,
        actor,
        asset.id,
        title=result.title[:300],
        source=result.source_url,
        tags=[provider, *extra],
        note=result.attribution,
    )
    audit(session, actor, "reference.saved", str(ref.id), provider=provider, stored=stored)
    await _announce(session, actor, project, ref)
    return SaveOutcome(ref, asset, stored, True)
