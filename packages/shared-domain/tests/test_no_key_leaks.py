# SPDX-License-Identifier: AGPL-3.0-or-later
"""A canary key goes through the services; neither it nor its first eight characters may surface.

Domain half of the canary check (the API and the worker have theirs): the key is stored and
listed, a job fails with the key in its exception text, and log lines carry the key, also inside
a URL (`?apikey=`). Everything stored in `jobs.error`, listed, printed or logged is searched.
"""

import logging

import pytest
from sqlalchemy import select
import structlog

from lightwake_domain import logsafe, logsetup
from lightwake_domain.byok import BYOK_TERMS_VERSION
from lightwake_domain.persistence.models import Job
from lightwake_domain.services import jobs
from lightwake_domain.services import provider_keys as pk

CANARY = "sk-ant-api03-ZQ7K2WX9PL4MN8RT5VB1cd34"
SECRET = "instance-secret-for-tests-0123456789abcdef"


@pytest.fixture(autouse=True)
def _logging_set_up_and_restored():
    logsafe.forget_secrets()
    logsetup.configure(json=True)
    yield
    structlog.reset_defaults()
    logsafe.forget_secrets()


async def test_the_canary_surfaces_nowhere(scope, owner, capsys, caplog):
    surfaced: list[str] = []
    async with scope(owner) as s:
        info = await pk.set_key(
            s,
            owner,
            "anthropic",
            CANARY,
            secrets_key=SECRET,
            accepted_terms_version=BYOK_TERMS_VERSION,
        )
        surfaced.append(repr(info))
        surfaced.append(repr(await pk.list_keys(s, owner)))
        assert await pk.load_for_adapter(s, owner, "anthropic", secrets_key=SECRET) == CANARY

        job = await jobs.enqueue(s, owner, "boom")
        await jobs.mark_failed(
            s,
            job.id,
            f"RuntimeError: provider said no to {CANARY} at https://h.test/v1?apikey={CANARY}",
        )
        surfaced += [j.error or "" for j in (await s.execute(select(Job))).scalars()]

    with caplog.at_level(logging.INFO):
        log = structlog.get_logger()
        log.info("probe", url=f"https://h.test/v1?apikey={CANARY}", api_key=CANARY)
        log.error("probe.failed", error=f"refused {CANARY}", headers={"Authorization": CANARY})
        logging.getLogger("httpx").info("HTTP Request: GET https://h.test/?apikey=%s", CANARY)
    out = capsys.readouterr()
    everything = "\n".join([*surfaced, out.out, out.err, caplog.text])
    assert CANARY not in everything and CANARY[:8] not in everything
    assert "probe" in everything and "…" in everything
    assert "last4" not in everything or CANARY[-4:] in everything  # at most the ending
