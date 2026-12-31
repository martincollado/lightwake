# SPDX-License-Identifier: AGPL-3.0-or-later
"""Shared helpers: scoped lookups (always by workspace), audit and slugs."""

from collections.abc import Generator, Iterable
from contextlib import contextmanager
from contextvars import ContextVar
from datetime import UTC, date, datetime
import json
import re
import unicodedata
import uuid
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
import structlog

from lightwake_domain import audit_events
from lightwake_domain.auth import Actor
from lightwake_domain.enums import PermitStatus, Role
from lightwake_domain.errors import NotFoundError, ValidationError
from lightwake_domain.extensions import AuditRecord, get_extensions
from lightwake_domain.persistence.models import (
    AuditEntry,
    Part,
    Permit,
    Project,
    Shot,
    VoiceBlock,
)
from lightwake_domain.services import access


def slugify(text: str) -> str:
    norm = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    slug = re.sub(r"[^a-z0-9]+", "-", norm.lower()).strip("-")
    return slug[:100] or "project"


def shot_code(part_order: int, shot_order: int) -> str:
    """The visible code is derived, never stored as a key (ADR-014)."""
    return f"{part_order}.{shot_order}"


def voice_code(order: int) -> str:
    return f"V{order}"


def parse_shot_code(code: str) -> tuple[int, int]:
    try:
        a, b = code.split(".")
        return int(a), int(b)
    except ValueError as exc:
        raise ValidationError("invalid shot code", code=code) from exc


async def get_project(
    session: AsyncSession, actor: Actor, ref: str | uuid.UUID, need: Role = Role.VIEWER
) -> Project:
    """By id or slug, inside the actor's workspace AND only if the actor sees the project
    (ADR-038): a project they are not a member of does not exist for them (`NotFoundError`).
    `need` is the effective role the call requires (min of workspace and project role): a write
    passes `Role.EDITOR`, so a project viewer is refused (`ForbiddenError`) even when their role in
    the workspace is editor."""
    actor.read()
    stmt = select(Project).where(Project.workspace_id == actor.workspace_id)
    try:
        pid = ref if isinstance(ref, uuid.UUID) else uuid.UUID(str(ref))
        stmt = stmt.where(Project.id == pid)
    except ValueError:
        stmt = stmt.where(Project.slug == str(ref))
    project = (await session.execute(stmt)).scalar_one_or_none()
    if project is None:
        raise NotFoundError("project not found", ref=str(ref))
    await access.require_project(session, actor, project.id, need)
    return project


async def get_part(session: AsyncSession, project: Project, order: int) -> Part:
    part = (
        await session.execute(
            select(Part).where(Part.project_id == project.id, Part.order == order)
        )
    ).scalar_one_or_none()
    if part is None:
        raise NotFoundError("part not found", order=order)
    return part


async def get_shot_by_code(session: AsyncSession, project: Project, code: str) -> Shot:
    p, o = parse_shot_code(code)
    shot = (
        await session.execute(
            select(Shot)
            .join(Part, Part.id == Shot.part_id)
            .where(Shot.project_id == project.id, Part.order == p, Shot.order == o)
        )
    ).scalar_one_or_none()
    if shot is None:
        raise NotFoundError("shot not found", code=code)
    return shot


async def shots_by_code(
    session: AsyncSession, project: Project, codes: list[str]
) -> dict[uuid.UUID, str]:
    """Shot id to code, in the order asked. The first code the project lacks fails the call."""
    rows = await session.execute(
        select(Part.order, Shot.order, Shot.id)
        .join(Shot, Shot.part_id == Part.id)
        .where(Shot.project_id == project.id)
    )
    by_position = {(part, order): shot_id for part, order, shot_id in rows}
    found: dict[uuid.UUID, str] = {}
    for code in codes:
        shot_id = by_position.get(parse_shot_code(code))
        if shot_id is None:
            raise NotFoundError("shot not found", code=code)
        if shot_id in found:  # «1.1» and «01.1»
            raise ValidationError("a shot is named twice", code=code)
        found[shot_id] = code
    return found


async def get_voice_block(session: AsyncSession, project: Project, code: str) -> VoiceBlock:
    try:
        order = int(code.lstrip("Vv"))
    except ValueError as exc:
        raise ValidationError("invalid voice block code", code=code) from exc
    block = (
        await session.execute(
            select(VoiceBlock).where(VoiceBlock.project_id == project.id, VoiceBlock.order == order)
        )
    ).scalar_one_or_none()
    if block is None:
        raise NotFoundError("voice block not found", code=code)
    return block


def audit(
    session: AsyncSession, actor: Actor, action: str, target: str | None = None, **detail: object
) -> None:
    """Writes the `audit_log` row and hands the same record to the edition's `AuditSink`
    (structlog in Community). The sink is called now, before commit; it never breaks the caller."""
    who = f"{actor.via}:{actor.user_id}"
    text = {k: str(v) for k, v in detail.items()}
    stored: dict[str, object] = dict(text)
    if actor.agent is not None:  # ADR-052: `actor` keeps its format, the agent rides in the detail
        agent = {
            "kind": actor.agent.kind,
            "client": actor.agent.client,
            "peer": actor.agent.peer_id,
        }
        stored["agent"] = agent
        text["agent"] = json.dumps(agent, separators=(",", ":"))
    session.add(
        AuditEntry(
            workspace_id=actor.workspace_id, actor=who, action=action, target=target, detail=stored
        )
    )
    # The platform trail (audit_events): same transaction, savepoint, never breaks the action.
    # An operator's action is NOT mirrored here: the edition that gives operators a door (Cloud)
    # records one `operator.*` event per write, with the operator and the request, and a second
    # row for the same write would be a duplicate.
    if actor.via != "operator":
        try:
            audit_events.queue(session, audit_events.event_for_actor(actor, action, target, stored))
        except Exception:
            structlog.get_logger(__name__).exception("audit_event_failed", action=action)
    try:
        get_extensions().audit.emit(
            AuditRecord(
                workspace_id=actor.workspace_id,
                actor=who,
                action=action,
                target=target,
                detail=text,
            )
        )
    except Exception:
        structlog.get_logger(__name__).exception("audit_sink_failed", action=action)


_QUIET: ContextVar[bool] = ContextVar("lightwake_audit_quiet", default=False)

#: How many ids a one-row summary of a batch keeps (the detail is a string, the row stays small).
SUMMARY_IDS = 5


@contextmanager
def quiet_audit() -> Generator[None]:
    """Inside this block `record` writes nothing. A service that calls other audited services
    (accepting a proposal, restoring a snapshot) writes ONE entry of its own, not a burst."""
    token = _QUIET.set(True)
    try:
        yield
    finally:
        _QUIET.reset(token)


def record(
    session: AsyncSession, actor: Actor, action: str, target: str | None = None, **detail: object
) -> None:
    """`audit` for the batch writes that a caller may nest: skipped under `quiet_audit`."""
    if not _QUIET.get():
        audit(session, actor, action, target, **detail)


def summary_ids(ids: Iterable[object]) -> str:
    """The first few ids joined, for an audit detail (the count says the rest)."""
    return ",".join(str(i) for i in list(ids)[:SUMMARY_IDS])


def project_today(project: Project) -> date:
    """Today where the project is shot; UTC if its zone name is not a known one."""
    try:
        return datetime.now(ZoneInfo(project.timezone)).date()
    except ZoneInfoNotFoundError, ValueError:
        return datetime.now(UTC).date()


def stamp_requested_on(
    project: Project, permit: Permit, previous: str | None, sent: Iterable[str]
) -> None:
    """The `requested_on` rule, after a write that sent the fields `sent` to `permit` (whose status
    was `previous`; None for a new one). A date sent explicitly always wins. Otherwise moving to
    `requested` with none stored stamps today, and moving back to `not_requested` clears it."""
    fields = set(sent)
    if "requested_on" in fields or "status" not in fields or permit.status == previous:
        return
    if permit.status == PermitStatus.REQUESTED:
        permit.requested_on = permit.requested_on or project_today(project)
    elif permit.status == PermitStatus.NOT_REQUESTED:
        permit.requested_on = None
