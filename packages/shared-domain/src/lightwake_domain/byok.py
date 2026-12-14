# SPDX-License-Identifier: AGPL-3.0-or-later
"""The liability notice for bringing your own provider key (BYOK), and its recorded acceptance.

Whoever stores a provider key or credential says, in the same request, which version of the notice
they accepted. The version is kept with the key (`provider_keys.terms_*`) and in the audit entry.
When the text changes, this constant changes: the web asks again, and a request that carries an
older version is refused with `byok_terms_required`.
"""

from lightwake_domain.errors import ByokTermsRequiredError

BYOK_TERMS_VERSION = "byok-2026-12-05"


def require_accepted(accepted_version: str | None) -> str:
    """The accepted version when it is the current one; ByokTermsRequiredError otherwise."""
    if accepted_version != BYOK_TERMS_VERSION:
        raise ByokTermsRequiredError(
            "accept the current notice about using your own key",
            required_version=BYOK_TERMS_VERSION,
        )
    return BYOK_TERMS_VERSION
