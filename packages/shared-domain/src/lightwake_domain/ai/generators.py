# SPDX-License-Identifier: AGPL-3.0-or-later
"""Paid generation adapters (ADR-013): image (Gemini), voice, music and effects (ElevenLabs).

An adapter estimates cost without any call (`estimate`) and builds the provider request
(`build_request`); `generate` sends it through an injected transport. Prices are configurable
estimates, not a quote: the real cost is whatever the provider reports, recorded afterwards.
Nothing here is called by default, and tests never reach the network.
"""

import base64
from dataclasses import dataclass, field, replace
from decimal import Decimal
import io
import json
import re
from typing import Any, Final, Protocol
import uuid
import wave

from lightwake_domain.ai import gemini_models, music_models, voice_models
from lightwake_domain.ai.endpoints import GeminiEndpoint, VertexConfig
from lightwake_domain.ai.gateway_scope import current_call, gateway_call_id, gateway_cost
from lightwake_domain.ai.transport import HttpRequest, HttpResponse, ProviderError, Transport
from lightwake_domain.errors import ValidationError


@dataclass(frozen=True)
class Estimate:
    cost: Decimal
    unit: str = "USD"
    detail: dict[str, Any] = field(default_factory=dict)


@dataclass(frozen=True)
class GenerationResult:
    content: bytes
    mime: str
    external_ids: dict[str, Any] = field(default_factory=dict)
    actual_cost: Decimal | None = None
    model: str | None = None


class Generator(Protocol):
    provider: str
    kind: str
    model: str

    def estimate(self, params: dict[str, Any]) -> Estimate: ...

    async def generate(self, params: dict[str, Any]) -> GenerationResult: ...


class ImageGenerator(Generator, Protocol):
    """params: prompt (str), optional aspect_ratio, optional reference_images
    (a list of {"mime", "data" (base64)}, attached as image inputs)."""


class VoiceGenerator(Generator, Protocol):
    """params: text (str), voice_id (str), optional stability / similarity."""


class MusicGenerator(Generator, Protocol):
    """params: prompt (str); Lyria also takes negative_prompt and makes ONE fixed ~30 s clip;
    ElevenLabs needs music_length_ms (3000-600000) and takes force_instrumental."""


class SfxGenerator(Generator, Protocol):
    """params: text (str), duration_seconds (0.5-30), optional prompt_influence (0-1)."""


class FakeGenerator:
    """Offline, deterministic. `cost_per_unit` is per image or per 1000 characters."""

    def __init__(
        self,
        kind: str = "image",
        provider: str = "fake",
        cost_per_unit: Decimal = Decimal("0.05"),
        fail: bool = False,
    ) -> None:
        self.kind, self.provider, self.model = kind, provider, "fake-1"
        self.cost_per_unit = cost_per_unit
        self.fail = fail
        self.calls = 0

    def _units(self, params: dict[str, Any]) -> Decimal:
        if self.kind == "image":
            return Decimal(int(params.get("n", 1)))
        if self.kind in ("music", "sfx"):
            return Decimal(1)
        return Decimal(len(str(params.get("text", "")))) / 1000

    def estimate(self, params: dict[str, Any]) -> Estimate:
        return Estimate(cost=(self._units(params) * self.cost_per_unit).quantize(Decimal("0.0001")))

    async def generate(self, params: dict[str, Any]) -> GenerationResult:
        self.calls += 1
        if self.fail:
            raise ProviderError("fake provider failure")
        mime = "image/png" if self.kind == "image" else "audio/mpeg"
        ids: dict[str, Any] = {"fake_id": str(uuid.uuid4())}
        if self.kind in ("music", "sfx"):
            ids["duration_s"] = float(params.get("duration_seconds") or 30)
        return GenerationResult(
            content=b"fake-" + str(params).encode()[:32],
            mime=mime,
            external_ids=ids,
            actual_cost=self.estimate(params).cost,
            model=self.model,
        )


class _HttpGenerator:
    def __init__(self, api_key: str, transport: Transport, model: str) -> None:
        self._api_key = api_key
        self._transport = transport
        self.model = model

    def build_request(self, params: dict[str, Any]) -> HttpRequest:
        raise NotImplementedError

    def estimate(self, params: dict[str, Any]) -> Estimate:
        raise NotImplementedError

    def parse(self, response_body: bytes, status: int) -> GenerationResult:
        raise NotImplementedError

    async def generate(self, params: dict[str, Any]) -> GenerationResult:
        response = await self._transport(self.build_request(params))
        if not response.ok:
            raise ProviderError(
                f"generation provider error (HTTP {response.status})", status=response.status
            )
        return with_gateway_cost(self.parse(response.body, response.status), response)


def with_gateway_cost(result: GenerationResult, response: HttpResponse) -> GenerationResult:
    """The result with the cost the LiteLLM gateway reported, when it reported one (its own price
    list x what was generated), and its call id for reconciling. Other providers send neither."""
    cost = gateway_cost(response.headers)
    if cost is None:
        return result
    ids = dict(result.external_ids)
    if (call_id := gateway_call_id(response.headers)) is not None:
        ids["litellm_call_id"] = call_id
    return replace(result, actual_cost=cost, external_ids=ids)


class GeminiImage(_HttpGenerator):
    """Gemini image generation ("Nano Banana"). Priced per image from `gemini_models.IMAGE_PRICES`
    for its model unless `price_per_image` is given."""

    provider = "gemini"
    kind = "image"
    DEFAULT_MODEL: Final = "gemini-2.5-flash-image"

    def __init__(
        self,
        api_key: str,
        transport: Transport,
        model: str = DEFAULT_MODEL,
        price_per_image: Decimal | None = None,
        endpoint: GeminiEndpoint | None = None,
    ) -> None:
        endpoint = endpoint or GeminiEndpoint(api_key)
        super().__init__(api_key, endpoint.bind(transport), model)
        self._endpoint = endpoint
        self.price_per_image = (
            price_per_image if price_per_image is not None else gemini_models.image_price(model)
        )

    def estimate(self, params: dict[str, Any]) -> Estimate:
        n = int(params.get("n", 1))
        return Estimate(cost=self.price_per_image * n, detail={"images": n})

    def build_request(self, params: dict[str, Any]) -> HttpRequest:
        prompt = str(params.get("prompt", "")).strip()
        if not prompt:
            raise ValidationError("an image prompt is required")
        parts: list[dict[str, Any]] = [{"text": prompt}]
        for image in params.get("reference_images") or []:
            data, mime = image.get("data"), image.get("mime")
            if not data or not str(mime or "").startswith("image/"):
                raise ValidationError("a reference image needs base64 data and an image mime")
            parts.append({"inlineData": {"mimeType": mime, "data": data}})
        config: dict[str, Any] = {"responseModalities": ["IMAGE"]}
        if params.get("aspect_ratio"):
            config["imageConfig"] = {"aspectRatio": params["aspect_ratio"]}
        return self._endpoint.request(
            self.model, {"contents": [{"role": "user", "parts": parts}], "generationConfig": config}
        )

    def parse(self, response_body: bytes, status: int) -> GenerationResult:
        body = json.loads(response_body)
        for cand in body.get("candidates", []):
            for part in cand.get("content", {}).get("parts", []):
                if part.get("thought"):  # a reasoning model's draft, not the answer
                    continue
                inline = part.get("inlineData") or part.get("inline_data")
                if inline:
                    return GenerationResult(
                        content=base64.b64decode(inline["data"]),
                        mime=inline.get("mimeType") or inline.get("mime_type") or "image/png",
                        external_ids={
                            "response_id": body.get("responseId"),
                            "usage": body.get("usageMetadata"),
                        },
                        model=self.model,
                    )
        raise ProviderError("the provider returned no image")


#: the longest a single provider call may take (the music call below): the worker's stale-job
#: threshold must stay well above it, or a slow call is taken for a dead worker
MAX_CALL_S: Final = 300.0

_VOICE_ID = re.compile(r"[A-Za-z0-9]{1,64}")


class ElevenLabs(_HttpGenerator):
    """ElevenLabs text to speech, estimated by characters (USD per 1000, per model in
    `voice_models`, or `price_per_1k_chars`). `params.model_id` picks one of `voice_models.MODELS`
    (the default when absent); for a model that would read audio tags aloud they are removed first,
    in the estimate and in the request alike.

    With the workspace key it calls ElevenLabs. With `gateway` (a LiteLLM instance that serves
    ElevenLabs voice, ADR-053) it calls the gateway's `/v1/audio/speech` with the virtual key of the
    workspace's scope (`gateway_scope`), and the gateway reports the cost."""

    provider = "elevenlabs"
    kind = "voice"
    DEFAULT_MODEL: Final = voice_models.DEFAULT_MODEL

    def __init__(
        self,
        api_key: str,
        transport: Transport,
        model: str = DEFAULT_MODEL,
        price_per_1k_chars: Decimal | None = None,
        gateway: VertexConfig | None = None,
    ) -> None:
        if gateway is not None and gateway.gateway is None:
            raise ValidationError("ElevenLabs through the instance needs the LiteLLM gateway")
        super().__init__(api_key, gateway.bind(transport) if gateway else transport, model)
        self.price_per_1k_chars = price_per_1k_chars
        self._gateway = gateway.gateway if gateway else None

    def _voice_model(self, params: dict[str, Any]) -> voice_models.VoiceModel:
        # absent means the adapter's own; anything given must name a model (no silent default)
        return voice_models.model(params.get("model_id", self.model))

    def _text(self, params: dict[str, Any]) -> tuple[str, voice_models.VoiceModel]:
        vm = self._voice_model(params)
        return voice_models.spoken_text(str(params.get("text", "")), vm), vm

    def estimate(self, params: dict[str, Any]) -> Estimate:
        text, vm = self._text(params)
        if not text:  # refused now, not after the yes: only tags this model removes, or nothing
            raise ValidationError("nothing to say with this model", model=vm.id)
        price = self.price_per_1k_chars or vm.usd_per_1k_chars
        cost = (Decimal(len(text)) / 1000 * price).quantize(Decimal("0.0001"))
        detail: dict[str, Any] = {"characters": len(text), "model": vm.id}
        if not vm.audio_tags and voice_models.has_tags(str(params.get("text", ""))):
            # said, not hidden: the owner sees the tags will not be performed with this model
            detail["audio_tags_removed"] = True
        return Estimate(cost=cost, detail=detail)

    def build_request(self, params: dict[str, Any]) -> HttpRequest:
        (text, vm), voice = self._text(params), params.get("voice_id")
        if not text or not voice:
            raise ValidationError("text and voice_id are required")
        if not _VOICE_ID.fullmatch(str(voice)):  # it goes into the URL path
            raise ValidationError("voice_id must be 1-64 letters or digits")
        settings = {k: params[k] for k in ("stability", "similarity_boost", "style") if k in params}
        if self._gateway is not None:
            call = current_call()
            body: dict[str, Any] = {
                "model": f"elevenlabs/{vm.id}",
                "input": text,
                "voice": voice,
                "response_format": "mp3",
                "metadata": {"app": "lightwake", **(call.metadata() if call else {})},
            }
            if settings:
                body["extra_body"] = {"voice_settings": settings}
            return HttpRequest(
                method="POST",
                url=self._gateway.speech_url(),
                headers={"content-type": "application/json"},
                json_body=body,
                timeout_s=120.0,
            )
        return HttpRequest(
            method="POST",
            url=f"https://api.elevenlabs.io/v1/text-to-speech/{voice}",
            headers={"xi-api-key": self._api_key, "content-type": "application/json"},
            json_body={"text": text, "model_id": vm.id, "voice_settings": settings},
        )

    async def generate(self, params: dict[str, Any]) -> GenerationResult:
        result = await super().generate(params)
        return replace(result, model=self._voice_model(params).id)

    def parse(self, response_body: bytes, status: int) -> GenerationResult:
        if not response_body:
            raise ProviderError("the provider returned no audio")
        return GenerationResult(content=response_body, mime="audio/mpeg", model=self.model)


def _wav_duration(data: bytes) -> float | None:
    """Seconds of PCM in a WAV, from the bytes that are really there: Lyria's header declares a
    data size twice the real one (measured 2026-11-24), so the header frame count is not trusted."""
    try:
        with wave.open(io.BytesIO(data)) as w:
            frame_bytes = w.getnchannels() * w.getsampwidth()
            rate = w.getframerate()
        start = data.find(b"data") + 8
        if start < 8 or not frame_bytes or not rate:
            return None
        return round((len(data) - start) // frame_bytes / rate, 3)
    except wave.Error, EOFError:
        return None


def _require_range(
    params: dict[str, Any], key: str, low: Decimal | int, high: Decimal | int
) -> Decimal:
    raw = params.get(key)
    try:
        value = Decimal(str(raw))
    except ArithmeticError, ValueError:
        raise ValidationError(f"{key} is required", field=key) from None
    if raw is None or not value.is_finite() or not low <= value <= high:
        raise ValidationError(f"{key} must be between {low} and {high}", field=key)
    return value


class LyriaMusic(_HttpGenerator):
    """Lyria 2 on Vertex AI (`publishers/google/models/lyria-002:predict`), workload identity only.

    It makes one instrumental WAV clip of about 30 s (48 kHz); there is no duration parameter, and
    `seed` is never sent because it cannot go with `sample_count`. The prompt must be US English."""

    provider = "gemini"
    kind = "music"
    DEFAULT_MODEL: Final = music_models.LYRIA_MODEL
    TIMEOUT_S: Final = 180.0

    def __init__(
        self,
        transport: Transport,
        endpoint: GeminiEndpoint,
        model: str = DEFAULT_MODEL,
    ) -> None:
        if endpoint.vertex is None:
            raise ValidationError("Lyria runs on Vertex AI only: this instance has no Vertex setup")
        super().__init__("", endpoint.bind(transport), model)
        self._endpoint = endpoint

    def estimate(self, params: dict[str, Any]) -> Estimate:
        return Estimate(
            cost=music_models.lyria_cost(1),
            detail={
                "clips": 1,
                "clip_seconds": float(music_models.LYRIA_CLIP_S),
                "verified": False,
            },
        )

    def build_request(self, params: dict[str, Any]) -> HttpRequest:
        prompt = str(params.get("prompt", "")).strip()
        if not prompt:
            raise ValidationError("a music prompt is required")
        instance: dict[str, Any] = {"prompt": prompt}
        if str(params.get("negative_prompt", "")).strip():
            instance["negative_prompt"] = str(params["negative_prompt"]).strip()
        return self._endpoint.request(
            self.model,
            {"instances": [instance], "parameters": {"sample_count": 1}},
            timeout_s=self.TIMEOUT_S,
            method="predict",
        )

    async def generate(self, params: dict[str, Any]) -> GenerationResult:
        response = await self._transport(self.build_request(params))
        if not response.ok and response.status in (401, 403, 404):
            gateway = self._endpoint.vertex is not None and self._endpoint.vertex.gateway
            raise ProviderError(
                f"music is not available: {'the LiteLLM gateway' if gateway else 'Vertex AI'} refuses"
                f" {self.model} for this instance (HTTP {response.status}); the model must be"
                " registered and allowed",
                status=response.status,
            )
        if not response.ok:
            raise ProviderError(
                f"generation provider error (HTTP {response.status})", status=response.status
            )
        return with_gateway_cost(self.parse(response.body, response.status), response)

    def parse(self, response_body: bytes, status: int) -> GenerationResult:
        try:
            body = json.loads(response_body)
            first = body["predictions"][0]
        except ValueError, KeyError, IndexError, TypeError:
            raise ProviderError("the provider returned no music") from None
        raw = first.get("audioContent") or first.get("bytesBase64Encoded")
        if not raw:
            raise ProviderError("the provider returned no music")
        content = base64.b64decode(raw)
        ids: dict[str, Any] = {"model": body.get("model") or self.model}
        if (duration := _wav_duration(content)) is not None:
            ids["duration_s"] = duration
        return GenerationResult(
            content=content,
            mime=first.get("mimeType") or "audio/wav",
            external_ids=ids,
            model=self.model,
        )


class _ElevenLabsAudio(_HttpGenerator):
    """Shared by ElevenLabs sound effects and music: workspace key (ADR-024), binary MP3 back."""

    def _headers(self) -> dict[str, str]:
        return {"xi-api-key": self._api_key, "content-type": "application/json"}

    def parse(self, response_body: bytes, status: int) -> GenerationResult:
        if not response_body:
            raise ProviderError("the provider returned no audio")
        return GenerationResult(content=response_body, mime="audio/mpeg", model=self.model)


class ElevenLabsSfx(_ElevenLabsAudio):
    """ElevenLabs sound effects: `POST /v1/sound-generation`. The duration is required so the
    estimate is exact (the model would otherwise guess it and the price with it)."""

    provider = "elevenlabs"
    kind = "sfx"
    DEFAULT_MODEL: Final = music_models.ELEVENLABS_SFX_MODEL

    def __init__(self, api_key: str, transport: Transport, model: str = DEFAULT_MODEL) -> None:
        super().__init__(api_key, transport, model)

    def _duration(self, params: dict[str, Any]) -> Decimal:
        return _require_range(
            params, "duration_seconds", music_models.SFX_MIN_S, music_models.SFX_MAX_S
        )

    def estimate(self, params: dict[str, Any]) -> Estimate:
        seconds = self._duration(params)
        return Estimate(
            cost=music_models.seconds_cost(self.model, seconds),
            detail={"seconds": float(seconds), "verified": False},
        )

    def build_request(self, params: dict[str, Any]) -> HttpRequest:
        text = str(params.get("text", "")).strip()
        if not text:
            raise ValidationError("a sound effect description is required")
        body: dict[str, Any] = {
            "text": text,
            "duration_seconds": float(self._duration(params)),
            "model_id": self.model,
        }
        if params.get("prompt_influence") is not None:
            body["prompt_influence"] = float(_require_range(params, "prompt_influence", 0, 1))
        return HttpRequest(
            method="POST",
            url="https://api.elevenlabs.io/v1/sound-generation?output_format=mp3_44100_128",
            headers=self._headers(),
            json_body=body,
            timeout_s=120.0,
        )

    async def generate(self, params: dict[str, Any]) -> GenerationResult:
        result = await super().generate(params)
        return GenerationResult(
            content=result.content,
            mime=result.mime,
            external_ids={"duration_s": float(self._duration(params))},
            model=self.model,
        )


class ElevenLabsMusic(_ElevenLabsAudio):
    """ElevenLabs music: `POST /v1/music` with a prompt and `music_length_ms` (3-600 s)."""

    provider = "elevenlabs"
    kind = "music"
    DEFAULT_MODEL: Final = music_models.ELEVENLABS_MUSIC_MODEL

    def __init__(self, api_key: str, transport: Transport, model: str = DEFAULT_MODEL) -> None:
        super().__init__(api_key, transport, model)

    def _seconds(self, params: dict[str, Any]) -> Decimal:
        ms = _require_range(
            params,
            "music_length_ms",
            music_models.MUSIC_MIN_S * 1000,
            music_models.MUSIC_MAX_S * 1000,
        )
        return ms / 1000

    def estimate(self, params: dict[str, Any]) -> Estimate:
        seconds = self._seconds(params)
        return Estimate(
            cost=music_models.seconds_cost(self.model, seconds),
            detail={"seconds": float(seconds), "verified": False},
        )

    def build_request(self, params: dict[str, Any]) -> HttpRequest:
        prompt = str(params.get("prompt", "")).strip()
        if not prompt:
            raise ValidationError("a music prompt is required")
        return HttpRequest(
            method="POST",
            url="https://api.elevenlabs.io/v1/music?output_format=mp3_44100_128",
            headers=self._headers(),
            json_body={
                "prompt": prompt,
                "music_length_ms": int(self._seconds(params) * 1000),
                "model_id": self.model,
                "force_instrumental": bool(params.get("force_instrumental", True)),
            },
            timeout_s=MAX_CALL_S,
        )

    async def generate(self, params: dict[str, Any]) -> GenerationResult:
        result = await super().generate(params)
        return GenerationResult(
            content=result.content,
            mime=result.mime,
            external_ids={"duration_s": float(self._seconds(params))},
            model=self.model,
        )
