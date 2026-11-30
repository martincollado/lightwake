# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
"""Signed licence key (ADR-046, proposal pending the owner's approval).

A licence is `LW1.<payload>.<signature>`: `payload` is the JSON document below (UTF-8, base64url
without padding) and `signature` is an Ed25519 signature over those exact payload bytes. Checking
is offline, with the public key embedded in `lightwake_ee.keys`.

Without a valid licence the instance runs as Community and keeps all its data: this module never
raises into the base, it returns a `LicenseStatus` whose `reason` says what went wrong. A token is
never logged, not even partly.
"""

import base64
import binascii
from collections.abc import Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from enum import StrEnum
import json
import os
from pathlib import Path

from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey, Ed25519PublicKey
from pydantic import AwareDatetime, BaseModel, ConfigDict, Field, ValidationError
import structlog

from lightwake_ee.keys import embedded_public_key

ENV_LICENSE = "LIGHTWAKE_LICENSE"  # the token itself
ENV_LICENSE_FILE = "LIGHTWAKE_LICENSE_FILE"  # path to a file holding the token
PREFIX = "LW1"

# Feature ids a licence may grant (the `features` of `Edition`).
FEATURE_SAML = "saml"
FEATURE_SCIM = "scim"
FEATURE_AUDIT_EXPORT = "audit_export"
KNOWN_FEATURES = frozenset({FEATURE_SAML, FEATURE_SCIM, FEATURE_AUDIT_EXPORT})

_log = structlog.get_logger("lightwake.ee.license")


class LicenseReason(StrEnum):
    VALID = "valid"
    MISSING = "missing"
    MALFORMED = "malformed"
    BAD_SIGNATURE = "bad_signature"
    EXPIRED = "expired"
    NO_PUBLIC_KEY = "no_public_key"


class License(BaseModel):
    """The signed document."""

    model_config = ConfigDict(frozen=True)

    v: int = 1
    customer: str = Field(min_length=1)
    editor_seats: int | None = Field(default=None, ge=1)  # None = unlimited
    expires_at: AwareDatetime
    features: frozenset[str] = frozenset()
    issued_at: AwareDatetime | None = None


@dataclass(frozen=True)
class LicenseStatus:
    reason: LicenseReason
    license: License | None = None

    @property
    def valid(self) -> bool:
        return self.reason is LicenseReason.VALID


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    standard = text.replace("-", "+").replace("_", "/")
    return base64.b64decode(standard + "=" * (-len(standard) % 4), validate=True)  # strict


def sign_license(private_key: Ed25519PrivateKey, document: Mapping[str, object]) -> str:
    """Signs `document` (a `License` payload) and returns the token. Used by
    `ee/scripts/license_tool.py` and the tests; the private key never ships."""
    data = License.model_validate(document).model_dump(mode="json")  # unreadable payloads fail here
    data["features"] = sorted(data["features"])
    raw = json.dumps(data, sort_keys=True, separators=(",", ":")).encode("utf-8")
    return f"{PREFIX}.{_b64e(raw)}.{_b64e(private_key.sign(raw))}"


def verify_license(
    token: str, *, public_key: Ed25519PublicKey | None = None, now: datetime | None = None
) -> LicenseStatus:
    """Checks signature and expiry offline. `public_key` defaults to the embedded one."""
    key = public_key or embedded_public_key()
    if key is None:
        return LicenseStatus(LicenseReason.NO_PUBLIC_KEY)
    parts = token.strip().split(".")
    if len(parts) != 3 or parts[0] != PREFIX:
        return LicenseStatus(LicenseReason.MALFORMED)
    try:
        payload, signature = _b64d(parts[1]), _b64d(parts[2])
    except binascii.Error, ValueError:
        return LicenseStatus(LicenseReason.MALFORMED)
    try:
        key.verify(signature, payload)
    except InvalidSignature:
        return LicenseStatus(LicenseReason.BAD_SIGNATURE)
    try:
        document = License.model_validate(json.loads(payload))
    except ValueError, ValidationError:
        return LicenseStatus(LicenseReason.MALFORMED)
    if document.v != 1:
        return LicenseStatus(LicenseReason.MALFORMED)
    if document.expires_at <= (now or datetime.now(UTC)):
        return LicenseStatus(LicenseReason.EXPIRED, document)
    return LicenseStatus(LicenseReason.VALID, document)


def read_token(environ: Mapping[str, str] | None = None) -> str | None:
    """The token from `LIGHTWAKE_LICENSE` or, failing that, the file `LIGHTWAKE_LICENSE_FILE`."""
    env = os.environ if environ is None else environ
    if token := env.get(ENV_LICENSE, "").strip():
        return token
    if path := env.get(ENV_LICENSE_FILE, "").strip():
        try:
            return Path(path).read_text(encoding="utf-8").strip() or None
        except (OSError, UnicodeDecodeError) as exc:
            _log.warning("licence file unreadable", path=path, error=type(exc).__name__)
    return None


def load_license(
    environ: Mapping[str, str] | None = None,
    *,
    public_key: Ed25519PublicKey | None = None,
    now: datetime | None = None,
) -> LicenseStatus:
    """Reads and verifies the configured licence, logging a clear warning when the instance
    falls back to Community. Never raises."""
    token = read_token(environ)
    status = (
        LicenseStatus(LicenseReason.MISSING)
        if token is None
        else verify_license(token, public_key=public_key, now=now)
    )
    if status.valid and status.license is not None:
        _log.info(
            "enterprise licence valid",
            customer=status.license.customer,
            editor_seats=status.license.editor_seats,
            expires_at=status.license.expires_at.isoformat(),
            features=sorted(status.license.features),
        )
    else:
        _log.warning(
            "no valid Lightwake Enterprise licence: running as Community "
            "(your data is untouched; enterprise features are off)",
            reason=status.reason.value,
            customer=status.license.customer if status.license else None,
            hint=f"set {ENV_LICENSE} or {ENV_LICENSE_FILE}",
        )
    return status
