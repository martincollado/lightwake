# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0053 (active workspace of a session, last use of a membership; ADR-002 phase B) run for
real on a scratch database: upgrade, the new columns, `members` keeps its forced RLS, ON DELETE SET
NULL of the session's workspace, the downgrade, and that the models and the migrations agree."""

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
    name = f"{make_url(OWNER).database}_active_ws_mig"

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


async def _columns(dsn: str) -> set[tuple[str, str]]:
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE (table_name, column_name) IN "
            "(('session', 'active_workspace_id'), ('members', 'last_used_at'))"
        )
        return {(r["table_name"], r["column_name"]) for r in rows}
    finally:
        await conn.close()


async def _check_schema(owner_dsn: str, app_dsn: str) -> None:
    conn = await asyncpg.connect(owner_dsn)
    try:
        flags = await conn.fetchrow(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = 'members'"
        )
        assert tuple(flags) == (True, True)  # the column changes nothing about members' RLS
        ws = uuid.uuid4()
        await conn.execute(
            "INSERT INTO workspaces (id, name, default_language, settings) "
            "VALUES ($1, 'w', 'es', '{}'::jsonb)",
            ws,
        )
        await conn.execute(
            "INSERT INTO \"user\" (id, name, email, \"emailVerified\") VALUES ('u', 'u', 'u@example.com', true)"
        )
        await conn.execute(
            'INSERT INTO session (id, "expiresAt", token, "userId", active_workspace_id) '
            "VALUES ('s', now() + interval '1 day', 't', 'u', $1)",
            ws,
        )
        await conn.execute("DELETE FROM workspaces WHERE id = $1", ws)
        # deleting the workspace clears the choice; the session itself stays
        assert await conn.fetchval("SELECT active_workspace_id FROM session WHERE id = 's'") is None
        assert await conn.fetchval("SELECT count(*) FROM session") == 1
    finally:
        await conn.close()


def test_upgrade_adds_columns_downgrade_removes_and_models_match(scratch):
    owner_dsn, app_dsn = scratch
    cfg = _cfg()
    command.upgrade(cfg, "0052")
    assert _run(_columns(owner_dsn)) == set()
    command.upgrade(cfg, "0053")
    assert _run(_columns(owner_dsn)) == {
        ("session", "active_workspace_id"),
        ("members", "last_used_at"),
    }
    _run(_check_schema(owner_dsn, app_dsn))
    command.downgrade(cfg, "0052")
    assert _run(_columns(owner_dsn)) == set()
    command.upgrade(cfg, "head")
    assert len(_run(_columns(owner_dsn))) == 2
    command.check(cfg)  # the models and the migrations describe the same schema
