# SPDX-License-Identifier: AGPL-3.0-or-later
"""What SECRETS_KEY must look like before a service starts (shared by the API, the worker, the MCP).

Outside development (`ENVIRONMENT` set to anything but dev/local/test) an empty, short or sample
value of SECRETS_KEY stops the start-up (a weak SECRETS_KEY_PREVIOUS only warns: it is the old
value being rotated away). In development, and when `ENVIRONMENT` is empty (a laptop, CI, a compose
file that never sets it), the same problems are a warning, so nothing that works today breaks.
"""

import logging

from pydantic import SecretStr

from lightwake_domain.services.provider_keys import Keyring

MIN_LENGTH = 32
#: `ENVIRONMENT` values that count as development (lowercase); empty counts too
DEV_ENVIRONMENTS = frozenset({"", "dev", "local", "test"})
_SAMPLES = ("dev-secrets-key-change-me", "change-me", "changeme", "secret", "x")

log = logging.getLogger(__name__)


def is_strict(environment: str) -> bool:
    """True for pro, stg and any other value that is not development."""
    return environment.strip().lower() not in DEV_ENVIRONMENTS


def _is_sample(value: str) -> bool:
    low = value.strip().lower()
    return low in _SAMPLES or low.startswith(("change-me", "changeme"))


def problems(value: str, *, name: str = "SECRETS_KEY") -> list[str]:
    if not value:
        return [f"{name} is empty"]
    out: list[str] = []
    if len(value) < MIN_LENGTH:
        out.append(f"{name} is shorter than {MIN_LENGTH} characters")
    if _is_sample(value):
        out.append(f"{name} is a sample value")
    return out


def check_secrets_key(
    current: SecretStr, previous: SecretStr, *, environment: str, service: str = ""
) -> Keyring:
    """The keyring, or ValueError (pydantic turns it into a start-up failure) outside development.
    Generate a real value with `openssl rand -base64 48`."""
    cur, prev = current.get_secret_value(), previous.get_secret_value()
    prefix = f"{service}: " if service else ""
    found = problems(cur)
    if found:
        message = "; ".join(found) + " (generate one with: openssl rand -base64 48)"
        if is_strict(environment):
            raise ValueError(f"ENVIRONMENT={environment}: {message}")
        log.warning("%s%s", prefix, message)
    # The previous value is whatever the instance ran with until now: a weak one must still be
    # readable so it can be rotated away, so it only warns, in every environment.
    if prev:
        old = problems(prev, name="SECRETS_KEY_PREVIOUS")
        if prev == cur:
            old.append("SECRETS_KEY_PREVIOUS equals SECRETS_KEY")
        if old:
            log.warning("%s%s", prefix, "; ".join(old))
    return Keyring(cur, prev)
