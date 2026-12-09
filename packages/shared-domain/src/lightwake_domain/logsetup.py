# SPDX-License-Identifier: AGPL-3.0-or-later
"""One structlog and stdlib logging set-up for the API, the worker and the MCP, credentials censored.

Every service calls `configure` once at start-up. Output goes to stdout: JSON lines when `json`,
otherwise a readable console line. The censorship (`lightwake_domain.logsafe`) runs on structlog
events (by field name and by value) and on every stdlib record (uvicorn, granian, httpx).
"""

import logging
import sys

import structlog

from lightwake_domain import logsafe


def configure(*, json: bool = True, basic: bool = False) -> None:
    """`basic=True` also installs a stdout handler on the root logger (the worker's way); the API
    and the MCP leave handlers to their server."""
    if basic:
        logging.basicConfig(format="%(message)s", stream=sys.stdout, level=logging.INFO)
    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            structlog.processors.format_exc_info,
            logsafe.censor,
            structlog.processors.JSONRenderer() if json else structlog.dev.ConsoleRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(logging.INFO),
        cache_logger_on_first_use=False,
    )
    logsafe.quiet_http_clients()
    logsafe.install()
