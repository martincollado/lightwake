# SPDX-License-Identifier: AGPL-3.0-or-later
"""Instance configuration, only from environment variables (ADR-023)."""

from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from lightwake_domain import weather
from lightwake_domain.ai.endpoints import (
    ManagedAI,
    VertexConfig,
    instance_managed,
    refused_providers,
    vertex_config,
)
from lightwake_domain.ai.gateway_features import GatewayFeatures, parse_features
from lightwake_domain.ai.gemini_models import DEFAULT_MODEL as DEFAULT_GEMINI_MODEL
from lightwake_domain.ai.lens import LensFeedback
from lightwake_domain.ai.tracing import TracingConfig
from lightwake_domain.errors import DomainError
from lightwake_domain.secrets_policy import check_secrets_key
from lightwake_domain.services.provider_keys import Keyring
from lightwake_domain.storage import GCSSettings


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        # a start-up ValidationError otherwise prints `input_value=` (raw env, secrets included)
        hide_input_in_errors=True,
    )

    database_url: str = "postgresql+asyncpg://lightwake_app:lightwake_app@localhost:5440/lightwake"
    owner_database_url: str = (
        "postgresql+asyncpg://lightwake_owner:lightwake_owner@localhost:5440/lightwake"
    )
    dev_auth_bypass: bool = False
    storage_backend: str = "local"
    storage_local_path: str = "./var/storage"
    # Google Cloud Storage (STORAGE_BACKEND=gcs). Credentials are ambient (ADC), never settings.
    gcs_bucket: str = ""
    # Emulator only (fake-gcs-server); leave empty for the real service.
    gcs_endpoint: str = ""
    web_origin: str = "http://localhost:4321"
    # Outgoing mail (collaboration emails), the SAME pair the web app uses for magic links. Empty
    # = mail off. The URL carries the password: it comes from a Secret, never a ConfigMap or argv.
    smtp_url: str = ""
    smtp_from: str = ""
    # Real-time collaboration (ADR-038 §3). Off: the socket answers 4404 and nothing is listened to.
    live_enabled: bool = True
    # Extra origins allowed to open the live socket, comma separated. `web_origin` always is.
    live_origins: str = ""
    # A JSON ping every this many seconds keeps the socket alive through proxies (Envoy's idle
    # timeout is minutes, not seconds) and finds dead ones.
    live_heartbeat_s: float = Field(default=25.0, gt=0)
    live_idle_timeout_s: float = Field(default=70.0, gt=0)
    live_max_message_bytes: int = Field(default=8192, ge=256)
    # A socket re-checks its session this often (sign-out, expiry, revocation from another device).
    live_session_recheck_s: float = Field(default=60.0, gt=0)
    # At most this many sockets per person in one API process, across projects.
    live_max_sockets_per_user: int = Field(default=16, ge=1)
    # Inbound messages per second a peer may sustain (token bucket) and the burst it may spend at
    # once; beyond that the socket is closed (1008).
    live_max_messages_per_s: float = Field(default=50.0, gt=0)
    live_message_burst: int = Field(default=100, ge=1)
    # Share presence (cursors) between API replicas through NOTIFY. Off: only people on the same
    # replica see each other's cursors (data events always reach every replica).
    live_presence_fanout: bool = True
    #: seconds an agent (ADR-052) stays in the room after its last beacon
    live_agent_ttl_s: float = Field(default=120.0, gt=0)
    # Audit trail (docs/configuration.md): the environment label stored in every `audit_events` row,
    # how many days they are kept, and the proxies in front of the API (the client address).
    audit_env: str = "dev"
    audit_retention_days: int = Field(default=90, ge=1)
    trusted_proxies: str = ""
    mcp_api_key: str | None = None
    # The OAuth server's public origin and signing key, the SAME variables as the MCP's so one
    # Secret serves both. The API only verifies the capture tokens it issued (ADR-044); without
    # both, `/v1/captures` still works with a web session but not with the clipper or the app.
    mcp_public_url: str | None = None
    mcp_jwt_secret: SecretStr | None = None
    # Only this address can claim an empty instance (first sign-in). Unset = anyone (dev only).
    owner_email: str | None = None
    workspace_name: str = "Workspace"
    # Encrypts the provider keys stored per workspace (ADR-024).
    secrets_key: SecretStr = SecretStr("")
    # While rotating SECRETS_KEY: the value it replaces. Stored keys under it stay readable; new ones
    # use SECRETS_KEY. Remove it once `lightwake_api.scripts.rotate_secrets_key` has run.
    secrets_key_previous: SecretStr = SecretStr("")
    # Off by default: dev and tests never reach a provider. Real AI calls need this and a key.
    ai_network_enabled: bool = False
    # Automatic snapshots (label `auto:`, taken before a delete) kept per project; the oldest go.
    # Manual snapshots are never pruned (ADR-036).
    auto_snapshots_keep: int = Field(default=20, ge=1)
    # AI backend (ADR-033): "keys" = per-workspace API keys (default, ADR-024); "vertex" = Claude and
    # Gemini through Google Vertex AI with the pod's ambient (federated) identity, no keys; "litellm" =
    # Gemini through the team's LiteLLM gateway (Vertex pass-through), its virtual key, no workspace keys.
    ai_backend: Literal["keys", "vertex", "litellm"] = "keys"
    vertex_project: str = ""
    vertex_location: str = "global"
    # `litellm` backend: the gateway and its virtual key (a Secret, never a ConfigMap). VERTEX_PROJECT
    # and VERTEX_LOCATION then only route Lyria (the Vertex pass-through).
    litellm_base_url: str = ""
    litellm_api_key: SecretStr = SecretStr("")
    # The gateway registers its Vertex models as `vertex_ai/<id>`; our ids stay unprefixed.
    litellm_model_prefix: str = "vertex_ai/"
    # What the gateway does besides serving models (ADR-040 addenda). All off by default.
    # Managed prompts: the system prompts live in LiteLLM (deploy/litellm). Off = the code prompts.
    # LiteLLM does not error on an unknown prompt id, so this is an explicit switch, never a probe.
    litellm_managed_prompts: bool = False
    # JSON, path -> prompt id (`id` or `id@version` to pin one); merged over the built-in names.
    litellm_prompts: str = ""
    # JSON, path -> guardrail names asked for per request, e.g. {"brief": ["lightwake-pii-contact"]}
    litellm_guardrails: str = ""
    # LiteLLM's MCP gateway (default `{LITELLM_BASE_URL}/mcp/`) and what each path may use of it, JSON:
    # {"director": ["server/tool"]}. Empty = no MCP tool, no connection. Read-only tools only.
    litellm_mcp_url: str = ""
    litellm_mcp_tools: str = ""
    # The gateway serves ElevenLabs text to speech too (ADR-053): `elevenlabs/<model>` entries for
    # every model of `voice_models.MODELS`, with the instance's ElevenLabs key and a pinned price.
    # On, voice needs no workspace key (the workspace's virtual key pays); music and effects keep it.
    # Only with AI_BACKEND=litellm; ignored otherwise.
    litellm_elevenlabs_voice: bool = False
    # The LiteLLM BACKEND (admin) service, where Lens takes feedback (`/lens/feedback`); the virtual key
    # must be allowed that route. Empty = a thumbs stays on the answer and is not forwarded.
    lens_feedback_url: str = ""
    # Assistant traces to Lens through the gateway (ADR-040 addendum): only with AI_BACKEND=litellm.
    # With content on, prompts, project data returned by read tools and replies are sent to the
    # gateway (the owner's own Lens); off sends names, ids, tokens and timings only.
    lens_tracing_enabled: bool = False
    lens_include_content: bool = True
    # The Lens web UI (e.g. https://llm.example.com): the owner gets a link from each assistant answer
    # to its trace. Empty = no link. Not a secret.
    lens_ui_url: str = ""
    # `pro` / `stg`: the trace's `deployment.environment`. The release image sets LIGHTWAKE_VERSION.
    environment: str = ""
    # Lyria's location, apart from VERTEX_LOCATION: `us-central1` works, `global` hung (measured).
    vertex_music_location: str = "us-central1"
    # Gemini models per feature (Vertex backend only; swap them to compare models, no code change).
    gemini_model_assistant: str = DEFAULT_GEMINI_MODEL
    gemini_model_research: str = DEFAULT_GEMINI_MODEL
    gemini_model_writer: str = DEFAULT_GEMINI_MODEL

    @model_validator(mode="after")
    def _secrets_key_is_real(self) -> Self:
        check_secrets_key(
            self.secrets_key, self.secrets_key_previous, environment=self.environment, service="api"
        )
        return self

    @property
    def keyring(self) -> Keyring:
        """SECRETS_KEY (and the previous one, while rotating) for the encryption helpers."""
        return Keyring(
            self.secrets_key.get_secret_value(), self.secrets_key_previous.get_secret_value()
        )

    @model_validator(mode="after")
    def _vertex_needs_project(self) -> Self:
        if self.ai_backend in ("vertex", "litellm") and not self.vertex_project:
            raise ValueError(f"AI_BACKEND={self.ai_backend} needs VERTEX_PROJECT")
        if self.ai_backend == "litellm" and not (
            self.litellm_base_url and self.litellm_api_key.get_secret_value()
        ):
            raise ValueError("AI_BACKEND=litellm needs LITELLM_BASE_URL and LITELLM_API_KEY")
        _ = self.gateway_features  # fail at start-up on a malformed JSON setting
        return self

    @field_validator("gemini_model_assistant", "gemini_model_research", "gemini_model_writer")
    @classmethod
    def _model_not_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("a Gemini model id cannot be empty")
        return value.strip()

    @property
    def allowed_live_origins(self) -> frozenset[str]:
        extra = (o.strip().rstrip("/") for o in self.live_origins.split(",") if o.strip())
        return frozenset({self.web_origin.rstrip("/"), *extra})

    @property
    def research_model(self) -> str | None:
        """The Gemini model that prices the spec search; None on the key path (its own constants)."""
        return self.gemini_model_research if self.ai_backend != "keys" else None

    @property
    def gateway_features(self) -> GatewayFeatures:
        try:
            return parse_features(
                managed_prompts=self.litellm_managed_prompts,
                prompts=self.litellm_prompts,
                guardrails=self.litellm_guardrails,
                mcp_url=self.litellm_mcp_url,
                mcp_tools=self.litellm_mcp_tools,
            )
        except DomainError as exc:
            raise ValueError(str(exc)) from exc

    @property
    def lens_feedback(self) -> LensFeedback | None:
        key = self.litellm_api_key.get_secret_value()
        if self.ai_backend != "litellm" or not (self.lens_feedback_url and key):
            return None
        return LensFeedback(self.lens_feedback_url, key)

    @property
    def vertex(self) -> VertexConfig | None:
        return vertex_config(
            self.ai_backend,
            self.vertex_project,
            self.vertex_location,
            self.litellm_base_url,
            self.litellm_api_key.get_secret_value(),
            self.litellm_model_prefix,
            self.gateway_features,
        )

    def lens_config(self, version: str = "") -> TracingConfig | None:
        """The tracing setup, or None: tracing is off, or the backend is not the gateway (the
        gateway is where the traces go, so any other backend has nowhere to send them)."""
        if not (self.lens_tracing_enabled and self.ai_backend == "litellm"):
            return None
        return TracingConfig(
            endpoint=self.litellm_base_url,
            api_key=self.litellm_api_key.get_secret_value(),
            include_content=self.lens_include_content,
            environment=self.environment,
            version=version,
        )

    @property
    def managed_providers(self) -> ManagedAI:
        return instance_managed(self.ai_backend, self.litellm_elevenlabs_voice)

    @property
    def weather_spec(self) -> weather.ProviderSpec:
        """The forecast provider this instance asks (`WEATHER_PROVIDER`, else the upgrade rule)."""
        return weather.resolve_provider(
            self.weather_provider, base_url=self.weather_base_url, api_key=self.weather_api_key
        )

    @property
    def idle_integrations(self) -> frozenset[str]:
        """Integrations listed but left unused by this instance: the forecast provider it does not
        ask (only one serves `weather.forecast`)."""
        return frozenset(p.integration for p in weather.PROVIDERS.values()) - {
            self.weather_spec.integration
        }

    @field_validator("weather_provider")
    @classmethod
    def _known_weather_provider(cls, value: str | None) -> str | None:
        if value:
            weather.resolve_provider(value)  # ValueError names the bad value at startup
        return value or None

    @property
    def refused_providers(self) -> frozenset[str]:
        return refused_providers(self.ai_backend)

    # Off by default (ADR-026): the reference search reaches no provider until this is on.
    references_network_enabled: bool = False
    # Wikimedia asks for a contact in the User-Agent; a public instance should set its own.
    references_user_agent: str = "lightwake/0.1 (self-hosted reference search)"
    # Off by default: dev and tests never reach the weather provider (the answer is `offline`).
    weather_network_enabled: bool = False
    # `metno` (MET Norway, free also for commercial use, the default) or `openmeteo`. Unset with a
    # key or host below keeps Open-Meteo, as before MET Norway existed (`weather.resolve_provider`).
    weather_provider: str | None = None
    # Open-Meteo's free host is non-commercial only: a commercial plan sets its customer host and
    # key here (or a self-hosted server's host). The key is never sent to MET Norway.
    weather_base_url: str | None = None
    weather_api_key: str | None = None
    # MET Norway refuses generic agents: name the instance and a contact (a site or repository,
    # never a person's private address). Unset: `weather.DEFAULT_USER_AGENT`.
    weather_user_agent: str | None = None
    # Off by default: dev and tests never reach the tide service (the answer stays "check it").
    # The IHM service (ADR-037) is public and keyless; the user agent says who is asking.
    tides_network_enabled: bool = False
    # Off by default: a pasted link to a gear photo is only fetched when this is on (the worker
    # downloads it behind its SSRF guard; the API refuses early when it is off).
    gear_photo_network_enabled: bool = False
    # Off by default (ADR-047): with it off no workspace's Aerset key leaves the instance, even
    # with the integration switched on. Aerset's drone briefing is called only from the server,
    # with a place's coordinates and a date.
    drones_network_enabled: bool = False
    # Aerset's API host. Instance config on purpose: a per-workspace field would let a workspace
    # send its key anywhere.
    aerset_base_url: str = "https://api.aerset.com"
    tides_base_url: str = "https://ideihm.covam.es/api-ihm/getmarea"
    tides_user_agent: str = "lightwake/0.1 (self-hosted tide lookup)"

    @property
    def gcs(self) -> GCSSettings | None:
        if not self.gcs_bucket:
            return None
        return GCSSettings(bucket=self.gcs_bucket, endpoint=self.gcs_endpoint or None)


@lru_cache
def get_settings() -> Settings:
    return Settings()
