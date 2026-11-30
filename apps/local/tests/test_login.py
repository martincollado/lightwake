# SPDX-License-Identifier: AGPL-3.0-or-later
"""`lightwake-local login`: the token is read from a hidden prompt or the environment (never argv),
the file is private (600 in a 700 folder), a bad token is not saved, and the other commands use it."""

import json
import os
import stat
import sys

import httpx
import pytest

from lightwake_local import __main__ as cli
from lightwake_local import config
from lightwake_local.client import RunnerClient

TOKEN = "rdj_abcd1234_secretsecretsecret"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    """Nothing here may touch the real config folder."""
    monkeypatch.setenv("HOME", str(tmp_path))
    monkeypatch.setenv("XDG_CONFIG_HOME", str(tmp_path / "xdg"))
    for name in ("LIGHTWAKE_TOKEN", "LOCAL_RUNNER_TOKEN", "LIGHTWAKE_API_URL"):
        monkeypatch.delenv(name, raising=False)
    return tmp_path


@pytest.fixture
def server(monkeypatch):
    """An instance that accepts TOKEN on /v1/runner/whoami, injected under the client."""
    calls: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(request)
        if request.headers.get("authorization") == f"Bearer {TOKEN}":
            return httpx.Response(200, json={"role": "editor", "workspace_id": "w"})
        return httpx.Response(401, json={"detail": "invalid"})

    real = RunnerClient.__init__

    def init(self, base_url, token, *, transport=None, timeout=60.0):
        real(self, base_url, token, transport=httpx.MockTransport(handler), timeout=timeout)

    monkeypatch.setattr(RunnerClient, "__init__", init)
    return calls


def _stored():
    return json.loads(config.config_path().read_text("utf-8"))


def test_login_saves_a_private_file_from_the_environment(monkeypatch, server, capsys):
    monkeypatch.setenv("LIGHTWAKE_TOKEN", TOKEN)
    assert cli.main(["login", "--server", "https://lightwake.example.org/"]) == 0
    path = config.config_path()
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert _stored() == {
        "server": "https://lightwake.example.org",
        "api_url": "https://lightwake.example.org/api",
        "token": TOKEN,
    }
    assert server[0].url.path == "/api/v1/runner/whoami"
    out = capsys.readouterr()
    assert TOKEN not in out.out + out.err  # never echoed


def test_login_reads_the_token_from_a_hidden_prompt(monkeypatch, server):
    asked: list[str] = []
    monkeypatch.setattr(sys.stdin, "isatty", lambda: True)
    monkeypatch.setattr(cli.getpass, "getpass", lambda prompt="": asked.append(prompt) or TOKEN)
    assert cli.main(["login", "--server", "https://lightwake.example.org"]) == 0
    assert asked and _stored()["token"] == TOKEN


def test_there_is_no_token_flag():
    with pytest.raises(SystemExit):
        cli.build_parser().parse_args(["login", "--server", "https://x.org", "--token", TOKEN])


def test_without_terminal_or_variable_it_refuses(monkeypatch, server, capsys):
    monkeypatch.setattr(sys.stdin, "isatty", lambda: False)
    assert cli.main(["login", "--server", "https://lightwake.example.org"]) == 2
    assert "LIGHTWAKE_TOKEN" in capsys.readouterr().err
    assert not config.config_path().exists()


def test_a_rejected_token_is_not_saved(monkeypatch, server, capsys):
    monkeypatch.setenv("LIGHTWAKE_TOKEN", "rdj_wrong_token")
    assert cli.main(["login", "--server", "https://lightwake.example.org"]) == 2
    err = capsys.readouterr().err
    assert "did not accept" in err and "rdj_wrong_token" not in err
    assert not config.config_path().exists()


def test_plain_http_to_a_remote_host_is_refused(monkeypatch, server, capsys):
    monkeypatch.setenv("LIGHTWAKE_TOKEN", TOKEN)
    assert cli.main(["login", "--server", "http://lightwake.example.org"]) == 2
    assert not config.config_path().exists()
    assert config.normalize_server("http://localhost:8100") == "http://localhost:8100"
    assert config.normalize_server("lightwake.example.org") == "https://lightwake.example.org"
    with pytest.raises(config.ConfigError):
        config.normalize_server("https://user:pw@lightwake.example.org")


def test_saving_again_replaces_the_file_and_keeps_it_private(monkeypatch, server):
    monkeypatch.setenv("LIGHTWAKE_TOKEN", TOKEN)
    cli.main(["login", "--server", "https://one.example.org"])
    config.config_path().chmod(0o644)  # someone loosened it
    cli.main(["login", "--server", "https://two.example.org"])
    assert _stored()["server"] == "https://two.example.org"
    assert stat.S_IMODE(config.config_path().stat().st_mode) == 0o600
    assert [p.name for p in config.config_dir().iterdir()] == ["runner.json"]  # no temp left


def test_other_commands_use_the_saved_connection(monkeypatch, server):
    monkeypatch.setenv("LIGHTWAKE_TOKEN", TOKEN)
    cli.main(["login", "--server", "https://lightwake.example.org"])
    monkeypatch.delenv("LIGHTWAKE_TOKEN")
    with cli._client(None) as api:
        assert api._headers == {"Authorization": f"Bearer {TOKEN}"}
        assert str(api._http.base_url).rstrip("/") == "https://lightwake.example.org/api"


def test_flags_and_environment_beat_the_saved_connection(monkeypatch, server):
    monkeypatch.setenv("LIGHTWAKE_TOKEN", TOKEN)
    cli.main(["login", "--server", "https://lightwake.example.org"])
    monkeypatch.setenv("LOCAL_RUNNER_TOKEN", "rdj_other_token")
    with cli._client("http://127.0.0.1:8100") as api:
        assert api._headers == {"Authorization": "Bearer rdj_other_token"}
        assert str(api._http.base_url).rstrip("/") == "http://127.0.0.1:8100"


def test_not_connected_says_how_to_connect(capsys):
    assert cli.main(["conform", "--package", "abc"]) == 2
    assert "lightwake-local login" in capsys.readouterr().err


def test_logout_forgets(monkeypatch, server, capsys):
    monkeypatch.setenv("LIGHTWAKE_TOKEN", TOKEN)
    cli.main(["login", "--server", "https://lightwake.example.org"])
    assert cli.main(["logout"]) == 0
    assert not config.config_path().exists()
    assert cli.main(["logout"]) == 0
    assert os.path.isdir(config.config_dir())


def test_a_damaged_file_does_not_block_login_and_is_replaced(monkeypatch, server, capsys):
    config.config_dir().mkdir(parents=True)
    config.config_path().write_text("{not json")
    assert cli.main(["conform", "--package", "abc"]) == 2  # says to log in again
    assert "login" in capsys.readouterr().err
    monkeypatch.setenv("LIGHTWAKE_TOKEN", TOKEN)
    assert cli.main(["login", "--server", "https://lightwake.example.org"]) == 0
    assert _stored()["token"] == TOKEN


def test_flag_and_environment_work_even_with_a_damaged_file(monkeypatch, server):
    config.config_dir().mkdir(parents=True)
    config.config_path().write_text("{not json")
    monkeypatch.setenv("LOCAL_RUNNER_TOKEN", TOKEN)
    with cli._client("https://lightwake.example.org/api") as api:
        assert api._headers == {"Authorization": f"Bearer {TOKEN}"}
