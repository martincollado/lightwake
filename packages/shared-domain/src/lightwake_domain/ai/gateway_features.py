# SPDX-License-Identifier: AGPL-3.0-or-later
"""What the LiteLLM gateway does for Lightwake besides serving models (ADR-040 addenda).

Everything here is configuration the instance owner sets on the gateway and then switches on:

- **managed prompts** (`LITELLM_MANAGED_PROMPTS`): the system prompt of a path lives in LiteLLM and a
  request names it (`prompt_id`, `prompt_variables`) instead of carrying it. The code prompt stays the
  source of truth and the fallback. LiteLLM gives NO error for an unknown `prompt_id` or version (the
  request just runs without the rules of ADR-025) and the virtual key cannot list prompts, so there is
  no way to fall back on an error: the switch is explicit, the version is pinned (`id@version`) and
  `deploy/litellm/check_prompts.py` compares the pinned content with the code from the admin side.
- **guardrails per request** (`LITELLM_GUARDRAILS`): `{"brief": ["lightwake-pii-contact"]}`.
- **MCP tools served by LiteLLM** (`LITELLM_MCP_TOOLS`): `{"director": ["server/tool"]}`; see `mcp_tools`.

A *path* is the specialist id (`director`, `writer`, `location_scout`, ...) or one of `writer_from_sentence`,
`brief` and `canvas` (the whole-board run, the brief organizer and the canvas bar).

The dataclass is hashable on purpose: it is part of `LiteLLMGateway`, the cache key of the model choice.
"""

from __future__ import annotations

from dataclasses import dataclass
import json
from typing import Any, Final

from lightwake_domain.errors import ValidationError

#: path -> managed prompt id, as `deploy/litellm/generate_prompts.py` names them.
DEFAULT_PROMPTS: Final[tuple[tuple[str, str], ...]] = (
    ("writer", "lightwake-writer"),
    ("writer_from_sentence", "lightwake-writer-from-sentence"),
    ("director", "lightwake-director"),
    ("location_scout", "lightwake-location-scout"),
    ("art_director", "lightwake-art-director"),
    ("sound_editor", "lightwake-sound-editor"),
    ("first_ad", "lightwake-first-ad"),
    ("brief", "lightwake-brief-organizer"),
    ("canvas", "lightwake-canvas-bar"),
)
#: LiteLLM splits a rendered prompt on lines that start like this, and does so INSIDE variable values.
ROLE_MARKERS: Final = ("System:", "User:", "Assistant:")


@dataclass(frozen=True)
class ManagedPrompt:
    """One managed prompt call: the id, the pinned version (None = latest) and the variables."""

    prompt_id: str
    version: int | None
    variables: tuple[tuple[str, str], ...]

    def extra_body(self) -> dict[str, Any]:
        body: dict[str, Any] = {
            "prompt_id": self.prompt_id,
            "prompt_variables": dict(self.variables),
        }
        if self.version is not None:
            body["prompt_version"] = self.version
        return body


def splits_messages(values: dict[str, str]) -> bool:
    """True when a variable value has a line LiteLLM would read as the start of another message (it
    would turn the prompt into several messages). The call then uses the code prompt."""
    return any(
        line.strip().startswith(ROLE_MARKERS)
        for value in values.values()
        for line in value.splitlines()
    )


@dataclass(frozen=True)
class GatewayFeatures:
    """The switches, as tuples so the whole thing can be hashed."""

    managed_prompts: bool = False
    prompts: tuple[tuple[str, str], ...] = DEFAULT_PROMPTS
    guardrails: tuple[tuple[str, tuple[str, ...]], ...] = ()
    mcp_url: str = ""
    mcp_tools: tuple[tuple[str, tuple[str, ...]], ...] = ()

    def prompt_for(self, path: str, variables: dict[str, str]) -> ManagedPrompt | None:
        """The managed prompt of `path`, or None when the code prompt must be used: the switch is
        off, the path has none, or a variable would split the message."""
        if not self.managed_prompts or splits_messages(variables):
            return None
        ref = dict(self.prompts).get(path)
        if not ref:
            return None
        prompt_id, _, version = ref.partition("@")
        return ManagedPrompt(
            prompt_id=prompt_id,
            version=int(version) if version else None,
            variables=tuple(sorted(variables.items())),
        )

    def guardrails_for(self, path: str) -> list[str]:
        return list(dict(self.guardrails).get(path, ()))

    def mcp_for(self, path: str) -> tuple[str, ...]:
        return dict(self.mcp_tools).get(path, ())


def _object(raw: str, what: str) -> dict[str, Any]:
    if not raw.strip():
        return {}
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise ValidationError(f"{what} must be JSON") from exc
    if not isinstance(data, dict):
        raise ValidationError(f"{what} must be a JSON object")
    return data


PATHS: Final = frozenset(path for path, _ in DEFAULT_PROMPTS)


def _known(path: str, what: str) -> str:
    """A typo'd path would silently switch nothing on (or leave a prompt unmanaged): refuse it."""
    if path not in PATHS:
        raise ValidationError(f"{what}: unknown path `{path}` (one of {', '.join(sorted(PATHS))})")
    return path


def _lists(raw: str, what: str) -> tuple[tuple[str, tuple[str, ...]], ...]:
    """`{"path": ["a", "b"]}` as sorted tuples."""
    out: list[tuple[str, tuple[str, ...]]] = []
    for path, names in _object(raw, what).items():
        if not isinstance(names, list) or not all(isinstance(n, str) and n.strip() for n in names):
            raise ValidationError(f"{what}: `{path}` must be a list of names")
        out.append((_known(str(path), what), tuple(n.strip() for n in names)))
    return tuple(sorted(out))


def parse_features(
    *,
    managed_prompts: bool = False,
    prompts: str = "",
    guardrails: str = "",
    mcp_url: str = "",
    mcp_tools: str = "",
) -> GatewayFeatures:
    """Builds the switches from the instance settings (JSON strings, as environment variables)."""
    overrides = _object(prompts, "LITELLM_PROMPTS")
    if not all(isinstance(v, str) and v.strip() for v in overrides.values()):
        raise ValidationError("LITELLM_PROMPTS: every value must be a prompt id (`id` or `id@N`)")
    merged = {
        **dict(DEFAULT_PROMPTS),
        **{_known(str(k), "LITELLM_PROMPTS"): v.strip() for k, v in overrides.items()},
    }
    for ref in merged.values():
        version = ref.partition("@")[2]
        if version and not version.isdecimal():
            raise ValidationError(f"LITELLM_PROMPTS: `{ref}` has a version that is not a number")
    return GatewayFeatures(
        managed_prompts=managed_prompts,
        prompts=tuple(sorted(merged.items())),
        guardrails=_lists(guardrails, "LITELLM_GUARDRAILS"),
        mcp_url=mcp_url.strip(),
        mcp_tools=_lists(mcp_tools, "LITELLM_MCP_TOOLS"),
    )
