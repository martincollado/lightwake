# SPDX-License-Identifier: AGPL-3.0-or-later
"""Template example shots (ADR-043) and the documents that must not show them.

Pure. The shooting guide and the dossier are what a person takes to a shoot or hands to others, so
a shot that is still a template example never reaches them. The full project export keeps every
shot, flag included: the web, snapshots and the assistant need to see them.
"""

from typing import Any


def without_examples(doc: dict[str, Any]) -> dict[str, Any]:
    """The same document without the shots still marked `is_example` (a copy when any goes)."""
    shots = doc.get("shots") or []
    kept = [s for s in shots if not s.get("is_example")]
    return doc if len(kept) == len(shots) else {**doc, "shots": kept}
