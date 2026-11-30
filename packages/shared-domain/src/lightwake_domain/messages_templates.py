# SPDX-License-Identifier: AGPL-3.0-or-later
"""English name of the blank template (ADR-043, ADR-021).

The template documents carry their own texts: Spanish in `template_data/`, English in
`template_data/en/`. Only the blank template has no file, so its English name lives here.
"""

from typing import Final

EN_BLANK: Final[tuple[str, str]] = ("Blank", "An empty project, with no parts or shots.")
