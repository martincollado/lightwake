# SPDX-License-Identifier: AGPL-3.0-or-later
"""Workspace bootstrap and membership (ADR-002, ADR-005).

Phase A: one workspace per instance. The first user to sign in becomes its owner; later users
need an invitation or an allowed domain.

Phase B (ADR-002, issue #43): an instance may hold several workspaces, created through the edition's
`WorkspaceProvisioning`. A person may belong to many. Which one a request acts in:

- a web session carries a chosen workspace (`session.active_workspace_id`), a HINT that is
  re-checked on every request; without a valid one the person lands in the last one they used
  (`members.last_used_at`), else in the first they joined;
- per-user tokens (`rdj_`) and OAuth grants (MCP, capture) are bound to the workspace they were
  created in and never follow the session;
- the instance `MCP_API_KEY`, the first sign-in (claiming an empty instance) and allowed domains
  stay on the DEFAULT workspace (`instance_workspace()`: the first one created). An invitation
  joins the workspace that sent it.
"""

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
import hashlib
import secrets
import uuid

from sqlalchemy import delete, func, select, text, update
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.enums import ProjectStatus, Role
from lightwake_domain.errors import (
    ForbiddenError,
    NotFoundError,
    SeatLimitError,
    ValidationError,
    WorkspaceSuspendedError,
)
from lightwake_domain.extensions import get_extensions
from lightwake_domain.persistence.models import (
    AuthSession,
    AuthUser,
    Invitation,
    Member,
    Project,
    ProjectMember,
    Team,
    TeamMember,
    Workspace,
)
from lightwake_domain.services import access, mail_outbox, notifications, suspension
from lightwake_domain.services.common import audit

_BOOTSTRAP_LOCK = "lightwake:instance-bootstrap"


async def lock_memberships(session: AsyncSession) -> None:
    """Serialises first-user and first-workspace decisions across concurrent transactions, and
    the ones about who is left in a workspace (demoting an owner, deleting an account).

    Transaction-scoped: released at commit/rollback, so the caller's transaction must commit the
    workspace and member it creates before the next waiter counts (the default in owner_scope).
    """
    await session.execute(
        text("SELECT pg_advisory_xact_lock(hashtextextended(:k, 0))"), {"k": _BOOTSTRAP_LOCK}
    )


async def _first_workspace(session: AsyncSession) -> Workspace | None:
    stmt = select(Workspace).order_by(Workspace.created_at, Workspace.id)
    return (await session.execute(stmt)).scalars().first()


async def instance_workspace(session: AsyncSession, name: str = "Workspace") -> Workspace:
    """The single workspace of a phase-A instance, created on first use.

    Creation happens under an advisory lock and re-checks after taking it, so concurrent first
    requests cannot create two workspaces.
    """
    ws = await _first_workspace(session)
    if ws is None:
        await lock_memberships(session)
        ws = await _first_workspace(session)
        if ws is None:
            ws = await get_extensions().provisioning.create_workspace(session, None, name)
    return ws


#: Roles that take an editor seat (ADR-046); viewers and clients are free in every edition.
SEAT_ROLES = (Role.OWNER, Role.EDITOR)
#: Reserved test domains (RFC 2606/6761). An account under one of them (the store-review account,
#: ADR-051) is invented: it may not bring anybody in, so it stays alone with invented data and the
#: instance never mails a real address on its behalf.
RESERVED_SUFFIXES = (".test", ".invalid", ".example")


async def _is_member_email(session: AsyncSession, workspace_id: uuid.UUID, email: str) -> bool:
    found = await session.execute(
        select(Member.id).where(
            Member.workspace_id == workspace_id,
            func.lower(Member.email) == email.strip().lower(),
        )
    )
    return found.first() is not None


async def require_editor_seat(
    session: AsyncSession, workspace_id: uuid.UUID, *, count_invitations: bool = False
) -> None:
    """Raises `SeatLimitError` when one more owner/editor would exceed the edition's seats.

    Serialised with the instance bootstrap lock so two concurrent additions cannot both take the
    last seat. `count_invitations` also counts open owner/editor invitations (used when inviting,
    so the owner cannot hand out more seats than exist; joining only counts people who joined).
    Only additions are checked: someone already in is never blocked, even over the limit.
    """
    limit = await get_extensions().entitlements.editor_seat_limit(workspace_id)
    if limit is None:
        return
    await lock_memberships(session)
    used = (
        await session.execute(
            select(func.count()).where(
                Member.workspace_id == workspace_id,
                Member.role.in_([r.value for r in SEAT_ROLES]),
            )
        )
    ).scalar_one()
    if count_invitations:
        # distinct addresses that are not members yet: an invitation to someone already in only
        # adds them to a team or project (their workspace role is not applied) and takes no seat
        member_emails = select(func.lower(Member.email)).where(Member.workspace_id == workspace_id)
        used += (
            await session.execute(
                select(func.count(func.distinct(func.lower(Invitation.email)))).where(
                    Invitation.workspace_id == workspace_id,
                    Invitation.role.in_([r.value for r in SEAT_ROLES]),
                    Invitation.accepted_at.is_(None),
                    Invitation.expires_at > datetime.now(UTC),
                    func.lower(Invitation.email).not_in(member_emails),
                )
            )
        ).scalar_one()
    if used >= limit:
        raise SeatLimitError(
            f"all {limit} editor seats are taken: make someone a viewer or free a seat",
            limit=limit,
            used=used,
        )


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _may_claim(email: str, owner_email: str | None) -> bool:
    """Whether `email` may become the owner of an instance with no members yet."""
    # a blank value (OWNER_EMAIL= in an env file) means "not configured", not "nobody"
    pinned = (owner_email or "").strip().lower()
    return not pinned or email.strip().lower() == pinned


def _domain_role(ws: Workspace, email: str) -> Role | None:
    """The role an allowed domain gives `email`, or None when its domain is not allowed."""
    domains = [d.lower() for d in ws.settings.get("allowed_domains", [])]
    if email.strip().lower().rsplit("@", 1)[-1] in domains:
        return Role(ws.settings.get("domain_role", Role.VIEWER))
    return None


async def may_create_user(session: AsyncSession, email: str, owner_email: str | None) -> bool:
    """Whether a sign-in with `email` may create a login (a Better Auth `user` row) at all.

    Asked before the row exists, so a stranger who signs in with any Google account leaves nothing
    behind. The same entry rules as `resolve_member`, read only: the owner claiming an empty
    instance, an allowed domain, or a pending invitation addressed to this email. The invitation's
    token is not needed here (the link may be opened on another device than the magic-link mail);
    `resolve_member` still demands it before the person joins. Owner-role session (no workspace).
    """
    email = email.strip().lower()
    if not email or "@" not in email:
        return False
    suspended = (
        await session.execute(
            select(AuthUser.suspended_at).where(func.lower(AuthUser.email) == email)
        )
    ).scalar_one_or_none()
    if suspended is not None:  # a suspended person gets no new login, link or session (ADR-054)
        return False
    ws = await _first_workspace(session)
    members = 0
    if ws is not None:
        members = (
            await session.execute(select(func.count()).where(Member.workspace_id == ws.id))
        ).scalar_one()
    if ws is None or members == 0:
        return _may_claim(email, owner_email)
    if _domain_role(ws, email) is not None:
        return True
    pending = await session.execute(  # an invitation of ANY workspace of the instance
        select(Invitation.id).where(
            func.lower(Invitation.email) == email,
            Invitation.accepted_at.is_(None),
            Invitation.expires_at > datetime.now(UTC),
        )
    )
    return pending.first() is not None


async def _membership(
    session: AsyncSession, workspace_id: uuid.UUID, user_id: str
) -> Member | None:
    return (
        await session.execute(
            select(Member).where(Member.workspace_id == workspace_id, Member.user_id == user_id)
        )
    ).scalar_one_or_none()


def _actor(member: Member) -> Actor:
    return Actor(workspace_id=member.workspace_id, user_id=member.user_id, role=Role(member.role))


async def member_in(session: AsyncSession, user_id: str, workspace_id: uuid.UUID) -> Actor:
    """The person as an Actor of exactly this workspace, or `ForbiddenError`. Never joins anybody
    and never falls back to another workspace: for what is bound to one (grants, tokens)."""
    member = await _membership(session, workspace_id, user_id)
    if member is None:
        raise ForbiddenError("not a member of this workspace")
    await suspension.ensure_active(session, user_id=user_id, workspace_id=workspace_id)
    return _actor(member)


async def _current_membership(
    session: AsyncSession,
    user_id: str,
    preferred: uuid.UUID | None,
    *,
    allow_suspended: bool = False,
) -> Member | None:
    """The membership a person acts through: the preferred workspace if they still belong to it,
    else the one they used last, else the first they joined. The preference is only a hint.

    A suspended workspace is never silently swapped for another (ADR-054): a session pinned to one
    gets `WorkspaceSuspendedError`, because a stale tab would otherwise create things somewhere
    the person did not choose. A person with no pin (or whose pin is no longer a membership: they
    were removed) lands in their first ACTIVE workspace, and when every one is suspended gets the
    same error. `allow_suspended` is for the few calls that list and switch workspaces: they act
    through the suspended one so the person can move to another."""
    found = (
        await session.execute(
            select(Member, Workspace.suspended_at)
            .join(Workspace, Workspace.id == Member.workspace_id)
            .where(Member.user_id == user_id)
            .order_by(Member.last_used_at.desc().nulls_last(), Member.created_at, Member.id)
        )
    ).all()
    if preferred is not None:
        for member, at in found:
            if member.workspace_id == preferred:
                if at is not None and not allow_suspended:
                    raise WorkspaceSuspendedError("this workspace is suspended")
                return member
    active = [member for member, at in found if at is None]
    if active:
        return active[0]
    if found:
        if not allow_suspended:
            raise WorkspaceSuspendedError("this workspace is suspended")
        return found[0][0]
    return None


async def _invited_workspace(session: AsyncSession, email: str, token: str) -> Workspace | None:
    """The workspace that sent a live invitation with this token to this email, if any."""
    return (
        await session.execute(
            select(Workspace)
            .join(Invitation, Invitation.workspace_id == Workspace.id)
            .where(
                Invitation.token_hash == _hash(token),
                Invitation.accepted_at.is_(None),
                Invitation.expires_at > datetime.now(UTC),
                func.lower(Invitation.email) == email.strip().lower(),
            )
        )
    ).scalar_one_or_none()


async def resolve_member(
    session: AsyncSession,
    *,
    user_id: str,
    email: str,
    name: str | None = None,
    invitation_token: str | None = None,
    owner_email: str | None = None,
    email_verified: bool = True,
    workspace_id: uuid.UUID | None = None,
    allow_suspended_workspace: bool = False,
) -> Actor:
    """Turns an authenticated identity into an Actor, applying the entry rules.

    `email_verified` is what the sign-in provider vouched for (`user.emailVerified`). Every way in
    for a NEW member (claiming an empty instance, an allowed domain, an invitation) is decided by
    the address, so an address nobody verified (a generic OIDC provider with open sign-up reports
    `email_verified: false`) opens none of them. Someone who is already a member is never affected.

    `workspace_id` is the session's chosen workspace (a hint: ignored when the person is not a
    member of it). A person with no membership joins the invitation's workspace, else the default
    one. The first member of the default workspace becomes its owner, but when `owner_email` is
    configured only that address can claim it (otherwise anyone who signs in first would own it).
    The count and the insert happen under an advisory lock so two simultaneous first sign-ins
    cannot both win. A workspace created later never has an unclaimed owner seat: its creator is
    made owner in the same transaction (`create_workspace`).
    """
    await suspension.ensure_active(session, user_id=user_id)
    member = await _current_membership(
        session, user_id, workspace_id, allow_suspended=allow_suspended_workspace
    )
    if member is not None:
        return _actor(member)
    if not email_verified:
        raise ForbiddenError("the sign-in provider did not verify this email address")
    # a person who belongs nowhere yet joins the workspace whose invitation they hold, else the
    # default one. Someone who already belongs somewhere accepts an invitation to another workspace
    # through `accept_invitation` (never as a side effect of a header on an ordinary request)
    invited = (
        await _invited_workspace(session, email, invitation_token) if invitation_token else None
    )
    ws = invited if invited is not None else await instance_workspace(session)
    return await _join(session, ws, user_id, email, name, invitation_token, owner_email)


async def _join(
    session: AsyncSession,
    ws: Workspace,
    user_id: str,
    email: str,
    name: str | None,
    invitation_token: str | None,
    owner_email: str | None,
) -> Actor:
    """Adds the person to `ws` under the entry rules (first owner, invitation, allowed domain)."""
    await suspension.ensure_active(session, user_id=user_id, workspace_id=ws.id)
    await lock_memberships(session)
    # another transaction may have created this member while we waited for the lock
    member = (
        await session.execute(
            select(Member).where(Member.workspace_id == ws.id, Member.user_id == user_id)
        )
    ).scalar_one_or_none()
    if member is not None:
        return Actor(workspace_id=ws.id, user_id=user_id, role=Role(member.role))
    members = (
        await session.execute(select(func.count()).where(Member.workspace_id == ws.id))
    ).scalar_one()
    role: Role | None = None
    landing: Invitation | None = None
    if members == 0:
        # A workspace with nobody in it is claimable only as the instance's default workspace (the
        # phase-A first sign-in, still bound by `OWNER_EMAIL`), never by a live invitation's
        # holder: the owners who wrote those are gone (deleting a user cascades its memberships),
        # and an invitation must not turn its holder into the owner of any other emptied workspace.
        # Those stay closed; their data is kept for the operator to recover or drop.
        first = await _first_workspace(session)
        if first is not None and first.id == ws.id and _may_claim(email, owner_email):
            role = Role.OWNER
            # what was written by owners who no longer exist does not outlive the claim
            await session.execute(delete(Invitation).where(Invitation.workspace_id == ws.id))
    elif invitation_token:
        inv = (
            await session.execute(
                select(Invitation).where(
                    Invitation.workspace_id == ws.id,
                    Invitation.token_hash == _hash(invitation_token),
                    Invitation.accepted_at.is_(None),
                )
            )
        ).scalar_one_or_none()
        if inv and inv.expires_at > datetime.now(UTC) and inv.email.lower() == email.lower():
            role = Role(inv.role)
            inv.accepted_at = datetime.now(UTC)
            landing = inv
    else:
        role = _domain_role(ws, email)
    if role is None:
        raise ForbiddenError("not a member of this instance")
    if members > 0 and role in SEAT_ROLES:
        try:
            await require_editor_seat(session, ws.id)
        except SeatLimitError as exc:
            # callers (API, MCP) already answer ForbiddenError with "not a member": the person
            # stays out, the invitation is not consumed (the transaction rolls back), and they
            # can enter once the owner frees a seat
            raise ForbiddenError(str(exc), **exc.context) from exc

    new = Member(
        workspace_id=ws.id,
        user_id=user_id,
        email=email,
        name=name,
        role=role,
        last_used_at=datetime.now(UTC),  # joining a workspace is choosing it
    )
    session.add(new)
    await session.flush()
    actor = Actor(workspace_id=ws.id, user_id=user_id, role=role)
    audit(session, actor, "member.joined", email, role=role)
    if landing is not None:
        await _apply_landing(session, new, landing)
    return actor


async def invite(
    session: AsyncSession,
    actor: Actor,
    email: str,
    role: Role,
    days: int = 7,
    *,
    team_id: uuid.UUID | None = None,
    project_id: uuid.UUID | None = None,
    project_role: Role | str | None = None,
) -> tuple[Invitation, str]:
    """Returns the invitation and the clear token (shown once, stored hashed). Besides joining the
    workspace with `role`, accepting can put the person in a team and/or on a project with
    `project_role` (default: editor, capped by `role` when they act). Owner only."""
    actor.admin()
    me = await access.member_of(session, actor)
    if me is not None and me.email.strip().lower().endswith(RESERVED_SUFFIXES):
        raise ForbiddenError("this account cannot invite anyone (ADR-051)")
    if actor.via == "scim" and role == Role.OWNER:
        raise ForbiddenError("an identity provider cannot make an owner")
    if role in SEAT_ROLES and not await _is_member_email(session, actor.workspace_id, email):
        await require_editor_seat(session, actor.workspace_id, count_invitations=True)
    team: Team | None = None
    if team_id is not None:
        team = await session.get(Team, team_id)
        if team is None or team.workspace_id != actor.workspace_id:
            raise NotFoundError("team not found", id=str(team_id))
    if project_id is not None:
        project = await session.get(Project, project_id)
        if project is None or project.workspace_id != actor.workspace_id:
            raise NotFoundError("project not found", id=str(project_id))
    if project_role is not None and project_id is None:
        raise ValidationError("a project role needs a project")
    landing_role: str | None = None
    if project_id is not None:
        from lightwake_domain.services.teams import project_role_of

        landing_role = project_role_of(project_role or Role.EDITOR).value
    token = secrets.token_urlsafe(24)
    inv = Invitation(
        workspace_id=actor.workspace_id,
        email=email.strip().lower(),
        role=role,
        token_hash=_hash(token),
        expires_at=datetime.now(UTC) + timedelta(days=days),
        team_id=team.id if team else None,
        project_id=project_id,
        project_role=landing_role,
    )
    session.add(inv)
    audit(session, actor, "member.invited", email, role=role)
    await session.flush()
    return inv, token


async def deliver_invitation(
    session: AsyncSession, actor: Actor, invitation: Invitation, token: str
) -> bool:
    """Queues the invitation email when the instance has SMTP configured. Returns whether one was
    queued; the link stays valid and is shown either way (so the owner can still copy it)."""
    me = await access.member_of(session, actor)
    name = (me.name or me.email.split("@", 1)[0]) if me else None
    return await mail_outbox.queue_invitation(session, invitation, token, name)


async def _apply_landing(session: AsyncSession, member: Member, inv: Invitation) -> None:
    """What accepting an invitation adds beyond the workspace: a team and/or a project. Idempotent
    (accepting twice, or a person already there, adds nothing). A team or project deleted since
    the invitation was written (the key is SET NULL) is simply skipped."""
    if inv.team_id is not None:
        present = (
            await session.execute(
                select(TeamMember.id).where(
                    TeamMember.team_id == inv.team_id, TeamMember.member_id == member.id
                )
            )
        ).first()
        if not present:
            session.add(
                TeamMember(
                    workspace_id=member.workspace_id, team_id=inv.team_id, member_id=member.id
                )
            )
    if inv.project_id is not None and member.role != Role.OWNER:
        present = (
            await session.execute(
                select(ProjectMember.id).where(
                    ProjectMember.project_id == inv.project_id, ProjectMember.member_id == member.id
                )
            )
        ).first()
        if not present:
            session.add(
                ProjectMember(
                    workspace_id=member.workspace_id,
                    project_id=inv.project_id,
                    member_id=member.id,
                    role=inv.project_role or Role.EDITOR.value,
                )
            )
    await session.flush()
    await access.access_changed(session, member.workspace_id, member.id, inv.project_id)
    if inv.project_id is not None and member.role != Role.OWNER:
        project = await session.get(Project, inv.project_id)
        if project is not None:
            who = Actor(
                workspace_id=member.workspace_id, user_id=member.user_id, role=Role(member.role)
            )
            await notifications.access_granted(
                session,
                who,
                [member.id],
                project,
                inv.project_role or Role.EDITOR.value,
                include_self=True,
            )


async def accept_invitation(session: AsyncSession, actor: Actor, token: str) -> dict[str, str]:
    """For someone who is already a member somewhere: applies an invitation addressed to their
    email. If it comes from a workspace they are in, that is its team and project (the workspace
    role is not applied: the owner changes roles on purpose, not by a link); if it comes from
    another workspace of the instance they join it with the role it carries (an owner/editor needs
    a free seat). The token alone finds the invitation, in any workspace, so the session is an
    OWNER-role one when the caller may be joining another workspace. `workspace_id` in the answer
    is where the invitation lives (the caller may then make it their active one)."""
    actor.read()
    inv = (
        await session.execute(
            select(Invitation).where(
                Invitation.token_hash == _hash(token), Invitation.accepted_at.is_(None)
            )
        )
    ).scalar_one_or_none()
    user = await session.get(AuthUser, actor.user_id)
    member = await _membership(session, inv.workspace_id, actor.user_id) if inv else None
    email = member.email if member else (user.email if user else "")
    if inv is None or inv.expires_at <= datetime.now(UTC) or inv.email.lower() != email.lower():
        raise NotFoundError("invitation not found")
    out = {
        "team_id": str(inv.team_id) if inv.team_id else "",
        "project_id": str(inv.project_id) if inv.project_id else "",
        "workspace_id": str(inv.workspace_id),
    }
    if member is None and user is not None:
        # joins the workspace that invited them; a full house refuses (`ForbiddenError`)
        await _join(
            session,
            await session.get_one(Workspace, inv.workspace_id),
            user.id,
            user.email,
            user.name,
            token,
            None,
        )
        return out
    assert member is not None
    inv.accepted_at = datetime.now(UTC)
    await _apply_landing(session, member, inv)
    audit(
        session,
        Actor(workspace_id=inv.workspace_id, user_id=actor.user_id, role=actor.role, via=actor.via),
        "member.invitation_accepted",
        member.email,
    )
    return out


async def list_invitations(session: AsyncSession, actor: Actor) -> list[Invitation]:
    """The open (not accepted, not expired) invitations. Owner only."""
    actor.admin()
    return list(
        (
            await session.execute(
                select(Invitation)
                .where(
                    Invitation.workspace_id == actor.workspace_id,
                    Invitation.accepted_at.is_(None),
                    Invitation.expires_at > datetime.now(UTC),
                )
                .order_by(Invitation.created_at.desc())
            )
        ).scalars()
    )


async def revoke_invitation(session: AsyncSession, actor: Actor, invitation_id: uuid.UUID) -> None:
    actor.admin()
    inv = await session.get(Invitation, invitation_id)
    if inv is None or inv.workspace_id != actor.workspace_id or inv.accepted_at is not None:
        raise NotFoundError("invitation not found")
    audit(session, actor, "member.invitation_revoked", inv.email)
    await session.delete(inv)


async def list_members(session: AsyncSession, actor: Actor) -> list[Member]:
    actor.read()
    return list(
        (
            await session.execute(
                select(Member)
                .where(Member.workspace_id == actor.workspace_id)
                .order_by(Member.created_at)
            )
        ).scalars()
    )


async def set_role(session: AsyncSession, actor: Actor, member_id: uuid.UUID, role: Role) -> Member:
    actor.admin()
    if actor.via == "scim" and role == Role.OWNER:
        raise ForbiddenError("an identity provider cannot make an owner")
    # taken before reading: a co-owner deleting their account must not leave nobody in charge
    await lock_memberships(session)
    me = await _membership(session, actor.workspace_id, actor.user_id)
    # the actor may be a cached (up to 15 s old) role: the row, read under the lock, decides. The
    # one exception is a SCIM call (`via == "scim"`): its actor is a token, not a person, and the
    # token is only ever made by an owner and checked for the licence on every request
    if actor.via != "scim" and (me is None or me.role != Role.OWNER):
        raise ForbiddenError("only an owner can change roles")
    member = await session.get(Member, member_id)
    if member is None or member.workspace_id != actor.workspace_id:
        raise NotFoundError("member not found")
    if member.role == Role.OWNER and role != Role.OWNER:
        owners = (
            await session.execute(
                select(func.count()).where(
                    Member.workspace_id == actor.workspace_id, Member.role == Role.OWNER
                )
            )
        ).scalar_one()
        if owners <= 1:
            raise ForbiddenError("the last owner cannot be demoted")
    if role in SEAT_ROLES and member.role not in SEAT_ROLES:
        await require_editor_seat(session, actor.workspace_id)
    member.role = role
    audit(session, actor, "member.role", member.email, role=role)
    await access.access_changed(session, actor.workspace_id, member.id, None)
    return member


async def remove_member(session: AsyncSession, actor: Actor, member_id: uuid.UUID) -> None:
    """Takes the person out of the workspace: their team and project rows go with them (cascade).
    The owner cannot remove themself or the last owner."""
    actor.admin()
    member = await session.get(Member, member_id)
    if member is None or member.workspace_id != actor.workspace_id:
        raise NotFoundError("member not found")
    if member.role == Role.OWNER:
        raise ForbiddenError("an owner cannot be removed: demote them first")
    audit(session, actor, "member.removed", member.email)
    await session.delete(member)
    await session.flush()
    await access.access_changed(session, actor.workspace_id, member_id, None)


# ── Several workspaces per instance (ADR-002 phase B) ───────────────────────
# The functions below read and write across workspaces (a person's memberships, the instance's
# workspace count), so they take an OWNER-role session, like the sign-in path. Each one is
# filtered by the caller's `user_id`; nothing here returns another person's data.


@dataclass(frozen=True)
class WorkspaceSummary:
    id: uuid.UUID
    name: str
    role: Role
    active: bool
    #: Projects (not archived) this person sees in the workspace: what the switcher shows under the name.
    project_count: int = 0
    #: an operator suspended it (ADR-054): the switcher shows it and cannot enter it
    suspended: bool = False


async def list_for_user(
    session: AsyncSession, user_id: str, active: uuid.UUID | None = None
) -> list[WorkspaceSummary]:
    """The workspaces this person belongs to, oldest membership first. `active` marks the one the
    request acts in. Owner-role session; only the caller's own memberships."""
    rows = (
        await session.execute(
            select(Workspace, Member)
            .join(Member, Member.workspace_id == Workspace.id)
            .where(Member.user_id == user_id)
            .order_by(Member.created_at, Member.id)
        )
    ).all()
    out: list[WorkspaceSummary] = []
    for w, member in rows:
        actor = _actor(member)
        count = (
            await session.execute(
                select(func.count())
                .select_from(Project)
                .where(
                    Project.workspace_id == w.id,
                    Project.status != ProjectStatus.ARCHIVED.value,
                    access.project_filter(actor, Project.id),
                )
            )
        ).scalar_one()
        out.append(
            WorkspaceSummary(
                w.id,
                w.name,
                Role(member.role),
                w.id == active,
                count,
                suspended=w.suspended_at is not None,
            )
        )
    return out


async def can_create_workspace(session: AsyncSession, actor: Actor) -> bool:
    """Whether `create_workspace` would be allowed to this person right now, for the web to offer or
    dim «Crear espacio». Only an owner creates one. Then the edition's provisioning answers: its
    instance cap `limit` (Community, `MAX_WORKSPACES`) first, then its optional
    `can_create_workspace(session, actor)` when it has one (Cloud: the plan of the person's account).
    A provisioning that exposes neither is assumed to allow it: the `POST` stays the judge and
    answers 409 `workspace_limit`.
    Owner-role session."""
    if actor.role != Role.OWNER:
        return False
    provisioning = get_extensions().provisioning
    limit = getattr(provisioning, "limit", None)
    if limit is not None:  # an instance cap holds whatever the per-person rule says
        existing = (await session.execute(select(func.count()).select_from(Workspace))).scalar_one()
        if existing >= limit:
            return False
    ask = getattr(provisioning, "can_create_workspace", None)
    if ask is not None:
        return bool(await ask(session, actor))
    return True


async def set_active(
    session: AsyncSession, user_id: str, workspace_id: uuid.UUID, session_token: str | None = None
) -> Actor:
    """The person chooses the workspace they act in: remembered on their web session (when there is
    one) and as the one they used last. Refused unless they are a member of it. Owner-role session."""
    actor = await member_in(session, user_id, workspace_id)
    now = datetime.now(UTC)
    member = await _membership(session, workspace_id, user_id)
    if member is not None:
        member.last_used_at = now
    if session_token:
        await session.execute(
            update(AuthSession)
            .where(AuthSession.token == session_token, AuthSession.userId == user_id)
            .values(active_workspace_id=workspace_id)
        )
    return actor


async def switch_workspace(
    session: AsyncSession, actor: Actor, workspace_id: uuid.UUID, session_token: str | None = None
) -> Actor:
    """`set_active` for a person who is acting in `actor.workspace_id` right now. Besides
    remembering the choice it announces an access event for the workspace they leave (at commit):
    every API replica then forgets its cached actors at once, instead of serving the old workspace
    for up to 15 s (a write could land there while the screen shows the new one), and the person's
    live sockets there reconnect. Owner-role session."""
    chosen = await set_active(session, actor.user_id, workspace_id, session_token)
    if chosen.workspace_id != actor.workspace_id:
        left = await _membership(session, actor.workspace_id, actor.user_id)
        if left is not None:
            await access.access_changed(session, actor.workspace_id, left.id, None)
    return chosen


async def pin_session(
    session: AsyncSession, session_token: str, user_id: str, workspace_id: uuid.UUID
) -> None:
    """Remembers on the web session the workspace it was resolved to, so it stays there while the
    same person acts elsewhere from another device (their `last_used_at` only decides where a
    session with no choice lands the FIRST time). Owner-role session; a no-op when it already is."""
    await session.execute(
        update(AuthSession)
        .where(
            AuthSession.token == session_token,
            AuthSession.userId == user_id,
            AuthSession.active_workspace_id.is_distinct_from(workspace_id),
        )
        .values(active_workspace_id=workspace_id)
    )


async def create_workspace(
    session: AsyncSession, actor: Actor, name: str
) -> tuple[Workspace, Member]:
    """Creates a workspace through the edition's `WorkspaceProvisioning` and makes the caller its
    owner in the same transaction, so there is never an empty workspace for the next sign-in to
    claim. Raises `WorkspaceLimitError` when the edition does not allow another. Only a workspace
    owner may create one. Owner-role session: the limit counts every workspace of the instance."""
    actor.admin()
    name = " ".join(name.split())
    if not 1 <= len(name) <= 200:
        raise ValidationError("name must be 1 to 200 characters")
    me = await _membership(session, actor.workspace_id, actor.user_id)
    if me is None:
        raise ForbiddenError("not a member of this workspace")
    if me.role != Role.OWNER:  # the actor may be a cached (up to 15 s old) role: the row decides
        raise ForbiddenError("only an owner can create a workspace")
    await lock_memberships(session)
    # the role the edition sees is the row's, not the (possibly cached) actor's
    creator = Actor(
        workspace_id=me.workspace_id, user_id=me.user_id, role=Role(me.role), via=actor.via
    )
    ws = await get_extensions().provisioning.create_workspace(session, creator, name)
    member = Member(
        workspace_id=ws.id, user_id=actor.user_id, email=me.email, name=me.name, role=Role.OWNER
    )
    session.add(member)
    await session.flush()
    audit(
        session,
        Actor(workspace_id=ws.id, user_id=actor.user_id, role=Role.OWNER, via=actor.via),
        "workspace.created",
        name,
    )
    return ws, member
