# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
"""Generates the licence signing key pair and signs licences (ADR-046, offline Ed25519).

    uv run python ee/scripts/license_tool.py keygen --private-key ~/secure/lightwake-license-signing.key
    uv run python ee/scripts/license_tool.py sign --private-key ~/secure/lightwake-license-signing.key \\
        --customer "Acme" --seats 25 --expires 2027-12-31 --features saml,scim,audit_export \\
        --out acme.license

The PRIVATE key is written where the person running the script says, with mode 0600, and never inside
this repository (the script refuses). Paste the PUBLIC key that `keygen` prints into
`lightwake_ee/keys.py` (`PUBLIC_KEY_B64`). Keep the private key in a password manager or an offline
volume: whoever has it can issue licences.
"""

import argparse
import base64
from datetime import UTC, datetime
import os
from pathlib import Path
import sys

from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from lightwake_ee.license import KNOWN_FEATURES, sign_license

REPO_ROOT = Path(__file__).resolve().parents[2]


def _refuse_inside_repo(path: Path) -> None:
    resolved = path.expanduser().resolve()
    if resolved.is_relative_to(REPO_ROOT):
        sys.exit(f"refusing to put the private key inside the repository ({REPO_ROOT}): {resolved}")


def _keygen(args: argparse.Namespace) -> None:
    path = Path(args.private_key).expanduser()
    _refuse_inside_repo(path)
    key = Ed25519PrivateKey.generate()
    pem = key.private_bytes(
        serialization.Encoding.PEM,
        serialization.PrivateFormat.PKCS8,
        serialization.NoEncryption(),
    )
    try:
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)  # never overwrite a key
    except FileExistsError:
        sys.exit(f"{path} already exists; refusing to overwrite a signing key")
    with os.fdopen(fd, "wb") as handle:
        handle.write(pem)
    public = key.public_key().public_bytes(
        serialization.Encoding.Raw, serialization.PublicFormat.Raw
    )
    print(f"private key written to {path} (mode 0600). Back it up; it is not recoverable.")
    print("public key (paste into lightwake_ee/keys.py PUBLIC_KEY_B64):")
    print(base64.b64encode(public).decode("ascii"))


def _load_private(path: Path) -> Ed25519PrivateKey:
    key = serialization.load_pem_private_key(path.expanduser().read_bytes(), password=None)
    if not isinstance(key, Ed25519PrivateKey):
        sys.exit("that is not an Ed25519 private key")
    return key


def _sign(args: argparse.Namespace) -> None:
    features = {f.strip() for f in args.features.split(",") if f.strip()}
    unknown = features - KNOWN_FEATURES
    if unknown:
        sys.exit(f"unknown features {sorted(unknown)}; known: {sorted(KNOWN_FEATURES)}")
    expires = datetime.fromisoformat(args.expires)
    if expires.tzinfo is None:
        expires = expires.replace(tzinfo=UTC)  # a bare date means midnight UTC
    document = {
        "v": 1,
        "customer": args.customer,
        "editor_seats": args.seats,
        "expires_at": expires,
        "features": features,
        "issued_at": datetime.now(UTC),
    }
    token = sign_license(_load_private(Path(args.private_key)), document)
    if args.out:
        Path(args.out).write_text(token + "\n", encoding="utf-8")
        print(f"licence written to {args.out}")
    else:
        print(token)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="command", required=True)
    keygen = sub.add_parser("keygen", help="create a signing key pair")
    keygen.add_argument("--private-key", required=True, help="where to write the private key")
    keygen.set_defaults(func=_keygen)
    sign = sub.add_parser("sign", help="sign a licence")
    sign.add_argument("--private-key", required=True)
    sign.add_argument("--customer", required=True)
    sign.add_argument("--seats", type=int, help="editor seats; omit for unlimited")
    sign.add_argument("--expires", required=True, help="ISO date or datetime (UTC if no zone)")
    sign.add_argument("--features", default="", help=f"comma-separated of {sorted(KNOWN_FEATURES)}")
    sign.add_argument("--out", help="write the token here instead of stdout")
    sign.set_defaults(func=_sign)
    args = parser.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
