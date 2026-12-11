# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0065 (suspension columns, ADR-054) run for real on a scratch database: existing
people and workspaces start active, the columns take a value, the downgrade drops them, and the
models and the migrations agree."""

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

OWNER, _APP = database_urls("api")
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
    name = f"{make_url(OWNER).database}_suspension_mig"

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


async def _columns(dsn: str) -> set[str]:
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT table_name || '.' || column_name AS c FROM information_schema.columns "
            "WHERE table_name IN ('user', 'workspaces') AND column_name LIKE 'suspended_%'"
        )
        return {r["c"] for r in rows}
    finally:
        await conn.close()


async def _seed(dsn: str) -> tuple[str, uuid.UUID]:
    conn = await asyncpg.connect(dsn)
    try:
        ws = uuid.uuid4()
        await conn.execute(
            "INSERT INTO workspaces (id, name, default_language, settings) "
            "VALUES ($1, 'w', 'es', '{}'::jsonb)",
            ws,
        )
        await conn.execute(
            'INSERT INTO "user" (id, name, email, "emailVerified") VALUES ($1, $2, $3, true)',
            "u1",
            "U",
            "u@example.com",
        )
        return "u1", ws
    finally:
        await conn.close()


async def _check(dsn: str, user: str, ws: uuid.UUID) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        # everybody from before starts active
        row = await conn.fetchrow(
            'SELECT suspended_at, suspended_reason FROM "user" WHERE id=$1', user
        )
        assert row["suspended_at"] is None and row["suspended_reason"] is None
        row = await conn.fetchrow(
            "SELECT suspended_at, suspended_reason FROM workspaces WHERE id=$1", ws
        )
        assert row["suspended_at"] is None and row["suspended_reason"] is None
        await conn.execute(
            "UPDATE workspaces SET suspended_at = now(), suspended_reason = 'x' WHERE id=$1", ws
        )
        await conn.execute(
            "UPDATE \"user\" SET suspended_at = now(), suspended_reason = 'y' WHERE id=$1", user
        )
        assert await conn.fetchval(
            "SELECT suspended_at IS NOT NULL FROM workspaces WHERE id=$1", ws
        )
    finally:
        await conn.close()


def test_upgrade_adds_columns_downgrade_removes_and_models_match(scratch):
    cfg = _cfg()
    command.upgrade(cfg, "0064")
    user, ws = _run(_seed(scratch))
    assert _run(_columns(scratch)) == set()
    command.upgrade(cfg, "0065")
    assert _run(_columns(scratch)) == {
        "user.suspended_at",
        "user.suspended_reason",
        "workspaces.suspended_at",
        "workspaces.suspended_reason",
    }
    _run(_check(scratch, user, ws))
    command.downgrade(cfg, "0064")
    assert _run(_columns(scratch)) == set()
    command.upgrade(cfg, "head")
    command.check(cfg)  # the models and the migrations describe the same schema
