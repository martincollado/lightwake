# SPDX-License-Identifier: AGPL-3.0-or-later
"""httpx client for the instance's runner API."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import httpx

from lightwake_local.package import PackageManifest

MAX_MIX_BYTES = 50 * 1024 * 1024  # the server's upload cap (media.MAX_UPLOAD)
_LOCAL_HOSTS = {"localhost", "127.0.0.1", "::1"}


def _port(url: httpx.URL) -> int | None:
    return url.port or {"http": 80, "https": 443}.get(url.scheme)


class RunnerClient:
    def __init__(
        self,
        base_url: str,
        token: str,
        *,
        transport: httpx.BaseTransport | None = None,
        timeout: float = 60.0,
    ) -> None:
        if not token:
            raise ValueError("no token: run `lightwake-local login` (or set LOCAL_RUNNER_TOKEN)")
        base = httpx.URL(base_url)
        if base.scheme == "http" and base.host not in _LOCAL_HOSTS:
            raise ValueError("refusing to send the runner token over plain http to a remote host")
        if base.scheme not in ("http", "https"):
            raise ValueError("the API URL must be http(s)")
        self._headers = {"Authorization": f"Bearer {token}"}
        self._http = httpx.Client(
            base_url=base_url.rstrip("/"),
            transport=transport,
            timeout=timeout,
            follow_redirects=True,
        )

    def close(self) -> None:
        self._http.close()

    def __enter__(self) -> RunnerClient:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def _same_origin(self, target: httpx.URL) -> bool:
        """Scheme, host and port must all match the instance (a bare host compare would also
        send the token to another port, or downgrade to http)."""
        if not target.is_absolute_url:
            return not target.host  # "//other/x" is not relative to the instance
        base = self._http.base_url
        return (
            target.scheme == base.scheme
            and target.host == base.host
            and _port(target) == _port(base)
        )

    def whoami(self) -> dict[str, Any]:
        """The role the token acts with; `login` calls it to check a token before saving it."""
        r = self._http.get("/v1/runner/whoami", headers=self._headers)
        r.raise_for_status()
        return r.json()

    def get_package(self, package_id: str) -> PackageManifest:
        r = self._http.get(f"/v1/runner/packages/{package_id}", headers=self._headers)
        r.raise_for_status()
        return PackageManifest.model_validate(r.json())

    def put_report(self, package_id: str, report: dict[str, Any]) -> None:
        r = self._http.put(
            f"/v1/runner/packages/{package_id}/report", json=report, headers=self._headers
        )
        r.raise_for_status()

    def put_mix(self, package_id: str, mix: Path) -> dict[str, Any]:
        """The reference mix (MP3) of a package: stored on the project as an asset of kind `mix`."""
        size = mix.stat().st_size
        if size > MAX_MIX_BYTES:
            raise ValueError(
                f"the reference mix is {size} bytes; the server accepts {MAX_MIX_BYTES}"
            )
        r = self._http.put(
            f"/v1/runner/packages/{package_id}/mix",
            files={"file": (mix.name, mix.read_bytes(), "audio/mpeg")},
            headers=self._headers,
        )
        r.raise_for_status()
        return r.json()

    def get_conform(self, package_id: str) -> dict[str, Any]:
        r = self._http.get(f"/v1/runner/conform/{package_id}", headers=self._headers)
        r.raise_for_status()
        return r.json()

    def put_rushes(self, project: str, takes: list[dict[str, Any]], stills: dict[str, Path]) -> Any:
        """One chunk of a rushes report: the take rows and the still files they name."""
        files = [
            ("stills", (t["still"], stills[t["still"]].read_bytes(), "image/jpeg"))
            for t in takes
            if t.get("still") in stills
        ]
        r = self._http.put(
            f"/v1/runner/rushes/{project}",
            data={"report": json.dumps({"takes": takes})},
            files=files or None,
            headers=self._headers,
        )
        r.raise_for_status()
        return r.json()

    def download(self, url: str, dest: str | Path) -> None:
        """Stream an asset to `dest` (relative URLs go to the instance, with the token)."""
        path = Path(dest)
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(path.suffix + ".part")
        # Never send the instance token to another host (e.g. signed storage URLs).
        target = httpx.URL(url)
        headers = self._headers if self._same_origin(target) else {}
        with self._http.stream("GET", url, headers=headers) as r:
            r.raise_for_status()
            with tmp.open("wb") as fh:
                for chunk in r.iter_bytes():
                    fh.write(chunk)
        tmp.replace(path)
