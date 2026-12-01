# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
"""SCIM users on top of the workspace model.

A SCIM user is a `ScimUser` row (the id the IdP keeps) plus, while `active`, a workspace `Member`
(the person already has a Lightwake login) or an open `Invitation` (they have none yet, so the
invitation email is how they enter). Membership is only ever changed through `workspaces`
(`require_editor_seat`, `invite`, `set_role`, `remove_member`) so seats, audit and live access
revocation apply as for the owner clicking in the app. The IdP never grants `owner`.
"""

from datetime import UTC, datetime
import re
from typing import Any
import uuid

from sqlalchemy import delete, func, select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.enums import Role
from lightwake_domain.errors import ConflictError, ForbiddenError, ValidationError
from lightwake_domain.persistence.models import Invitation, Member, ScimToken, ScimUser
from lightwake_domain.services import workspaces
from lightwake_domain.services.common import audit
from lightwake_ee.scim import tokens
from lightwake_ee.scim.errors import ScimError
from lightwake_ee.scim.filters import Eq

_EMAIL = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")
MAX_PAGE = 200


def scim_actor(token: ScimToken) -> Actor:
    """The identity the IdP acts as: an owner-level actor that only this module can build, named
    after the token in the audit trail (`scim:<token prefix>`)."""
    return Actor(workspace_id=token.workspace_id, user_id=token.prefix, role=Role.OWNER, via="scim")


def _email(value: object) -> str:
    if not isinstance(value, str) or not _EMAIL.match(value.strip()):
        raise ScimError(400, "userName must be the person's email address", "invalidValue")
    return value.strip().lower()


def _str(value: object, limit: int, what: str) -> str | None:
    if value is None:
        return None
    if not isinstance(value, str):
        raise ScimError(400, f"{what} must be a string", "invalidValue")
    return value.strip()[:limit] or None


def _role(value: object) -> Role:
    try:
        return tokens.parse_role(value)
    except ValidationError as exc:
        raise ScimError(400, str(exc), "invalidValue") from exc


def role_from_payload(payload: dict[str, Any], fallback: str) -> Role:
    roles = payload.get("roles")
    if roles is None:
        return _role(fallback)
    if not isinstance(roles, list):
        raise ScimError(400, "roles must be a list", "invalidValue")
    if not roles:
        return _role(fallback)
    first = next((r for r in roles if isinstance(r, dict) and r.get("primary")), roles[0])
    value = first.get("value") if isinstance(first, dict) else first
    return _role(value)


async def _member(session: AsyncSession, ws: uuid.UUID, email: str) -> Member | None:
    return (
        await session.execute(
            select(Member)
            .where(Member.workspace_id == ws, func.lower(Member.email) == email)
            # read anew: a row loaded before the membership lock may have changed since
            .execution_options(populate_existing=True)
        )
    ).scalar_one_or_none()


async def _open_invitations(session: AsyncSession, ws: uuid.UUID, email: str) -> list[Invitation]:
    return list(
        (
            await session.execute(
                select(Invitation).where(
                    Invitation.workspace_id == ws,
                    func.lower(Invitation.email) == email,
                    Invitation.accepted_at.is_(None),
                    Invitation.expires_at > datetime.now(UTC),
                )
            )
        ).scalars()
    )


async def get(session: AsyncSession, ws: uuid.UUID, scim_id: str) -> ScimUser:
    try:
        key = uuid.UUID(scim_id)
    except ValueError:
        raise ScimError(404, "user not found") from None
    row = (
        await session.execute(
            select(ScimUser).where(ScimUser.workspace_id == ws, ScimUser.id == key)
        )
    ).scalar_one_or_none()
    if row is None:
        raise ScimError(404, "user not found")
    return row


async def list_users(
    session: AsyncSession, ws: uuid.UUID, flt: Eq | None, start: int, count: int
) -> tuple[list[ScimUser], int]:
    """(page, total). `start` is 1-based as in RFC 7644; an unmatched filter is just an empty list."""
    where = [ScimUser.workspace_id == ws]
    if flt is not None:
        if flt.column == "id":
            try:
                where.append(ScimUser.id == uuid.UUID(str(flt.value)))
            except ValueError:
                return [], 0
        elif flt.column == "user_name":
            where.append(ScimUser.user_name == flt.value)
        elif flt.column == "external_id":
            where.append(ScimUser.external_id == flt.value)
        else:
            where.append(ScimUser.active == flt.value)
    total = (
        await session.execute(select(func.count()).select_from(ScimUser).where(*where))
    ).scalar_one()
    page = (
        await session.execute(
            select(ScimUser)
            .where(*where)
            .order_by(ScimUser.created_at, ScimUser.id)
            .offset(max(start - 1, 0))
            .limit(min(max(count, 0), MAX_PAGE))
        )
    ).scalars()
    return list(page), total


async def _grant(session: AsyncSession, actor: Actor, row: ScimUser) -> None:
    """Gives an active SCIM user their way into the workspace (idempotent)."""
    ws = actor.workspace_id
    if await _member(session, ws, row.user_name) is not None:
        return  # already in (adopted): their role is theirs, SCIM does not touch it here
    # Never joins anybody without their consent, even someone with a verified login on another
    # workspace: everyone gets the invitation (the person accepts it, as in the app).
    role = Role(row.role)
    if await _open_invitations(session, ws, row.user_name):
        return
    inv, token = await workspaces.invite(session, actor, row.user_name, role)
    await workspaces.deliver_invitation(session, actor, inv, token)


async def _revoke_access(session: AsyncSession, actor: Actor, row: ScimUser) -> None:
    """Takes the person out under the app's own invariants. An owner is demoted first (which
    refuses the last owner), exactly what the owner would have to do in the product."""
    ws = actor.workspace_id
    # demote and remove under the same membership lock `set_role` takes, so a co-owner's deletion or
    # demotion cannot slip between the last-owner check and the removal
    await workspaces.lock_memberships(session)
    member = await _member(session, ws, row.user_name)
    if member is not None:
        try:
            if member.role == Role.OWNER:
                await workspaces.set_role(session, actor, member.id, Role.VIEWER)
            await workspaces.remove_member(session, actor, member.id)
        except ForbiddenError as exc:
            raise ScimError(409, str(exc), "mutability") from exc
    for inv in await _open_invitations(session, ws, row.user_name):
        await workspaces.revoke_invitation(session, actor, inv.id)


async def create(session: AsyncSession, token: ScimToken, payload: dict[str, Any]) -> ScimUser:
    actor = scim_actor(token)
    await workspaces.lock_memberships(session)  # before the new row can be flushed
    email = _email(payload.get("userName"))
    existing = (
        await session.execute(
            select(ScimUser.id).where(
                ScimUser.workspace_id == actor.workspace_id, ScimUser.user_name == email
            )
        )
    ).first()
    if existing is not None:
        raise ScimError(409, f"{email} is already provisioned", "uniqueness")
    raw_name = payload.get("name")
    name: dict[str, Any] = raw_name if isinstance(raw_name, dict) else {}
    active = payload.get("active", True)
    if not isinstance(active, bool):
        raise ScimError(400, "active must be true or false", "invalidValue")
    row = ScimUser(
        workspace_id=actor.workspace_id,
        user_name=email,
        external_id=_str(payload.get("externalId"), 255, "externalId"),
        display_name=_str(payload.get("displayName"), 200, "displayName"),
        given_name=_str(name.get("givenName"), 100, "name.givenName"),
        family_name=_str(name.get("familyName"), 100, "name.familyName"),
        active=active,
        role=role_from_payload(payload, token.default_role).value,
    )
    session.add(row)
    try:
        await session.flush()
    except IntegrityError:  # two concurrent creates of the same userName
        raise ScimError(409, f"{email} is already provisioned", "uniqueness") from None
    if active:
        await _grant_or_conflict(session, actor, row)
    # audited last: a refusal above (seats) rolls everything back and must leave no record in a sink
    audit(session, actor, "scim.user_created", email, active=active, role=row.role)
    return row


async def _grant_or_conflict(session: AsyncSession, actor: Actor, row: ScimUser) -> None:
    try:
        await _grant(session, actor, row)
    except ConflictError as exc:  # SeatLimitError and friends
        raise ScimError(409, str(exc), "tooMany") from exc


def _apply_attributes(row: ScimUser, values: dict[str, Any]) -> None:
    """Sets the profile attributes present in `values` (a flat, already resolved mapping)."""
    if "externalId" in values:
        row.external_id = _str(values["externalId"], 255, "externalId")
    if "displayName" in values:
        row.display_name = _str(values["displayName"], 200, "displayName")
    if "name.givenName" in values:
        row.given_name = _str(values["name.givenName"], 100, "name.givenName")
    if "name.familyName" in values:
        row.family_name = _str(values["name.familyName"], 100, "name.familyName")


async def update(
    session: AsyncSession,
    token: ScimToken,
    row: ScimUser,
    *,
    values: dict[str, Any],
    active: bool | None,
    role: Role | None,
) -> ScimUser:
    """Applies a PUT or PATCH already flattened by the API layer (see `api._flatten`)."""
    actor = scim_actor(token)
    # first of all: before any read or autoflush of `scim_users`, in the same order as
    # `delete_account` (membership lock, then rows), so the two can never wait for each other
    await workspaces.lock_memberships(session)
    if "userName" in values and _email(values["userName"]) != row.user_name:
        raise ScimError(400, "userName cannot be changed", "mutability")
    _apply_attributes(row, values)
    member = await _member(session, actor.workspace_id, row.user_name)
    if member is not None and not member.name:  # a name the person already has is theirs
        member.name = (
            row.display_name or " ".join(p for p in (row.given_name, row.family_name) if p) or None
        )
    if (
        role is not None
        and role.value != row.role
        and not (
            member is not None and member.role == Role.OWNER
        )  # an owner's role is not SCIM's to set (deprovisioning one is, see `_revoke_access`)
    ):
        row.role = role.value
        if member is not None and member.role != role:
            try:
                await workspaces.set_role(session, actor, member.id, role)
            except ConflictError as exc:
                raise ScimError(409, str(exc), "tooMany") from exc
        invitations = await _open_invitations(session, actor.workspace_id, row.user_name)
        if invitations and member is None and role in workspaces.SEAT_ROLES:
            try:  # an invitation counts toward the seats: do not over-promise them
                await workspaces.require_editor_seat(
                    session, actor.workspace_id, count_invitations=True
                )
            except ConflictError as exc:
                raise ScimError(409, str(exc), "tooMany") from exc
        for inv in invitations:
            inv.role = role.value
        if invitations:
            audit(session, actor, "scim.invitation_role", row.user_name, role=role)
    if active is not None and active != row.active:
        row.active = active
        if active:
            await _grant_or_conflict(session, actor, row)
        else:
            await _revoke_access(session, actor, row)
        audit(session, actor, "scim.user_active", row.user_name, active=active)
    row.updated_at = datetime.now(UTC)
    return row


async def delete_user(session: AsyncSession, token: ScimToken, row: ScimUser) -> None:
    actor = scim_actor(token)
    await workspaces.lock_memberships(session)
    await _revoke_access(session, actor, row)
    audit(session, actor, "scim.user_deleted", row.user_name)
    await session.execute(delete(ScimUser).where(ScimUser.id == row.id))


async def access_state(session: AsyncSession, ws: uuid.UUID, row: ScimUser) -> Role:
    """The role to report: the member's own when they are in, else the one SCIM will give."""
    member = await _member(session, ws, row.user_name)
    return Role(member.role) if member is not None else Role(row.role)
