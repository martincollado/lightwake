# SPDX-License-Identifier: AGPL-3.0-or-later
"""`GET /v1/projects/{ref}/live`: the real-time socket of one project (ADR-038 §3).

Joining is the only moment access is decided: the connecting actor resolves the project through
`get_project`, exactly like any other route, so whatever the access rules say about who may see a
project (membership, teams) applies here with no second copy of them. NOTIFY is not scoped by
row-level security, so the hub only forwards what names this workspace and this project.

Failure modes the browser can tell apart (it does not retry the 44xx ones):
- a bad `Origin` is refused at the handshake (HTTP 403): a page of another site must not be able
  to open a socket with the visitor's cookie;
- 4401 not signed in, 4403 may not see the project, 4404 no such project (or live turned off).

Client to server (JSON text frames, at most `LIVE_MAX_MESSAGE_BYTES`):
  {"type":"presence","cursor":{"x","y"}|null,"selection":["<node id>"…],
   "viewport":{"x","y","zoom"}|null,"editing":{"kind","id"}|null}   (keys sent are merged)
  {"type":"ping"} / {"type":"pong"}
Server to client: hello, joined, left, presence, event, resync, ping, pong (see `live.hub`).
"""

import asyncio
import re
import uuid

from fastapi import APIRouter, HTTPException, WebSocket, WebSocketDisconnect
from sqlalchemy import select
import structlog

from lightwake_api.auth import actor_for
from lightwake_api.live.hub import (
    CLOSE_FORBIDDEN,
    CLOSE_NOT_FOUND,
    CLOSE_TOO_BIG,
    CLOSE_UNAUTHENTICATED,
    MAX_IMAGE_CHARS,
    MAX_NAME_CHARS,
    Hub,
    Peer,
    PeerInfo,
    pick_color,
)
from lightwake_api.settings import Settings
from lightwake_domain.db import workspace_scope
from lightwake_domain.errors import ForbiddenError, NotFoundError
from lightwake_domain.persistence.models import AuthUser, Member
from lightwake_domain.services.common import get_project

router = APIRouter(prefix="/v1", tags=["live"])
log = structlog.get_logger()

_LOCAL = re.compile(r"^http://(localhost|127\.0\.0\.1|\[::1\])(:\d+)?$")


def origin_allowed(ws: WebSocket, settings: Settings) -> bool:
    """A browser always sends `Origin` on a WebSocket; it must be this instance's own page.

    No `Origin` means no browser (a script, the tests): fine when it carries its own bearer token
    or the instance runs the development bypass, never for a bare cookie (that is how a foreign
    page would arrive)."""
    origin = ws.headers.get("origin")
    if origin is None:
        return settings.dev_auth_bypass or ws.headers.get("authorization") is not None
    origin = origin.rstrip("/")
    if origin in settings.allowed_live_origins:
        return True
    return settings.dev_auth_bypass and _LOCAL.match(origin) is not None


def _short(value: str | None, limit: int) -> str | None:
    return value[:limit] if value else None


@router.websocket("/projects/{ref}/live")
async def project_live(ws: WebSocket, ref: str) -> None:
    state = ws.app.state
    settings: Settings = state.settings
    if not origin_allowed(ws, settings):
        await ws.close(code=1008)  # before accept: the handshake is refused (HTTP 403)
        return
    await ws.accept()
    hub: Hub | None = getattr(state, "hub", None)
    if hub is None:
        await ws.close(code=CLOSE_NOT_FOUND)
        return
    try:
        actor = await actor_for(
            ws, state.owner_factory, settings.dev_auth_bypass, settings.owner_email
        )
    except HTTPException as exc:
        await ws.close(code=CLOSE_UNAUTHENTICATED if exc.status_code == 401 else CLOSE_FORBIDDEN)
        return
    try:
        async with workspace_scope(state.app_factory, actor.workspace_id) as db:
            project = await get_project(db, actor, ref)
            member = (
                await db.execute(
                    select(Member.id, Member.name, Member.email).where(
                        Member.workspace_id == actor.workspace_id, Member.user_id == actor.user_id
                    )
                )
            ).one_or_none()
            user = (
                await db.execute(
                    select(AuthUser.name, AuthUser.image).where(AuthUser.id == actor.user_id)
                )
            ).one_or_none()
    except NotFoundError:
        await ws.close(code=CLOSE_NOT_FOUND)
        return
    except ForbiddenError:
        await ws.close(code=CLOSE_FORBIDDEN)
        return

    name = (user.name if user else None) or (member.name if member else None)
    name = name or ((member.email if member else actor.user_id).split("@")[0])
    identity = str(member.id) if member else actor.user_id
    info = PeerInfo(
        peer=uuid.uuid4().hex[:12],
        user=actor.user_id,
        member=str(member.id) if member else None,
        name=_short(name, MAX_NAME_CHARS) or "?",
        image=_short(user.image if user else None, MAX_IMAGE_CHARS),
        color=pick_color(identity, actor.user_id, hub.colors_in(actor.workspace_id, project.id)),
    )
    peer = Peer(
        info=info,
        workspace_id=actor.workspace_id,
        project_id=project.id,
        send=ws.send_text,
        close=lambda code: ws.close(code=code),
    )
    hub.join(peer)
    try:
        while True:
            async with asyncio.timeout(settings.live_idle_timeout_s + settings.live_heartbeat_s):
                text = await ws.receive_text()
            if hub.receive(peer, text) is not None:
                await ws.close(code=CLOSE_TOO_BIG)
                return
    except WebSocketDisconnect, TimeoutError, RuntimeError:
        pass  # gone, idle or already closed by the hub
    finally:
        hub.leave(peer)
