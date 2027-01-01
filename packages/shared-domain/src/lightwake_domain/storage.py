# SPDX-License-Identifier: AGPL-3.0-or-later
"""Object storage behind one small interface (ADR-010): a local folder or Google Cloud Storage.

Assets are content-addressed (`sha256`), so the same bytes are stored once per workspace. Keys are
always built here from a workspace id, the digest and a validated suffix; a key that comes from
outside is only ever accepted if it has exactly that shape.
"""

from contextlib import suppress
from dataclasses import dataclass
from datetime import timedelta
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
from typing import TYPE_CHECKING, Protocol, runtime_checkable
import uuid

from obstore import delete_async, get_async, head_async, put_async, sign_async
from obstore import list as list_objects
from obstore.exceptions import BaseError
from obstore.store import GCSStore

if TYPE_CHECKING:
    from obstore.auth.google import GoogleCredentialProvider

from lightwake_domain.errors import DomainError, NotFoundError, ValidationError

_SUFFIX = re.compile(r"(\.[A-Za-z0-9]{1,16})?")
_KEY = re.compile(
    r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}/[0-9a-f]{2}/[0-9a-f]{64}"
    r"(\.[A-Za-z0-9]{1,16})?"
)
MAX_PRESIGN_SECONDS = 7 * 24 * 3600  # the V4 signed URL ceiling of GCS


class Storage(Protocol):
    async def put(self, workspace_id: uuid.UUID, data: bytes, suffix: str = "") -> tuple[str, str]:
        """Stores bytes; returns (key, sha256)."""
        ...

    async def get(self, key: str) -> bytes: ...

    async def exists(self, key: str) -> bool: ...

    async def delete(self, key: str) -> None:
        """Removes one object. Idempotent: a missing key is not an error."""
        ...

    async def delete_workspace(self, workspace_id: uuid.UUID, limit: int | None = None) -> int:
        """Removes the objects of a workspace (all its keys start with its id), at most `limit`.
        Returns how many went: `limit` of them means some may be left. Calling it again, or for a
        workspace with no files, is not an error."""
        ...


@runtime_checkable
class PresigningStorage(Storage, Protocol):
    """A store that can hand out time-limited download URLs (GCS only)."""

    async def presigned_get(self, key: str, expires: timedelta) -> str: ...


def _key(workspace_id: uuid.UUID, sha: str, suffix: str) -> str:
    if not _SUFFIX.fullmatch(suffix):
        raise ValidationError("invalid storage suffix", suffix=suffix)
    return f"{workspace_id}/{sha[:2]}/{sha}{suffix}"


def _workspace_prefix(workspace_id: uuid.UUID) -> str:
    # only a real UUID: an empty or crafted value must never widen what a delete reaches
    if not isinstance(workspace_id, uuid.UUID):
        raise ValidationError("invalid workspace id")
    return str(workspace_id)


def _check_key(key: str) -> str:
    if not _KEY.fullmatch(key):
        raise ValidationError("invalid storage key")
    return key


@dataclass
class LocalStorage:
    root: Path

    async def put(self, workspace_id: uuid.UUID, data: bytes, suffix: str = "") -> tuple[str, str]:
        sha = hashlib.sha256(data).hexdigest()
        key = _key(workspace_id, sha, suffix)
        path = self.root / key
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return key, sha

    async def get(self, key: str) -> bytes:
        path = (self.root / key).resolve()
        if not path.is_relative_to(self.root.resolve()):
            raise ValueError("key escapes the storage root")
        try:
            return path.read_bytes()
        except FileNotFoundError:
            raise NotFoundError("object not found") from None

    async def exists(self, key: str) -> bool:
        return (self.root / key).exists()

    async def delete(self, key: str) -> None:
        (self.root / _check_key(key)).unlink(missing_ok=True)

    async def delete_workspace(self, workspace_id: uuid.UUID, limit: int | None = None) -> int:
        folder = self.root / _workspace_prefix(workspace_id)
        if not folder.is_dir():
            return 0
        removed = 0
        for path in folder.rglob("*"):
            if limit is not None and removed >= limit:
                return removed
            if path.is_file():
                path.unlink(missing_ok=True)
                removed += 1
        shutil.rmtree(folder)  # only empty folders are left
        return removed


class PresignUnavailableError(DomainError):
    """The store cannot sign URLs with the credentials at hand; callers stream through the API."""

    code = "presign_unavailable"


@dataclass(frozen=True)
class GCSSettings:
    """Connection settings of the GCS bucket.

    No credentials live here on purpose: they come from Application Default Credentials
    (Workload Identity on GKE, `gcloud auth application-default login` locally, or the file named
    by the standard `GOOGLE_APPLICATION_CREDENTIALS` variable). On a cluster outside Google Cloud
    that variable names a Workload Identity Federation file (`"type": "external_account"`, a
    projected service-account token traded for a Google token, no key); obstore cannot read those
    itself, so `google-auth` refreshes them (see `_federated_provider`).
    `endpoint` points at an emulator (fake-gcs-server) and disables authentication.
    """

    bucket: str
    endpoint: str | None = None

    def __post_init__(self) -> None:
        if not self.bucket:
            raise ValueError("GCS bucket is required")


class GCSStorage:
    """Content-addressed storage on Google Cloud Storage."""

    def __init__(self, settings: GCSSettings) -> None:
        config: dict[str, str] = {"bucket": settings.bucket}
        client_options: dict[str, bool] = {}
        if settings.endpoint:
            # Emulator: a throwaway "service account" that names the base URL and skips OAuth.
            config["service_account_key"] = json.dumps(
                {
                    "gcs_base_url": settings.endpoint.rstrip("/"),
                    "disable_oauth": True,
                    "client_email": "",
                    "private_key": "",
                    "private_key_id": "",
                }
            )
            client_options["allow_http"] = settings.endpoint.startswith("http://")
        provider = None if settings.endpoint else _federated_provider()
        # Federated credentials have no key to sign with: obstore would spend seconds probing the
        # metadata server on every download before failing, so signing is refused at once.
        self._can_sign = provider is None
        self._store = GCSStore(
            config=config, client_options=client_options, credential_provider=provider
        )

    async def put(self, workspace_id: uuid.UUID, data: bytes, suffix: str = "") -> tuple[str, str]:
        sha = hashlib.sha256(data).hexdigest()
        key = _key(workspace_id, sha, suffix)
        if not await self.exists(key):  # same bytes, same key: nothing to upload twice
            await put_async(self._store, key, data)
        return key, sha

    async def get(self, key: str) -> bytes:
        try:
            result = await get_async(self._store, _check_key(key))
            return bytes(await result.bytes_async())
        except FileNotFoundError:
            raise NotFoundError("object not found") from None

    async def exists(self, key: str) -> bool:
        try:
            await head_async(self._store, _check_key(key))
        except FileNotFoundError:
            return False
        return True

    async def delete(self, key: str) -> None:
        """Idempotent: deleting a missing key is not an error."""
        with suppress(FileNotFoundError):
            await delete_async(self._store, _check_key(key))

    async def delete_workspace(self, workspace_id: uuid.UUID, limit: int | None = None) -> int:
        removed = 0
        prefix = f"{_workspace_prefix(workspace_id)}/"
        async for page in list_objects(self._store, prefix):
            for meta in page:
                if limit is not None and removed >= limit:
                    return removed
                with suppress(FileNotFoundError):
                    await delete_async(self._store, meta["path"])
                removed += 1
        return removed

    async def presigned_get(self, key: str, expires: timedelta) -> str:
        """A V4 signed URL. Needs a service account key or Workload Identity with signBlob
        (`roles/iam.serviceAccountTokenCreator` on itself); user ADC cannot sign."""
        if not timedelta(seconds=1) <= expires <= timedelta(seconds=MAX_PRESIGN_SECONDS):
            raise ValidationError("presign expiry out of range", max_seconds=MAX_PRESIGN_SECONDS)
        key = _check_key(key)
        if not self._can_sign:
            raise PresignUnavailableError(
                "federated credentials cannot sign URLs; stream through the API instead"
            )
        try:
            return await sign_async(self._store, "GET", key, expires)
        except BaseError:
            raise PresignUnavailableError(
                "cannot sign URLs with the current credentials; stream through the API instead"
            ) from None


GCS_SCOPE = "https://www.googleapis.com/auth/devstorage.read_write"


def _federated_provider() -> GoogleCredentialProvider | None:
    """A google-auth credential provider when ADC is a federated (`external_account`) file.

    None for every other case (user ADC, a service account on Google Cloud, the metadata server):
    obstore handles those natively and nothing changes for them.
    """
    path = os.environ.get("GOOGLE_APPLICATION_CREDENTIALS")
    if not path:
        return None
    try:
        kind = json.loads(Path(path).read_text()).get("type")
    except OSError, ValueError:
        return None  # obstore reports an unreadable file itself
    if kind != "external_account":
        return None
    from google.auth import identity_pool
    from obstore.auth.google import GoogleCredentialProvider

    # identity_pool, not google.auth.load_credentials_from_file: that one also looks the project up
    # over the network at start-up. A Kubernetes projected token is a file-sourced identity pool.
    credentials = identity_pool.Credentials.from_file(path, scopes=[GCS_SCOPE])
    return GoogleCredentialProvider(credentials=credentials)


def storage_from_env(backend: str, local_path: str, gcs: GCSSettings | None = None) -> Storage:
    if backend == "local":
        return LocalStorage(Path(local_path))
    if backend == "gcs":
        if gcs is None:
            raise ValueError("STORAGE_BACKEND=gcs needs GCS settings (GCS_BUCKET)")
        return GCSStorage(gcs)
    raise ValueError(f"unknown storage backend {backend!r}")
