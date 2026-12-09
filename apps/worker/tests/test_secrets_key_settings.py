# SPDX-License-Identifier: AGPL-3.0-or-later
"""The worker refuses a weak SECRETS_KEY outside development, like the API and the MCP."""

from pydantic import SecretStr
import pytest

from lightwake_worker.settings import Settings


@pytest.mark.parametrize("bad", ["", "short", "dev-secrets-key-change-me"])
def test_a_weak_key_stops_the_start_up_in_pro_and_stg(bad):
    for environment in ("pro", "stg"):
        with pytest.raises(ValueError, match="SECRETS_KEY"):
            Settings(_env_file=None, environment=environment, secrets_key=SecretStr(bad))


def test_development_starts_and_the_keyring_carries_both_values():
    Settings(_env_file=None, environment="", secrets_key=SecretStr("short"))
    ok = Settings(
        _env_file=None,
        environment="pro",
        secrets_key=SecretStr("n" * 40),
        secrets_key_previous=SecretStr("o" * 40),
    )
    assert (ok.keyring.current, ok.keyring.previous) == ("n" * 40, "o" * 40)
