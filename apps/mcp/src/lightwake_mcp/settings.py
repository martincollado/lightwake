# SPDX-License-Identifier: AGPL-3.0-or-later
"""Instance configuration, only from environment variables (ADR-023)."""

from functools import lru_cache
from typing import Literal, Self

from pydantic import Field, SecretStr, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

from lightwake_domain.ai.endpoints import (
    VertexConfig,
    managed_providers,
    refused_providers,
    vertex_config,
)
from lightwake_domain.ai.gemini_models import DEFAULT_MODEL as DEFAULT_GEMINI_MODEL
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
    mcp_api_key: str | None = None
    # Same variables as the API, so one .env serves both: the images Claude sends are stored here.
    storage_backend: str = "local"
    storage_local_path: str = "./var/storage"
    gcs_bucket: str = ""
    gcs_endpoint: str = ""
    # Only this address can claim an empty instance (first sign-in). Unset = anyone (dev only).
    owner_email: str | None = None
    # Proxies in front of this server (comma separated CIDRs; empty = the private ranges). The
    # OAuth endpoints rate limit per client address, read from X-Forwarded-For past these.
    trusted_proxies: str = ""
    # Audit trail: the environment label of every `audit_events` row (see docs/configuration.md).
    audit_env: str = "dev"
    workspace_name: str = "Workspace"
    # The same switch as the API's: when off, `enrich_gear_model` reports the search unavailable
    # instead of budgeting one that the worker would refuse.
    ai_network_enabled: bool = False
    # The same switches as the API's (ADR-026): off by default, `REFERENCES_NETWORK_ENABLED` lets the
    # reference search and save tools reach Wikimedia, Pexels and Unsplash. The keys of
    # Pexels and Unsplash are the workspace's own, decrypted with `SECRETS_KEY`.
    references_network_enabled: bool = False
    references_user_agent: str = "lightwake/0.1 (self-hosted reference search)"
    # `pro` / `stg` / anything but dev, local, test or empty: SECRETS_KEY is then checked strictly.
    environment: str = ""
    secrets_key: SecretStr = SecretStr("")
    # While rotating SECRETS_KEY: the value it replaces. Stored keys under it stay readable; new ones
    # use SECRETS_KEY. Remove it once `lightwake_api.scripts.rotate_secrets_key` has run.
    secrets_key_previous: SecretStr = SecretStr("")
    # The same switch as the API's and the worker's: the MCP only queues the download of a photo
    # link (the worker fetches it); when off the tool says so instead of queueing a refused job.
    gear_photo_network_enabled: bool = False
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
    # Gemini models per feature (Vertex backend only; swap them to compare models, no code change).
    gemini_model_research: str = DEFAULT_GEMINI_MODEL

    @model_validator(mode="after")
    def _secrets_key_is_real(self) -> Self:
        check_secrets_key(
            self.secrets_key, self.secrets_key_previous, environment=self.environment, service="mcp"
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
    def managed_providers(self) -> frozenset[str]:
        return managed_providers(self.ai_backend)

    @property
    def refused_providers(self) -> frozenset[str]:
        return refused_providers(self.ai_backend)

    mcp_host: str = "127.0.0.1"
    mcp_port: int = 8101
    # OAuth for interactive clients (claude.ai, Claude Desktop). Off unless BOTH are set; there is
    # no default secret. `MCP_PUBLIC_URL` is the instance origin the client sees (no path): the
    # issuer, the base of every endpoint and the origin of the `/mcp` resource.
    mcp_public_url: str | None = None
    mcp_jwt_secret: SecretStr | None = None  # HS256 key, at least 32 bytes
    mcp_access_token_ttl: int = 900  # seconds
    # Where the web app signs people in; `?next=<path>` brings them back to the consent screen.
    web_signin_path: str = "/entrar"
    # Comma separated private-use schemes a native app may use as its redirect URI (the mobile
    # capture app: `lightwake`). Empty = none; https and loopback are always allowed (ADR-044).
    oauth_native_schemes: str = ""
    # Comma separated exact origins the consent screen shows as a known return address (display
    # only; what is allowed is the client's registered redirect URI). Loopback and the Lightwake
    # app's address always count. A browser extension needs its exact `https://<id>.chromiumapp.org`.
    oauth_known_redirect_origins: str = "https://claude.ai,https://claude.com"

    @property
    def gcs(self) -> GCSSettings | None:
        if not self.gcs_bucket:
            return None
        return GCSSettings(bucket=self.gcs_bucket, endpoint=self.gcs_endpoint or None)


@lru_cache
def get_settings() -> Settings:
    return Settings()
