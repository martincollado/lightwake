# SPDX-License-Identifier: AGPL-3.0-or-later
"""The Community edition (AGPL): one workspace, up to 5 editor seats, OIDC included."""

from collections.abc import Sequence
from datetime import UTC, datetime
import os
import uuid

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession
import structlog

from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError, SupportUnavailableError, WorkspaceLimitError
from lightwake_domain.extensions.protocols import (
    GITHUB,
    GOOGLE,
    MAGIC_LINK,
    OIDC,
    PERMITTED,
    UNLIMITED,
    AIUsage,
    AuditRecord,
    Capability,
    Charge,
    DeletionBlocker,
    Edition,
    Limit,
    SupportContext,
    SupportMessage,
    SupportThread,
    SupportTicket,
)
from lightwake_domain.persistence.models import Workspace

#: Editor seats (owner + editors) of the Community edition (ADR-046).
COMMUNITY_EDITOR_SEATS = 5

_audit_log = structlog.get_logger("lightwake.audit")


class CommunityEdition:
    name = "community"
    max_workspaces: int | None = 1
    editor_seats: int | None = COMMUNITY_EDITOR_SEATS
    features: frozenset[str] = frozenset()


class UnlimitedEntitlements:
    """The newer questions of `Entitlements`, answered "no limit, everything allowed". An edition
    that does not limit projects, storage or capabilities (Community, Enterprise today) inherits
    this and keeps its own seats and `allows`."""

    async def active_project_limit(self, workspace_id: uuid.UUID) -> Limit:
        return UNLIMITED

    async def space_key_monthly_limit(self, workspace_id: uuid.UUID) -> Limit:
        return UNLIMITED

    async def storage_limit_bytes(self, workspace_id: uuid.UUID) -> Limit:
        return UNLIMITED

    async def capability(self, workspace_id: uuid.UUID, capability: str) -> Capability:
        return PERMITTED


class CommunityEntitlements(UnlimitedEntitlements):
    """Answers from the edition in force at call time, so a plugin may replace only `edition`."""

    def __init__(self, edition: Edition) -> None:
        self._edition = edition

    async def editor_seat_limit(self, workspace_id: uuid.UUID) -> int | None:
        return self._edition.editor_seats

    async def allows(self, workspace_id: uuid.UUID, feature: str) -> bool:
        return feature in self._edition.features

    async def account_deletion_blockers(
        self, session: AsyncSession, user_id: str, owned_workspace_ids: Sequence[uuid.UUID]
    ) -> Sequence[DeletionBlocker]:
        return ()  # nothing is billed. A subclass has to answer for itself (services.entitlements)


class CommunityUsageMetering:
    """Community charges nothing: no credits, no plans."""

    async def charge(self, usage: AIUsage) -> Charge:
        return Charge()

    async def refund(self, workspace_id: uuid.UUID, reference: str) -> None:
        return None


class CommunityAuthProviders:
    """Google, GitHub, generic OIDC and magic link. SAML and SCIM are `ee/`."""

    def methods(self) -> frozenset[str]:
        return frozenset({GOOGLE, GITHUB, OIDC, MAGIC_LINK})


class StructlogAuditSink:
    """Audit to the structured log (JSON in production); the `audit_log` rows are untouched."""

    def emit(self, record: AuditRecord) -> None:
        _audit_log.info(
            "audit",
            workspace_id=str(record.workspace_id),
            actor=record.actor,
            action=record.action,
            target=record.target,
            detail=dict(record.detail),
            at=(record.at or datetime.now(UTC)).isoformat(),
        )


#: Optional operator cap on the workspaces one instance holds, read once when the registry is built.
#: It can only lower the edition's own limit (Community: 1); empty or unset keeps the edition's.
ENV_MAX_WORKSPACES = "MAX_WORKSPACES"


def _configured_max_workspaces() -> int | None:
    raw = os.environ.get(ENV_MAX_WORKSPACES, "").strip()
    if not raw:
        return None
    try:
        value = int(raw)
    except ValueError:
        value = 0
    if value < 1:  # a typo must not silently lift (or zero) a limit
        raise ValueError(f"{ENV_MAX_WORKSPACES} must be a whole number of 1 or more, got {raw!r}")
    return value


class SingleWorkspaceProvisioning:
    """Workspaces of an instance under the edition's limit (phase A of ADR-002: one).

    Community's rule: only an owner creates a workspace, and the instance never holds more than
    the edition allows (`Edition.max_workspaces`) or the operator's `MAX_WORKSPACES`, whichever is
    lower. Without `MAX_WORKSPACES` that is exactly the edition's limit.
    """

    def __init__(self, edition: Edition, max_workspaces: int | None = None) -> None:
        self._edition = edition
        self._configured = (
            max_workspaces if max_workspaces is not None else _configured_max_workspaces()
        )

    @property
    def limit(self) -> int | None:
        limits = [n for n in (self._edition.max_workspaces, self._configured) if n is not None]
        return min(limits) if limits else None

    async def create_workspace(
        self, session: AsyncSession, actor: Actor | None, name: str
    ) -> Workspace:
        if actor is not None and actor.role != Role.OWNER:
            raise ForbiddenError("only an owner can create a workspace")
        existing = (await session.execute(select(func.count()).select_from(Workspace))).scalar_one()
        if actor is None and existing:  # only the instance bootstrap has nobody asking
            raise ForbiddenError("a workspace needs someone to ask for it")
        limit = self.limit
        if limit is not None and existing >= limit:
            detail = "a single workspace" if limit == 1 else f"{limit} workspaces"
            raise WorkspaceLimitError(f"this instance holds {detail}", limit=limit)
        ws = Workspace(name=name)
        session.add(ws)
        await session.flush()
        return ws


class NoSupportDesk:
    """Community: no desk. The web shows the instance's `CONTACT_EMAIL` (its own setting, when set)
    instead of the ticket form, and the API answers 409 `support_unavailable` before ever calling
    the methods below."""

    def available(self) -> bool:
        return False

    async def open_ticket(
        self, context: SupportContext, kind: str, subject: str, body: str
    ) -> SupportTicket:
        raise SupportUnavailableError("this instance has no support desk")

    async def my_tickets(self, user_id: str) -> Sequence[SupportTicket]:
        return ()

    async def thread(self, user_id: str, ticket_id: uuid.UUID) -> SupportThread | None:
        return None

    async def reply(self, user_id: str, ticket_id: uuid.UUID, body: str) -> SupportMessage | None:
        raise SupportUnavailableError("this instance has no support desk")
