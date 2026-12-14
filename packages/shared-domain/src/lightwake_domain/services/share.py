# SPDX-License-Identifier: AGPL-3.0-or-later
"""Client share links (spec §9.4): a signed, expiring, read-only view of a project's shots.

Editors create, list and revoke links and read what the client marked. The client holds only the
link: no account, no session. A link looks like `shr_<prefix>_<secret>`; only the prefix (public
selector), a per-link salt and `sha256(salt + token)` are stored.

The public path has no workspace until the token is resolved, so it runs in two steps, like the
MCP token sign-in: `resolve` (OWNER role, reads exactly one link row and its project's privacy) and
then everything else as the APP role inside that workspace's RLS scope. The public payload is built
here from narrow selects, field by field (an allow-list): it never filters the project export, which
carries internal notes, prompts, permit contacts and location notes.

Expiry, revocation and the project's privacy are re-checked on EVERY public call, so a link dies
the moment the project turns private.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import secrets
from typing import Any
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import live
from lightwake_domain.auth import Actor, system_actor
from lightwake_domain.enums import Privacy, Role
from lightwake_domain.errors import GoneError, NotFoundError, ValidationError
from lightwake_domain.persistence.models import (
    Asset,
    ClientShare,
    ClientShareFeedback,
    Frame,
    Location,
    Part,
    Project,
    Shot,
    ShotLocation,
)
from lightwake_domain.services import suspension
from lightwake_domain.services.common import audit, get_project, get_shot_by_code, shot_code

TOKEN_PREFIX = "shr_"
MAX_ACTIVE_PER_PROJECT = 20
DEFAULT_DAYS = 14
MAX_DAYS = 90
MAX_COMMENT = 500
MAX_LABEL = 120
_TOUCH_EVERY = timedelta(minutes=5)


class PrivateProjectError(ValidationError):
    code = "private_project"


def _digest(salt: str, token: str) -> str:
    return hashlib.sha256(f"{salt}{token}".encode()).hexdigest()


def token_key(token: str) -> str:
    """A stable, non-reversible key for rate limiting and logs (never the token itself)."""
    return hashlib.sha256(token.encode()).hexdigest()[:24]


def _split(token: str) -> str | None:
    parts = token.split("_", 2)
    if len(parts) != 3 or parts[0] != "shr" or not parts[1] or not parts[2] or len(token) > 120:
        return None
    return f"{TOKEN_PREFIX}{parts[1]}"


# ── Editors ──────────────────────────────────────────────────────────────────


async def create_share(
    session: AsyncSession,
    actor: Actor,
    ref: str,
    *,
    label: str = "",
    expires_in_days: int = DEFAULT_DAYS,
    now: datetime | None = None,
) -> tuple[ClientShare, str]:
    """Returns the row and the clear token (shown once). Private projects get no link."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    if project.privacy == Privacy.PRIVATE:
        raise PrivateProjectError("a private project cannot be shared")
    if not 1 <= expires_in_days <= MAX_DAYS:
        raise ValidationError(f"expiry must be 1 to {MAX_DAYS} days", max_days=MAX_DAYS)
    label = label.strip()
    if len(label) > MAX_LABEL:
        raise ValidationError(f"label is at most {MAX_LABEL} characters")
    now = now or datetime.now(UTC)
    active = (
        await session.execute(
            select(func.count()).where(
                ClientShare.project_id == project.id,
                ClientShare.revoked_at.is_(None),
                ClientShare.expires_at > now,
            )
        )
    ).scalar_one()
    if active >= MAX_ACTIVE_PER_PROJECT:
        raise ValidationError(f"at most {MAX_ACTIVE_PER_PROJECT} active links", limit=active)
    prefix = secrets.token_hex(4)
    token = f"{TOKEN_PREFIX}{prefix}_{secrets.token_urlsafe(32)}"
    salt = secrets.token_hex(16)
    row = ClientShare(
        workspace_id=actor.workspace_id,
        project_id=project.id,
        label=label,
        prefix=f"{TOKEN_PREFIX}{prefix}",
        salt=salt,
        token_hash=_digest(salt, token),
        created_by=f"{actor.via}:{actor.user_id}"[:64],
        expires_at=now + timedelta(days=expires_in_days),
    )
    session.add(row)
    await session.flush()
    await session.refresh(row)
    audit(session, actor, "share.created", row.prefix, project=project.slug, days=expires_in_days)
    await live.emit(session, project.id, live.SHARE, [row.id], actor)
    return row, token


def status_of(row: ClientShare, now: datetime | None = None) -> str:
    if row.revoked_at is not None:
        return "revoked"
    if row.expires_at <= (now or datetime.now(UTC)):
        return "expired"
    return "active"


def share_out(row: ClientShare, favorites: int = 0, comments: int = 0) -> dict[str, Any]:
    return {
        "id": str(row.id),
        "label": row.label,
        "status": status_of(row),
        "created_at": row.created_at.isoformat(),
        "expires_at": row.expires_at.isoformat(),
        "revoked_at": row.revoked_at.isoformat() if row.revoked_at else None,
        "last_viewed_at": row.last_viewed_at.isoformat() if row.last_viewed_at else None,
        "favorites": favorites,
        "comments": comments,
    }


async def list_shares(session: AsyncSession, actor: Actor, ref: str) -> list[dict[str, Any]]:
    """Every link of the project (newest first) with how many favourites and comments it has."""
    actor.write()
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    rows = list(
        (
            await session.execute(
                select(ClientShare)
                .where(ClientShare.project_id == project.id)
                .order_by(ClientShare.created_at.desc())
            )
        ).scalars()
    )
    counts = {
        r.share_id: (r.favorites, r.comments)
        for r in (
            await session.execute(
                select(
                    ClientShareFeedback.share_id,
                    func.count().filter(ClientShareFeedback.favorite.is_(True)).label("favorites"),
                    func.count().filter(ClientShareFeedback.comment.is_not(None)).label("comments"),
                )
                .where(ClientShareFeedback.share_id.in_([r.id for r in rows]))
                .group_by(ClientShareFeedback.share_id)
            )
        ).all()
    }
    return [share_out(r, *counts.get(r.id, (0, 0))) for r in rows]


async def _own_share(
    session: AsyncSession, actor: Actor, ref: str, share_id: uuid.UUID
) -> ClientShare:
    project = await get_project(session, actor, ref, need=Role.EDITOR)
    row = (
        await session.execute(
            select(ClientShare).where(
                ClientShare.id == share_id, ClientShare.project_id == project.id
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("share link not found")
    return row


async def revoke_share(
    session: AsyncSession, actor: Actor, ref: str, share_id: uuid.UUID
) -> ClientShare:
    actor.write()
    row = await _own_share(session, actor, ref, share_id)
    if row.revoked_at is None:
        row.revoked_at = datetime.now(UTC)
        audit(session, actor, "share.revoked", row.prefix)
        await live.emit(session, row.project_id, live.SHARE, [row.id], actor)
    return row


async def share_feedback(
    session: AsyncSession, actor: Actor, ref: str, share_id: uuid.UUID
) -> list[dict[str, Any]]:
    """What the client marked through one link, in shot order. Editors only."""
    actor.write()
    row = await _own_share(session, actor, ref, share_id)
    found = (
        await session.execute(
            select(ClientShareFeedback, Shot, Part.order)
            .join(Shot, Shot.id == ClientShareFeedback.shot_id)
            .join(Part, Part.id == Shot.part_id)
            .where(ClientShareFeedback.share_id == row.id)
            .order_by(Part.order, Shot.order)
        )
    ).all()
    return [
        {
            "code": shot_code(part_order, shot.order),
            "what": shot.what,
            "favorite": fb.favorite,
            "comment": fb.comment,
            "updated_at": fb.updated_at.isoformat(),
        }
        for fb, shot, part_order in found
    ]


# ── The public path ──────────────────────────────────────────────────────────


@dataclass(frozen=True)
class ShareScope:
    """What `resolve` hands to the APP-role steps: nothing else about the link leaves it."""

    share_id: uuid.UUID
    workspace_id: uuid.UUID
    project_id: uuid.UUID


async def resolve(
    owner_session: AsyncSession, token: str, now: datetime | None = None
) -> ShareScope:
    """OWNER-role session. A live link of a public project, else NotFound (unknown token, private
    project) or Gone (expired, revoked). Touches `last_viewed_at` at most every few minutes."""
    prefix = _split(token)
    if prefix is None:
        raise NotFoundError("share link not found")
    row = (
        await owner_session.execute(select(ClientShare).where(ClientShare.prefix == prefix))
    ).scalar_one_or_none()
    if row is None or not hmac.compare_digest(row.token_hash, _digest(row.salt, token)):
        raise NotFoundError("share link not found")
    if await suspension.workspace_suspended(owner_session, row.workspace_id):
        raise NotFoundError("share link not found")  # a suspended space does not reveal itself
    now = now or datetime.now(UTC)
    project = await owner_session.get(Project, row.project_id)
    if project is None or project.privacy == Privacy.PRIVATE:
        raise NotFoundError("share link not found")  # indistinguishable from an unknown link
    if row.revoked_at is not None or row.expires_at <= now:
        raise GoneError("this link has expired or was revoked")
    if row.last_viewed_at is None or now - row.last_viewed_at > _TOUCH_EVERY:
        row.last_viewed_at = now
    return ShareScope(row.id, row.workspace_id, row.project_id)


async def public_view(session: AsyncSession, scope: ShareScope) -> dict[str, Any]:
    """The allow-listed payload (APP role, bound to the link's workspace). Every key is listed here;
    adding a field to the model never adds it to the client's view."""
    project = (
        await session.execute(select(Project).where(Project.id == scope.project_id))
    ).scalar_one()
    shots = list(
        (
            await session.execute(
                select(Shot, Part)
                .join(Part, Part.id == Shot.part_id)
                # template examples are placeholders, not content (ADR-043)
                .where(Shot.project_id == scope.project_id, Shot.is_example.is_(False))
                .order_by(Part.order, Shot.order)
            )
        ).all()
    )
    shot_ids = [s.id for s, _ in shots]
    with_frame = set(
        (
            await session.execute(
                select(Frame.shot_id).where(Frame.shot_id.in_(shot_ids), Frame.active.is_(True))
            )
        ).scalars()
    )
    sites: dict[uuid.UUID, str] = {}
    for shot_id, name in (
        await session.execute(
            select(ShotLocation.shot_id, Location.name)
            .join(Location, Location.id == ShotLocation.location_id)
            .where(ShotLocation.shot_id.in_(shot_ids))
            .order_by(ShotLocation.order.desc())
        )
    ).all():
        sites[shot_id] = name  # descending order: the primary (lowest order) wins last
    marks = {
        fb.shot_id: fb
        for fb in (
            await session.execute(
                select(ClientShareFeedback).where(ClientShareFeedback.share_id == scope.share_id)
            )
        ).scalars()
    }
    share = await session.get(ClientShare, scope.share_id)
    assert share is not None
    return {
        "project": {
            "title": project.title,
            "subtitle": project.subtitle,
            "language": project.language,
        },
        "expires_at": share.expires_at.isoformat(),
        "shots": [
            {
                "code": shot_code(part.order, s.order),
                "part": {"order": part.order, "name": part.name},
                "what": s.what,
                "site": sites.get(s.id),
                "has_frame": s.id in with_frame,
                "favorite": marks[s.id].favorite if s.id in marks else False,
                "comment": marks[s.id].comment if s.id in marks else None,
            }
            for s, part in shots
        ],
    }


async def public_frame(session: AsyncSession, scope: ShareScope, code: str) -> tuple[str, str]:
    """(storage key, mime) of the ACTIVE frame of one shot of this link's project, never an asset
    chosen by the caller. Externally hotlinked assets are not served."""
    project = await session.get(Project, scope.project_id)
    assert project is not None
    shot = await get_shot_by_code(session, project, code)
    if shot.is_example:
        raise NotFoundError("no frame for this shot")
    row = (
        await session.execute(
            select(Asset)
            .join(Frame, Frame.asset_id == Asset.id)
            .where(Frame.shot_id == shot.id, Frame.active.is_(True), Asset.storage == "object")
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("no frame for this shot")
    return row.key, row.mime


async def public_mark(
    session: AsyncSession,
    scope: ShareScope,
    code: str,
    *,
    favorite: bool | None = None,
    comment: str | None = None,
) -> dict[str, Any]:
    """Upserts the client's mark on one shot. `comment=""` clears it; None leaves it alone."""
    if comment is not None:
        comment = comment.strip()
        if len(comment) > MAX_COMMENT:
            raise ValidationError(f"a comment is at most {MAX_COMMENT} characters")
    project = await session.get(Project, scope.project_id)
    assert project is not None
    shot = await get_shot_by_code(session, project, code)
    if shot.is_example:
        raise NotFoundError("shot not found")
    row = (
        await session.execute(
            select(ClientShareFeedback).where(
                ClientShareFeedback.share_id == scope.share_id,
                ClientShareFeedback.shot_id == shot.id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        row = ClientShareFeedback(
            workspace_id=scope.workspace_id, share_id=scope.share_id, shot_id=shot.id
        )
        session.add(row)
    if favorite is not None:
        row.favorite = favorite
    if comment is not None:
        row.comment = comment or None
    await session.flush()
    # the client has no actor: the entry and the event are the system's, so the editors see the
    # mark appear (and a reconnecting page counts it)
    client = system_actor(scope.workspace_id)
    audit(session, client, "share.marked", project.slug, shot=code)
    await live.emit(session, scope.project_id, live.SHARE, [scope.share_id], client)
    return {"code": code, "favorite": bool(row.favorite), "comment": row.comment}
