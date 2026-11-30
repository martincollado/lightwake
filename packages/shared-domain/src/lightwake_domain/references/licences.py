# SPDX-License-Identifier: AGPL-3.0-or-later
"""Licence normalisation. Anything not recognised stays `other` with the original text."""

import re

from lightwake_domain.references.models import License

PEXELS = License("pexels", "Pexels License", "https://www.pexels.com/license/")
UNSPLASH = License("unsplash", "Unsplash License", "https://unsplash.com/license")
_CC_URL = "https://creativecommons.org/licenses/{slug}/{version}/"
_CC0_URL = "https://creativecommons.org/publicdomain/zero/1.0/"

# Licences with a restriction worth warning about (references are never published, but still).
RESTRICTED = {"cc-by-nc", "cc-by-nc-sa", "cc-by-nd", "cc-by-nc-nd"}


def _cc(slug: str, version: str | None, url: str | None) -> License:
    slug = slug.lower()
    name = f"CC {slug.upper()}" + (f" {version}" if version else "")
    if url is None and version:
        url = _CC_URL.format(slug=slug, version=version)
    return License(f"cc-{slug}", name, url)


_CC_NAME = re.compile(r"^CC[ -](BY(?:[ -](?:NC|SA|ND))*)(?:[ -](\d\.\d))?", re.IGNORECASE)


def from_commons(short_name: str | None, url: str | None) -> License:
    """`LicenseShortName` and `LicenseUrl` from Commons' extmetadata."""
    name = (short_name or "").strip()
    if not name:
        return License("other", "unknown", url)
    low = name.lower()
    if "cc0" in low:
        return License("cc0", "CC0 1.0", url or _CC0_URL)
    if low.startswith(("public domain", "pd")):
        return License("pdm", name, url)
    m = _CC_NAME.match(name)
    if m:
        return _cc(re.sub(r"[ ]", "-", m.group(1)).lower(), m.group(2), url)
    return License("other", name, url)
