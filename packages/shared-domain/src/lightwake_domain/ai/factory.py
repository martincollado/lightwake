# SPDX-License-Identifier: AGPL-3.0-or-later
"""Which generator adapter runs a (provider, kind): shared by the API (estimates, the single run)
and the worker (queued runs, E2E-08), so both build exactly the same adapter."""

from collections.abc import Callable

from lightwake_domain.ai.endpoints import GeminiEndpoint, VertexConfig, gemini_endpoint
from lightwake_domain.ai.gemini_models import VERTEX_IMAGE_LOCATION, VERTEX_IMAGE_MODEL
from lightwake_domain.ai.generators import (
    ElevenLabs,
    ElevenLabsMusic,
    ElevenLabsSfx,
    GeminiImage,
    Generator,
    LyriaMusic,
)
from lightwake_domain.ai.httpx_transport import HttpxTransport
from lightwake_domain.ai.transport import Transport
from lightwake_domain.errors import ValidationError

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
            endpoint=gemini_endpoint(
                api_key, vertex.in_location(VERTEX_IMAGE_LOCATION) if vertex else None
            ),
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
