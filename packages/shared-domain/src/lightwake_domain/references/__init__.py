# SPDX-License-Identifier: AGPL-3.0-or-later
"""Visual reference search behind one adapter interface (ADR-026)."""

from lightwake_domain.references import instagram, instagram_service
from lightwake_domain.references.models import ReferenceResult, SearchPage
from lightwake_domain.references.service import (
    ProviderStatus,
    SaveOutcome,
    providers_status,
    save_result,
    search,
)

__all__ = [
    "ProviderStatus",
    "ReferenceResult",
    "SaveOutcome",
    "SearchPage",
    "instagram",
    "instagram_service",
    "providers_status",
    "save_result",
    "search",
]
