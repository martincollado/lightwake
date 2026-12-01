# SPDX-License-Identifier: AGPL-3.0-or-later
"""Settings screen data: the app permissions the caller has granted to each client: the clipper
(`lightwake:capture`) and the native app (`lightwake:mobile`, ADR-049), told apart by `kind`.

Backend only for now: the screen is pending its design in Pen (ADR-044, open question 2). Signed-in
sessions only: a capture or mobile token reaches none of this (`capture_auth` is for `/v1/captures`
and `/v1/mobile`)."""

from typing import Any
import uuid

from fastapi import APIRouter, Request

from lightwake_api import capture_auth
from lightwake_api.deps import CurrentActor
from lightwake_domain.db import owner_scope
from lightwake_domain.services import capture_grants, mcp_oauth

router = APIRouter(prefix="/v1/capture-grants", tags=["capture"])


def _out(g: capture_grants.CaptureGrant) -> dict[str, Any]:
    return {
        "id": str(g.id),
        "client_id": str(g.client_id),
        "client_name": g.client_name,
        "scope": g.scope,
        "kind": "mobile" if g.scope == mcp_oauth.MOBILE else "capture",
        "granted_at": g.granted_at.isoformat(),
        "last_used_at": g.last_used_at.isoformat() if g.last_used_at else None,
    }


@router.get("")
async def list_grants(request: Request, actor: CurrentActor) -> list[dict[str, Any]]:
    async with owner_scope(request.app.state.owner_factory) as session:
        return [_out(g) for g in await capture_grants.list_own(session, actor)]


@router.delete("/{grant_id}", status_code=204)
async def revoke_grant(grant_id: uuid.UUID, request: Request, actor: CurrentActor) -> None:
    async with owner_scope(request.app.state.owner_factory) as session:
        await capture_grants.revoke(session, actor, grant_id=grant_id)
    capture_auth.drop_cached()  # this replica stops trusting the grant now, not in 15 s


@router.delete("/clients/{client_id}", status_code=204)
async def revoke_client(client_id: uuid.UUID, request: Request, actor: CurrentActor) -> None:
    """Every capture permission the caller gave to one client."""
    async with owner_scope(request.app.state.owner_factory) as session:
        await capture_grants.revoke(session, actor, client_id=client_id)
    capture_auth.drop_cached()
