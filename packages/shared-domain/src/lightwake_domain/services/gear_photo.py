# SPDX-License-Identifier: AGPL-3.0-or-later
"""The photo of a gear piece, from bytes or from a link (ADR-028, ADR-031).

One path ends both ways: `store_photo` stores the bytes as a workspace-level `gear_photo` asset
(the original, untouched; the worker's `derive_asset` makes the AVIF/WebP renditions) and links it
to the piece. An upload calls it from the route; a pasted link goes through the `fetch_gear_photo`
job (the worker has the network guard and the image decoder) which calls it with the downloaded
bytes. The link itself is only checked for shape here; every network rule lives in the worker.
"""

from typing import Any
from urllib.parse import urlsplit
import uuid

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.enums import AssetKind
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.persistence.models import GearItem, Job
from lightwake_domain.services import gear, jobs, media
from lightwake_domain.services.common import audit
from lightwake_domain.storage import Storage as Store

JOB_KIND = "fetch_gear_photo"
MAX_URL = 2000
NAME_MAX = 300


def clean_url(raw: str) -> str:
    """The link as it will be fetched: http(s), a host, no credentials, no fragment."""
    url = (raw or "").strip()
    if not url or len(url) > MAX_URL:
        raise ValidationError("the link is empty or too long")
    parts = urlsplit(url)
    if parts.scheme not in ("http", "https") or not parts.hostname:
        raise ValidationError("the link must be an http or https address")
    if parts.username or parts.password:
        raise ValidationError("the link must not carry credentials")
    return parts._replace(fragment="").geturl()


def source_name(url: str) -> str:
    """`original_name` for a photo that came from a link: the address without query or
    credentials, kept as the attribution of the source."""
    parts = urlsplit(url)
    return f"{parts.scheme}://{parts.hostname}{parts.path}"[:NAME_MAX]


async def store_photo(
    session: AsyncSession,
    actor: Actor,
    storage: Store,
    item_id: uuid.UUID | str,
    data: bytes,
    *,
    mime: str,
    original_name: str | None = None,
    source_url: str | None = None,
) -> GearItem:
    """Stores `data` as the piece's photo; the previous asset is only unlinked."""
    actor.write()
    mime = media.normalize_mime(mime)
    if mime not in media.IMAGE_MIMES:
        raise ValidationError("a gear photo must be an image", mime=mime)
    await gear.get_item(session, actor, item_id)  # exists in this workspace, before any byte moves
    asset = await media.store_asset(
        session,
        actor,
        storage,
        data,
        kind=AssetKind.GEAR_PHOTO,
        mime=mime,
        original_name=original_name,
    )
    item = await gear.set_photo(session, actor, item_id, asset.id)
    if source_url:
        audit(session, actor, "gear.photo_source", str(item.id), url=source_url[:MAX_URL])
    return item


async def request_from_url(
    session: AsyncSession,
    actor: Actor,
    item_id: uuid.UUID | str,
    url: str,
    *,
    network_enabled: bool,
) -> Job:
    """Queues the download of a pasted link; the answer is the job to follow."""
    actor.write()
    clean = clean_url(url)
    if not network_enabled:
        raise ValidationError("downloading photos from a link is turned off on this instance")
    item = await gear.get_item(session, actor, item_id)
    return await jobs.enqueue(
        session, actor, JOB_KIND, {"item_id": item["id"], "url": clean}, priority=150
    )


def job_status(job: Job) -> dict[str, Any]:
    """`pending` | `running` | `done` | `failed`; a refused link is `failed` with its reason."""
    result = dict(job.result or {})
    if job.status == "done" and result.get("refused"):
        return {"id": str(job.id), "status": "failed", "error": str(result["refused"])}
    return {
        "id": str(job.id),
        "status": job.status,
        "error": job.error if job.status == "failed" else None,
    }


async def get_job(session: AsyncSession, actor: Actor, job_id: uuid.UUID) -> Job:
    actor.read()
    job = (
        await session.execute(
            select(Job).where(
                Job.id == job_id,
                Job.workspace_id == actor.workspace_id,
                Job.kind == JOB_KIND,
            )
        )
    ).scalar_one_or_none()
    if job is None:
        raise NotFoundError("photo job not found")
    return job
