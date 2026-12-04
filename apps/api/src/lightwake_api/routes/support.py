# SPDX-License-Identifier: AGPL-3.0-or-later
"""Support tickets from the studio (ADR-046, `SupportDesk`). A thin layer over
`lightwake_domain.services.support`: the edition's desk stores and answers, Community has none
(`GET /v1/support` says so and the writes answer 409 `support_unavailable`). Every call is about the
session's own person: there is no way to name someone else's tickets."""

from typing import Any, Literal
import uuid

from fastapi import APIRouter
from pydantic import BaseModel, Field

from lightwake_api.deps import CurrentActor
from lightwake_domain.extensions.protocols import SUPPORT_KINDS
from lightwake_domain.services import support

router = APIRouter(prefix="/v1/support", tags=["support"])

Kind = Literal[SUPPORT_KINDS]  # ty: ignore[invalid-type-form]


class TicketIn(BaseModel):
    kind: Kind
    subject: str = Field(min_length=1, max_length=support.MAX_SUBJECT * 2)
    body: str = Field(min_length=1, max_length=support.MAX_BODY * 2)
    #: where it was opened from: the one piece of context only the client knows
    path: str | None = Field(default=None, max_length=support.MAX_PATH * 2)
    locale: Literal["es", "en"] = "es"


class ReplyIn(BaseModel):
    body: str = Field(min_length=1, max_length=support.MAX_BODY * 2)


@router.get("")
async def desk(actor: CurrentActor) -> dict[str, Any]:
    """Whether this instance has a desk, or only an address to write to."""
    actor.read()
    return support.desk_info()


@router.get("/tickets")
async def my_tickets(actor: CurrentActor) -> list[dict[str, Any]]:
    return await support.my_tickets(actor)


@router.post("/tickets", status_code=201)
async def open_ticket(data: TicketIn, actor: CurrentActor) -> dict[str, Any]:
    return await support.open_ticket(
        actor,
        kind=data.kind,
        subject=data.subject,
        body=data.body,
        path=data.path,
        locale=data.locale,
    )


@router.get("/tickets/{ticket_id}")
async def thread(ticket_id: uuid.UUID, actor: CurrentActor) -> dict[str, Any]:
    return await support.get_thread(actor, ticket_id)


@router.post("/tickets/{ticket_id}/messages", status_code=201)
async def reply(ticket_id: uuid.UUID, data: ReplyIn, actor: CurrentActor) -> dict[str, Any]:
    return await support.reply(actor, ticket_id, data.body)
