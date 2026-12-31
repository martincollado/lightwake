# SPDX-License-Identifier: AGPL-3.0-or-later
"""A person's own data, for a GDPR access or portability request (ADR-055).

`export_personal_data` runs as the OWNER role (it reads across workspaces) and every statement is
filtered by the person's user id, their member ids or their email addresses, like the account
deletion it mirrors. It never dumps a row: each section names its columns, so a secret (a token
hash, a salt, a session token, a provider token, a password) cannot leak by being added to a table.
What is NOT the person's: other people's emails and names, other people's comments (one that
mentions them is listed in `mentioned_in` by id and date, its text is not copied), the operator's suspension reason (ADR-054 §4),
and everything derived (embeddings, queued jobs).

`COVERAGE` answers, for every COLUMN of `accounts.USER_COLUMNS`, which section of the export holds
it, or why it is left out. A test fails when the inventory gains a column that is in neither, so
a new column on a table that is already exported is caught too.
"""

from datetime import date, datetime
from decimal import Decimal
import re
from typing import Any
import uuid

from sqlalchemy import func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.errors import NotFoundError
from lightwake_domain.persistence.cine_models import CineNote
from lightwake_domain.persistence.models import (
    AssistantMessage,
    AssistantThread,
    AuditEntry,
    AuditEvent,
    AuthAccount,
    AuthSession,
    AuthUser,
    CaptureReceipt,
    ClientShare,
    Comment,
    CommentThread,
    GearModel,
    Generation,
    Invitation,
    McpToken,
    Member,
    Notification,
    NotificationPref,
    Place,
    Project,
    ProjectBrief,
    ProjectMember,
    Proposal,
    ScimUser,
    SpaceKey,
    Team,
    TeamMember,
    Workspace,
)
from lightwake_domain.persistence.oauth_models import McpOAuthClient, McpOAuthGrant

FORMAT = 1

#: every key of `accounts.USER_COLUMNS` -> the export section that holds it, or `omitted: <why>`
COVERAGE: dict[str, str] = {
    "user.email": "account",
    "session.userId": "sessions",
    "account.userId": "linked_sign_ins",
    "members.user_id": "memberships",
    "members.email": "memberships",
    "mcp_tokens.user_id": "mcp_tokens",
    "space_keys.user_id": "space_keys",
    "mcp_oauth_grants.user_id": "oauth_grants",
    "mcp_oauth_codes.user_id": "omitted: single-use sign-in codes that expire in minutes; secrets, no content",
    "team_members.member_id": "teams",
    "project_members.member_id": "project_access",
    "notification_prefs.member_id": "notification_prefs",
    "places.owner_member_id": "places",
    "notifications.recipient": "notifications",
    "comments.author": "comments",
    "comments.mentions": "mentioned_in",
    "comments.author_name": "omitted: a name kept as text for an author who was not a member (project imports), so it is on rows that are not linked to the account",
    "comment_threads.created_by": "comment_threads",
    "comment_threads.created_by_name": "omitted: a name kept as text for somebody who was not a member (project imports), not linked to the account",
    "comment_threads.resolved_by": "comment_threads",
    "comment_threads.resolved_by_name": "omitted: a name kept as text for somebody who was not a member (project imports), not linked to the account",
    "project_briefs.updated_by": "briefs_edited",
    "provider_keys.terms_accepted_by": "omitted: who accepted the liability notice for a workspace key; the key belongs to the workspace, the person is cleared on deletion and the version and date stay",
    "assistant_threads.user_id": "assistant_chats",
    "cine_notes.user_id": "private_notes",
    "cine_note_chunks.user_id": "omitted: search embeddings derived from private_notes, which hold the text",
    "capture_receipts.user_id": "capture_receipts",
    "invitations.email": "invitations",
    "scim_users.user_name": "identity_provider_records",
    "scim_users.display_name": "identity_provider_records",
    "scim_users.given_name": "identity_provider_records",
    "scim_users.family_name": "identity_provider_records",
    "audit_log.actor": "actions",
    "audit_events.actor_id": "audit_events",
    "generations.approved_by": "generations_approved",
    "proposals.created_by": "proposals",
    "client_shares.created_by": "client_shares",
    "gear_models.accepted_by": "gear_models_accepted",
}

#: the keys of a notification's payload that are the person's own business; the rest (an excerpt
#: of somebody else's comment, who asked, who answered) names other people
_NOTIFICATION_KEYS = (
    # notices an operator or the support desk wrote to the person
    "title",
    "body",
    "subject",
    "severity",
    "href",
    "ticket_id",
    "generation_id",
    "generation_kind",
    "label",
    "cost",
    "unit",
    "status",
    "project_title",
    "thread_id",
    "comment_id",
)
_MENTION = re.compile(r"@\[[^\]\n]+\]\([0-9a-fA-F-]{36}\)")


def _v(value: Any) -> Any:
    """JSON-serialisable: dates as ISO text, numbers as text (no float rounding), ids as text."""
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if isinstance(value, (Decimal, uuid.UUID)):
        return str(value)
    if isinstance(value, (list, tuple, set)):
        return [_v(i) for i in value]
    if isinstance(value, dict):
        return {str(k): _v(i) for k, i in value.items()}
    return value


def _row(obj: object, **columns: str) -> dict[str, Any]:
    """`{name: obj.attr}` for the listed columns only (`name=attr`)."""
    return {name: _v(getattr(obj, attr)) for name, attr in columns.items()}


async def export_personal_data(session: AsyncSession, *, user_id: str) -> dict[str, Any]:
    """Everything that is this person's own, as one JSON-serialisable dict. Owner-role session;
    read-only. `NotFoundError` when there is no such account."""
    user = (
        await session.execute(select(AuthUser).where(AuthUser.id == user_id))
    ).scalar_one_or_none()
    if user is None:
        raise NotFoundError("account not found")
    members = list(
        (
            await session.execute(
                select(Member).where(Member.user_id == user_id).order_by(Member.created_at)
            )
        ).scalars()
    )
    member_ids = [m.id for m in members]
    emails = {user.email.strip().lower()} | {m.email.strip().lower() for m in members}
    emails.discard("")
    # in the log the person is `<via>:<user id>`; the id of a login has no ':' of its own
    actor_tail = ":" + user_id

    async def rows(stmt: Any) -> list[Any]:
        return list((await session.execute(stmt)).scalars())

    names = dict(
        (
            await session.execute(
                select(Workspace.id, Workspace.name).where(
                    Workspace.id.in_({m.workspace_id for m in members})
                )
            )
        ).all()
    )

    out: dict[str, Any] = {
        "format": FORMAT,
        "exported_at": _v(datetime.now().astimezone()),
        "account": _row(
            user,
            id="id",
            email="email",
            name="name",
            email_verified="emailVerified",
            image="image",
            created_at="createdAt",
            updated_at="updatedAt",
        ),
    }
    out["sessions"] = [
        {
            **_row(
                s,
                id="id",
                created_at="createdAt",
                expires_at="expiresAt",
                ip_address="ipAddress",
                user_agent="userAgent",
            ),
            "active_workspace_id": _v(s.active_workspace_id),
        }
        for s in await rows(
            select(AuthSession).where(AuthSession.userId == user_id).order_by(AuthSession.createdAt)
        )
    ]
    out["linked_sign_ins"] = [
        _row(a, provider="providerId", account_id="accountId", created_at="createdAt")
        for a in await rows(select(AuthAccount).where(AuthAccount.userId == user_id))
    ]
    out["memberships"] = [
        {
            "workspace_id": str(m.workspace_id),
            "workspace_name": names.get(m.workspace_id, ""),
            **_row(
                m,
                role="role",
                email="email",
                display_name="name",
                language="language",
                theme="theme",
                joined_at="created_at",
                last_used_at="last_used_at",
            ),
        }
        for m in members
    ]
    out["mcp_tokens"] = [
        {
            **_row(
                t,
                id="id",
                name="name",
                prefix="prefix",
                created_at="created_at",
                last_used_at="last_used_at",
                revoked_at="revoked_at",
            ),
            "workspace_id": str(t.workspace_id),
        }
        for t in await rows(select(McpToken).where(McpToken.user_id == user_id))
    ]
    out["space_keys"] = [
        {
            **_row(
                k,
                id="id",
                name="name",
                prefix="prefix",
                scopes="scopes",
                monthly_quota="monthly_quota",
                created_at="created_at",
                last_used_at="last_used_at",
                revoked_at="revoked_at",
            ),
            "workspace_id": str(k.workspace_id),
        }
        for k in await rows(select(SpaceKey).where(SpaceKey.user_id == user_id))
    ]
    grants = await rows(select(McpOAuthGrant).where(McpOAuthGrant.user_id == user_id))
    clients = (
        dict(
            (
                await session.execute(
                    select(McpOAuthClient.id, McpOAuthClient.client_name).where(
                        McpOAuthClient.id.in_({g.client_id for g in grants})
                    )
                )
            ).all()
        )
        if grants
        else {}
    )
    out["oauth_grants"] = [
        {
            **_row(g, id="id", scope="scope", created_at="created_at", revoked_at="revoked_at"),
            "workspace_id": str(g.workspace_id),
            "client_name": clients.get(g.client_id, ""),
        }
        for g in grants
    ]

    wanted = list({m.workspace_id for m in members})
    team_rows = await rows(select(TeamMember).where(TeamMember.member_id.in_(member_ids)))
    team_names = (
        dict(
            (
                await session.execute(
                    select(Team.id, Team.name).where(Team.id.in_({t.team_id for t in team_rows}))
                )
            ).all()
        )
        if team_rows
        else {}
    )
    out["teams"] = [
        {
            "workspace_id": str(t.workspace_id),
            "team_id": str(t.team_id),
            "team_name": team_names.get(t.team_id, ""),
            "since": _v(t.created_at),
        }
        for t in team_rows
    ]
    access_rows = await rows(select(ProjectMember).where(ProjectMember.member_id.in_(member_ids)))
    titles = (
        dict(
            (
                await session.execute(
                    select(Project.id, Project.title).where(
                        Project.workspace_id.in_(wanted),
                        Project.id.in_({p.project_id for p in access_rows}),
                    )
                )
            ).all()
        )
        if access_rows
        else {}
    )
    out["project_access"] = [
        {
            "workspace_id": str(p.workspace_id),
            "project_id": str(p.project_id),
            "project_title": titles.get(p.project_id, ""),
            "role": p.role,
            "since": _v(p.created_at),
        }
        for p in access_rows
    ]
    out["notification_prefs"] = [
        {
            **_row(p, kind="kind", in_app="in_app", email="email"),
            "workspace_id": str(p.workspace_id),
        }
        for p in await rows(
            select(NotificationPref).where(NotificationPref.member_id.in_(member_ids))
        )
    ]
    out["places"] = [
        {
            **_row(
                p,
                id="id",
                name="name",
                setting="setting",
                map_query="map_query",
                lat="lat",
                lon="lon",
                timezone="timezone",
                access="access",
                tide_station="tide_station",
                notes="notes",
                created_at="created_at",
                updated_at="updated_at",
            ),
            "workspace_id": str(p.workspace_id),
        }
        for p in await rows(
            select(Place).where(Place.owner_member_id.in_(member_ids)).order_by(Place.name)
        )
    ]
    out["notifications"] = [
        {
            **_row(n, id="id", kind="kind", created_at="created_at", read_at="read_at"),
            "workspace_id": str(n.workspace_id),
            "project_id": _v(n.project_id),
            "details": {k: _v(n.payload[k]) for k in _NOTIFICATION_KEYS if k in (n.payload or {})},
        }
        for n in await rows(
            select(Notification)
            .where(Notification.recipient.in_(member_ids))
            .order_by(Notification.created_at)
        )
    ]
    out["comments"] = [
        {
            **_row(
                c, id="id", thread_id="thread_id", created_at="created_at", edited_at="edited_at"
            ),
            "workspace_id": str(c.workspace_id),
            "deleted": c.deleted_at is not None,
            # what they wrote, without the names of the people they mentioned
            "body": None if c.deleted_at is not None else _MENTION.sub("@[mention]", c.body),
        }
        for c in await rows(
            select(Comment).where(Comment.author.in_(member_ids)).order_by(Comment.created_at)
        )
    ]
    out["mentioned_in"] = [
        {
            **_row(c, id="id", thread_id="thread_id", created_at="created_at"),
            "workspace_id": str(c.workspace_id),
        }
        for c in await rows(
            select(Comment)
            .where(Comment.mentions.overlap(member_ids), Comment.deleted_at.is_(None))
            .order_by(Comment.created_at)
        )
    ]
    out["comment_threads"] = [
        {
            **_row(
                t,
                id="id",
                project_id="project_id",
                anchor_kind="anchor_kind",
                created_at="created_at",
                resolved_at="resolved_at",
            ),
            "workspace_id": str(t.workspace_id),
            "started_by_you": t.created_by in member_ids,
            "resolved_by_you": t.resolved_by in member_ids,
        }
        for t in await rows(
            select(CommentThread).where(
                or_(
                    CommentThread.created_by.in_(member_ids),
                    CommentThread.resolved_by.in_(member_ids),
                )
            )
        )
    ]
    out["briefs_edited"] = [
        {
            **_row(b, project_id="project_id", updated_at="updated_at"),
            "workspace_id": str(b.workspace_id),
        }
        for b in await rows(select(ProjectBrief).where(ProjectBrief.updated_by.in_(member_ids)))
    ]

    threads = await rows(
        select(AssistantThread)
        .where(AssistantThread.user_id == user_id)
        .order_by(AssistantThread.created_at)
    )
    by_thread: dict[uuid.UUID, list[AssistantMessage]] = {}
    if threads:
        for msg in await rows(
            select(AssistantMessage)
            .where(
                AssistantMessage.thread_id.in_([t.id for t in threads]),
                AssistantMessage.held.is_(False),
                AssistantMessage.superseded.is_(False),
            )
            .order_by(AssistantMessage.created_at)
        ):
            by_thread.setdefault(msg.thread_id, []).append(msg)
    out["assistant_chats"] = [
        {
            **_row(
                t,
                id="id",
                specialist="specialist",
                title="title",
                project_id="project_id",
                created_at="created_at",
            ),
            "workspace_id": str(t.workspace_id),
            "messages": [
                _row(
                    m,
                    role="role",
                    content="content",
                    created_at="created_at",
                    feedback_score="feedback_score",
                    feedback_comment="feedback_comment",
                )
                for m in by_thread.get(t.id, [])
            ],
        }
        for t in threads
    ]
    out["private_notes"] = [
        {
            **_row(
                n,
                id="id",
                title="title",
                body="body",
                language="language",
                topics="topics",
                created_at="created_at",
                updated_at="updated_at",
            ),
            "workspace_id": str(n.workspace_id),
        }
        for n in await rows(select(CineNote).where(CineNote.user_id == user_id))
    ]
    out["capture_receipts"] = [
        {**_row(r, created_at="created_at", outcome="outcome"), "workspace_id": str(r.workspace_id)}
        for r in await rows(select(CaptureReceipt).where(CaptureReceipt.user_id == user_id))
    ]
    out["invitations"] = [
        {
            **_row(
                i,
                role="role",
                created_at="created_at",
                expires_at="expires_at",
                accepted_at="accepted_at",
            ),
            "workspace_id": str(i.workspace_id),
            "workspace_name": names.get(i.workspace_id, ""),
        }
        for i in await rows(select(Invitation).where(func.lower(Invitation.email).in_(emails)))
    ]
    out["identity_provider_records"] = [
        {
            **_row(
                s,
                user_name="user_name",
                display_name="display_name",
                given_name="given_name",
                family_name="family_name",
                external_id="external_id",
                active="active",
                role="role",
            ),
            "workspace_id": str(s.workspace_id),
        }
        for s in await rows(select(ScimUser).where(func.lower(ScimUser.user_name).in_(emails)))
    ]
    # what they did, not whom it was done to: `target` and `detail` can hold other people's emails
    out["actions"] = [
        {"workspace_id": str(a.workspace_id), "action": a.action, "at": _v(a.at)}
        for a in await rows(
            select(AuditEntry)
            .where(AuditEntry.actor.endswith(actor_tail, autoescape=True))
            .order_by(AuditEntry.at)
        )
    ]
    # the platform audit trail: what they did, with when and from where (their own address and
    # browser), never what was done to others (`target_id` and `metadata` can name them)
    out["audit_events"] = [
        {
            **_row(
                e,
                at="at",
                category="category",
                action="action",
                outcome="outcome",
                user_agent="user_agent",
            ),
            "ip": None if e.ip is None else str(e.ip),
            "workspace_id": _v(e.workspace_id),
        }
        for e in await rows(
            select(AuditEvent).where(AuditEvent.actor_id == user_id).order_by(AuditEvent.at)
        )
    ]
    out["generations_approved"] = [
        {
            **_row(
                g,
                id="id",
                kind="kind",
                status="status",
                estimated_cost="estimated_cost",
                cost_unit="cost_unit",
                approved_at="approved_at",
            ),
            "workspace_id": str(g.workspace_id),
        }
        for g in await rows(
            select(Generation).where(Generation.approved_by.endswith(actor_tail, autoescape=True))
        )
    ]
    out["proposals"] = [
        {
            **_row(
                p,
                id="id",
                project_id="project_id",
                request="request",
                status="status",
                created_at="created_at",
            ),
            "workspace_id": str(p.workspace_id),
        }
        for p in await rows(
            select(Proposal).where(Proposal.created_by.endswith(actor_tail, autoescape=True))
        )
    ]
    out["client_shares"] = [
        {
            **_row(
                s,
                id="id",
                project_id="project_id",
                label="label",
                created_at="created_at",
                expires_at="expires_at",
                revoked_at="revoked_at",
                last_viewed_at="last_viewed_at",
            ),
            "workspace_id": str(s.workspace_id),
        }
        for s in await rows(
            select(ClientShare).where(ClientShare.created_by.endswith(actor_tail, autoescape=True))
        )
    ]
    out["gear_models_accepted"] = [
        {
            **_row(g, id="id", brand="brand", model="model", accepted_at="accepted_at"),
            "workspace_id": str(g.workspace_id),
        }
        for g in await rows(
            select(GearModel).where(GearModel.accepted_by.endswith(actor_tail, autoescape=True))
        )
    ]
    return out
