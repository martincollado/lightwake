# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey
import pytest
from structlog.testing import capture_logs

from lightwake_ee import keys
from lightwake_ee.license import LicenseReason, load_license, verify_license


def test_valid_license(signing_key: Ed25519PrivateKey, make_token: Callable[..., str]) -> None:
    status = verify_license(make_token(), public_key=signing_key.public_key())
    assert status.valid
    assert status.license is not None
    assert status.license.customer == "Acme"
    assert status.license.editor_seats == 25
    assert "saml" in status.license.features


def test_expired_license(signing_key: Ed25519PrivateKey, make_token: Callable[..., str]) -> None:
    token = make_token(expires_at=datetime.now(UTC) - timedelta(days=1))
    status = verify_license(token, public_key=signing_key.public_key())
    assert status.reason is LicenseReason.EXPIRED
    assert not status.valid


def test_bad_signature_other_key(make_token: Callable[..., str]) -> None:
    other = Ed25519PrivateKey.generate().public_key()
    assert verify_license(make_token(), public_key=other).reason is LicenseReason.BAD_SIGNATURE


def test_tampered_payload(signing_key: Ed25519PrivateKey, make_token: Callable[..., str]) -> None:
    prefix, payload, signature = make_token().split(".")
    forged = make_token(editor_seats=9999).split(".")[1]
    token = ".".join([prefix, forged, signature])
    status = verify_license(token, public_key=signing_key.public_key())
    assert status.reason is LicenseReason.BAD_SIGNATURE
    assert payload != forged


@pytest.mark.parametrize("token", ["", "garbage", "LW1.a.b", "LW2.a.b.c", "LW1.!!.??"])
def test_malformed(signing_key: Ed25519PrivateKey, token: str) -> None:
    status = verify_license(token, public_key=signing_key.public_key())
    assert status.reason is LicenseReason.MALFORMED


def test_no_embedded_key_means_no_valid_license(
    make_token: Callable[..., str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(keys, "PUBLIC_KEY_B64", "")
    assert verify_license(make_token()).reason is LicenseReason.NO_PUBLIC_KEY


def test_release_key_is_embedded_and_rejects_foreign_signatures(
    make_token: Callable[..., str],
) -> None:
    """The shipped build carries a real key, and a licence signed by any other key fails."""
    assert keys.embedded_public_key() is not None
    assert not verify_license(make_token()).valid


@pytest.mark.usefixtures("embedded_key")
def test_load_from_env(make_token: Callable[..., str]) -> None:
    token = make_token()
    with capture_logs() as logs:
        status = load_license({"LIGHTWAKE_LICENSE": token})
    assert status.valid
    assert token not in repr(logs)


@pytest.mark.usefixtures("embedded_key")
def test_load_from_file(make_token: Callable[..., str], tmp_path: Path) -> None:
    path = tmp_path / "lightwake.license"
    path.write_text(make_token() + "\n", encoding="utf-8")
    assert load_license({"LIGHTWAKE_LICENSE_FILE": str(path)}).valid


def test_no_license_warns_and_falls_back() -> None:
    with capture_logs() as logs:
        status = load_license({})
    assert status.reason is LicenseReason.MISSING
    [warning] = [e for e in logs if e["log_level"] == "warning"]
    assert "running as Community" in warning["event"]
    assert warning["reason"] == "missing"


@pytest.mark.usefixtures("embedded_key")
def test_invalid_license_never_logs_the_token(make_token: Callable[..., str]) -> None:
    token = make_token(expires_at=datetime.now(UTC) - timedelta(days=1))
    with capture_logs() as logs:
        status = load_license({"LIGHTWAKE_LICENSE": token})
    assert status.reason is LicenseReason.EXPIRED
    assert token not in repr(logs)
    assert token.split(".")[2] not in repr(logs)


def test_unreadable_licence_file_falls_back_to_community(tmp_path: Path) -> None:
    path = tmp_path / "bad.license"
    path.write_bytes(b"\xff\xfe\x00garbage")
    assert load_license({"LIGHTWAKE_LICENSE_FILE": str(path)}).reason is LicenseReason.MISSING
    assert load_license({"LIGHTWAKE_LICENSE_FILE": str(tmp_path / "nope")}).reason is (
        LicenseReason.MISSING
    )
