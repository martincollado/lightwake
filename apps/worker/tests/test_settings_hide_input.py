# SPDX-License-Identifier: AGPL-3.0-or-later
"""A start-up validation error must not print the raw environment (pydantic input_value)."""

import pytest

from lightwake_worker.settings import Settings

MARKER = "env-value-that-must-not-be-printed-9f3a"


@pytest.mark.parametrize("environment", ["pro", "stg"])
def test_the_strict_boot_error_does_not_carry_the_environment(monkeypatch, environment):
    monkeypatch.setenv("ENVIRONMENT", environment)
    monkeypatch.setenv("SECRETS_KEY", "weak")  # refused: the start-up error is raised
    monkeypatch.setenv("SECRETS_KEY_PREVIOUS", MARKER)
    monkeypatch.setenv("LITELLM_API_KEY", MARKER)
    with pytest.raises(ValueError, match="SECRETS_KEY") as caught:
        Settings(_env_file=None)
    text = str(caught.value)
    assert MARKER not in text and "weak\x27" not in text and "input_value" not in text
