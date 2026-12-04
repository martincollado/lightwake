# SPDX-License-Identifier: AGPL-3.0-or-later
"""The extension points of ADR-046: small interfaces the base asks, never `if edition == ...`.

Contract for every implementation (Community here; `ee/` and `lightwake-cloud` elsewhere):

- The base only ever talks to these Protocols through `lightwake_domain.extensions.get_extensions()`.
- Methods are cheap and safe to call on every request. Anything slow (a licence check, a Stripe
  lookup) is cached by the implementation.
- Nothing here may raise for "no": answers are values (`False`, a limit, `None` for unlimited).
  The base turns an answer into the right domain error (`SeatLimitError`, `WorkspaceLimitError`).
- A seat is an owner or an editor. Viewers and clients are free and unlimited in every edition.
- Limits and capabilities (ADR-046) follow the seat pattern: the implementation answers a value
  (`Limit`, `Capability`), the base measures usage, compares and raises `EntitlementDeniedError`.
  Only additions are ever refused; what a workspace already has is never removed or blocked.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from typing import Protocol, runtime_checkable
import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.integrations import Origin
from lightwake_domain.persistence.models import Workspace

# Sign-in method ids (the values Better Auth uses for its providers, plus the enterprise ones).
GOOGLE = "google"
GITHUB = "github"
OIDC = "oidc"
MAGIC_LINK = "magic_link"
SAML = "saml"  # enterprise (ee/)
SCIM = "scim"  # enterprise (ee/): provisioning, not a login, but offered through the same point


# Capability ids the base asks `Entitlements.capability` about (ADR-046). Community allows them all.
MCP = "mcp"  # using the MCP server
ANIMATIC = "animatic"  # exporting the animatic (OpenTimelineIO and the Resolve package)


@dataclass(frozen=True)
class Limit:
    """A numeric allowance. `value` `None` is unlimited; `upgradable` says some plan or licence
    gives more, so a refusal may offer an upgrade."""

    value: int | None = None
    upgradable: bool = False


@dataclass(frozen=True)
class Capability:
    """Whether a capability is allowed, and whether a higher plan or licence would allow it."""

    allowed: bool = True
    upgradable: bool = False


UNLIMITED = Limit()
PERMITTED = Capability()


@dataclass(frozen=True)
class DeletionBlocker:
    """Why an account cannot be deleted yet. `code` is stable (the web words it); `workspace_id`
    names the workspace in the way, or is None when the reason is not about one."""

    code: str
    workspace_id: uuid.UUID | None = None


@runtime_checkable
class Edition(Protocol):
    """Which edition runs and its static limits."""

    @property
    def name(self) -> str:
        """Stable id: `community`, `enterprise` or `cloud`."""
        ...

    @property
    def max_workspaces(self) -> int | None:
        """Workspaces one instance may hold; `None` is unlimited."""
        ...

    @property
    def editor_seats(self) -> int | None:
        """Default editor seats (owners and editors) per workspace; `None` is unlimited."""
        ...

    @property
    def features(self) -> frozenset[str]:
        """Ids of the `ee` features the edition ships (empty in Community)."""
        ...


@runtime_checkable
class Entitlements(Protocol):
    """What a given workspace may do right now. Community answers from `Edition`; Enterprise from
    the licence; Cloud from the plan."""

    async def editor_seat_limit(self, workspace_id: uuid.UUID) -> int | None:
        """Editor seats (owners + editors) the workspace may hold; `None` is unlimited. Counting and
        refusing is the base's job (`SeatLimitError`): people already in are never removed."""
        ...

    async def allows(self, workspace_id: uuid.UUID, feature: str) -> bool:
        """Whether the workspace may use the `ee`/plan feature `feature`."""
        ...

    async def account_deletion_blockers(
        self, session: AsyncSession, user_id: str, owned_workspace_ids: Sequence[uuid.UUID]
    ) -> Sequence[DeletionBlocker]:
        """What the edition needs settled before `user_id` deletes their account: Cloud answers a
        workspace they own whose subscription would keep billing. `owned_workspace_ids` is EVERY
        workspace they own: those that would be deleted and also the co-owned ones they would only
        leave, because the one leaving may be who pays and the base cannot know. `session` is the
        OWNER-role one of the deletion (no workspace scope: filter by id); read only. The one
        question that is NOT answered "allowed" for a plugin that lacks it: the base then refuses
        the deletion (`billing_unchecked`), because guessing could leave somebody paying for
        nothing. The class registered must define it itself: an inherited one does not count."""
        ...

    # -- ADR-046. An older plugin may lack these three: the base then treats the answer as
    # unlimited / allowed (`services.entitlements`), so adding them never breaks an installed one.

    async def active_project_limit(self, workspace_id: uuid.UUID) -> Limit:
        """Active (not archived) projects the workspace may hold. The base counts them and refuses
        creating or reactivating one at the limit."""
        ...

    async def space_key_monthly_limit(self, workspace_id: uuid.UUID) -> Limit:
        """Projects per calendar month that ALL the space keys of the workspace may create together
        (a key's own quota can only be lower). The base counts them from the keys' ledger and
        refuses at the limit (`quota_exceeded`, HTTP 429)."""
        ...

    async def storage_limit_bytes(self, workspace_id: uuid.UUID) -> Limit:
        """Bytes of uploaded files the workspace may store. The base sums `assets.bytes` and refuses
        an upload that would pass it. Generated results and derived files are never refused."""
        ...

    async def capability(self, workspace_id: uuid.UUID, capability: str) -> Capability:
        """Whether the workspace may use `capability` (`MCP`, `ANIMATIC`). Unlike `allows`, which
        is opt-in for `ee`/plan features and answers `False` for anything unknown, the answer to a
        capability the implementation does not know is `PERMITTED`."""
        ...


@runtime_checkable
class AuthProviders(Protocol):
    """Which sign-in methods the instance offers (ids above). Whether one is *configured* (client
    id and secret present) stays the web app's business; this says whether it is *allowed*."""

    def methods(self) -> frozenset[str]: ...


@dataclass(frozen=True)
class AuditRecord:
    """One audited action, as handed to the sink."""

    workspace_id: uuid.UUID
    actor: str  # `<via>:<user_id>`, e.g. `web:abc`
    action: str  # dotted, e.g. `member.invited`
    target: str | None = None
    detail: Mapping[str, str] = field(default_factory=dict)
    at: datetime | None = None


@runtime_checkable
class AuditSink(Protocol):
    """Where audited actions go besides the `audit_log` rows. Called synchronously from the
    service that audits, before the transaction commits, so it must be fast and must not touch the
    session. A raising sink is logged and ignored: auditing never breaks a request."""

    def emit(self, record: AuditRecord) -> None: ...


@runtime_checkable
class WorkspaceProvisioning(Protocol):
    """Creating workspaces (phase B of ADR-002)."""

    async def create_workspace(
        self, session: AsyncSession, actor: Actor | None, name: str
    ) -> Workspace:
        """Creates and flushes a workspace, or says no.

        `actor` is who asks: their user id and their role in the workspace they act in, read from
        the membership row in this transaction (never from a cached actor). It lets an edition
        decide per person: Community only lets an owner create one, Cloud may cap how many an
        account holds. `None` is only the instance bootstrap, when the first sign-in finds no
        workspace at all and one is created for it (nobody is a member yet); every other caller
        passes a real actor.

        Raises `ForbiddenError` when the actor may not create workspaces and
        `WorkspaceLimitError` when the edition (or the account) may not hold another. The caller
        holds the instance bootstrap lock. Changed in ADR-046's contract (breaking for external
        implementations): before, the method received only `session` and `name`.

        Optional companion, not part of this protocol (an implementation without it still
        satisfies it): `async def can_create_workspace(session, actor: Actor) -> bool`, the same
        decision answered ahead of time without creating anything, so the web offers «Crear
        espacio» only when the `POST` would succeed. Implement it when the rule is per person
        (Cloud's plan); without it the base reads the instance cap `limit`, if any."""
        ...


#: What a support ticket is about, and where it is in its life. Stable ids, worded by the web.
SUPPORT_KINDS = ("problem", "idea", "question")
SUPPORT_STATUSES = ("new", "in_progress", "resolved")
#: who wrote a message: the person who opened the ticket, or the operator's staff
SUPPORT_SENDERS = ("user", "staff")


@dataclass(frozen=True)
class SupportContext:
    """Who opens a ticket and from where, frozen at that moment (a plan or a role that changes
    later does not rewrite what the ticket was about). Built by the base from the session, never
    from the request body, except `path`, the one thing only the client knows."""

    user_id: str
    workspace_id: uuid.UUID
    role: str
    edition: str
    locale: str
    path: str | None = None


@dataclass(frozen=True)
class SupportTicket:
    id: uuid.UUID
    kind: str
    subject: str
    status: str
    created_at: datetime
    #: when the thread last moved (the newest message), computed by the desk
    last_activity_at: datetime
    messages: int
    #: the newest message is staff's and the person has not opened the thread since
    unread: bool = False
    #: the first line of the first message, trimmed by the desk (the list shows it under the subject)
    preview: str = ""
    #: the studio page it was opened from, as frozen in the context (the thread shows it)
    path: str | None = None


@dataclass(frozen=True)
class SupportMessage:
    id: uuid.UUID
    sender: str  # one of SUPPORT_SENDERS
    body: str
    created_at: datetime


@dataclass(frozen=True)
class SupportThread:
    ticket: SupportTicket
    messages: Sequence[SupportMessage]


@runtime_checkable
class SupportDesk(Protocol):
    """Support tickets between a person and the instance's operator. The base owns the screens
    and the API; the desk owns the storage and whoever answers (Cloud: its operator console).

    Every call is about ONE person: `user_id` is the session's, set by the base, and a desk must
    only ever return that person's own tickets (a teammate in the same workspace never sees them).
    Validation (kinds, lengths) is done by the base before calling; status changes and staff
    replies are the desk's own business and have no method here. Community has no desk."""

    def available(self) -> bool:
        """Whether tickets can be opened here. Cheap; asked on every page that offers support."""
        ...

    async def open_ticket(
        self, context: SupportContext, kind: str, subject: str, body: str
    ) -> SupportTicket: ...

    async def my_tickets(self, user_id: str) -> Sequence[SupportTicket]:
        """Newest activity first."""
        ...

    async def thread(self, user_id: str, ticket_id: uuid.UUID) -> SupportThread | None:
        """The ticket and its messages, oldest first, or None when it is not this person's (never
        say which). Opening it counts as having read staff's replies."""
        ...

    async def reply(self, user_id: str, ticket_id: uuid.UUID, body: str) -> SupportMessage | None:
        """Adds the person's message (sender `user`); None when the ticket is not theirs. A reply
        to a resolved ticket reopens it (the desk decides how)."""
        ...

    # -- Optional companion (not part of the protocol; read by `services.support`):
    #
    # `async def forget(user_id: str) -> None`: the person deleted their account
    # (docs/account-deletion.md), so their tickets and messages must go. Called after the deletion
    # committed, best effort: an exception is logged (`support_forget_failed`) and never fails the
    # deletion, so the desk must also be able to prune on its own. Idempotent.


@dataclass(frozen=True)
class AIUsage:
    """One paid generation being approved (ADR-046), as the base hands it to the metering."""

    workspace_id: uuid.UUID
    #: Idempotency key, stable per generation (`generation:<id>`): charging it twice charges once.
    reference: str
    estimated_cost: Decimal
    cost_unit: str  # `USD` for today's providers
    #: `Origin.WORKSPACE`: the workspace's own key, never charged. `Origin.INSTANCE`: the instance
    #: serves the AI (Vertex, LiteLLM), so it may cost the workspace credits.
    origin: Origin
    provider: str
    kind: str
    #: The cost is already incurred (an assistant turn is metered once the model has answered, so
    #: `estimated_cost` is the real one). The metering must record it, not gate it: a refusal
    #: cannot undo a spent turn, so the base logs it and keeps the answer. Cloud may take the
    #: balance below zero and refuse the NEXT paid action instead.
    settled: bool = False
    #: Measured usage, for the metering's own ledger. All optional; a charge that is only an
    #: estimate (an approval) leaves them empty.
    model: str | None = None
    input_tokens: int | None = None
    output_tokens: int | None = None
    #: Who asked, as `<via>:<user id>` (the same text as `generations.approved_by`).
    actor: str | None = None


@dataclass(frozen=True)
class Charge:
    """The metering's answer. Refusing is a value (`allowed=False`), never an exception."""

    allowed: bool = True
    charged: int = 0  # whatever unit the implementation counts (Cloud: credits); 0 for Community
    #: Stable code when refused: `credits_insufficient` (default) or `credits_cap_reached`.
    code: str | None = None
    upgradable: bool = False


@runtime_checkable
class UsageMetering(Protocol):
    """Charges and gives back AI usage (ADR-046). Separate from `Entitlements` on purpose: those are
    cheap, cacheable questions with no side effects, while a charge writes, must be idempotent and
    has a way back. Community charges nothing."""

    async def charge(self, usage: AIUsage) -> Charge:
        """Called where a paid generation is approved, after the budget and the owner's policy and
        cap passed. Must be idempotent per `usage.reference`. A refusal for `Origin.WORKSPACE` is
        not enforced (an own key never costs and is never stopped). An exception is not swallowed:
        the approval fails, so a broken metering cannot hand out free AI."""
        ...

    async def refund(self, workspace_id: uuid.UUID, reference: str) -> None:
        """Gives back what `charge` took for `reference`: the generation was discarded after the
        approval, failed, or was part of a batch another charge refused. Idempotent, and a no-op for
        a reference that was never charged. **A refunded reference may be charged again** (a batch
        that was refused is approved later with the same `generation:<id>` references): a refund
        must not leave a "already charged" marker that makes the new charge free."""
        ...

    # -- Optional companions (not part of the protocol: an implementation without them still
    # satisfies it, and the base then behaves as Community). Read by `services.entitlements`.
    #
    # `async def gateway_key(workspace_id: uuid.UUID) -> str | None`: the LiteLLM virtual key the
    # instance-served AI of this workspace must use, or None for the instance's single key. Asked
    # before each unit of AI work (a generation run, an assistant turn), so cache it. An exception
    # is logged and the instance key is used.
    #
    # `async def settle(workspace_id: uuid.UUID, reference: str, actual_cost: Decimal,
    # cost_unit: str, request_id: str | None) -> None`: the real cost of a generation that `charge`
    # took at approval is now known (the gateway's `x-litellm-response-cost`, or the provider's
    # own figure). Called after the run completes, best effort; must be idempotent and a no-op
    # for a reference that was never charged or was refunded. `request_id` is the gateway's call
    # id, for reconciling with its spend logs.
    #
    # `async def revoke_gateway_key(workspace_id: uuid.UUID) -> bool`: the workspace was deleted
    # (account deletion), so its gateway virtual key must go. Called after the deletion committed,
    # best effort. Idempotent; True when nothing is left (revoked, or it never had a key), False
    # when the gateway refused and an edition-side prune must retry. An exception is logged
    # (`ai_gateway_revoke_failed`), False as `ai_gateway_revoke_pending`; neither fails the deletion.
