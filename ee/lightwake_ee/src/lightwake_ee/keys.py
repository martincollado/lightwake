# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
"""The licence verification key embedded in this build (offline verification, ADR-046).

Only the PUBLIC half lives here. The private key stays with the owner, outside the repository
(`ee/scripts/license_tool.py keygen`). Until the owner pastes the public key printed by `keygen`
into `PUBLIC_KEY_B64`, no licence can verify and every instance runs as Community.
"""

import base64
import binascii

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

# Lightwake licence signing key, generated 2026-11-29 (raw 32 bytes, base64).
PUBLIC_KEY_B64: str = "rQ16by7ZKEWhbPl4q9A/1zsjnlk11b89SvYUkSsCQmw="


def embedded_public_key() -> Ed25519PublicKey | None:
    """The embedded verification key, or `None` while none has been set."""
    if not PUBLIC_KEY_B64:
        return None
    try:
        return Ed25519PublicKey.from_public_bytes(base64.b64decode(PUBLIC_KEY_B64, validate=True))
    except binascii.Error, ValueError:
        return None
