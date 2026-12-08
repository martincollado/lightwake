# SPDX-License-Identifier: AGPL-3.0-or-later
"""structlog: JSON lines in production, readable in a terminal. Credentials are censored."""

from lightwake_domain import logsetup


def configure_logging(*, json: bool = True) -> None:
    logsetup.configure(json=json, basic=True)
