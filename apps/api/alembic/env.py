# SPDX-License-Identifier: AGPL-3.0-or-later
import asyncio
import os

from alembic import context
from sqlalchemy import pool
from sqlalchemy.ext.asyncio import create_async_engine

from lightwake_domain.persistence import models  # noqa: F401 — registers every ORM model
from lightwake_domain.persistence.base import Base

target_metadata = Base.metadata
config = context.config


def do_run_migrations(connection):
    context.configure(
        connection=connection,
        target_metadata=target_metadata,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


async def run_migrations_online() -> None:
    engine = create_async_engine(os.environ["OWNER_DATABASE_URL"], poolclass=pool.NullPool)
    async with engine.connect() as conn:
        await conn.run_sync(do_run_migrations)
    await engine.dispose()


asyncio.run(run_migrations_online())
