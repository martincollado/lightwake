# SPDX-License-Identifier: AGPL-3.0-or-later
"""«Mejorar con IA» for a project's custom frame style (E101b): what it would cost, and the
proposal. Thin layer over `assistant.frame_style`. Saving the style is the normal project PATCH."""

from typing import Annotated, Any

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, Field

from lightwake_api.deps import CurrentActor, Db
from lightwake_api.providers import AppSettings, ModelForDep, TransportDep
from lightwake_api.routes.assistant import _runtime
from lightwake_domain import frame_styles
from lightwake_domain.assistant import frame_style as style_ai
from lightwake_domain.schemas import FRAME_STYLE_MAX

router = APIRouter(prefix="/v1", tags=["projects"])


class ImproveIn(BaseModel):
    text: str = Field(min_length=1, max_length=FRAME_STYLE_MAX)
    locale: str = Field(default="es", pattern="^(es|en)$")


@router.get("/frame-styles")
async def presets(actor: CurrentActor) -> dict[str, Any]:
    """What each preset adds to the prompt, in the order the settings page shows them."""
    return {
        "presets": [{"key": k.value, "prompt": text} for k, text in frame_styles.FRAGMENTS.items()]
    }


@router.get("/projects/{ref}/frame-style/improve/estimate")
async def improve_estimate(
    ref: str,
    actor: CurrentActor,
    db: Db,
    model_for: ModelForDep,
    chars: Annotated[int, Query(ge=0, le=FRAME_STYLE_MAX)] = 0,
) -> dict[str, Any]:
    """What «Mejorar con IA» would cost: nothing is sent to any model."""
    return await style_ai.estimate(db, actor, ref, chars, model_for)


@router.post("/projects/{ref}/frame-style/improve")
async def improve(
    ref: str,
    data: ImproveIn,
    request: Request,
    actor: CurrentActor,
    settings: AppSettings,
    model_for: ModelForDep,
    transport: TransportDep,
) -> dict[str, Any]:
    """A rewritten style to use or discard. Writes nothing of the project; the cost is recorded
    as a Generation of kind `assistant`."""
    return await style_ai.improve(
        request.app.state.app_factory,
        actor,
        ref,
        data.text,
        locale=data.locale,
        runtime=_runtime(settings, transport),
        model_for=model_for,
    )
