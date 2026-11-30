# SPDX-License-Identifier: AGPL-3.0-or-later
"""GCS credentials on a cluster outside Google Cloud: a Workload Identity Federation file."""

import json
from pathlib import Path

from google.auth import identity_pool
import obstore.auth.google
import pytest

from lightwake_domain import storage


def _write(tmp_path: Path, data: dict) -> str:
    path = tmp_path / "adc.json"
    path.write_text(json.dumps(data))
    return str(path)


def test_no_adc_file_leaves_obstore_alone(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.delenv("GOOGLE_APPLICATION_CREDENTIALS", raising=False)
    assert storage._federated_provider() is None


def test_other_adc_files_leave_obstore_alone(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    path = _write(tmp_path, {"type": "authorized_user", "client_id": "x"})
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", path)
    assert storage._federated_provider() is None


def test_a_federated_file_gets_a_google_auth_provider(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    token = tmp_path / "token"
    token.write_text("projected-service-account-token")
    path = _write(
        tmp_path,
        {
            "type": "external_account",
            "audience": "//iam.googleapis.com/projects/1/locations/global/"
            "workloadIdentityPools/pool/providers/provider",
            "subject_token_type": "urn:ietf:params:oauth:token-type:jwt",
            "token_url": "https://sts.googleapis.com/v1/token",
            "credential_source": {"file": str(token)},
        },
    )
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", path)
    seen: dict = {}

    class Stub:  # a token request would go to Google's STS; the store must not need one to start
        def __init__(self, credentials: object) -> None:
            seen["credentials"] = credentials

    monkeypatch.setattr(obstore.auth.google, "GoogleCredentialProvider", Stub)
    assert isinstance(storage._federated_provider(), Stub)
    assert isinstance(seen["credentials"], identity_pool.Credentials)
    assert seen["credentials"].requires_scopes is False


async def test_a_federated_store_starts_offline_and_refuses_to_sign_at_once(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    from datetime import UTC, datetime, timedelta
    import time
    import uuid

    token = tmp_path / "token"
    token.write_text("projected-service-account-token")
    path = _write(
        tmp_path,
        {
            "type": "external_account",
            "audience": "//iam.googleapis.com/projects/1/locations/global/"
            "workloadIdentityPools/pool/providers/provider",
            "subject_token_type": "urn:ietf:params:oauth:token-type:jwt",
            "token_url": "https://sts.googleapis.com/v1/token",
            "credential_source": {"file": str(token)},
        },
    )
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", path)

    class Stub:
        def __init__(self, credentials: object) -> None: ...

        def __call__(self) -> dict:
            return {"token": "t", "expires_at": datetime.now(UTC) + timedelta(hours=1)}

    monkeypatch.setattr(obstore.auth.google, "GoogleCredentialProvider", Stub)
    store = storage.GCSStorage(storage.GCSSettings(bucket="bucket"))
    started = time.monotonic()
    with pytest.raises(storage.PresignUnavailableError):
        await store.presigned_get(
            storage._key(uuid.uuid4(), "a" * 64, ".bin"), timedelta(minutes=5)
        )
    assert time.monotonic() - started < 1
