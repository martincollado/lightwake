# SPDX-License-Identifier: AGPL-3.0-or-later
"""Telling a guardrail's answer from any other provider failure (ADR-040 addendum).

LiteLLM refuses a request a guardrail blocks with a 400 whose body names the guardrail
(`provider_specific_fields.guardrail_name`); `deploy/litellm/README.md` has the measured shape. A
guardrail that could not run is a server error that names one. Whatever else a provider says stays
a plain failure and its text is never shown: it may echo the request.
"""

from __future__ import annotations

from typing import Final

from pydantic_ai.exceptions import ModelHTTPError

#: the guardrail that refuses a request carrying a key or a token (deploy/litellm/guardrails.yaml)
SECRETS_GUARDRAIL: Final = "lightwake-secrets-block"


def _names_a_guardrail(exc: ModelHTTPError) -> bool:
    return "guardrail" in str(exc.body).lower()


def blocked(exc: BaseException) -> bool:
    """A guardrail refused the request: a 400 that names one."""
    return isinstance(exc, ModelHTTPError) and exc.status_code == 400 and _names_a_guardrail(exc)


def failed(exc: BaseException) -> bool:
    """The gateway could not run a guardrail (a 5xx that names one): the request was neither
    checked nor sent. The text is not at fault and trying again can work. (A failure's exact shape
    was not measured; this is what LiteLLM's server errors name.)"""
    return isinstance(exc, ModelHTTPError) and exc.status_code >= 500 and _names_a_guardrail(exc)


def reason(exc: BaseException) -> str:
    """Why a guardrail refused, as a coarse word the web can word: `secrets` (a key or a token) or
    `other`. Never the pattern that matched, so the screen cannot say which kind of key it was."""
    return "secrets" if SECRETS_GUARDRAIL in str(getattr(exc, "body", "")).lower() else "other"
