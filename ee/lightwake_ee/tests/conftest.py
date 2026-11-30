# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
import base64
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest

from lightwake_domain.extensions import reset_extensions
from lightwake_ee import keys
from lightwake_ee.license import sign_license


@pytest.fixture
def signing_key() -> Ed25519PrivateKey:
    return Ed25519PrivateKey.generate()


@pytest.fixture
def make_token(signing_key: Ed25519PrivateKey) -> Callable[..., str]:
    def make(**overrides: object) -> str:
        document: dict[str, object] = {
            "v": 1,
            "customer": "Acme",
            "editor_seats": 25,
            "expires_at": datetime.now(UTC) + timedelta(days=30),
            "features": {"saml", "scim", "audit_export"},
        }
        document.update(overrides)
        return sign_license(signing_key, document)

    return make


@pytest.fixture
def embedded_key(signing_key: Ed25519PrivateKey, monkeypatch: pytest.MonkeyPatch) -> None:
    """Makes the test key the one 'embedded' in the build."""
    raw = signing_key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    monkeypatch.setattr(keys, "PUBLIC_KEY_B64", base64.b64encode(raw).decode())


@pytest.fixture(autouse=True)
def clean_registry(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    for name in (
        "LIGHTWAKE_LICENSE",
        "LIGHTWAKE_LICENSE_FILE",
        "LIGHTWAKE_EXTENSIONS",
        "LIGHTWAKE_AUDIT_JSONL",
        "LIGHTWAKE_AUDIT_WEBHOOK_URL",
        "LIGHTWAKE_AUDIT_WEBHOOK_SECRET",
    ):
        monkeypatch.delenv(name, raising=False)
    reset_extensions()
    yield
    reset_extensions()
