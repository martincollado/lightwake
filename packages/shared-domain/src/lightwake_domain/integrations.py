# SPDX-License-Identifier: AGPL-3.0-or-later
"""The registry of integrations (ADR-047): every provider declared once.

An integration says what it gives (capabilities), what it asks for (credential fields), who may
serve it (the workspace with its own key, or the instance) and whether a real client exists yet.
The rest of the system asks for CAPABILITIES ("tts", "music", "drones.briefing"), never for
provider names, so adding a provider is one entry here plus its client.

Pure data: no I/O. The per-workspace state (switch, non-secret settings, stored credential) lives
in `services.integrations`.
"""

from dataclasses import dataclass
from enum import StrEnum
from typing import Final


class FieldKind(StrEnum):
    SECRET = "secret"  # stored encrypted in `provider_keys`, never returned
    TEXT = "text"  # non-secret, stored in `workspace_integrations.config`
    URL = "url"  # non-secret, http(s) only


class Category(StrEnum):
    AI_TEXT = "ai_text"
    IMAGE = "image"
    VOICE = "voice"
    MUSIC = "music"
    REFERENCES = "references"
    DRONES = "drones"
    WEATHER = "weather"


class Origin(StrEnum):
    WORKSPACE = "workspace"  # the workspace brings its own credential
    INSTANCE = "instance"  # the instance serves it (Vertex AI, LiteLLM): no credential


class Network(StrEnum):
    """Which instance-wide switch gates the outgoing calls of an integration."""

    AI = "ai"  # AI_NETWORK_ENABLED
    REFERENCES = "references"  # REFERENCES_NETWORK_ENABLED
    DRONES = "drones"  # DRONES_NETWORK_ENABLED
    WEATHER = "weather"  # WEATHER_NETWORK_ENABLED
    NONE = "none"  # no instance switch (the integration has no client yet)


# Capabilities the code may ask for.
LLM: Final = "llm"
IMAGE: Final = "image"
TTS: Final = "tts"
SFX: Final = "sfx"
MUSIC: Final = "music"
#: The capability a generation kind needs (generations are budgeted by kind).
KIND_CAPABILITY: Final[dict[str, str]] = {"image": IMAGE, "voice": TTS, "sfx": SFX, "music": MUSIC}
STOCK_REFERENCES: Final = "stock-references"
DRONES_BRIEFING: Final = "drones.briefing"
WEATHER_FORECAST: Final = "weather.forecast"


@dataclass(frozen=True)
class CredentialField:
    name: str
    kind: FieldKind
    required: bool = True


@dataclass(frozen=True)
class Integration:
    id: str
    category: Category
    capabilities: frozenset[str]
    fields: tuple[CredentialField, ...]
    network: Network = Network.AI
    origins: frozenset[Origin] = frozenset({Origin.WORKSPACE})
    # Capabilities that exist only when the instance serves it (Lyria needs the Vertex identity).
    instance_capabilities: frozenset[str] = frozenset()
    # False while there is no real client: it can be listed, but not switched on.
    available: bool = True
    # With no row yet: a stored key counts as switched on (how every key worked before ADR-047).
    # False means it only works once the owner switches it on.
    on_by_default: bool = True
    min_edition: str = "community"  # ADR-046; every integration of today is Community

    @property
    def secret_field(self) -> CredentialField | None:
        return next((f for f in self.fields if f.kind is FieldKind.SECRET), None)

    @property
    def config_fields(self) -> tuple[CredentialField, ...]:
        return tuple(f for f in self.fields if f.kind is not FieldKind.SECRET)


def _key() -> tuple[CredentialField, ...]:
    return (CredentialField("api_key", FieldKind.SECRET),)


_ALL: Final = (
    Integration("anthropic", Category.AI_TEXT, frozenset({LLM}), _key(), Network.AI),
    Integration(
        "gemini",
        Category.IMAGE,
        frozenset({LLM, IMAGE}),
        _key(),
        Network.AI,
        origins=frozenset({Origin.WORKSPACE, Origin.INSTANCE}),
        instance_capabilities=frozenset({MUSIC}),
    ),
    Integration(
        "elevenlabs",
        Category.VOICE,
        frozenset({TTS, SFX, MUSIC}),
        _key(),
        Network.AI,
    ),
    Integration(
        "pexels", Category.REFERENCES, frozenset({STOCK_REFERENCES}), _key(), Network.REFERENCES
    ),
    Integration(
        "unsplash", Category.REFERENCES, frozenset({STOCK_REFERENCES}), _key(), Network.REFERENCES
    ),
    # Aerset's read-only key (`aek_…`) opens its drone briefing (ADR-047). Off until the owner
    # switches it on, even with a key stored: every call spends the studio's Aerset allowance.
    # The base URL is instance config (`AERSET_BASE_URL`), never a workspace field: a field
    # would let a workspace send its key to any host.
    Integration(
        "aerset",
        Category.DRONES,
        frozenset({DRONES_BRIEFING}),
        _key(),
        Network.DRONES,
        on_by_default=False,
    ),
    # The forecast (`lightwake_domain.weather`): keyless and served by the instance only, so
    # there is nothing for a workspace to put or switch. The instance turns the network on with
    # WEATHER_NETWORK_ENABLED and picks ONE provider with WEATHER_PROVIDER; the other is listed
    # as unused (`idle`), so the screen says where the forecast comes from and who serves it.
    # MET Norway (the default) is free for any use; Open-Meteo's free host is non-commercial, so
    # it is for an instance with its commercial key (WEATHER_API_KEY) or its own server.
    Integration(
        "metno",
        Category.WEATHER,
        frozenset({WEATHER_FORECAST}),
        (),
        Network.WEATHER,
        origins=frozenset({Origin.INSTANCE}),
    ),
    Integration(
        "openmeteo",
        Category.WEATHER,
        frozenset({WEATHER_FORECAST}),
        (),
        Network.WEATHER,
        origins=frozenset({Origin.INSTANCE}),
    ),
)

REGISTRY: Final[dict[str, Integration]] = {i.id: i for i in _ALL}


def _validate(registry: dict[str, Integration]) -> None:
    for i in registry.values():
        secrets = [f for f in i.fields if f.kind is FieldKind.SECRET]
        # One secret per integration: it is stored under the integration id in `provider_keys`.
        assert len(secrets) <= 1, f"{i.id}: at most one secret field"
        assert len({f.name for f in i.fields}) == len(i.fields), f"{i.id}: duplicate field"


_validate(REGISTRY)


def get(integration_id: str, registry: dict[str, Integration] | None = None) -> Integration | None:
    return (registry or REGISTRY).get(integration_id)


def providers_of(
    capability: str, registry: dict[str, Integration] | None = None
) -> list[Integration]:
    """Every integration that can give `capability` (instance-served extras included)."""
    return [
        i
        for i in (registry or REGISTRY).values()
        if capability in i.capabilities | i.instance_capabilities
    ]


def all_capabilities(registry: dict[str, Integration] | None = None) -> frozenset[str]:
    caps: set[str] = set()
    for i in (registry or REGISTRY).values():
        caps |= i.capabilities | i.instance_capabilities
    return frozenset(caps)


__all__ = [
    "REGISTRY",
    "Category",
    "CredentialField",
    "FieldKind",
    "Integration",
    "Network",
    "Origin",
    "all_capabilities",
    "get",
    "providers_of",
]
