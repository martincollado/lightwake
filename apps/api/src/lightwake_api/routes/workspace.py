# SPDX-License-Identifier: AGPL-3.0-or-later
"""Who am I, members, invitations, sun and assets."""

from datetime import date
from typing import Literal
import uuid

from fastapi import APIRouter, HTTPException, Query, Request
from fastapi.responses import RedirectResponse, Response
from pydantic import BaseModel
from sqlalchemy import select

from lightwake_api.auth import (
    drop_cached_actors,
    drop_cached_token,
    expire_session_cookies,
    token_from,
)
from lightwake_api.deps import CurrentActor, Db, LenientActor, LenientDb, SessionUser
from lightwake_domain import derivatives, mail, sun
from lightwake_domain.db import owner_scope
from lightwake_domain.enums import Role
from lightwake_domain.errors import ForbiddenError, SuspendedError
from lightwake_domain.extensions import get_extensions
from lightwake_domain.persistence.models import Asset, Member, Workspace
from lightwake_domain.services import accounts, entitlements, media, support, workspaces
from lightwake_domain.services import derivatives as derivatives_svc
from lightwake_domain.services import settings as settings_svc

router = APIRouter(prefix="/v1", tags=["workspace"])


class MePatch(BaseModel):
    language: str | None = None
    theme: str | None = None


@router.get("/me")
async def me(request: Request, actor: LenientActor, db: LenientDb) -> dict:
    ws = await db.get(Workspace, actor.workspace_id)
    member = (
        await db.execute(select(Member).where(Member.user_id == actor.user_id))
    ).scalar_one_or_none()
    # the workspace switcher offers «Crear espacio» only when this would work (an owner, under the
    # edition's cap); the count needs the owner role, which only an owner can ever need
    can_create = False
    if actor.role == Role.OWNER:
        async with owner_scope(request.app.state.owner_factory) as session:
            can_create = await workspaces.can_create_workspace(session, actor)
    return {
        "user_id": actor.user_id,
        "member_id": str(member.id) if member else None,
        "email": member.email if member else None,
        "name": member.name if member else None,
        "role": actor.role,
        "workspace": {"id": str(actor.workspace_id), "name": ws.name if ws else ""},
        # ADR-054: an operator suspended it; only the list and the switch still answer
        "workspace_suspended": bool(ws and ws.suspended_at),
        "language": (member.language if member else None) or (ws.default_language if ws else "es"),
        "theme": member.theme if member else "system",
        # whether this instance can send email at all (SMTP configured): the notification switches
        # for «Por correo» only work when it can
        "email_enabled": mail.enabled(),
        # which edition runs ("community", "enterprise", "cloud"): the web shows the plan and billing
        # tab only on Cloud
        "edition": get_extensions().edition.name,
        "can_create_workspace": can_create,
    }


# ── Deleting your own account ───────────────────────────────────────────────
# About the person, not one workspace: the identity is the web session alone (no personal token,
# no MCP tool) and the service works as the owner role across every workspace, filtered by it.


@router.get("/me/deletion")
async def account_deletion_preview(request: Request, who: SessionUser) -> dict:
    """What deleting the account would do: what stands in the way, the workspaces that would be
    deleted with it and the ones the person would only leave."""
    async with owner_scope(request.app.state.owner_factory) as session:
        plan = await accounts.deletion_plan(session, who[0])
    return {
        "email": plan.email,
        "blockers": plan.blocker_list(),
        "deletes": [{"id": str(w.id), "name": w.name} for w in plan.deletes],
        "leaves": [{"id": str(w.id), "name": w.name} for w in plan.leaves],
    }


class AccountDeletionIn(BaseModel):
    #: typed by the person: their own email, so nobody deletes an account by a stray click
    confirm_email: str


@router.delete("/me", status_code=204)
async def delete_me(
    data: AccountDeletionIn, request: Request, response: Response, who: SessionUser
) -> None:
    """Deletes the account, now and for good. 422 `confirmation_mismatch` when the email is not
    theirs; 409 `account_deletion_blocked` (with `blockers`) when something must be settled
    first. The session goes with the account, and the answer expires its cookies."""
    user_id, token = who
    async with owner_scope(request.app.state.owner_factory) as session:
        plan = await accounts.delete_account(session, user_id, data.confirm_email)
    # committed: the deleted workspaces' gateway keys are of no use to anybody now (best effort)
    await entitlements.revoke_gateway_keys(ref.id for ref in plan.deletes)
    await support.forget_person(user_id)  # what they wrote to support goes too (best effort)
    drop_cached_token(token)
    drop_cached_actors()  # this replica now; the others get the access event of the commit
    expire_session_cookies(request, response)


# ── Several workspaces per instance (ADR-002 phase B, issue #43) ────────────
# These read and write across workspaces (the caller's memberships, the instance's workspace
# count), so they run as the owner role, filtered by the caller. The web shows them in the sidebar
# switcher (Pen E98).


class WorkspaceIn(BaseModel):
    name: str


class ActiveIn(BaseModel):
    workspace_id: uuid.UUID


def _workspace_out(w: workspaces.WorkspaceSummary) -> dict:
    return {
        "id": str(w.id),
        "name": w.name,
        "role": w.role,
        "active": w.active,
        "project_count": w.project_count,
        "suspended": w.suspended,
    }


@router.get("/workspaces")
async def my_workspaces(request: Request, actor: LenientActor) -> list[dict]:
    """The workspaces the caller belongs to; `active` marks the one this request acts in."""
    async with owner_scope(request.app.state.owner_factory) as session:
        found = await workspaces.list_for_user(session, actor.user_id, actor.workspace_id)
    return [_workspace_out(w) for w in found]


@router.post("/workspaces", status_code=201)
async def create_workspace(data: WorkspaceIn, request: Request, actor: CurrentActor) -> dict:
    """Creates a workspace through the edition's `WorkspaceProvisioning` and makes the caller its
    owner. 409 `workspace_limit` when the edition (Community: one) does not allow another. The new
    workspace is not activated: the caller switches with `POST /v1/workspaces/active`."""
    async with owner_scope(request.app.state.owner_factory) as session:
        ws, _ = await workspaces.create_workspace(session, actor, data.name)
        return {"id": str(ws.id), "name": ws.name, "role": Role.OWNER, "active": False}


@router.post("/workspaces/active")
async def activate_workspace(data: ActiveIn, request: Request, actor: LenientActor) -> dict:
    """The caller chooses the workspace this web session acts in (403 unless they are a member)."""
    token = token_from(request)
    async with owner_scope(request.app.state.owner_factory) as session:
        try:
            chosen = await workspaces.switch_workspace(session, actor, data.workspace_id, token)
        except SuspendedError:
            raise  # ADR-054: the switcher shows it as suspended; entering it is refused with its code
        except ForbiddenError as exc:
            raise HTTPException(status_code=403, detail="not a member of that workspace") from exc
        found = await workspaces.list_for_user(session, actor.user_id, chosen.workspace_id)
    drop_cached_token(token)  # this replica re-resolves now; the others within the cache TTL
    return {
        "workspace_id": str(chosen.workspace_id),
        "role": chosen.role,
        "workspaces": [_workspace_out(w) for w in found],
    }


@router.patch("/me")
async def patch_me(data: MePatch, actor: CurrentActor, db: Db) -> dict:
    member = (
        await db.execute(select(Member).where(Member.user_id == actor.user_id))
    ).scalar_one_or_none()
    if member is None:
        raise HTTPException(status_code=404, detail="member not found")
    if data.language in ("es", "en"):
        member.language = data.language
    if data.theme in ("dark", "light", "system"):
        member.theme = data.theme
    return {"language": member.language, "theme": member.theme}


@router.get("/members")
async def members(actor: CurrentActor, db: Db) -> list[dict]:
    return [_member_out(m) for m in await workspaces.list_members(db, actor)]


def _member_out(m: Member) -> dict:
    return {"id": str(m.id), "email": m.email, "name": m.name, "role": m.role}


class InvitationIn(BaseModel):
    email: str
    role: Role = Role.VIEWER
    # ADR-038: where the person lands besides the workspace. A project needs no team and vice versa.
    team_id: uuid.UUID | None = None
    project_id: uuid.UUID | None = None
    project_role: Role | None = None


def _invitation_out(inv, token: str | None = None) -> dict:
    out = {
        "id": str(inv.id),
        "email": inv.email,
        "role": inv.role,
        "team_id": str(inv.team_id) if inv.team_id else None,
        "project_id": str(inv.project_id) if inv.project_id else None,
        "project_role": inv.project_role,
        "expires_at": inv.expires_at.isoformat(),
        # when it was sent: the invitations list shows «enviada hace 2 días»
        "created_at": inv.created_at.isoformat() if inv.created_at else None,
    }
    return {**out, "token": token} if token else out


@router.post("/invitations", status_code=201)
async def invite(data: InvitationIn, actor: CurrentActor, db: Db) -> dict:
    inv, token = await workspaces.invite(
        db,
        actor,
        data.email,
        data.role,
        team_id=data.team_id,
        project_id=data.project_id,
        project_role=data.project_role,
    )
    # the link is always returned; the email goes out too only when the instance has SMTP
    emailed = await workspaces.deliver_invitation(db, actor, inv, token)
    return {**_invitation_out(inv, token), "email_sent": emailed}


@router.get("/invitations")
async def invitations(actor: CurrentActor, db: Db) -> list[dict]:
    """The open invitations (owner only)."""
    return [_invitation_out(i) for i in await workspaces.list_invitations(db, actor)]


class AcceptIn(BaseModel):
    token: str


@router.post("/invitations/accept")
async def accept_invitation(data: AcceptIn, request: Request, actor: CurrentActor) -> dict:
    """For someone already in a workspace: applies the team and project of an invitation sent to
    their email; if it comes from another workspace of the instance they join it and this session
    moves there. A new person gets the same when they sign in with the invitation. The token alone
    finds the invitation, in any workspace, hence the owner role (filtered by token and caller)."""
    token = token_from(request)
    async with owner_scope(request.app.state.owner_factory) as session:
        out = await workspaces.accept_invitation(session, actor, data.token)
        if out["workspace_id"] != str(actor.workspace_id):
            await workspaces.switch_workspace(session, actor, uuid.UUID(out["workspace_id"]), token)
    drop_cached_token(token)
    return out


@router.delete("/invitations/{invitation_id}", status_code=204)
async def revoke_invitation(invitation_id: uuid.UUID, actor: CurrentActor, db: Db) -> None:
    await workspaces.revoke_invitation(db, actor, invitation_id)


class MemberPatch(BaseModel):
    role: Role


@router.patch("/members/{member_id}")
async def patch_member(
    member_id: uuid.UUID, data: MemberPatch, actor: CurrentActor, db: Db
) -> dict:
    return _member_out(await workspaces.set_role(db, actor, member_id, data.role))


@router.delete("/members/{member_id}", status_code=204)
async def remove_member(member_id: uuid.UUID, actor: CurrentActor, db: Db) -> None:
    await workspaces.remove_member(db, actor, member_id)


@router.get("/sun")
async def solar_day(
    actor: CurrentActor, db: Db, lat: float, lon: float, date: date, tz: str = "Europe/Madrid"
) -> dict:
    actor.read()
    day = sun.solar_day(
        date, lat, lon, tz, await settings_svc.load_thresholds(db, actor.workspace_id)
    )
    # ISO-8601 instants with the zone offset, as the location sun endpoint returns them.
    iso = lambda d: d.isoformat() if d else None  # noqa: E731
    return {
        "date": day.date.isoformat(),
        "sunrise": iso(day.sunrise),
        "sunrise_azimuth": day.sunrise_azimuth,
        "sunset": iso(day.sunset),
        "sunset_azimuth": day.sunset_azimuth,
        "noon": iso(day.noon),
        "noon_elevation": day.noon_elevation,
        "state": day.state,
        "windows": [
            {"kind": w.kind, "start": iso(w.start), "end": iso(w.end)} for w in day.windows
        ],
    }


@router.get("/assets/{asset_id}/derivatives")
async def asset_derivatives(asset_id: uuid.UUID, actor: CurrentActor, db: Db) -> list[dict]:
    """The renditions made for an original (ADR-028), with what the quality search measured."""
    actor.read()
    row = await db.get(Asset, asset_id)
    if row is None or row.storage != "object":
        raise HTTPException(status_code=404, detail="asset not found")
    await media.authorize_asset_read(db, actor, row)
    out = []
    for name, d in sorted((await derivatives_svc.existing(db, row.id)).items()):
        a = await db.get(Asset, d.asset_id)
        out.append(
            {
                "profile": name,
                "asset": str(d.asset_id),
                "mime": a.mime if a else None,
                "width": a.width if a else None,
                "height": a.height if a else None,
                "bytes": a.bytes if a else None,
                "metrics": d.metrics,
            }
        )
    return out


@router.get("/assets/{asset_id}")
async def asset(
    asset_id: uuid.UUID,
    request: Request,
    actor: CurrentActor,
    db: Db,
    w: int | None = Query(default=None, ge=1, le=8000),
    original: bool = False,
    listen: Literal["opus", "aac"] | None = None,
) -> Response:
    """The stored file. For an image with renditions (ADR-028) and a client that accepts AVIF or
    WebP, the best rendition for `w` is served instead (`original=true` forces the original).
    For audio, `listen=opus|aac` serves the normalised listening rendition when it exists."""
    actor.read()
    row = await db.get(Asset, asset_id)  # RLS: another workspace's asset does not exist here
    if row is not None and row.storage == "external":
        # A hotlinked reference (ADR-026): the browser loads the provider's URL itself.
        if not row.key.startswith("https://images.unsplash.com/"):
            raise HTTPException(status_code=404, detail="asset not found")
        await media.authorize_asset_read(db, actor, row)  # ADR-038: before telling where it is
        return RedirectResponse(row.key, status_code=307)
    if row is None or row.storage != "object":
        raise HTTPException(status_code=404, detail="asset not found")
    await media.authorize_asset_read(db, actor, row)
    served = row
    if not original and (row.mime or "").startswith("image/"):
        chosen = await derivatives_svc.choose(db, row.id, request.headers.get("accept", ""), w)
        if chosen is not None and chosen.storage == "object":
            served = chosen
    elif not original and listen and (row.mime or "").startswith("audio/"):
        heard = await derivatives_svc.listening(db, row, listen)
        if heard is not None and heard.storage == "object":
            served = heard
    data = await request.app.state.storage.get(served.key)
    headers = {
        "Cache-Control": "private, max-age=86400",
        # Stored files are untrusted: never sniffed, never allowed to run script from our origin.
        "X-Content-Type-Options": "nosniff",
        "Content-Security-Policy": "sandbox",
    }
    if (row.mime or "").startswith("image/"):
        headers["Vary"] = "Accept"  # the same URL answers AVIF, WebP or the original
        if (
            served is row
            and not original
            and any(
                f"image/{f}" in request.headers.get("accept", "").lower() for f in ("avif", "webp")
            )
            and derivatives.profiles_for(row.kind, row.mime or "", row.origin or "")
        ):
            # The original stands in until the worker has made the renditions: a browser must not
            # keep the heavy file for a day under a URL that will soon answer a light one.
            headers["Cache-Control"] = "private, max-age=60"
    if not media.is_inline_safe(served.mime):
        headers["Content-Disposition"] = "attachment"
    return Response(content=data, media_type=served.mime, headers=headers)
