# SPDX-License-Identifier: AGPL-3.0-or-later
"""Registering a media asset for a project, by storage key or by URL (worker download).

By key: the bytes are already in the instance storage (content-addressed); the asset row is
created once per (project, key), so repeating the call returns the same asset. By URL: a
`download_asset` job fetches it (provider URLs expire; the worker keeps a copy and its sha256) and
the same URL for the same project and kind is never queued twice.
"""

from typing import Any
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.enums import AssetKind, AssetOrigin, Role, Storage
from lightwake_domain.errors import ValidationError
from lightwake_domain.persistence.models import Asset, Job
from lightwake_domain.services import jobs
from lightwake_domain.services.common import audit, get_project
from lightwake_domain.services.media import normalize_mime
from lightwake_domain.storage import Storage as Store
from lightwake_domain.storage import _check_key

INTERNAL_KINDS = {AssetKind.GUIDE, AssetKind.GUIDE_MIX, AssetKind.RESOLVE_PACKAGE, AssetKind.MIX}


async def register_asset(
    session: AsyncSession,
    actor: Actor,
    storage: Store,
    ref: str,
    kind: AssetKind,
    *,
    storage_key: str | None = None,
    url: str | None = None,
    mime: str | None = None,
    original_name: str | None = None,
    retry: bool = False,
) -> tuple[Asset | None, Job | None]:
    """Returns (asset, None) when the asset exists, or (None, job) for the download job.

    A failed download is returned as it is (status 'failed' with its error), not queued again
    behind the caller's back: the worker refuses hosts the instance does not list, and a silent
    re-queue would answer 'queued' forever. `retry=True` queues it again once that is fixed.
    """
    actor.write()
    if (storage_key is None) == (url is None):
        raise ValidationError("give exactly one of storage_key or url")
    if kind in INTERNAL_KINDS:
        raise ValidationError("this kind is produced by the platform", kind=kind)
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    if storage_key is not None:
        asset = await _by_key(
            session, actor, storage, project.id, kind, storage_key, mime, original_name
        )
        return asset, None
    assert url is not None
    if not url.startswith("https://"):
        raise ValidationError("only https URLs can be downloaded")
    payload: dict[str, Any] = {"project": str(project.id), "kind": kind.value, "url": url}
    if original_name:
        payload["name"] = original_name
    known = await _existing_job(session, actor, payload)
    if known is not None:
        asset_id = (known.result or {}).get("asset_id")
        if known.status == "done" and asset_id:
            asset = await session.get(Asset, uuid.UUID(asset_id))
            if asset is not None:
                return asset, None
        if known.status != "failed" or not retry:
            return None, known
    job = await jobs.enqueue(session, actor, "download_asset", payload)
    audit(session, actor, "asset.download_queued", project.slug, kind=kind.value)
    return None, job


async def _existing_job(session: AsyncSession, actor: Actor, payload: dict[str, Any]) -> Job | None:
    return (
        await session.execute(
            select(Job)
            .where(
                Job.kind == "download_asset",
                Job.workspace_id == actor.workspace_id,
                Job.status.in_(["pending", "running", "done", "failed"]),
                Job.payload["project"].astext == payload["project"],
                Job.payload["url"].astext == payload["url"],
                Job.payload["kind"].astext == payload["kind"],
            )
            .order_by(Job.created_at.desc())
            .limit(1)
        )
    ).scalar_one_or_none()


async def _by_key(
    session: AsyncSession,
    actor: Actor,
    storage: Store,
    project_id: uuid.UUID,
    kind: AssetKind,
    key: str,
    mime: str | None,
    original_name: str | None,
) -> Asset:
    # keys are built as <workspace>/<xx>/<sha256>[.ext]: never accept another workspace's blob
    _check_key(key)  # exact <workspace>/<xx>/<sha256>[.ext] shape: no `..`, no odd paths
    if not key.startswith(f"{actor.workspace_id}/"):
        raise ValidationError("unknown storage key")
    existing = (
        await session.execute(
            select(Asset).where(
                Asset.project_id == project_id, Asset.key == key, Asset.storage == Storage.OBJECT
            )
        )
    ).scalar_one_or_none()
    if existing is not None:
        return existing
    clean = normalize_mime(mime)
    if not await storage.exists(key):
        raise ValidationError("unknown storage key")
    asset = Asset(
        workspace_id=actor.workspace_id,
        project_id=project_id,
        kind=kind,
        storage=Storage.OBJECT,
        key=key,
        sha256=key.rsplit("/", 1)[-1].split(".", 1)[0],
        mime=clean,
        origin=AssetOrigin.UPLOADED,
        original_name=original_name,
    )
    session.add(asset)
    await session.flush()
    audit(session, actor, "asset.registered", str(asset.id), kind=kind.value)
    return asset
