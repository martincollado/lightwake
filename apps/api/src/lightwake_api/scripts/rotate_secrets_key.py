# SPDX-License-Identifier: AGPL-3.0-or-later
"""`python -m lightwake_api.scripts.rotate_secrets_key`: re-encrypts the stored provider keys.

Rotation of SECRETS_KEY, step 3 (see the pull request of this change for the whole procedure):
with the NEW value in `SECRETS_KEY` and the OLD one in `SECRETS_KEY_PREVIOUS`, this reads every
workspace's `provider_keys` and writes them again under the new key. It is idempotent: rows that
already use the new key are left alone, so it can be run again after an interruption. A row that
neither key opens is reported and left untouched.

The owner role only LISTS the workspaces (as the worker's maintenance does); each workspace is
then rewritten as the app role bound to it, so RLS applies. No provider is called and no key is
printed. Exit code 0 = everything is under the current key; 1 = some row could not be opened or
the configuration is wrong.

lightwake-cloud keeps its own encrypted column (`ai_gateway_keys`): it runs the same
`provider_keys.reencrypt` over it with the same two values.
"""

import argparse
import asyncio
import sys

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from lightwake_api.settings import Settings, get_settings
from lightwake_domain.db import make_engine, make_sessionmaker, owner_scope, workspace_scope
from lightwake_domain.errors import DomainError
from lightwake_domain.persistence.models import Workspace
from lightwake_domain.services import provider_keys
from lightwake_domain.services.provider_keys import Keyring, RotationReport


async def rotate_all(
    owner: async_sessionmaker[AsyncSession],
    app: async_sessionmaker[AsyncSession],
    keyring: Keyring,
) -> RotationReport:
    async with owner_scope(owner) as s:
        workspaces = list((await s.execute(select(Workspace.id))).scalars())
    total = RotationReport()
    for workspace_id in workspaces:
        async with workspace_scope(app, workspace_id) as s:
            total += await provider_keys.rotate_workspace(s, workspace_id, keyring)
    return total


async def run(settings: Settings) -> RotationReport:
    owner_engine = make_engine(settings.owner_database_url, pool_size=1)
    app_engine = make_engine(settings.database_url, pool_size=1)
    try:
        return await rotate_all(
            make_sessionmaker(owner_engine), make_sessionmaker(app_engine), settings.keyring
        )
    finally:
        await owner_engine.dispose()
        await app_engine.dispose()


def main(argv: list[str] | None = None, settings: Settings | None = None) -> int:
    argparse.ArgumentParser(
        description="Re-encrypt the stored provider keys under SECRETS_KEY "
        "(SECRETS_KEY_PREVIOUS holds the old value)."
    ).parse_args(argv)
    settings = settings or get_settings()
    if not settings.secrets_key_previous.get_secret_value():
        print(
            "SECRETS_KEY_PREVIOUS is empty: nothing to rotate from. Put the old value there.",
            file=sys.stderr,
        )
        return 1
    try:
        report = asyncio.run(run(settings))
    except (OSError, DomainError) as exc:
        print(f"rotation failed: {type(exc).__name__}", file=sys.stderr)
        return 1
    print(
        f"rotated={report.rotated} already_current={report.already_current} failed={report.failed}"
    )
    return 1 if report.failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
