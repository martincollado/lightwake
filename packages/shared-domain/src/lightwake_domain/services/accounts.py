# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person deletes their own account (docs/account-deletion.md).

Everything here runs as the OWNER role, which bypasses row-level security, because a person's data
lives in several workspaces. So the rule of this module: **every statement is filtered by the
person's user id, by their member ids, by their email addresses, or by the id of a workspace that
goes with them**. Nothing is selected "for the current workspace": there is none.

What happens to each workspace the person belongs to:

- sole owner and other people in it: the deletion is refused (`sole_owner`) until somebody else
  is made an owner or the others are removed;
- sole owner and nobody else: the workspace goes with the account, everything in it included
  (its files through `storage_purges`, which the worker empties);
- anything else: they leave it. What they made there belongs to the workspace and stays, without
  their name.

`USER_COLUMNS` is the inventory of every column that says who a person is; a test reads the ORM
metadata and fails when a new one is not in it.
"""

from collections.abc import Collection
from dataclasses import dataclass, field
import re
from typing import Any
import uuid

from sqlalchemy import Text, and_, cast, delete, func, literal, or_, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession
import structlog

from lightwake_domain import audit_events
from lightwake_domain.enums import Role
from lightwake_domain.errors import (
    AccountDeletionBlockedError,
    ConfirmationMismatchError,
    NotFoundError,
)
from lightwake_domain.persistence.models import (
    AssistantThread,
    AuditEntry,
    AuditEvent,
    AuthUser,
    AuthVerification,
    CaptureReceipt,
    CineNote,
    CineNoteChunk,
    Comment,
    CommentThread,
    Invitation,
    Job,
    Member,
    Notification,
    ScimUser,
    StoragePurge,
    Workspace,
)
from lightwake_domain.services import access, comments, entitlements, mail_outbox, support
from lightwake_domain.services.workspaces import lock_memberships

_log = structlog.get_logger("lightwake.accounts")

#: what takes the place of a deleted person's email where a record must stay
REDACTED = "[deleted account]"

#: How each column that points at a person is dealt with:
#: - `cascade`: a foreign key removes the row with the login or the membership;
#: - `set_null`: a foreign key empties the column and the row stays;
#: - `delete`: no foreign key, so this module deletes the rows;
#: - `scrub`: a record that stays, from which the address or name is removed here;
#: - `keep`: an opaque id (`web:<user id>`) that names nobody once the login is gone.
USER_COLUMNS: dict[str, str] = {
    # the login itself and what hangs from it
    "user.email": "delete",
    "session.userId": "cascade",
    "account.userId": "cascade",
    "members.user_id": "cascade",
    "members.email": "cascade",
    "mcp_tokens.user_id": "cascade",
    "space_keys.user_id": "cascade",
    "mcp_oauth_grants.user_id": "cascade",
    "mcp_oauth_codes.user_id": "cascade",
    # hanging from the membership
    "team_members.member_id": "cascade",
    "project_members.member_id": "cascade",
    "notification_prefs.member_id": "cascade",
    "places.owner_member_id": "cascade",
    "notifications.recipient": "cascade",
    "comments.author": "set_null",
    "comments.mentions": "scrub",
    "comments.author_name": "scrub",
    "comment_threads.created_by": "set_null",
    "comment_threads.created_by_name": "scrub",
    "comment_threads.resolved_by": "set_null",
    "comment_threads.resolved_by_name": "scrub",
    "project_briefs.updated_by": "set_null",
    "provider_keys.terms_accepted_by": "set_null",
    # private to the person, with no foreign key
    "assistant_threads.user_id": "delete",
    "cine_notes.user_id": "delete",
    "cine_note_chunks.user_id": "delete",
    "capture_receipts.user_id": "delete",
    "invitations.email": "delete",
    # the identity provider's copy of the person (Enterprise SCIM), found by email, in every workspace
    "scim_users.user_name": "delete",
    "scim_users.display_name": "delete",
    "scim_users.given_name": "delete",
    "scim_users.family_name": "delete",
    # records of a workspace
    "audit_log.actor": "keep",
    # the platform audit trail (owner role only): what the person did is deleted with them
    "audit_events.actor_id": "delete",
    "generations.approved_by": "keep",
    "proposals.created_by": "keep",
    "client_shares.created_by": "keep",
    "gear_models.accepted_by": "keep",
}

#: a mention as comments store it, for one member id. Wider than the mentions the app accepts
#: (120): a body may hold a longer name, and a member's is up to 200
_LABEL = r"@\[[^\]\n]+\]\({id}\)"


@dataclass(frozen=True)
class WorkspaceRef:
    id: uuid.UUID
    name: str


@dataclass(frozen=True)
class Blocker:
    code: str
    workspace_id: uuid.UUID | None = None
    workspace_name: str | None = None

    def as_dict(self) -> dict[str, str | None]:
        return {
            "code": self.code,
            "workspace_id": str(self.workspace_id) if self.workspace_id else None,
            "workspace_name": self.workspace_name,
        }


@dataclass
class DeletionPlan:
    email: str
    name: str = ""
    blockers: list[Blocker] = field(default_factory=list)
    #: workspaces that go with the account
    deletes: list[WorkspaceRef] = field(default_factory=list)
    #: workspaces the person only leaves
    leaves: list[WorkspaceRef] = field(default_factory=list)
    memberships: list[Member] = field(default_factory=list)

    def staying(self) -> list[Member]:
        """Their memberships in the workspaces that go on without them."""
        left = {ref.id for ref in self.leaves}
        return [m for m in self.memberships if m.workspace_id in left]

    def blocker_list(self) -> list[dict[str, str | None]]:
        return [b.as_dict() for b in self.blockers]


async def deletion_plan(session: AsyncSession, user_id: str, *, lock: bool = False) -> DeletionPlan:
    """What deleting this account would do. With `lock` the memberships involved are held until
    commit, so what is decided here is still true when it is done. Owner-role session."""
    user = await session.get(AuthUser, user_id, with_for_update=lock)
    if user is None:
        raise NotFoundError("account not found")
    mine = list(
        (
            await session.execute(
                select(Member)
                .where(Member.user_id == user_id)
                .order_by(Member.created_at)
                # asked twice by a deletion: the second time, under the lock, reads the rows anew
                .execution_options(populate_existing=True)
            )
        ).scalars()
    )
    plan = DeletionPlan(email=user.email, name=user.name, memberships=mine)
    ids = [m.workspace_id for m in mine]
    names: dict[uuid.UUID, str] = {}
    people: dict[uuid.UUID, list[tuple[str, str]]] = {}
    if ids:
        names = dict(
            (
                await session.execute(
                    select(Workspace.id, Workspace.name).where(Workspace.id.in_(ids))
                )
            ).all()
        )
        rows = select(Member.workspace_id, Member.user_id, Member.role).where(
            Member.workspace_id.in_(ids)
        )
        if lock:
            rows = rows.with_for_update()
        for workspace_id, other, role in (await session.execute(rows)).all():
            if other != user_id:
                people.setdefault(workspace_id, []).append((other, role))

    owned: list[uuid.UUID] = []
    for member in mine:
        ref = WorkspaceRef(member.workspace_id, names.get(member.workspace_id, ""))
        others = people.get(member.workspace_id, [])
        if member.role == Role.OWNER:
            owned.append(ref.id)
        if member.role != Role.OWNER or any(role == Role.OWNER for _, role in others):
            plan.leaves.append(ref)
        elif others:
            plan.blockers.append(Blocker("sole_owner", ref.id, ref.name))
        else:
            plan.deletes.append(ref)

    if plan.deletes:
        # The instance's first workspace is where the instance API key, allowed domains and the
        # first sign-in land (ADR-002). Deleting it while others exist would hand all of that to
        # whichever workspace is next, which is somebody else's: the operator settles it by hand.
        instance = (
            await session.execute(
                select(Workspace.id).order_by(Workspace.created_at, Workspace.id).limit(1)
            )
        ).scalar_one()
        total = (await session.execute(select(func.count()).select_from(Workspace))).scalar_one()
        for ref in plan.deletes:
            if ref.id == instance and total > len(plan.deletes):
                plan.blockers.append(Blocker("instance_workspace", ref.id, ref.name))

    for found in await entitlements.account_deletion_blockers(session, user_id, owned):
        plan.blockers.append(Blocker(found.code, found.workspace_id, names.get(found.workspace_id)))
    return plan


#: taken only by account deletions, so two of them never wait for each other's rows
_DELETION_LOCK = "lightwake:account-deletion"


def _addresses(plan: DeletionPlan) -> set[str]:
    found = {plan.email.strip().lower()} | {m.email.strip().lower() for m in plan.memberships}
    return found - {""}


def _require_allowed(plan: DeletionPlan, confirm_email: str) -> None:
    if confirm_email.strip().lower() != plan.email.strip().lower():
        raise ConfirmationMismatchError("type the email address of your account to confirm")
    if plan.blockers:
        raise AccountDeletionBlockedError(
            "something has to be settled before this account can be deleted", plan.blocker_list()
        )


async def delete_account(session: AsyncSession, user_id: str, confirm_email: str) -> DeletionPlan:
    """Deletes the account in one transaction (the caller's): all of it or none. `confirm_email`
    is what the person typed. Owner-role session; the caller drops its cached actors after the
    commit. Raises `ConfirmationMismatchError` or `AccountDeletionBlockedError`."""
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": _DELETION_LOCK}
    )
    # Asked first without the membership lock, so a wrong email or a blocker costs nothing more,
    # and so whatever has to look through a whole table or a whole workspace happens BEFORE that
    # lock, which holds back every join and role change of the instance. What is written here
    # (audit rows, comments, notifications, queued mail, sign-in links, private rows) is not
    # updated or deleted by anybody holding that lock, so nobody can wait for these rows while we wait for it. Invitations are
    # (accepting one writes its row), so here they are only found. A refusal below rolls all of
    # it back. A row made between this and the commit is not seen, as one made just after.
    early = await deletion_plan(session, user_id)
    _require_allowed(early, confirm_email)
    seen_emails = _addresses(early)
    await _redact_audit(session, seen_emails)
    for member in early.staying():
        await _scrub_workspace(session, member, _names(early, member))
    await _delete_sign_in_links(session, seen_emails)
    await _delete_private_rows(session, user_id)
    invitations = await _find_invitations(session, seen_emails)

    await lock_memberships(session)  # no join, demotion or new workspace while we decide
    plan = await deletion_plan(session, user_id, lock=True)
    _require_allowed(plan, confirm_email)

    # what changed while we waited for the lock (normally nothing)
    searched = {m.id for m in early.staying()}
    for member in plan.staying():
        if member.id not in searched:
            await _scrub_workspace(session, member, _names(plan, member))
    if new_emails := _addresses(plan) - seen_emails:
        await _redact_audit(session, new_emails)
        await _delete_sign_in_links(session, new_emails)
        invitations += await _find_invitations(session, new_emails)

    gone = {ref.id for ref in plan.deletes}
    for member in plan.memberships:
        # at commit: live sockets close and every API replica forgets its cached actors
        await access.access_changed(session, member.workspace_id, member.id, None)

    await _delete_invitations(session, invitations)
    await _delete_scim_users(session, _addresses(plan))

    for ref in plan.deletes:
        session.add(StoragePurge(purged_workspace_id=ref.id))
        await session.execute(delete(Workspace).where(Workspace.id == ref.id))
    await session.flush()
    # sessions, linked sign-ins, memberships, personal tokens and OAuth grants go by cascade
    await session.execute(delete(AuthUser).where(AuthUser.id == user_id))
    await _record_deleted(session, plan)
    _log.info(
        "account.deleted",
        user_id=user_id,
        workspaces_deleted=[str(w) for w in gone],
        workspaces_left=len(plan.leaves),
    )
    return plan


async def _record_deleted(session: AsyncSession, plan: DeletionPlan) -> None:
    """ONE `security/account.deleted` event, written AFTER the person's own events went and kept for
    the retention period without personal data: the actor is the email's keyed fingerprint, no
    address, no network data. It lets the operator see a deleted person coming back. Without the
    server key (a dev instance) there is nothing safe to write, so nothing is."""
    try:
        who = audit_events.email_fingerprint(plan.email)
    except audit_events.FingerprintKeyMissingError:
        return
    await audit_events.record_in_tx(
        session,
        "account.deleted",
        category="security",
        actor_type="user",
        actor_id=who,
        request=audit_events.RequestInfo(),
        metadata={"workspaces_count": len(plan.memberships)},
    )


async def forget_after_deletion(user_id: str, deleted_workspace_ids: Collection[uuid.UUID]) -> None:
    """What follows a COMMITTED `delete_account` (never inside its transaction): the deleted
    workspaces' gateway keys are revoked and the support desk forgets the person. Best effort, it
    never raises. The route of `DELETE /v1/me` and the operator's entry point both call it; the
    caller still drops its own cached actors."""
    await entitlements.revoke_gateway_keys(deleted_workspace_ids)
    await support.forget_person(user_id)


async def _delete_private_rows(session: AsyncSession, user_id: str) -> None:
    """What is the person's own in any workspace and has no foreign key to them. Their chats with
    the assistant and their private notes go; messages and chunks follow by cascade."""
    await session.execute(delete(AssistantThread).where(AssistantThread.user_id == user_id))
    await session.execute(delete(CineNoteChunk).where(CineNoteChunk.user_id == user_id))
    await session.execute(delete(CineNote).where(CineNote.user_id == user_id))
    await session.execute(delete(CaptureReceipt).where(CaptureReceipt.user_id == user_id))
    # the platform audit trail (`audit_events`): the events they caused (actor_id is their id)
    await session.execute(delete(AuditEvent).where(AuditEvent.actor_id == user_id))


#: (invitation id, workspace id)
_Invited = list[tuple[uuid.UUID, uuid.UUID]]


async def _find_invitations(session: AsyncSession, emails: Collection[str]) -> _Invited:
    """Invitations addressed to them, accepted or not. In EVERY workspace on purpose: most are in
    ones they never joined, and each holds their address. Reads only: it scans the table."""
    rows = await session.execute(
        select(Invitation.id, Invitation.workspace_id).where(
            func.lower(Invitation.email).in_(emails)
        )
    )
    return [(i, w) for i, w in rows.all()]


async def _delete_scim_users(session: AsyncSession, emails: Collection[str]) -> None:
    """The identity provider's rows for them (`scim_users`: email, display name, names), in every
    workspace: their id is only meaningful to the IdP, which will see a 404 for it."""
    if emails:
        await session.execute(
            delete(ScimUser).where(func.lower(ScimUser.user_name).in_(list(emails)))
        )


async def _delete_invitations(session: AsyncSession, found: _Invited) -> None:
    """Deletes them and any mail of one still queued, by id. Under the membership lock:
    accepting one takes that lock and then writes the row."""
    if not found:
        return
    await session.execute(
        delete(Job).where(
            Job.workspace_id.in_({w for _, w in found}),
            Job.kind == mail_outbox.KIND,
            Job.payload["key"].astext.in_([f"invitation:{i}" for i, _ in found]),
        )
    )
    await session.execute(delete(Invitation).where(Invitation.id.in_([i for i, _ in found])))


def _names(plan: DeletionPlan, member: Member) -> set[str]:
    """What an export may have called them: their name here or on the account, or, for a member
    without a name, the part of the address before the @ (`notifications.display_name`)."""
    found = {plan.name, member.name or member.email.split("@", 1)[0]}
    return {n.strip().lower() for n in found} - {""}


async def _scrub_workspace(session: AsyncSession, member: Member, names: set[str]) -> None:
    """Takes the person out of what stays in a workspace they leave. Before their membership
    goes: it is found through the member id, which the cascade then empties."""
    await _delete_notification_mail(session, member)
    await _unname_mentions(session, member.workspace_id, member.id)
    await _unname_imports(session, member, names)


async def _delete_notification_mail(session: AsyncSession, member: Member) -> None:
    """Mail of their notifications, queued or done (a refused one keeps the address in its
    result). The notifications themselves go with the membership."""
    keys = select(literal("notification:").concat(cast(Notification.id, Text))).where(
        Notification.recipient == member.id
    )
    await session.execute(
        delete(Job).where(
            Job.workspace_id == member.workspace_id,
            Job.kind == mail_outbox.KIND,
            Job.payload["key"].astext.in_(keys),
        )
    )


async def _unname_imports(session: AsyncSession, member: Member, names: set[str]) -> None:
    """Names kept as text. An imported project writes them for whoever was not a member then,
    with no id: one is theirs when it reads exactly as one of their names."""
    for model, link, label in (
        (Comment, Comment.author, Comment.author_name),
        (CommentThread, CommentThread.created_by, CommentThread.created_by_name),
        (CommentThread, CommentThread.resolved_by, CommentThread.resolved_by_name),
    ):
        await session.execute(
            update(model)
            .where(
                model.workspace_id == member.workspace_id,
                label.is_not(None),
                or_(
                    link == member.id,
                    and_(link.is_(None), func.lower(func.btrim(label)).in_(names)),
                ),
            )
            # keeps updated_at: nobody edited the comment
            .values({label: None, model.updated_at: model.updated_at})
        )


async def _delete_sign_in_links(session: AsyncSession, emails: Collection[str]) -> None:
    for email in emails:
        await session.execute(
            delete(AuthVerification).where(
                or_(
                    func.lower(AuthVerification.identifier) == email,
                    # quoted: `a@x.org` must not match `ba@x.org`
                    func.strpos(func.lower(AuthVerification.value), f'"{email}"') > 0,
                )
            )
        )


def _address(email: str) -> re.Pattern[str]:
    """The address as a whole one: never as the tail or the head of somebody else's."""
    return re.compile(rf"(?<![\w.+-]){re.escape(email)}(?![\w-]|\.\w)", re.IGNORECASE)


def _redacted(value: Any, patterns: list[re.Pattern[str]]) -> Any:
    if isinstance(value, str):
        for pattern in patterns:
            value = pattern.sub(REDACTED, value)
        return value
    if isinstance(value, list):
        return [_redacted(v, patterns) for v in value]
    if isinstance(value, dict):
        return {k: _redacted(v, patterns) for k, v in value.items()}
    return value


async def _redact_audit(session: AsyncSession, emails: Collection[str]) -> None:
    """The audit trail stays (it is the workspace's), without the address. In EVERY workspace on
    purpose: it also names people who left one, and people who were only invited to it, so the
    current memberships do not say where the address is. It scans the table, which is why the
    caller runs it before taking the membership lock."""
    patterns = [_address(e) for e in emails]
    mentioned = [
        cond
        for email in emails
        for cond in (
            func.strpos(func.lower(func.coalesce(AuditEntry.target, "")), email) > 0,
            func.strpos(func.lower(cast(AuditEntry.detail, Text)), email) > 0,
        )
    ]
    if not mentioned:
        return
    for entry in (await session.execute(select(AuditEntry).where(or_(*mentioned)))).scalars():
        if entry.target is not None:
            entry.target = _redacted(entry.target, patterns)[:120]
        entry.detail = _redacted(entry.detail or {}, patterns)
    await session.flush()


async def _unname_mentions(
    session: AsyncSession, workspace_id: uuid.UUID, member_id: uuid.UUID
) -> None:
    """Other people's comments write a mention as `@[Name](member id)`: the name goes too, and
    from the excerpt that notifications of those comments keep."""
    label = re.compile(_LABEL.format(id=re.escape(str(member_id))), re.IGNORECASE)
    rows = await session.execute(
        select(Comment).where(
            Comment.workspace_id == workspace_id,
            or_(
                Comment.mentions.contains([member_id]),
                func.strpos(func.lower(Comment.body), str(member_id)) > 0,
            ),
        )
    )
    changed: dict[str, str] = {}
    for comment in rows.scalars():
        comment.body = label.sub("@—", comment.body)
        comment.mentions = [m for m in (comment.mentions or []) if m != member_id]
        changed[str(comment.id)] = comments.plain_text(comment.body)[:200]
    if changed:
        told = await session.execute(
            select(Notification).where(
                Notification.workspace_id == workspace_id,
                Notification.payload["comment_id"].astext.in_(list(changed)),
            )
        )
        for notification in told.scalars():
            excerpt = changed[notification.payload["comment_id"]]
            notification.payload = {**notification.payload, "excerpt": excerpt}
    await session.flush()
