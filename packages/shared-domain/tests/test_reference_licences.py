# SPDX-License-Identifier: AGPL-3.0-or-later
import pytest

from lightwake_domain.references import licences
from lightwake_domain.references.http import sniff_mime


@pytest.mark.parametrize(
    ("short", "code"),
    [
        ("CC BY-SA 4.0", "cc-by-sa"),
        ("CC-BY-NC-ND-3.0", "cc-by-nc-nd"),
        ("CC0", "cc0"),
        ("Public domain", "pdm"),
        ("PD-old-70", "pdm"),
        ("GFDL 1.2", "other"),
        ("", "other"),
    ],
)
def test_commons_licences(short, code):
    assert licences.from_commons(short, None).code == code


def test_commons_unknown_keeps_original_text():
    assert licences.from_commons("GFDL 1.2", "https://x").name == "GFDL 1.2"


def test_sniff_mime():
    assert sniff_mime(b"\x89PNG\r\n\x1a\nxx") == "image/png"
    assert sniff_mime(b"\xff\xd8\xffxx") == "image/jpeg"
    assert sniff_mime(b"RIFF\0\0\0\0WEBPxx") == "image/webp"
    assert sniff_mime(b"GIF89a") is None
