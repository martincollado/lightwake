# SPDX-License-Identifier: AGPL-3.0-or-later
"""Where Gemini is called (ADR-033): Google's key API with a workspace key (ADR-024), Google Vertex
AI with the pod's federated identity, or Vertex AI through the team's LiteLLM gateway (its Vertex
pass-through, same native request bodies; the credential is the gateway's virtual key). Claude keeps
its key path only (the assistant, through Pydantic AI, in `ai.agents`); on an instance with `AI_BACKEND=vertex` or
`litellm` it is not used at all.

The adapters stay raw HTTP over the domain `Transport`. They build a request through an endpoint
and send it through `endpoint.bind(transport)`: with keys the credential is a header added when the
request is built; on Vertex the Bearer token is added by the bound transport right before sending
(the token refresh is blocking I/O, so it cannot happen inside the synchronous `build_request`);
through LiteLLM the virtual key goes in `x-litellm-api-key`, added by the bound transport too.
Nothing here logs a credential.
"""

import asyncio
from collections.abc import Collection, Iterable
from dataclasses import dataclass, field, replace
import json
import os
from pathlib import Path
from typing import Any, Final, Literal, Protocol

from lightwake_domain.ai.gateway_features import GatewayFeatures
from lightwake_domain.ai.gateway_scope import current_call
from lightwake_domain.ai.transport import HttpRequest, HttpResponse, Transport
from lightwake_domain.errors import ValidationError

AiBackendName = Literal["keys", "vertex", "litellm"]
#: Served by the instance (identity or gateway key): no workspace key is loaded or accepted.
VERTEX_MANAGED: Final = frozenset({"gemini"})
#: Off on a Vertex instance (the owner uses Gemini only): no key is accepted, nothing is called.
VERTEX_UNUSED: Final = frozenset({"anthropic"})
CLOUD_SCOPE: Final = "https://www.googleapis.com/auth/cloud-platform"

GEMINI_KEYS_URL: Final = "https://generativelanguage.googleapis.com/v1beta/models/{model}:{method}"


class TokenSource(Protocol):
    async def token(self) -> str: ...


class VertexAuth:
    """OAuth tokens for Vertex from ambient credentials (Workload Identity Federation in the pods).

    Credentials load lazily on the first call. Refreshing is blocking, so it runs in a thread under
    a lock; a token is reused until google-auth says it is close to expiring."""

    def __init__(self) -> None:
        self._credentials: Any = None
        self._lock = asyncio.Lock()

    @staticmethod
    def _load() -> Any:
        path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
        if path:
            try:
                kind = json.loads(Path(path).read_text()).get("type")
            except OSError, ValueError:
                kind = None
            if kind == "external_account":
                from google.auth import identity_pool

                # identity_pool, not load_credentials_from_file: that one also looks the project up
                # over the network at start-up (same choice as storage._federated_provider).
                return identity_pool.Credentials.from_file(path, scopes=[CLOUD_SCOPE])
        import google.auth

        credentials, _project = google.auth.default(scopes=[CLOUD_SCOPE])
        return credentials

    def _refresh(self) -> str:
        from google.auth.transport.requests import Request

        if self._credentials is None:
            self._credentials = self._load()
        if not self._credentials.valid:  # google-auth counts its own expiry skew in `valid`
            self._credentials.refresh(Request())
        return str(self._credentials.token)

    async def token(self) -> str:
        async with self._lock:
            return await asyncio.to_thread(self._refresh)


_shared: VertexAuth | None = None


def default_auth() -> VertexAuth:
    """One token cache per process: every request and adapter shares the same credentials."""
    global _shared
    if _shared is None:
        _shared = VertexAuth()
    return _shared


@dataclass(frozen=True)
class LiteLLMGateway:
    """The team's LiteLLM proxy. Gemini calls (generateContent, streamGenerateContent, countTokens) use
    its native Gemini route `/v1beta/models/<prefix><model>:<method>`: the gateway's model config
    decides project and location. Lyria `predict` is not served there, so it keeps the Vertex AI
    pass-through (`/vertex_ai/v1/projects/.../locations/.../models/<model>:predict`). Both forward the
    native request body and call Google with the proxy's own credentials; our credential is a virtual key. `x-litellm-api-key` is LiteLLM's own header, so it is never forwarded upstream."""

    base_url: str
    api_key: str = field(repr=False)
    #: Prepended to our unprefixed model ids: the gateway registers its Vertex models as `vertex_ai/<id>`.
    model_prefix: str = "vertex_ai/"
    #: managed prompts, per-request guardrails and MCP tools (all off by default)
    features: GatewayFeatures = field(default_factory=GatewayFeatures)

    def __post_init__(self) -> None:
        if not self.base_url or not self.api_key:
            raise ValidationError("LITELLM_BASE_URL and LITELLM_API_KEY are required for litellm")

    def speech_url(self) -> str:
        """LiteLLM's OpenAI-shaped text-to-speech route (ElevenLabs voice, ADR-053)."""
        return f"{self.base_url.rstrip('/')}/v1/audio/speech"


@dataclass(frozen=True)
class VertexConfig:
    """Project and location of the Vertex call. With a `gateway` they only route Lyria `predict` (the
    pass-through maps (project, location) to the credentials it holds, so they must be its own);
    Gemini calls leave them out."""

    project: str
    location: str = "global"
    auth: TokenSource | None = None
    gateway: LiteLLMGateway | None = None

    def __post_init__(self) -> None:
        if not self.project:
            raise ValidationError("VERTEX_PROJECT is required for the vertex AI backend")

    def in_location(self, location: str | None) -> VertexConfig:
        """The same setup in another location (Lyria). A gateway serves the one it maps."""
        if not location or self.gateway is not None:
            return self
        return replace(self, location=location)

    def model_url(self, model: str, method: str) -> str:
        """The URL of `model:method`."""
        gateway = self.gateway
        if gateway is None:
            return f"{self.base('google')}/{model}:{method}"
        root = gateway.base_url.rstrip("/")
        if method == "predict":  # not on the native route: the Vertex pass-through
            return f"{self.base('google')}/{model}:{method}"
        return f"{root}/v1beta/models/{gateway.model_prefix}{model}:{method}"

    def base(self, publisher: str) -> str:
        if self.gateway is not None:
            return (
                f"{self.gateway.base_url.rstrip('/')}/vertex_ai/v1/projects/{self.project}"
                f"/locations/{self.location}/publishers/{publisher}/models"
            )
        host = (
            "aiplatform.googleapis.com"
            if self.location == "global"
            else f"{self.location}-aiplatform.googleapis.com"
        )
        return (
            f"https://{host}/v1/projects/{self.project}/locations/{self.location}"
            f"/publishers/{publisher}/models"
        )

    def bind(self, transport: Transport) -> Transport:
        if self.gateway is not None:
            key = self.gateway.api_key

            async def send_gateway(request: HttpRequest) -> HttpResponse:
                # the workspace's own key when an edition gave it one (`gateway_scope`)
                call = current_call()
                headers = {
                    **request.headers,
                    "x-litellm-api-key": f"Bearer {(call and call.key) or key}",
                    "x-litellm-tags": "lightwake",
                }
                if call is not None and call.user:
                    headers["x-litellm-end-user-id"] = call.user
                response = await transport(replace(request, headers=headers))
                if call is not None:
                    call.record(response.headers)
                return response

            return send_gateway

        auth = self.auth or default_auth()

        async def send(request: HttpRequest) -> HttpResponse:
            headers = {**request.headers, "Authorization": f"Bearer {await auth.token()}"}
            return await transport(replace(request, headers=headers))

        return send


class GeminiEndpoint:
    """Gemini generateContent: the vendor API with `api_key`, or Vertex with `vertex`."""

    def __init__(self, api_key: str = "", vertex: VertexConfig | None = None) -> None:
        self._api_key = api_key
        self.vertex = vertex

    def request(
        self,
        model: str,
        body: dict[str, Any],
        timeout_s: float = 60.0,
        method: str = "generateContent",
    ) -> HttpRequest:
        if self.vertex is None:
            return HttpRequest(
                method="POST",
                url=GEMINI_KEYS_URL.format(model=model, method=method),
                headers={"x-goog-api-key": self._api_key, "content-type": "application/json"},
                json_body=body,
                timeout_s=timeout_s,
            )
        return HttpRequest(
            method="POST",
            url=self.vertex.model_url(model, method),
            headers={"content-type": "application/json"},
            json_body=body,
            timeout_s=timeout_s,
        )

    def bind(self, transport: Transport) -> Transport:
        return transport if self.vertex is None else self.vertex.bind(transport)


def gemini_endpoint(api_key: str | None, vertex: VertexConfig | None) -> GeminiEndpoint:
    return GeminiEndpoint(api_key or "", vertex)


def vertex_config(
    backend: str,
    project: str,
    location: str,
    litellm_base_url: str = "",
    litellm_api_key: str = "",
    litellm_model_prefix: str = "vertex_ai/",
    features: GatewayFeatures | None = None,
) -> VertexConfig | None:
    """The instance's Vertex setup (direct, or through the LiteLLM gateway), or None for the key
    path (the default)."""
    if backend == "vertex":
        return VertexConfig(project, location or "global")
    if backend == "litellm":
        gateway = LiteLLMGateway(
            litellm_base_url, litellm_api_key, litellm_model_prefix, features or GatewayFeatures()
        )
        return VertexConfig(project, location or "global", gateway=gateway)
    return None


#: (provider, kind) pairs a LiteLLM gateway can serve for a provider that otherwise needs a
#: workspace key (ADR-053): ElevenLabs text to speech, on its native `/v1/audio/speech` route.
GATEWAY_KINDS: Final = frozenset({("elevenlabs", "voice")})


class ManagedAI(frozenset[str]):
    """The providers the instance serves for every kind (plain names, so `provider in managed` and
    iterating keep meaning "fully served"), plus `kinds`: (provider, kind) pairs it serves for a
    provider whose other kinds still need the workspace key (ElevenLabs voice through LiteLLM,
    while music and effects keep the workspace key). Set operations return a plain frozenset, which
    drops `kinds`: pass the object itself where the kind matters (`serves`)."""

    kinds: frozenset[tuple[str, str]]

    def __new__(
        cls, providers: Iterable[str] = (), kinds: Iterable[tuple[str, str]] = ()
    ) -> ManagedAI:
        made = super().__new__(cls, providers)
        made.kinds = frozenset(kinds)
        return made

    def __reduce__(self) -> tuple[Any, ...]:
        return (ManagedAI, (frozenset(self), self.kinds))


def serves(managed: Collection[str], provider: str, kind: str | None = None) -> bool:
    """True when the instance serves `provider` (for `kind`, when given) without a workspace key."""
    if provider in managed:
        return True
    return kind is not None and (provider, kind) in getattr(managed, "kinds", frozenset())


def kinds_served(managed: Collection[str], provider: str) -> tuple[str, ...]:
    """The kinds the instance serves for a provider it does not fully serve, sorted."""
    return tuple(sorted(k for p, k in getattr(managed, "kinds", frozenset()) if p == provider))


def managed_providers(backend: str, gateway_kinds: Iterable[tuple[str, str]] = ()) -> ManagedAI:
    """Providers served without a workspace key: Gemini (and Lyria) on Vertex or through LiteLLM;
    with LiteLLM, also the `gateway_kinds` the instance turned on (`LITELLM_ELEVENLABS_VOICE`)."""
    if backend not in ("vertex", "litellm"):
        return ManagedAI()
    kinds = frozenset(gateway_kinds) & GATEWAY_KINDS if backend == "litellm" else frozenset()
    return ManagedAI(VERTEX_MANAGED, kinds)


def instance_managed(ai_backend: str, gateway_voice: bool = False) -> ManagedAI:
    """What an instance serves without a workspace key, from the two settings that decide it: the
    AI backend (`AI_BACKEND`) and whether the gateway also serves ElevenLabs voice
    (`LITELLM_ELEVENLABS_VOICE`). The ONE place that computes it: the API and the worker read it
    through their `Settings`, and the operator entry points (ADR-055) through their arguments, so
    the metering sees the same origin whoever approves."""
    return managed_providers(ai_backend, GATEWAY_KINDS if gateway_voice else frozenset())


def refused_providers(backend: str) -> frozenset[str]:
    """Providers whose workspace key is refused (409 `vertex_managed`): served or switched off."""
    return VERTEX_MANAGED | VERTEX_UNUSED if backend in ("vertex", "litellm") else frozenset()
