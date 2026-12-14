# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0060 (pacing of paid generations, E2E-08) run for real on a scratch database: the
instance-level table with forced RLS and no policy (the app role sees nothing), the index that finds
a generation's run, the downgrade, and that the models and the migrations agree."""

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
    name = f"{make_url(OWNER).database}_pacing_mig"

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


async def _found(dsn: str) -> tuple[bool, bool]:
    """(the table is there, the index is there): checked apart, so half a downgrade shows."""
    conn = await asyncpg.connect(dsn)
    try:
        row = await conn.fetchrow(
            "SELECT to_regclass('generation_pacing') IS NOT NULL AS t,"
            " to_regclass('ix_jobs_run_generation') IS NOT NULL AS i"
        )
        return bool(row["t"]), bool(row["i"])
    finally:
        await conn.close()


async def _check_closed(owner_dsn: str, app_dsn: str) -> None:
    owner = await asyncpg.connect(owner_dsn)
    app = await asyncpg.connect(app_dsn)
    try:
        flags = await owner.fetchrow(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
            "WHERE relname = 'generation_pacing'"
        )
        assert tuple(flags) == (True, True)
        assert (
            await owner.fetchval(
                "SELECT count(*) FROM pg_policies WHERE tablename = 'generation_pacing'"
            )
            == 0
        )
        await owner.execute(
            "INSERT INTO generation_pacing (bucket, next_start_at) VALUES ($1, now())",
            f"test/{uuid.uuid4()}",
        )
        # grants may or may not reach the app role on a scratch database: closed either way
        with contextlib.suppress(asyncpg.InsufficientPrivilegeError):
            assert await app.fetchval("SELECT count(*) FROM generation_pacing") == 0
    finally:
        await owner.close()
        await app.close()


def test_upgrade_creates_closed_table_downgrade_removes_and_models_match(scratch):
    owner_dsn, app_dsn = scratch
    cfg = _cfg()
    command.upgrade(cfg, "0059")
    assert _run(_found(owner_dsn)) == (False, False)
    command.upgrade(cfg, "0060")
    assert _run(_found(owner_dsn)) == (True, True)
    _run(_check_closed(owner_dsn, app_dsn))
    command.downgrade(cfg, "0059")
    assert _run(_found(owner_dsn)) == (False, False)
    command.upgrade(cfg, "head")
    assert _run(_found(owner_dsn)) == (True, True)
    command.check(cfg)  # the models and the migrations describe the same schema
