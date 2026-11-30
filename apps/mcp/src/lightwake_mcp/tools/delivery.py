# SPDX-License-Identifier: AGPL-3.0-or-later
"""Client delivery: the dossier PDF and the share links (services.dossier, services.share).

Privacy is the services' call, never bypassed here: a private project gets no share link, and its
dossier needs the owner role (a write token is capped to editor, so it is refused).
"""

from datetime import date
from typing import Annotated, Any
import uuid

from pydantic import Field
from pydantic_core import to_jsonable_python

from lightwake_domain.services import dossier as dossier_svc
from lightwake_domain.services import share as share_svc
from lightwake_mcp.scopes import READ_ONLY, WRITES
from lightwake_mcp.tools import Ctx


def _export(e: Any) -> dict[str, Any]:
    return to_jsonable_python(
        {
            "id": e.id,
            "kind": e.kind,
            "status": e.status,
            "asset_id": e.asset_id,
            "error": e.error,
            "created_at": e.created_at,
        }
    )


def register(ctx: Ctx) -> None:
    mcp, scoped = ctx.mcp, ctx.scoped

    @mcp.tool(tags=WRITES)
    async def request_dossier(
        project: str,
        references: Annotated[
            list[uuid.UUID] | None, Field(max_length=dossier_svc.MAX_REFERENCES)
        ] = None,
        dates: Annotated[list[date] | None, Field(max_length=dossier_svc.MAX_DATES)] = None,
    ) -> dict[str, Any]:
        """Queue the client dossier PDF (worker job). `references` are library reference ids to
        include, each marked «reference only»; `dates` are the shoot days for the sun windows
        (default: the project's own shoot window). Each call queues a new dossier; poll
        list_dossiers until it is done. A PRIVATE project's dossier is refused to this token (the
        owner makes it in the app). The PDF itself is downloaded in the web app."""
        async with scoped() as (s, a):
            export, job = await dossier_svc.request_dossier(
                s, a, project, references=references, dates=dates
            )
            await s.refresh(export)
            return {**_export(export), "job_id": str(job.id)}

    @mcp.tool(tags=READ_ONLY)
    async def list_dossiers(project: str) -> list[dict[str, Any]]:
        """Dossier exports of the project, newest first: status (pending, running, done, failed)
        and, once done, the asset id."""
        async with scoped() as (s, a):
            return [_export(e) for e in await dossier_svc.list_dossiers(s, a, project)]

    @mcp.tool(tags=WRITES)
    async def create_share(
        project: str,
        label: str = "",
        expires_in_days: Annotated[
            int, Field(ge=1, le=share_svc.MAX_DAYS)
        ] = share_svc.DEFAULT_DAYS,
    ) -> dict[str, Any]:
        """Create a client share link (read-only view with favourites and comments). The clear
        `token` is in this answer ONLY and cannot be shown again: hand it to the owner or
        the client, never log it. Not idempotent (each call makes a new link; a project allows a
        few active ones). A private project cannot be shared: the service refuses it."""
        async with scoped() as (s, a):
            row, token = await share_svc.create_share(
                s, a, project, label=label, expires_in_days=expires_in_days
            )
            return {**share_svc.share_out(row), "token": token}

    @mcp.tool(tags=WRITES)
    async def list_shares(project: str) -> list[dict[str, Any]]:
        """The share links of a project, newest first, with status (active, expired, revoked),
        last view and how many favourites and comments each has. Never the token."""
        async with scoped() as (s, a):
            return to_jsonable_python(await share_svc.list_shares(s, a, project))

    @mcp.tool(tags=WRITES)
    async def revoke_share(project: str, share_id: uuid.UUID) -> dict[str, Any]:
        """Revoke a share link at once. Idempotent: revoking a revoked link changes nothing."""
        async with scoped() as (s, a):
            return share_svc.share_out(await share_svc.revoke_share(s, a, project, share_id))

    @mcp.tool(tags=WRITES)
    async def share_feedback(project: str, share_id: uuid.UUID) -> list[dict[str, Any]]:
        """What the client marked through one link: favourite and comment per shot, in shot order."""
        async with scoped() as (s, a):
            return to_jsonable_python(await share_svc.share_feedback(s, a, project, share_id))
