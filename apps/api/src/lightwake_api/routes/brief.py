# SPDX-License-Identifier: AGPL-3.0-or-later
"""The project brief: read it, write it field by field, and ask the assistant to put a pasted brief
in order. Thin layer over `services.briefs` and `assistant.brief`."""

from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from lightwake_api.deps import CurrentActor, Db
from lightwake_api.providers import AppSettings, ModelForDep, TransportDep
from lightwake_api.routes.assistant import _runtime
from lightwake_domain.assistant import brief as brief_ai
from lightwake_domain.schemas import BriefIn
from lightwake_domain.services import briefs as svc

router = APIRouter(prefix="/v1", tags=["brief"])


@router.get("/projects/{ref}/brief")
async def get_brief(ref: str, actor: CurrentActor, db: Db) -> dict[str, Any]:
    """The brief, or an empty one (`exists: false`) when none was written."""
    return await svc.get_brief(db, actor, ref)


@router.patch("/projects/{ref}/brief")
async def patch_brief(ref: str, data: BriefIn, actor: CurrentActor, db: Db) -> dict[str, Any]:
    """Only the fields sent change; `null` clears a nullable one. Idempotent."""
    return await svc.upsert_brief(db, actor, ref, data)


@router.get("/projects/{ref}/brief/structure-prompt")
async def structure_prompt(
    ref: str,
    actor: CurrentActor,
    db: Db,
    locale: Annotated[str, Query(pattern="^(es|en)$")] = "es",
) -> dict[str, Any]:
    """The message that asks the Writer for parts and shots from the brief (sent as a normal
    assistant message; what comes back is the usual cards)."""
    return await svc.structure_prompt(db, actor, ref, locale)


class OrganizeIn(BaseModel):
    text: str = Field(min_length=1, max_length=brief_ai.MAX_TEXT_CHARS)
    locale: str = Field(default="es", pattern="^(es|en)$")


@router.get("/projects/{ref}/brief/organize/estimate")
async def organize_estimate(
    ref: str,
    actor: CurrentActor,
    db: Db,
    model_for: ModelForDep,
    chars: Annotated[int, Query(ge=0, le=brief_ai.MAX_TEXT_CHARS)] = 0,
) -> dict[str, Any]:
    """What «Ordenar con el asistente» would cost: nothing is sent to any model."""
    return await brief_ai.estimate(db, actor, ref, chars, model_for)


@router.post("/projects/{ref}/brief/organize")
async def organize(
    ref: str,
    data: OrganizeIn,
    request: Request,
    actor: CurrentActor,
    settings: AppSettings,
    model_for: ModelForDep,
    transport: TransportDep,
) -> dict[str, Any]:
    """A proposal of field values read from the pasted text. Writes nothing: the person accepts
    each field with PATCH. The cost is recorded as a Generation."""
    return await brief_ai.organize(
        request.app.state.app_factory,
        actor,
        ref,
        data.text,
        locale=data.locale,
        runtime=_runtime(settings, transport),
        model_for=model_for,
    )
