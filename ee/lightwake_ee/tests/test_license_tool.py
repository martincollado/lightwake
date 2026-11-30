# SPDX-License-Identifier: LicenseRef-Lightwake-Commercial
import base64
from pathlib import Path
import subprocess
import sys

from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PublicKey

from lightwake_ee.license import verify_license

TOOL = Path(__file__).resolve().parents[2] / "scripts" / "license_tool.py"


def _run(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(
        [sys.executable, str(TOOL), *args], capture_output=True, text=True, check=False
    )


def test_keygen_then_sign_roundtrip(tmp_path: Path) -> None:
    private = tmp_path / "signing.key"
    out = _run("keygen", "--private-key", str(private))
    assert out.returncode == 0, out.stderr
    assert oct(private.stat().st_mode & 0o777) == "0o600"
    public_b64 = out.stdout.strip().splitlines()[-1]
    public = Ed25519PublicKey.from_public_bytes(base64.b64decode(public_b64))

    token_file = tmp_path / "acme.license"
    signed = _run(
        "sign", "--private-key", str(private), "--customer", "Acme", "--seats", "7",
        "--expires", "2999-01-01", "--features", "saml,scim", "--out", str(token_file),
    )  # fmt: skip
    assert signed.returncode == 0, signed.stderr
    status = verify_license(token_file.read_text(encoding="utf-8"), public_key=public)
    assert status.valid
    assert status.license is not None
    assert status.license.editor_seats == 7
    assert status.license.features == {"saml", "scim"}


def test_keygen_never_overwrites_or_writes_inside_the_repo(tmp_path: Path) -> None:
    private = tmp_path / "signing.key"
    assert _run("keygen", "--private-key", str(private)).returncode == 0
    assert _run("keygen", "--private-key", str(private)).returncode != 0
    inside = TOOL.parent / "should-not-exist.key"
    refused = _run("keygen", "--private-key", str(inside))
    assert refused.returncode != 0
    assert not inside.exists()
