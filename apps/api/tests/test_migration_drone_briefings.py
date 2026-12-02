# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0058 (drone briefings, ADR-047, lightwake-private-history#49) run for real on a scratch database: upgrade,
RLS forced with its policy, one stored answer per (workspace, point, day), ON DELETE CASCADE with the
workspace, the downgrade, and that the models and the migrations agree."""

import asyncio
import os
from pathlib import Path
import uuid

from alembic import command
from alembic.config import Config
import asyncpg
import pytest
from sqlalchemy.engine import make_url

from lightwake_domain.testing import database_urls

OWNER, _ = database_urls("api")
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
    name = f"{make_url(OWNER).database}_drone_mig"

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
    yield _dsn(OWNER, name)
    _run(admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


def _cfg() -> Config:
    cfg = Config(str(INI))
    cfg.set_main_option("script_location", str(INI.parent / "alembic"))
    return cfg


async def _exists(dsn: str) -> bool:
    conn = await asyncpg.connect(dsn)
    try:
        return bool(
            await conn.fetchval(
                "SELECT count(*) FROM information_schema.tables "
                "WHERE table_name = 'drone_briefings'"
            )
        )
    finally:
        await conn.close()


async def _check_schema(dsn: str) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        flags = await conn.fetchrow(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
            "WHERE relname = 'drone_briefings'"
        )
        assert tuple(flags) == (True, True)
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM pg_policies WHERE tablename = 'drone_briefings' "
                "AND policyname = 'workspace_isolation'"
            )
            == 1
        )
        ws, other = uuid.uuid4(), uuid.uuid4()
        for w in (ws, other):
            await conn.execute(
                "INSERT INTO workspaces (id, name, default_language, settings) "
                "VALUES ($1, 'w', 'es', '{}'::jsonb)",
                w,
            )
        insert = (
            "INSERT INTO drone_briefings (id, workspace_id, lat_e4, lon_e4, on_date, fetched_at, "
            "payload) VALUES ($1, $2, 434690, -37665, DATE '2026-12-05', now(), '{}'::jsonb)"
        )
        await conn.execute(insert, uuid.uuid4(), ws)
        with pytest.raises(asyncpg.UniqueViolationError):  # one answer per point and day
            await conn.execute(insert, uuid.uuid4(), ws)
        await conn.execute(insert, uuid.uuid4(), other)  # another studio paid for its own
        await conn.execute("DELETE FROM workspaces WHERE id = $1", ws)
        assert await conn.fetchval("SELECT count(*) FROM drone_briefings") == 1
    finally:
        await conn.close()


def test_upgrade_creates_with_rls_downgrade_removes_and_models_match(scratch):
    cfg = _cfg()
    command.upgrade(cfg, "0057")
    assert not _run(_exists(scratch))
    command.upgrade(cfg, "0058")
    assert _run(_exists(scratch))
    _run(_check_schema(scratch))
    command.downgrade(cfg, "0057")
    assert not _run(_exists(scratch))
    command.upgrade(cfg, "head")
    assert _run(_exists(scratch))
    command.check(cfg)  # the models and the migrations describe the same schema
