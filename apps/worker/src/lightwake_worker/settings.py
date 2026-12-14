# SPDX-License-Identifier: AGPL-3.0-or-later
"""Worker configuration from the environment (no secrets in argv or in the repository)."""

import json
from typing import Annotated, Any, Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, NoDecode, SettingsConfigDict

from lightwake_domain import weather
from lightwake_domain.ai.endpoints import (
    ManagedAI,
    VertexConfig,
    instance_managed,
    refused_providers,
    vertex_config,
)
from lightwake_domain.ai.gemini_models import DEFAULT_MODEL as DEFAULT_GEMINI_MODEL
from lightwake_domain.ai.generators import MAX_CALL_S
from lightwake_domain.ai.tracing import TracingConfig
from lightwake_domain.secrets_policy import check_secrets_key
from lightwake_domain.services.pacing import Rules
from lightwake_domain.services.provider_keys import Keyring
from lightwake_domain.storage import GCSSettings


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env",
        extra="ignore",
        # a start-up ValidationError otherwise prints `input_value=` (raw env, secrets included)
        hide_input_in_errors=True,
    )

    # APP role (NOBYPASSRLS): runs every job inside a workspace scope.
    database_url: str = "postgresql+asyncpg://lightwake_app:lightwake_app@localhost:5440/lightwake"
    # OWNER role: claims jobs across workspaces, so it must bypass RLS. Also used for LISTEN.
    owner_database_url: str = (
        "postgresql+asyncpg://lightwake_owner:lightwake_owner@localhost:5440/lightwake"
    )
    storage_backend: str = "local"
    storage_local_path: str = "./var/storage"
    # Google Cloud Storage (STORAGE_BACKEND=gcs). Credentials are ambient (ADC), never settings.
    gcs_bucket: str = ""
    # Emulator only (fake-gcs-server); leave empty for the real service.
    gcs_endpoint: str = ""
    # Outgoing mail (`send_email` job), the same SMTP_URL / SMTP_FROM as the API and the web app.
    # Empty SMTP_URL = mail off. WEB_ORIGIN is the base of the links in the emails.
    smtp_url: str = ""
    smtp_from: str = ""
    web_origin: str = "http://localhost:4321"
    poll_interval_s: float = 5.0
    stale_after_s: int = 900
    log_json: bool = True
    # Audit trail (docs/configuration.md): environment label and retention of `audit_events`.
    audit_env: str = "dev"
    audit_retention_days: int = Field(default=90, ge=1)
    # Memory (ADR-028 renditions, client dossier PDF). Heavy renders run in a short-lived child
    # process so their memory goes back to the system at the end of the job (set false to run them
    # in the worker's own process, e.g. on a laptop); a child that outlives the timeout is killed
    # and the job retried. VIPS_CONCURRENCY caps libvips' threads (each holds its own tile buffers).
    isolate_renders: bool = True
    isolated_job_timeout_s: int = Field(default=600, ge=1)
    vips_concurrency: int = Field(default=2, ge=1, le=16)
    # Hosts a provider's result URL may point at, JSON: {"gemini": ["host.example"], ...}.
    # Entries may be "*.suffix". Empty (the default) refuses every download: configure it with
    # the hosts your providers really serve results from. The `asset` entry covers register_asset
    # URLs (without it they are queued by the MCP tool but refused by the worker). Only https, only public addresses.
    download_allowed_hosts: Annotated[dict[str, list[str]], NoDecode] = {}

    @field_validator("download_allowed_hosts", mode="before")
    @classmethod
    def _parse_hosts(cls, value: Any) -> Any:
        if isinstance(value, str):
            return json.loads(value) if value.strip() else {}
        return value

    # Paid AI jobs (enrich_gear, ADR-031): off by default, like the API's switch. The worker reads a
    # workspace's provider key only with this on and SECRETS_KEY set (the same value as the API's).
    ai_network_enabled: bool = False
    secrets_key: SecretStr = SecretStr("")
    # While rotating SECRETS_KEY: the value it replaces. Stored keys under it stay readable; new ones
    # use SECRETS_KEY. Remove it once `lightwake_api.scripts.rotate_secrets_key` has run.
    secrets_key_previous: SecretStr = SecretStr("")
    # Queued generations (run_generation, E2E-08). GENERATION_LANES jobs of that kind run at once in
    # this worker, beside the other jobs. GENERATION_PACING spaces the paid calls per provider and
    # model across every worker: `provider[/model]=concurrency/per_minute`, comma-separated, `*` for
    # the default (1/10), e.g. "gemini=1/10,elevenlabs=2/30". GENERATION_MAX_ATTEMPTS is how many
    # times a call the provider refused without doing the work (429, 5xx) is tried in all.
    generation_lanes: int = Field(default=2, ge=1, le=8)
    generation_pacing: str = ""
    generation_max_attempts: int = Field(default=6, ge=1, le=12)
    # Lyria (music) answers in fewer regions than Gemini: the API's VERTEX_MUSIC_LOCATION.
    vertex_music_location: str = "us-central1"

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
    # ElevenLabs voice through the LiteLLM gateway (ADR-053), the same switch as the API's: on, a
    # queued voice runs with no workspace key. Only with AI_BACKEND=litellm; ignored otherwise.
    litellm_elevenlabs_voice: bool = False
    # Traces of the worker's paid calls (spec research) to Lens through the gateway, like the API's
    # (ADR-040 addendum). Only with AI_BACKEND=litellm. `environment` names the trace's environment.
    lens_tracing_enabled: bool = False
    lens_include_content: bool = True
    environment: str = ""
    # Gemini models per feature (Vertex backend only; swap them to compare models, no code change).
    gemini_model_research: str = DEFAULT_GEMINI_MODEL

    @model_validator(mode="after")
    def _isolated_job_ends_before_it_is_reclaimed(self) -> Self:
        # a job older than STALE_AFTER_S is claimed again: its child must be dead by then
        if self.isolated_job_timeout_s >= self.stale_after_s:
            raise ValueError("ISOLATED_JOB_TIMEOUT_S must be below STALE_AFTER_S")
        # a paid call still waiting on its provider must not look dead: it would be failed as
        # interrupted (and refunded) while the provider may deliver
        if self.stale_after_s < 2 * MAX_CALL_S:
            raise ValueError(f"STALE_AFTER_S must be at least {int(2 * MAX_CALL_S)} s")
        return self

    @field_validator("generation_pacing")
    @classmethod
    def _pacing_parses(cls, value: str) -> str:
        Rules.parse(value)  # a typo fails at start-up, not at the first paid call
        return value

    @property
    def pacing_rules(self) -> Rules:
        return Rules.parse(self.generation_pacing)

    @model_validator(mode="after")
    def _secrets_key_is_real(self) -> Self:
        check_secrets_key(
            self.secrets_key,
            self.secrets_key_previous,
            environment=self.environment,
            service="worker",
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
        return self

    @field_validator("gemini_model_research")
    @classmethod
    def _model_not_empty(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("a Gemini model id cannot be empty")
        return value.strip()

    @property
    def research_model(self) -> str | None:
        """The Gemini model that prices the spec search; None on the key path (its own constants)."""
        return self.gemini_model_research if self.ai_backend != "keys" else None

    def lens_config(self, version: str = "") -> TracingConfig | None:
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
    def vertex(self) -> VertexConfig | None:
        return vertex_config(
            self.ai_backend,
            self.vertex_project,
            self.vertex_location,
            self.litellm_base_url,
            self.litellm_api_key.get_secret_value(),
            self.litellm_model_prefix,
        )

    @property
    def managed_providers(self) -> ManagedAI:
        return instance_managed(self.ai_backend, self.litellm_elevenlabs_voice)

    @property
    def refused_providers(self) -> frozenset[str]:
        return refused_providers(self.ai_backend)

    # Off by default: the worker never reaches the weather provider unless this is on.
    weather_network_enabled: bool = False
    # Same meaning as the API's (`lightwake_api.settings`): both must ask the same provider.
    weather_provider: str | None = None
    weather_base_url: str | None = None
    weather_api_key: str | None = None
    weather_user_agent: str | None = None

    @field_validator("weather_provider")
    @classmethod
    def _known_weather_provider(cls, value: str | None) -> str | None:
        if value:
            weather.resolve_provider(value)  # ValueError names the bad value at startup
        return value or None

    # Off by default: dev and tests never reach the tide service (the answer stays "check it").
    # The IHM service (ADR-037) is public and keyless; the user agent says who is asking.
    tides_network_enabled: bool = False
    # Off by default: a pasted link to a gear photo is only fetched when this is on (the worker
    # downloads it behind its SSRF guard; the API refuses early when it is off).
    gear_photo_network_enabled: bool = False
    tides_base_url: str = "https://ideihm.covam.es/api-ihm/getmarea"
    tides_user_agent: str = "lightwake/0.1 (self-hosted tide lookup)"

    @property
    def gcs(self) -> GCSSettings | None:
        if not self.gcs_bucket:
            return None
        return GCSSettings(bucket=self.gcs_bucket, endpoint=self.gcs_endpoint or None)
