# SPDX-License-Identifier: AGPL-3.0-or-later
"""The runner's saved connection: the instance URL and a personal token, in the user's config dir.

`lightwake-local login` writes it, every other command reads it, so nobody has to export
environment variables. The file holds a secret: it is created with mode 600 inside a 700
directory, never through a temporary file that is readable by others, and the token is never
taken from the command line (it would end up in the shell history and in `ps`).
"""

from __future__ import annotations

from dataclasses import dataclass
import json
import os
from pathlib import Path
import sys
from typing import Any

import httpx

FILE_NAME = "runner.json"
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


class ConfigError(ValueError):
    """The saved connection or the server URL is unusable."""


@dataclass(frozen=True)
class Connection:
    server: str
    api_url: str
    token: str


def config_dir() -> Path:
    """`~/Library/Application Support/lightwake` on macOS, `$XDG_CONFIG_HOME/lightwake` elsewhere."""
    home = Path.home()
    if sys.platform == "darwin":
        return home / "Library" / "Application Support" / "lightwake"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    return (Path(xdg) if xdg and Path(xdg).is_absolute() else home / ".config") / "lightwake"


def config_path() -> Path:
    return config_dir() / FILE_NAME


def normalize_server(value: str) -> str:
    """The origin of the instance (`https://host[:port]`), refusing plain http to a remote host."""
    raw = value.strip()
    if "://" not in raw:
        raw = f"https://{raw}"
    try:
        url = httpx.URL(raw)
    except httpx.InvalidURL as exc:
        raise ConfigError(f"not a valid server URL: {value!r}") from exc
    if url.scheme not in ("http", "https") or not url.host:
        raise ConfigError("the server URL must start with https://")
    if url.scheme == "http" and url.host not in _LOCAL_HOSTS:
        raise ConfigError("refusing plain http to a remote server: use https://")
    if url.userinfo or url.query or url.fragment:
        raise ConfigError(
            "the server URL must be just the address, e.g. https://lightwake.example.org"
        )
    return str(url.copy_with(path="/")).rstrip("/")


def api_url_for(server: str) -> str:
    """The reverse proxy serves the API under `/api` (it strips the prefix)."""
    return f"{server}/api"


def load() -> Connection | None:
    path = config_path()
    try:
        data: dict[str, Any] = json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, json.JSONDecodeError) as exc:
        raise ConfigError(f"cannot read {path}: {exc}. Run `lightwake-local login` again.") from exc
    server, api_url, token = data.get("server"), data.get("api_url"), data.get("token")
    if not (isinstance(server, str) and isinstance(api_url, str) and isinstance(token, str)):
        raise ConfigError(f"{path} is incomplete. Run `lightwake-local login` again.")
    return Connection(server, api_url, token)


def save(conn: Connection) -> Path:
    """Atomically replaces the file; the secret never exists with wider permissions than 600."""
    directory = config_dir()
    directory.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(directory, 0o700)
    path = directory / FILE_NAME
    tmp = directory / f".{FILE_NAME}.{os.getpid()}.tmp"
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    try:
        os.fchmod(fd, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as fh:
            json.dump(
                {"server": conn.server, "api_url": conn.api_url, "token": conn.token}, fh, indent=2
            )
            fh.write("\n")
            fh.flush()
            os.fsync(fh.fileno())
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise
    return path


def forget() -> bool:
    """Deletes the saved connection. True when there was one."""
    try:
        config_path().unlink()
    except FileNotFoundError:
        return False
    return True
