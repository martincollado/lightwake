# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0054 (files of deleted workspaces waiting to be removed) run for real on a scratch
database: the table, forced RLS with no policy (the app role sees nothing), the downgrade, and that
the models and the migrations agree."""

import asyncio
import contextlib
import os
from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config
import asyncpg
import pytest
from sqlalchemy.engine import make_url

from lightwake_domain.testing import database_urls

OWNER, APP = database_urls("api")
INI = Path(__file__).resolve().parents[1] / "alembic.ini"


def _dsn(url: str, database: str | None = None) -> str:
    u = make_url(url).set(drivername="postgresql")
    if database:
        u = u.set(database=database)
    return u.render_as_string(hide_password=False)


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture
def scratch(monkeypatch):
    name = f"{make_url(OWNER).database}_purge_mig"

    async def admin(sql: str) -> None:
        conn = await asyncpg.connect(_dsn(OWNER, "postgres"))
        try:
            await conn.execute(sql)
        finally:
            await conn.close()

    try:
        _run(admin(f'DROP DATABASE IF EXISTS "{name}"'))
        _run(admin(f'CREATE DATABASE "{name}"'))
    except (OSError, asyncpg.PostgresError) as exc:
        if os.environ.get("CI"):
            raise
        pytest.skip(f"no PostgreSQL to migrate on: {exc}")
    url = make_url(OWNER).set(database=name).render_as_string(hide_password=False)
    monkeypatch.setenv("OWNER_DATABASE_URL", url)
    yield _dsn(OWNER, name), _dsn(APP, name)
    _run(admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


def _cfg() -> Config:
    cfg = Config(str(INI))
    cfg.set_main_option("script_location", str(INI.parent / "alembic"))
    return cfg


async def _exists(dsn: str) -> bool:
    conn = await asyncpg.connect(dsn)
    try:
        return await conn.fetchval("SELECT to_regclass('storage_purges') IS NOT NULL")
    finally:
        await conn.close()


async def _check_closed(owner_dsn: str, app_dsn: str) -> None:
    owner = await asyncpg.connect(owner_dsn)
    app = await asyncpg.connect(app_dsn)
    try:
        flags = await owner.fetchrow(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
            "WHERE relname = 'storage_purges'"
        )
        assert tuple(flags) == (True, True)
        assert (
            await owner.fetchval(
                "SELECT count(*) FROM pg_policies WHERE tablename = 'storage_purges'"
            )
            == 0
        )
        await owner.execute(
            "INSERT INTO storage_purges (purged_workspace_id) VALUES ($1)", uuid.uuid4()
        )
        # grants may or may not reach the app role on a scratch database: closed either way
        with contextlib.suppress(asyncpg.InsufficientPrivilegeError):
            assert await app.fetchval("SELECT count(*) FROM storage_purges") == 0
    finally:
        await owner.close()
        await app.close()


def test_upgrade_creates_closed_table_downgrade_removes_and_models_match(scratch):
    owner_dsn, app_dsn = scratch
    cfg = _cfg()
    command.upgrade(cfg, "0053")
    assert not _run(_exists(owner_dsn))
    command.upgrade(cfg, "0054")
    assert _run(_exists(owner_dsn))
    _run(_check_closed(owner_dsn, app_dsn))
    command.downgrade(cfg, "0053")
    assert not _run(_exists(owner_dsn))
    command.upgrade(cfg, "head")
    assert _run(_exists(owner_dsn))
    command.check(cfg)  # the models and the migrations describe the same schema
