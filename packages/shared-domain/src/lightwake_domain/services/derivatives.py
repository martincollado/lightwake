# SPDX-License-Identifier: AGPL-3.0-or-later
"""Asset renditions (ADR-028): queue them when an original is stored, record what the worker made.

Nothing here encodes: the worker's `derive_asset` job does, asynchronously. Until a rendition
exists every reader falls back to the original, which is slower but always correct.
"""

import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import derivatives
from lightwake_domain.auth import Actor
from lightwake_domain.persistence.models import Asset, AssetDerivative, Job
from lightwake_domain.services import jobs
from lightwake_domain.storage import Storage as Store

JOB_KIND = "derive_asset"


async def request(session: AsyncSession, actor: Actor, asset: Asset) -> Job | None:
    """Queues the renditions of a freshly stored original; None when it gets none."""
    if not derivatives.profiles_for(asset.kind, asset.mime or "", asset.origin or ""):
        return None
    return await jobs.enqueue(session, actor, JOB_KIND, {"asset_id": str(asset.id)}, priority=200)


async def existing(session: AsyncSession, original_id: uuid.UUID) -> dict[str, AssetDerivative]:
    """The renditions already made for an original, keyed by profile name (current versions)."""
    rows = (
        await session.execute(
            select(AssetDerivative).where(AssetDerivative.original_asset_id == original_id)
        )
    ).scalars()
    current = {p.name: p.version for p in derivatives.ALL_PROFILES}
    return {r.profile: r for r in rows if current.get(r.profile) == r.profile_version}


async def record(
    session: AsyncSession,
    actor: Actor,
    original: Asset,
    profile: derivatives.Profile,
    derived: Asset,
    metrics: dict,
) -> AssetDerivative:
    """Stores the row for a rendition; idempotent per (original, profile, version)."""
    row = (
        await session.execute(
            select(AssetDerivative).where(
                AssetDerivative.original_asset_id == original.id,
                AssetDerivative.profile == profile.name,
                AssetDerivative.profile_version == profile.version,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = AssetDerivative(
            workspace_id=actor.workspace_id,
            original_asset_id=original.id,
            profile=profile.name,
            profile_version=profile.version,
            asset_id=derived.id,
            metrics=metrics,
        )
        session.add(row)
    else:
        row.asset_id, row.metrics = derived.id, metrics
    await session.flush()
    return row


async def choose(
    session: AsyncSession, original_id: uuid.UUID, accept: str, width: int | None
) -> Asset | None:
    """The rendition to serve for a request: a format the client accepts (AVIF first, then WebP)
    and the narrowest width >= `width` (the widest when `width` is None or nothing is wide
    enough). None means: serve the original. The guide's own profile is never served here."""
    accept = accept.lower()
    formats = [f for f in ("avif", "webp") if f"image/{f}" in accept]
    if not formats:
        return None
    rows = await existing(session, original_id)
    best: tuple[tuple[int, int, int], uuid.UUID] | None = None
    for name, row in rows.items():
        profile = derivatives.PROFILES_BY_NAME.get(name)
        if (
            not isinstance(profile, derivatives.ImageProfile)
            or name.endswith(".guide")
            or profile.fmt not in formats
        ):
            continue
        if width is None:
            key = (0, formats.index(profile.fmt), -profile.width)  # the widest, AVIF first
        elif profile.width >= width:
            key = (0, profile.width, formats.index(profile.fmt))  # narrowest that is wide enough
        else:
            key = (1, -profile.width, formats.index(profile.fmt))  # too narrow: the widest left
        if best is None or key < best[0]:
            best = (key, row.asset_id)
    return await session.get(Asset, best[1]) if best else None


GUIDE_PROFILE = "img.avif.guide"


async def guide_image(session: AsyncSession, storage: Store, asset: Asset) -> tuple[bytes, str]:
    """The image the shooting guide embeds: its small rendition when it exists (ADR-028; ~25 KB
    instead of a ~2 MB storyboard PNG), otherwise the original, so a guide always builds."""
    row = (await existing(session, asset.id)).get(GUIDE_PROFILE)
    if row is not None:
        small = await session.get(Asset, row.asset_id)
        if small is not None and small.storage == "object":
            return await storage.get(small.key), small.mime
    return await storage.get(asset.key), asset.mime


async def listening(session: AsyncSession, original: Asset, codec: str) -> Asset | None:
    """The listening rendition of an audio original in `codec` ("opus" or "aac"), if made. An
    original that no longer gets renditions (an already lossy effect) is served as it is, even if
    renditions were made for it before."""
    if not derivatives.profiles_for(original.kind, original.mime or "", original.origin or ""):
        return None
    row = (await existing(session, original.id)).get(f"aud.{original.kind}.{codec}")
    return await session.get(Asset, row.asset_id) if row else None
