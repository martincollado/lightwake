# SPDX-License-Identifier: AGPL-3.0-or-later
"""The assistant (ADR-025): status, findings, thread, messages (JSON or NDJSON) and cards.

Thin layer over `lightwake_domain.assistant.service`. The message route does not do the work on the
request: a `Job` runs it in its own task with its own sessions, so a client that leaves does not
cancel a turn half way (the cap is already reserved and the message must be stored).
"""

from typing import Any
import uuid

from fastapi import APIRouter, Request, Response
from fastapi.responses import StreamingResponse

from lightwake_api.assistant_contract import FeedbackIn, MessageIn, ThreadRenameIn
from lightwake_api.deps import CurrentActor, Db
from lightwake_api.providers import AppSettings, ModelForDep, TransportDep
from lightwake_api.routes import drone_briefing as drone_route
from lightwake_domain.ai.transport import (
    GuardrailBlockedError,
    GuardrailFailedError,
    ProviderError,
    Transport,
)
from lightwake_domain.assistant import feedback, service
from lightwake_domain.assistant.profiles import SPECIALISTS as SPECIALIST_IDS
from lightwake_domain.assistant.stream import NDJSON, Job, wants_ndjson
from lightwake_domain.enums import Role
from lightwake_domain.services import tides as tides_svc
from lightwake_domain.services import weather as weather_svc
from lightwake_domain.services.common import get_project

router = APIRouter(prefix="/v1", tags=["assistant"])


def _managed_prompts(settings: Any) -> tuple[str, ...]:
    """The specialists whose instructions the gateway serves, or none when Lightwake's own apply."""
    features = settings.gateway_features
    if settings.ai_backend != "litellm" or not features.managed_prompts:
        return ()
    served = dict(features.prompts)
    return tuple(specialist for specialist in SPECIALIST_IDS if specialist in served)


def _runtime(settings: Any, transport: Transport | None = None) -> service.Runtime:
    """The instance facts. With a transport, the read tools can reach tides and weather (each only
    when its own switch is on; a fresh source per turn, so its memo lives one turn)."""
    tide = weather = drone = None
    if transport is not None:
        tide = lambda: tides_svc.TideSource(  # noqa: E731
            transport=transport,
            network_enabled=settings.tides_network_enabled,
            base_url=settings.tides_base_url,
            user_agent=settings.tides_user_agent,
        )
        weather = lambda: weather_svc.configured_source(  # noqa: E731
            transport,
            network_enabled=settings.weather_network_enabled,
            provider=settings.weather_provider,
            base_url=settings.weather_base_url,
            api_key=settings.weather_api_key,
            user_agent=settings.weather_user_agent,
        )
        drone = lambda: drone_route.source(settings, transport)  # noqa: E731
    return service.Runtime(
        network_enabled=settings.ai_network_enabled,
        managed_providers=settings.managed_providers,
        tide_source=tide,
        weather_source=weather,
        drone_source=drone,
        lens_ui_url=settings.lens_ui_url,
        lens_feedback=settings.lens_feedback,
        traces_on=settings.lens_config() is not None,
        managed_prompts=_managed_prompts(settings),
    )


@router.get("/assistant/status")
async def status(
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    screen: str | None = None,
    project: str | None = None,
) -> dict:
    return await service.get_status(
        db, actor, runtime=_runtime(settings), screen=screen, project_ref=project
    )


@router.post("/assistant/messages/{message_id}/feedback")
async def message_feedback(
    message_id: uuid.UUID,
    data: FeedbackIn,
    request: Request,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    transport: TransportDep,
    locale: str | None = None,
) -> dict:
    """Thumbs up/down (and an optional comment) on one of the caller's own assistant answers.
    Kept on the message and forwarded to Lens as feedback on the turn's trace, beside the response
    (the outcome is stored on the message; a failure never reaches the caller)."""
    view, trace_id, version = await service.apply_feedback(
        db, actor, message_id, data.score, data.comment, runtime=_runtime(settings), locale=locale
    )
    feedback.spawn(
        feedback.forward(
            request.app.state.app_factory,
            actor.workspace_id,
            message_id,
            # the view of a member has no trace id (it is the owner's); Lens needs it all the same
            trace_id,
            version,
            str(actor.user_id),
            settings.lens_feedback,
            transport,
        )
    )
    return view


@router.delete("/assistant/messages/{message_id}/feedback")
async def clear_message_feedback(
    message_id: uuid.UUID,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    locale: str | None = None,
) -> dict:
    """Takes back the thumbs on one of the caller's own answers. Idempotent; not sent to Lens."""
    return await service.clear_feedback(
        db, actor, message_id, runtime=_runtime(settings), locale=locale
    )


@router.get("/assistant/quality")
async def quality(actor: CurrentActor, db: Db, settings: AppSettings) -> dict:
    """The «Quality and traces» card: trace state and the last 7 days of thumbs for everyone in
    the workspace; the Lens page and the source of the instructions for the owner only."""
    return await service.get_quality(db, actor, runtime=_runtime(settings))


@router.get("/projects/{ref}/assistant/{specialist}/findings")
async def findings(
    ref: str, specialist: str, actor: CurrentActor, db: Db, locale: str | None = None
) -> dict:
    return await service.list_findings(db, actor, ref, specialist, locale)


@router.get("/projects/{ref}/assistant/{specialist}/thread")
async def thread(
    ref: str,
    specialist: str,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    locale: str | None = None,
    thread_id: str | None = None,
) -> dict:
    return await service.get_thread(
        db, actor, ref, specialist, runtime=_runtime(settings), locale=locale, thread_id=thread_id
    )


@router.get("/projects/{ref}/assistant/{specialist}/threads")
async def threads(
    ref: str, specialist: str, actor: CurrentActor, db: Db, locale: str | None = None
) -> dict:
    return await service.list_threads(db, actor, ref, specialist, locale=locale)


@router.post("/projects/{ref}/assistant/{specialist}/threads", status_code=201)
async def create_thread(
    ref: str,
    specialist: str,
    actor: CurrentActor,
    db: Db,
    settings: AppSettings,
    locale: str | None = None,
) -> dict:
    return await service.create_thread(
        db, actor, ref, specialist, runtime=_runtime(settings), locale=locale
    )


@router.patch("/projects/{ref}/assistant/{specialist}/threads/{thread_id}")
async def rename_thread(
    ref: str,
    specialist: str,
    thread_id: str,
    data: ThreadRenameIn,
    actor: CurrentActor,
    db: Db,
    locale: str | None = None,
) -> dict:
    return await service.rename_thread(
        db, actor, ref, specialist, thread_id, data.title, locale=locale
    )


@router.delete("/projects/{ref}/assistant/{specialist}/threads/{thread_id}", status_code=204)
async def delete_thread(
    ref: str, specialist: str, thread_id: str, actor: CurrentActor, db: Db
) -> Response:
    await service.delete_thread(db, actor, ref, specialist, thread_id)
    return Response(status_code=204)


@router.post("/projects/{ref}/assistant/{specialist}/turns/{turn_id}/cancel")
async def cancel_turn(ref: str, specialist: str, turn_id: str, actor: CurrentActor, db: Db) -> dict:
    """Stops a live turn of the caller. `stopped: false` when it was already over."""
    await get_project(db, actor, ref, Role.EDITOR)  # a project the caller is not on does not exist
    return {"stopped": await service.cancel_turn(actor, turn_id)}


@router.post("/projects/{ref}/assistant/{specialist}/messages")
async def post_message(
    ref: str,
    specialist: str,
    data: MessageIn,
    request: Request,
    actor: CurrentActor,
    settings: AppSettings,
    model_for: ModelForDep,
    transport: TransportDep,
) -> Any:
    """NDJSON when the client asks for `application/x-ndjson`, else the final message as JSON.

    Refusals (role, switch, cap, bad input) are real HTTP statuses: the turn raises before its
    first event and `wait_started` re-raises it here, before any stream is opened."""
    factory = request.app.state.app_factory

    def produce():
        return service.send_message(
            factory,
            actor,
            ref,
            specialist,
            data.text,
            context=data.context.model_dump(),
            locale=data.locale,
            runtime=_runtime(settings, transport),
            model_for=model_for,
            thread_id=data.thread_id,
            replace_last=data.replace_last,
            mentions=None if data.mentions is None else [m.model_dump() for m in data.mentions],
        )

    job = Job(produce).start()
    await job.wait_started()
    if wants_ndjson(request.headers.get("accept")):
        return StreamingResponse(
            job.lines(),
            media_type=NDJSON,
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"},
        )
    last: dict[str, Any] = {}
    async for event in job.events(heartbeats=False):
        last = event
    if last.get("event") in ("final", "stopped"):
        return last["message"]
    if last.get("code") == "guardrail_blocked":
        raise GuardrailBlockedError(
            "the assistant's safety rule blocked the message", reason=last.get("reason") or "other"
        )
    if last.get("code") == "guardrail_error":
        raise GuardrailFailedError("the assistant's safety check could not run")
    if last.get("code") == "provider_error":
        raise ProviderError("assistant provider error")
    raise RuntimeError("assistant turn failed")


@router.post("/projects/{ref}/assistant/{specialist}/cards/{message_id}/{index}/accept")
async def accept_card(
    ref: str,
    specialist: str,
    message_id: uuid.UUID,
    index: int,
    actor: CurrentActor,
    db: Db,
    locale: str | None = None,
) -> dict:
    return await service.accept_card(db, actor, ref, specialist, message_id, index, locale=locale)


@router.post("/projects/{ref}/assistant/{specialist}/cards/{message_id}/{index}/discard")
async def discard_card(
    ref: str,
    specialist: str,
    message_id: uuid.UUID,
    index: int,
    actor: CurrentActor,
    db: Db,
    locale: str | None = None,
) -> dict:
    return await service.discard_card(db, actor, ref, specialist, message_id, index, locale=locale)
