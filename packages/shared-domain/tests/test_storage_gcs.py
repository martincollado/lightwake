# SPDX-License-Identifier: AGPL-3.0-or-later
"""GCSStorage against the fsouza/fake-gcs-server emulator.

The emulator must be reachable at TEST_GCS_ENDPOINT (default http://127.0.0.1:4443). Locally the
tests start one with docker when it is not there; they skip when neither works and fail under
`CI`. The bucket TEST_GCS_BUCKET (default `lightwake-test`) is created when missing.

obstore uploads with the XML API (`PUT /bucket/key`), which fake-gcs-server does not implement. A
small forwarding shim in front of the emulator turns that one request into a JSON API upload;
every other request (GET, HEAD, DELETE) reaches the emulator untouched.
"""

from collections.abc import Iterator
from datetime import timedelta
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import shutil
import subprocess
import threading
import time
import urllib.error
from urllib.parse import quote, unquote, urlsplit
import urllib.request
import uuid

import pytest

from lightwake_domain.errors import DomainError, NotFoundError, ValidationError
from lightwake_domain.storage import (
    GCSSettings,
    GCSStorage,
    LocalStorage,
    PresigningStorage,
    PresignUnavailableError,
    storage_from_env,
)

WS_A = uuid.UUID("11111111-1111-4111-8111-111111111111")
WS_B = uuid.UUID("22222222-2222-4222-8222-222222222222")
EMULATOR = os.environ.get("TEST_GCS_ENDPOINT", "http://127.0.0.1:4443")
BUCKET = os.environ.get("TEST_GCS_BUCKET", "lightwake-test")


def _call(
    method: str, url: str, body: bytes | None = None, headers: dict[str, str] | None = None
) -> tuple[int, bytes, dict[str, str]]:
    request = urllib.request.Request(url, data=body, method=method, headers=headers or {})
    try:
        with urllib.request.urlopen(request, timeout=5) as response:
            return response.status, response.read(), dict(response.headers)
    except urllib.error.HTTPError as error:
        return error.code, error.read(), dict(error.headers)


def _emulator_up() -> bool:
    try:
        return _call("GET", f"{EMULATOR}/storage/v1/b?project=test")[0] == 200
    except OSError:
        return False


@pytest.fixture(scope="module")
def emulator() -> Iterator[str]:
    container = None
    if not _emulator_up():
        port = urlsplit(EMULATOR).port or 4443
        if shutil.which("docker") and not os.environ.get("CI"):
            run = subprocess.run(
                [
                    "docker",
                    "run",
                    "-d",
                    "--rm",
                    "-p",
                    f"127.0.0.1:{port}:4443",
                    "fsouza/fake-gcs-server:latest",
                    "-scheme",
                    "http",
                    "-public-host",
                    f"127.0.0.1:{port}",
                ],
                capture_output=True,
                text=True,
                check=False,
            )
            container = run.stdout.strip() or None
            for _ in range(50):
                if container and _emulator_up():
                    break
                time.sleep(0.2)
        if not _emulator_up():
            if container:
                subprocess.run(["docker", "stop", container], check=False)
            if os.environ.get("CI"):
                pytest.fail(f"GCS emulator is not reachable at {EMULATOR}")
            pytest.skip("GCS emulator (fsouza/fake-gcs-server) is not available")
    _call(
        "POST",
        f"{EMULATOR}/storage/v1/b?project=test",
        json.dumps({"name": BUCKET}).encode(),
        {"Content-Type": "application/json"},
    )  # 409 when it exists: fine
    yield EMULATOR
    if container:
        subprocess.run(["docker", "stop", container], check=False)


class _Shim(BaseHTTPRequestHandler):
    upstream: str
    puts: list[str]

    def log_message(self, *args: object) -> None:
        pass

    def _forward(self, method: str, path: str, body: bytes | None, headers: dict[str, str]) -> None:
        status, data, response_headers = _call(method, f"{self.upstream}{path}", body, headers)
        self.send_response(status)
        self.send_header("Content-Type", response_headers.get("Content-Type", "text/plain"))
        self.send_header("Content-Length", response_headers.get("Content-Length", str(len(data))))
        for name in ("ETag", "x-goog-generation", "Last-Modified"):
            if name in response_headers:
                self.send_header(name, response_headers[name])
        if self.command == "PUT" and status == 200:  # XML PUT replies carry the ETag header
            self.send_header("ETag", f'"{json.loads(data)["etag"]}"')
        elif status == 200 and "ETag" not in response_headers:  # the emulator omits it on GET/HEAD
            self.send_header("ETag", '"emulator"')
        self.end_headers()
        if method != "HEAD":
            self.wfile.write(data)

    def _handle(self) -> None:
        length = int(self.headers.get("Content-Length", 0))
        body = self.rfile.read(length) if length else None
        if self.command == "PUT":
            _, bucket, key = unquote(urlsplit(self.path).path).split("/", 2)
            self.puts.append(key)
            path = f"/upload/storage/v1/b/{bucket}/o?uploadType=media&name={quote(key, safe='')}"
            self._forward("POST", path, body, {"Content-Type": "application/octet-stream"})
        else:
            # obstore percent-encodes the whole path ("%2F" for "/"); the emulator wants it plain
            self._forward(self.command, unquote(self.path), body, {})

    do_GET = do_HEAD = do_DELETE = do_POST = do_PUT = _handle  # noqa: N815 - http.server API


@pytest.fixture
def shim(emulator: str) -> Iterator[tuple[str, type[_Shim]]]:
    handler = type("Handler", (_Shim,), {"upstream": emulator, "puts": []})
    server = ThreadingHTTPServer(("127.0.0.1", 0), handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{server.server_port}", handler
    server.shutdown()


@pytest.fixture
def gcs(shim: tuple[str, type[_Shim]]) -> GCSStorage:
    return GCSStorage(GCSSettings(bucket=BUCKET, endpoint=shim[0]))


async def test_round_trip_and_workspace_prefix(gcs: GCSStorage) -> None:
    data = os.urandom(64) + uuid.uuid4().bytes  # unique per run on a shared emulator
    key, sha = await gcs.put(WS_A, data, ".png")
    assert key == f"{WS_A}/{sha[:2]}/{sha}.png"
    assert await gcs.get(key) == data
    assert await gcs.exists(key)
    # same bytes in another workspace live under another prefix
    other, _ = await gcs.put(WS_B, data, ".png")
    assert other.startswith(f"{WS_B}/") and other != key
    await gcs.delete(key)
    await gcs.delete(other)
    assert not await gcs.exists(key)
    await gcs.delete(key)  # idempotent


async def test_missing_key_is_not_found(gcs: GCSStorage) -> None:
    key = f"{WS_A}/00/{'0' * 64}"
    assert not await gcs.exists(key)
    with pytest.raises(NotFoundError):
        await gcs.get(key)


async def test_dedupe_uploads_once(shim: tuple[str, type[_Shim]]) -> None:
    endpoint, handler = shim
    gcs = GCSStorage(GCSSettings(bucket=BUCKET, endpoint=endpoint))
    data = b"same bytes " + uuid.uuid4().bytes
    first = await gcs.put(WS_A, data)
    second = await gcs.put(WS_A, data)
    assert first == second
    assert handler.puts == [first[0]]
    await gcs.delete(first[0])


async def test_presign_is_unavailable_without_a_signing_key(gcs: GCSStorage) -> None:
    key, _ = await gcs.put(WS_A, b"presign me " + uuid.uuid4().bytes)
    with pytest.raises(PresignUnavailableError) as raised:
        await gcs.presigned_get(key, timedelta(minutes=10))
    assert isinstance(raised.value, DomainError)
    await gcs.delete(key)


async def test_foreign_keys_are_rejected(gcs: GCSStorage) -> None:
    for bad in ("../etc/passwd", f"{WS_A}/../x", "anything", f"{WS_A}/ab/short", ""):
        with pytest.raises(ValidationError):
            await gcs.get(bad)
        with pytest.raises(ValidationError):
            await gcs.exists(bad)
        with pytest.raises(ValidationError):
            await gcs.delete(bad)
        with pytest.raises(ValidationError):
            await gcs.presigned_get(bad, timedelta(minutes=1))
    with pytest.raises(ValidationError):
        await gcs.put(WS_A, b"x", "/../evil")
    key = f"{WS_A}/{'a' * 2}/{'a' * 64}"
    with pytest.raises(ValidationError):
        await gcs.presigned_get(key, timedelta(days=8))


def test_settings_validation() -> None:
    with pytest.raises(ValueError, match="bucket"):
        GCSSettings(bucket="")


def test_storage_from_env(tmp_path) -> None:
    assert isinstance(storage_from_env("local", str(tmp_path)), LocalStorage)
    with pytest.raises(ValueError, match="GCS settings"):
        storage_from_env("gcs", str(tmp_path))
    store = storage_from_env("gcs", str(tmp_path), GCSSettings(bucket="b", endpoint="http://x:1"))
    assert isinstance(store, GCSStorage) and isinstance(store, PresigningStorage)
    with pytest.raises(ValueError, match="unknown"):
        storage_from_env("s3", str(tmp_path))


async def test_local_missing_key_is_not_found(tmp_path) -> None:
    with pytest.raises(NotFoundError):
        await LocalStorage(tmp_path).get(f"{WS_A}/00/{'0' * 64}")


async def test_delete_workspace_removes_only_that_prefix(gcs: GCSStorage) -> None:
    gone, kept = uuid.uuid4(), uuid.uuid4()  # unique per run on a shared emulator
    mine = [(await gcs.put(gone, f"file {n}".encode(), ".txt"))[0] for n in range(3)]
    other, _ = await gcs.put(kept, b"file 0", ".txt")
    assert await gcs.delete_workspace(gone, 2) == 2  # a capped call leaves the rest
    assert sum([await gcs.exists(k) for k in mine]) == 1
    assert await gcs.delete_workspace(gone) == 1
    for key in mine:
        assert not await gcs.exists(key)
    assert await gcs.exists(other)
    assert await gcs.delete_workspace(gone) == 0  # idempotent
    await gcs.delete(other)


async def test_delete_workspace_takes_nothing_but_a_workspace_id(tmp_path) -> None:
    local = LocalStorage(tmp_path)
    ws, other = uuid.uuid4(), uuid.uuid4()
    await local.put(ws, b"a")
    key, _ = await local.put(other, b"a")
    for bad in ("", str(ws), ".", None):
        with pytest.raises(ValidationError):
            await local.delete_workspace(bad)  # type: ignore[arg-type]
    assert await local.delete_workspace(ws) == 1
    assert await local.delete_workspace(ws) == 0
    assert await local.exists(key)
