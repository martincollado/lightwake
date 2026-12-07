# SPDX-License-Identifier: AGPL-3.0-or-later
"""The only place the API touches the network: an httpx transport and the provider wiring.

Nothing here runs unless `AI_NETWORK_ENABLED` is on and the workspace stored a key. Tests swap
`get_transport` and `get_generator_factory` through FastAPI dependency overrides.
"""

from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
import hashlib
import time
from typing import Annotated, Final, Literal

from fastapi import Depends, Request
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_api.settings import Settings
from lightwake_domain import drone_briefing, weather
from lightwake_domain.ai.agents import AgentAssistant, claude_choice, gemini_choice
from lightwake_domain.ai.assistant import AssistantProvider, FakeAssistant
from lightwake_domain.ai.endpoints import GeminiEndpoint, VertexConfig, gemini_endpoint, serves
from lightwake_domain.ai.gemini_models import VERTEX_IMAGE_MODEL
from lightwake_domain.ai.generators import (
    ElevenLabs,
    ElevenLabsMusic,
    ElevenLabsSfx,
    GeminiImage,
    Generator,
    LyriaMusic,
)
from lightwake_domain.ai.httpx_transport import HttpxTransport
from lightwake_domain.ai.specs_researchers import (
    SpecsResearcherFactory,
    default_researcher,
)
from lightwake_domain.ai.transport import HttpRequest, ProviderError, Transport
from lightwake_domain.assistant.model import AgentSpecialist, FakeSpecialist, SpecialistModel
from lightwake_domain.auth import Actor
from lightwake_domain.errors import ConflictError, ValidationError
from lightwake_domain.services import provider_keys

# ── Key check (E20b): one free, read-only request per provider, nothing generated or billed ──

KeyCheck = Literal["ok", "invalid", "unreachable"]
AI_PROVIDERS = frozenset({"anthropic", "gemini", "elevenlabs"})
#: The forecast integrations (ADR-047). Only the one the instance asks is in use
#: (`Settings.weather_spec`); the other is listed as «No se usa».
WEATHER_PROVIDERS: Final = frozenset(p.integration for p in weather.PROVIDERS.values())


def key_check_request(provider: str, api_key: str) -> HttpRequest:
    """The cheapest authenticated call each provider offers: list models, or read the account."""
    if provider == "anthropic":
        return HttpRequest(
            "GET",
            "https://api.anthropic.com/v1/models?limit=1",
            {"x-api-key": api_key, "anthropic-version": "2023-06-01"},
            timeout_s=15,
        )
    if provider == "gemini":
        return HttpRequest(
            "GET",
            "https://generativelanguage.googleapis.com/v1beta/models?pageSize=1",
            {"x-goog-api-key": api_key},
            timeout_s=15,
        )
    if provider == "elevenlabs":
        return HttpRequest(
            "GET", "https://api.elevenlabs.io/v1/user", {"xi-api-key": api_key}, timeout_s=15
        )
    if provider == "pexels":
        return HttpRequest(
            "GET",
            "https://api.pexels.com/v1/search?query=film&per_page=1",
            {"authorization": api_key},
            timeout_s=15,
        )
    if provider == "unsplash":
        return HttpRequest(
            "GET",
            "https://api.unsplash.com/photos?per_page=1",
            {"authorization": f"Client-ID {api_key}"},
            timeout_s=15,
        )
    raise ValidationError("unknown provider", provider=provider)


async def check_key(
    provider: str, api_key: str, transport: Transport
) -> tuple[KeyCheck, int | None]:
    """`ok` on 2xx; `invalid` when the provider refuses the credential (400 with Gemini's
    API_KEY_INVALID, 401, 403); `unreachable` for anything else (network, 429, 5xx)."""
    try:
        r = await transport(key_check_request(provider, api_key))
    except ProviderError:
        return "unreachable", None
    if 200 <= r.status < 300:
        return "ok", r.status
    if r.status in (401, 403) or (r.status == 400 and b"API_KEY_INVALID" in r.body):
        return "invalid", r.status
    return "unreachable", r.status


def network_allowed(settings: Settings, provider: str) -> bool:
    """The instance-wide switch that gates this provider's outgoing calls."""
    if provider in AI_PROVIDERS:
        return settings.ai_network_enabled
    if provider == "aerset":
        return settings.drones_network_enabled
    if provider in WEATHER_PROVIDERS:
        return settings.weather_network_enabled
    return settings.references_network_enabled


#: Aerset's answer to a valid key asking for a date it never answers. It comes after the key is
#: checked and before the studio's allowance is counted, so it proves the key for free.
AERSET_KEY_PROOF: Final = b"briefing.date_out_of_range"


def aerset_check_request(base_url: str, api_key: str) -> HttpRequest:
    """Aerset has no free "who am I" for its `aek_` keys and every briefing spends one of the
    studio's allowance (ADR-047). A date in the past is refused with 422 after the key is checked
    and before anything is counted: 422 with that code means the key opens the briefing, 401/403
    means it does not. Only the instance's base URL, never a workspace's."""
    return HttpRequest(
        "GET",
        f"{base_url.rstrip('/')}{drone_briefing.PATH}?lat=0&lon=0&date=2000-01-01",
        {"Authorization": f"Bearer {api_key}", "Accept": "application/json"},
        timeout_s=15,
    )


async def check_aerset_key(
    base_url: str, api_key: str, transport: Transport
) -> tuple[KeyCheck, int | None]:
    try:
        r = await transport(aerset_check_request(base_url, api_key))
    except ProviderError:
        return "unreachable", None
    if r.status == 422 and AERSET_KEY_PROOF in r.body:
        return "ok", r.status
    if r.status in (401, 403):
        return "invalid", r.status
    return "unreachable", r.status


#: Last «Probar conexión» answer per provider and host: (until, result, status). MET Norway's
#: terms forbid asking again for the same forecast before its `Expires`, so a press inside that
#: time answers from here; a failure is kept a minute, so pressing again cannot hammer it.
_WEATHER_CHECKS: dict[tuple[str, str, str, str], tuple[float, KeyCheck, int | None]] = {}
_CHECK_KEEP_OK_S: Final = 30 * 60.0  # MET Norway's usual `Expires`, when the answer has none
_CHECK_KEEP_FAILED_S: Final = 60.0


def _expires_in(headers: dict[str, str], now: datetime) -> float | None:
    value = next((v for k, v in headers.items() if k.lower() == "expires"), None)
    if not value:
        return None
    try:
        return max((parsedate_to_datetime(value) - now).total_seconds(), 0.0)
    except TypeError, ValueError:
        return None


async def check_weather(
    settings: Settings, transport: Transport, *, clock: Callable[[], float] = time.monotonic
) -> tuple[KeyCheck, int | None]:
    """One forecast for the null island grid cell, from the provider, host and identity the
    instance is set up with. 401/403 is a refused Open-Meteo commercial key (or, for MET Norway,
    a refused `User-Agent`)."""
    spec = settings.weather_spec
    user_agent = (settings.weather_user_agent or "").strip() or weather.DEFAULT_USER_AGENT
    api_key = settings.weather_api_key if spec.id == weather.OPEN_METEO.id else None
    request = weather.build_request(
        spec, 0, 0, user_agent=user_agent, base_url=settings.weather_base_url, api_key=api_key
    )
    # A new key or identity is a new test, never the answer kept for the old one (the key is kept
    # as a digest only).
    key_digest = hashlib.sha256((api_key or "").encode()).hexdigest()[:16]
    memo_key = (spec.id, request.url.split("?", 1)[0], user_agent, key_digest)
    kept = _WEATHER_CHECKS.get(memo_key)
    if kept is not None and clock() < kept[0]:
        return kept[1], kept[2]
    keep = _CHECK_KEEP_FAILED_S
    try:
        r = await transport(request)
    except ProviderError:
        result: tuple[KeyCheck, int | None] = ("unreachable", None)
    else:
        if 200 <= r.status < 300:
            result = ("ok", r.status)
            expires_in = _expires_in(r.headers, datetime.now(UTC))
            keep = _CHECK_KEEP_OK_S if expires_in is None else expires_in
        elif r.status in (401, 403):
            result = ("invalid", r.status)
        else:  # 429 included: throttled is «no answer», and it is not asked again for a while
            result = ("unreachable", r.status)
    _WEATHER_CHECKS[memo_key] = (clock() + keep, *result)
    return result


async def connection_check(
    settings: Settings, provider: str, api_key: str | None, transport: Transport
) -> tuple[str, int | None]:
    """One free read-only call that proves the credential (or, with `api_key=None` on a managed
    instance, the app's own identity on Vertex or the gateway) is accepted. `network_off` when the
    instance switch is off: then nothing leaves. Shared by the old keys route and the integrations
    route, so both answer with the same codes."""
    if provider in WEATHER_PROVIDERS and provider != settings.weather_spec.integration:
        raise ConflictError("this instance does not use this forecast", integration=provider)
    if not network_allowed(settings, provider):
        return "network_off", None
    if provider in WEATHER_PROVIDERS:
        return await check_weather(settings, transport)
    if api_key is None:
        if settings.vertex is None or provider == "aerset":
            raise ValidationError("nothing to test: no key and no instance identity")
        return await check_vertex(settings.vertex, settings.gemini_model_assistant, transport)
    if provider == "aerset":
        return await check_aerset_key(settings.aerset_base_url, api_key, transport)
    return await check_key(provider, api_key, transport)


VERTEX_ERRORS = {
    401: "vertex_permission",  # LiteLLM: virtual key missing or refused
    403: "vertex_permission",  # permission; or LiteLLM: model not allowed for the virtual key
    404: "vertex_model_unavailable",
    429: "vertex_quota",
}


def vertex_check_request(vertex: VertexConfig, model: str) -> HttpRequest:
    """The free call that proves the identity may use Gemini: token counting, nothing billed."""
    return gemini_endpoint(None, vertex).request(
        model,
        {"contents": [{"role": "user", "parts": [{"text": "ping"}]}]},
        timeout_s=15,
        method="countTokens",
    )


async def check_vertex(
    vertex: VertexConfig, model: str, transport: Transport
) -> tuple[str, int | None]:
    """`ok`, or one of the `vertex_*` codes (403 permission or model not enabled in Model Garden,
    404 model unavailable in the region, 429 quota); anything else is `unreachable`."""
    try:
        r = await vertex.bind(transport)(vertex_check_request(vertex, model))
    except ProviderError:
        return "unreachable", None
    if 200 <= r.status < 300:
        return "ok", r.status
    return VERTEX_ERRORS.get(r.status, "unreachable"), r.status


def get_transport() -> Transport:
    return HttpxTransport()


# (provider, kind, api key or None for estimate-only or Vertex) -> generator
GeneratorFactory = Callable[[str, str, str | None], Generator]


def default_generator_factory(
    provider: str,
    kind: str,
    api_key: str | None,
    transport: Transport | None = None,
    vertex: VertexConfig | None = None,
    music_location: str | None = None,
    voice_gateway: bool = False,
) -> Generator:
    """`voice_gateway`: the instance's LiteLLM gateway serves ElevenLabs voice (ADR-053); with no
    workspace key, voice goes through it."""
    transport = transport or HttpxTransport()
    if (provider, kind) == ("gemini", "image"):
        return GeminiImage(
            api_key or "",
            transport,
            model=VERTEX_IMAGE_MODEL if vertex else GeminiImage.DEFAULT_MODEL,
            endpoint=gemini_endpoint(api_key, vertex),
        )
    if (provider, kind) == ("elevenlabs", "voice"):
        if api_key is None and voice_gateway and vertex is not None and vertex.gateway:
            return ElevenLabs("", transport, gateway=vertex)
        return ElevenLabs(api_key or "", transport)
    if (provider, kind) == ("elevenlabs", "music"):
        return ElevenLabsMusic(api_key or "", transport)
    if (provider, kind) == ("elevenlabs", "sfx"):
        return ElevenLabsSfx(api_key or "", transport)
    if (provider, kind) == ("gemini", "music"):
        if vertex is None:  # Lyria has no key path: it is Vertex with the instance identity
            raise ValidationError("Lyria needs the Vertex AI backend on this instance")
        return LyriaMusic(transport, GeminiEndpoint(vertex=vertex.in_location(music_location)))
    raise ValidationError("no generator for this provider and kind", provider=provider, kind=kind)


def get_generator_factory(request: Request) -> GeneratorFactory:
    settings = request.app.state.settings
    vertex, where = settings.vertex, settings.vertex_music_location
    voice = serves(settings.managed_providers, "elevenlabs", "voice")
    return lambda provider, kind, key: default_generator_factory(
        provider, kind, key, vertex=vertex, music_location=where, voice_gateway=voice
    )


async def key_for(
    session: AsyncSession, actor: Actor, settings: Settings, provider: str, kind: str | None = None
) -> str | None:
    """The workspace key an adapter needs; None when the instance serves the provider (Vertex), or
    serves it for this kind (ElevenLabs voice through LiteLLM, ADR-053: the instance wins over a
    stored workspace key, which still pays for music and effects)."""
    if serves(settings.managed_providers, provider, kind):
        return None
    return await provider_keys.load_for_adapter(
        session, actor, provider, secrets_key=settings.secrets_key
    )


def get_specs_researcher_factory(
    request: Request, transport: Transport = Depends(get_transport)
) -> SpecsResearcherFactory:
    """(provider, key or None) -> spec-sheet researcher. Tests swap it for a fake."""
    vertex = request.app.state.settings.vertex
    model = request.app.state.settings.research_model
    return lambda provider, key: default_researcher(
        provider,
        key,
        transport,
        vertex=vertex if provider == "gemini" else None,
        gemini_model=model if provider == "gemini" else None,
    )


def app_settings(request: Request) -> Settings:
    return request.app.state.settings


AppSettings = Annotated[Settings, Depends(app_settings)]
TransportDep = Annotated[Transport, Depends(get_transport)]
GeneratorFactoryDep = Annotated[GeneratorFactory, Depends(get_generator_factory)]


async def assistant_for(
    session: AsyncSession, actor: Actor, settings: Settings, transport: Transport
) -> AssistantProvider:
    """The real assistant when the network is allowed: Gemini on a Vertex or gateway instance (no
    key), else Claude with the workspace key; otherwise the fake. Pydantic AI runs all of them
    (ADR-040)."""
    if settings.ai_network_enabled and settings.vertex is not None:
        return AgentAssistant(gemini_choice(settings.vertex, settings.gemini_model_assistant))
    if settings.ai_network_enabled and "anthropic" in await provider_keys.configured_providers(
        session, actor
    ):
        key = await provider_keys.load_for_adapter(
            session, actor, "anthropic", secrets_key=settings.secrets_key
        )
        return AgentAssistant(claude_choice(key))
    return FakeAssistant()


def specialist_model_for(
    settings: Settings, transport: Transport
) -> Callable[[AsyncSession, Actor], Awaitable[SpecialistModel]]:
    """The assistant's model: Gemini on a gateway or Vertex instance (the gateway's OpenAI route
    for `litellm`, Pydantic AI's Google provider for `vertex`); else Claude with a workspace key
    AND the network allowed; in any other case the deterministic fake, which never leaves the
    process. The service reports the truthful state (`no_key`, `offline`) separately."""

    async def make(session: AsyncSession, actor: Actor) -> SpecialistModel:
        if settings.ai_network_enabled and settings.vertex is not None:
            return AgentSpecialist(
                gemini_choice(settings.vertex, settings.gemini_model_assistant),
                gemini_choice(settings.vertex, settings.gemini_model_writer),
            )
        if settings.ai_network_enabled and "anthropic" in await provider_keys.configured_providers(
            session, actor
        ):
            key = await provider_keys.load_for_adapter(
                session, actor, "anthropic", secrets_key=settings.secrets_key
            )
            return AgentSpecialist(claude_choice(key))
        return FakeSpecialist()

    return make


ModelFor = Callable[[AsyncSession, Actor], Awaitable[SpecialistModel]]


def get_model_for(settings: AppSettings, transport: TransportDep) -> ModelFor:
    """Dependency so tests can swap the assistant's model (they never reach the network)."""
    return specialist_model_for(settings, transport)


ModelForDep = Annotated[ModelFor, Depends(get_model_for)]
SpecsResearcherDep = Annotated[SpecsResearcherFactory, Depends(get_specs_researcher_factory)]
