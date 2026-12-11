# SPDX-License-Identifier: AGPL-3.0-or-later
"""Space keys: what a workspace owner gives another product (Aerset, F5b) so it can create projects
from a brief.

A key looks like `lws_<prefix>_<secret>` and is stored like an `rdj_` token (public prefix, salt,
`sha256(salt + key)`; the clear key is returned once by `create`) but in its own table with its own
prefix, so it can never be taken for a login, an MCP token or the runner's. It carries scopes (today
only `projects:create`) and a monthly quota, and it acts as the owner who made it, but only as an
EDITOR and never as the owner of the workspace: it reads nothing, it only adds one project at a time.
Only an owner creates, lists and revokes keys. If that owner stops being an owner, the key stops
working (nothing to clean up, nothing left behind).

`verify` is for the request path (owner role: no workspace is known yet) and is never cached, so a
revoked key fails on the very next call. `create_project_from_brief` runs as the app role in the
key's workspace.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import hmac
import secrets
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain import space_brief
from lightwake_domain.auth import Actor
from lightwake_domain.enums import Privacy, ProjectKind, Role
from lightwake_domain.errors import (
    ForbiddenError,
    GoneError,
    NotFoundError,
    QuotaExceededError,
    ValidationError,
)
from lightwake_domain.persistence.models import Member, Project, SpaceKey, SpaceKeyProject
from lightwake_domain.schemas import LocationIn, ProjectIn
from lightwake_domain.services import entitlements, projects, suspension
from lightwake_domain.services import settings as workspace_settings
from lightwake_domain.services.common import audit

KEY_PREFIX = "lws_"
SCOPE_CREATE_PROJECT = "projects:create"
SCOPES = (SCOPE_CREATE_PROJECT,)
MAX_ACTIVE = 10
DEFAULT_QUOTA = 30
MAX_QUOTA = 1000
_TOUCH_EVERY = timedelta(minutes=1)


def looks_like_key(value: str) -> bool:
    return value.startswith(KEY_PREFIX)


def _digest(salt: str, key: str) -> str:
    return hashlib.sha256(f"{salt}{key}".encode()).hexdigest()


def _split(key: str) -> str | None:
    """The public prefix of a key, or None when it is not shaped like one."""
    parts = key.split("_", 2)
    if len(parts) != 3 or parts[0] != "lws" or not parts[1] or not parts[2]:
        return None
    return parts[1]


def month_window(now: datetime | None = None) -> tuple[datetime, datetime]:
    """[start, end) of the calendar month (UTC) the quota is counted in."""
    now = now or datetime.now(UTC)
    start = now.replace(day=1, hour=0, minute=0, second=0, microsecond=0)
    nxt = (start + timedelta(days=32)).replace(day=1)
    return start, nxt


@dataclass(frozen=True)
class KeyAuth:
    """A verified key: who it acts as and what it may do."""

    actor: Actor
    key_id: uuid.UUID
    prefix: str
    scopes: tuple[str, ...]


@dataclass(frozen=True)
class Usage:
    limit: int
    used: int
    resets_at: datetime

    @property
    def remaining(self) -> int:
        return max(self.limit - self.used, 0)


# ── owner management ────────────────────────────────────────────────────────


async def create(
    session: AsyncSession, actor: Actor, name: str, monthly_quota: int = DEFAULT_QUOTA
) -> tuple[SpaceKey, str]:
    """Returns the row and the clear key (shown once). Owner only."""
    actor.require(Role.OWNER)
    name = name.strip()
    if not 1 <= len(name) <= 80:
        raise ValidationError("name must be 1 to 80 characters")
    if not 1 <= monthly_quota <= MAX_QUOTA:
        raise ValidationError(f"quota must be 1 to {MAX_QUOTA} projects a month", limit=MAX_QUOTA)
    active = (
        await session.execute(
            select(func.count()).where(
                SpaceKey.workspace_id == actor.workspace_id, SpaceKey.revoked_at.is_(None)
            )
        )
    ).scalar_one()
    if active >= MAX_ACTIVE:
        raise ValidationError(f"at most {MAX_ACTIVE} active keys", limit=MAX_ACTIVE)
    prefix = secrets.token_hex(4)
    key = f"{KEY_PREFIX}{prefix}_{secrets.token_urlsafe(32)}"
    salt = secrets.token_hex(16)
    row = SpaceKey(
        workspace_id=actor.workspace_id,
        user_id=actor.user_id,
        name=name,
        prefix=f"{KEY_PREFIX}{prefix}",
        salt=salt,
        token_hash=_digest(salt, key),
        scopes=list(SCOPES),
        monthly_quota=monthly_quota,
    )
    session.add(row)
    await session.flush()
    audit(session, actor, "space_key.created", row.prefix, name=name, quota=monthly_quota)
    return row, key


async def _used(session: AsyncSession, key_ids: list[uuid.UUID]) -> dict[uuid.UUID, int]:
    start, end = month_window()
    rows = await session.execute(
        select(SpaceKeyProject.key_id, func.count())
        .where(
            SpaceKeyProject.key_id.in_(key_ids),
            SpaceKeyProject.created_at >= start,
            SpaceKeyProject.created_at < end,
        )
        .group_by(SpaceKeyProject.key_id)
    )
    return {k: n for k, n in rows}


async def list_keys(session: AsyncSession, actor: Actor) -> list[tuple[SpaceKey, Usage]]:
    """The workspace's live keys with what each used this month. Owner only."""
    actor.require(Role.OWNER)
    keys = list(
        (
            await session.execute(
                select(SpaceKey)
                .where(SpaceKey.workspace_id == actor.workspace_id, SpaceKey.revoked_at.is_(None))
                .order_by(SpaceKey.created_at.desc())
            )
        ).scalars()
    )
    used = await _used(session, [k.id for k in keys])
    resets = month_window()[1]
    return [(k, Usage(k.monthly_quota, used.get(k.id, 0), resets)) for k in keys]


async def revoke(session: AsyncSession, actor: Actor, key_id: uuid.UUID) -> None:
    """Owner only. The key fails on its very next call."""
    actor.require(Role.OWNER)
    row = (
        await session.execute(
            select(SpaceKey).where(
                SpaceKey.id == key_id,
                SpaceKey.workspace_id == actor.workspace_id,
                SpaceKey.revoked_at.is_(None),
            )
        )
    ).scalar_one_or_none()
    if row is None:
        raise NotFoundError("key not found")
    row.revoked_at = datetime.now(UTC)
    audit(session, actor, "space_key.revoked", row.prefix)


# ── the key's own path ──────────────────────────────────────────────────────


async def verify(session: AsyncSession, key: str) -> KeyAuth | None:
    """Owner-role session. The authority of a valid, unrevoked key whose maker is still an owner of
    its workspace, else None. Touches `last_used_at` at most once a minute."""
    prefix = _split(key)
    if prefix is None:
        return None
    row = (
        await session.execute(
            select(SpaceKey).where(
                SpaceKey.prefix == f"{KEY_PREFIX}{prefix}", SpaceKey.revoked_at.is_(None)
            )
        )
    ).scalar_one_or_none()
    if row is None or not hmac.compare_digest(row.token_hash, _digest(row.salt, key)):
        return None
    member = (
        await session.execute(
            select(Member).where(
                Member.workspace_id == row.workspace_id, Member.user_id == row.user_id
            )
        )
    ).scalar_one_or_none()
    if member is None or Role(member.role) != Role.OWNER:
        return None
    # `AccountSuspendedError` / `WorkspaceSuspendedError` (ADR-054): the key is not reported invalid
    await suspension.ensure_active(session, user_id=row.user_id, workspace_id=row.workspace_id)
    now = datetime.now(UTC)
    if row.last_used_at is None or now - row.last_used_at > _TOUCH_EVERY:
        row.last_used_at = now
    # An editor, never the owner: the key adds projects and reads nothing of the workspace.
    actor = Actor(
        workspace_id=row.workspace_id,
        user_id=row.user_id,
        role=Role.EDITOR,
        via="space_key",
        owner=False,
    )
    return KeyAuth(actor, row.id, row.prefix, tuple(row.scopes))


def require_scope(auth: KeyAuth, scope: str) -> None:
    if scope not in auth.scopes:
        raise ForbiddenError(f"this key lacks the {scope} scope")


async def usage(session: AsyncSession, auth: KeyAuth) -> Usage:
    """The key's quota this month. Does not spend any."""
    key = await session.get(SpaceKey, auth.key_id)
    if key is None or key.revoked_at is not None:
        raise ForbiddenError("this key was revoked")
    used = (await _used(session, [key.id])).get(key.id, 0)
    return Usage(key.monthly_quota, used, month_window()[1])


async def workspace_name(session: AsyncSession, auth: KeyAuth) -> str:
    from lightwake_domain.persistence.models import Workspace

    ws = await session.get(Workspace, auth.actor.workspace_id)
    return ws.name if ws else ""


@dataclass(frozen=True)
class Created:
    project: Project
    created: bool  # False: this `external_ref` had already made it
    usage: Usage


async def create_project_from_brief(
    session: AsyncSession, auth: KeyAuth, brief: space_brief.Brief
) -> Created:
    """One project (and its place, as advice «por comprobar») from a brief, in one transaction.
    The key's row is locked so two concurrent calls cannot both take the last unit of quota, and a
    repeated `external_ref` answers with the project it already made, spending nothing."""
    require_scope(auth, SCOPE_CREATE_PROJECT)
    actor = auth.actor
    key = (
        await session.execute(select(SpaceKey).where(SpaceKey.id == auth.key_id).with_for_update())
    ).scalar_one_or_none()
    if key is None or key.revoked_at is not None:
        raise ForbiddenError("this key was revoked")

    if brief.external_ref:
        seen = (
            await session.execute(
                select(SpaceKeyProject).where(
                    SpaceKeyProject.key_id == key.id,
                    SpaceKeyProject.external_ref == brief.external_ref,
                )
            )
        ).scalar_one_or_none()
        if seen is not None:
            project = await session.get(Project, seen.project_id) if seen.project_id else None
            if project is None:
                raise GoneError("the project this reference made was deleted")
            return Created(project, False, await usage(session, auth))

    now_usage = await usage(session, auth)
    if now_usage.used >= now_usage.limit:
        raise QuotaExceededError(
            "this key used its projects for the month",
            limit=now_usage.limit,
            used=now_usage.used,
            resets_at=now_usage.resets_at.isoformat(),
        )
    plan = await entitlements.space_key_monthly_limit(actor.workspace_id)
    if plan.value is not None:
        start, end = month_window()
        total = (
            await session.execute(
                select(func.count()).where(
                    SpaceKeyProject.workspace_id == actor.workspace_id,
                    SpaceKeyProject.created_at >= start,
                    SpaceKeyProject.created_at < end,
                )
            )
        ).scalar_one()
        if total >= plan.value:
            raise QuotaExceededError(
                "this workspace used its projects through keys for the month",
                limit=plan.value,
                used=total,
                resets_at=end.isoformat(),
                upgradable=plan.upgradable,
            )

    project = await projects.create_project(
        session,
        actor,
        ProjectIn(
            title=brief.title,
            kind=ProjectKind.VIDEO,
            privacy=Privacy.PRIVATE,
            language=brief.locale,
            shoot_from=brief.date,
            note=space_brief.note(brief),
        ),
    )
    # the workspace's default checklists, as a project made in the app gets them
    await workspace_settings.apply_templates(session, actor, project.id)
    if brief.has_place:
        await projects.upsert_locations(
            session,
            actor,
            project.slug,
            [
                LocationIn(
                    name=brief.place_name or brief.title,
                    lat=brief.lat,
                    lon=brief.lon,
                    notes=space_brief.place_note(brief),
                )
            ],
        )
    ref = brief.external_ref or f"auto-{uuid.uuid4().hex}"
    session.add(
        SpaceKeyProject(
            workspace_id=actor.workspace_id, key_id=key.id, external_ref=ref, project_id=project.id
        )
    )
    await session.flush()
    audit(session, actor, "space_key.project_created", project.slug, key=key.prefix, ref=ref)
    return Created(project, True, await usage(session, auth))
