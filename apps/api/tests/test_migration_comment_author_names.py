# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0046 (comment authors keep a display name) run for real on a scratch database: three
nullable columns, a clean downgrade, and the models and the migrations agree."""

import asyncio
import os
from pathlib import Path

from alembic import command
from alembic.config import Config
import asyncpg
import pytest
from sqlalchemy.engine import make_url

from lightwake_domain.testing import database_urls

OWNER, _ = database_urls("api")
INI = Path(__file__).resolve().parents[1] / "alembic.ini"
COLUMNS = {
    ("comments", "author_name"),
    ("comment_threads", "created_by_name"),
    ("comment_threads", "resolved_by_name"),
}


def _dsn(url: str, database: str | None = None) -> str:
    u = make_url(url).set(drivername="postgresql")
    if database:
        u = u.set(database=database)
    return u.render_as_string(hide_password=False)


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture
def scratch(monkeypatch):
    name = f"{make_url(OWNER).database}_author_names_mig"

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


async def _columns(dsn: str) -> dict[tuple[str, str], str]:
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT table_name, column_name, is_nullable FROM information_schema.columns "
            "WHERE column_name IN ('author_name', 'created_by_name', 'resolved_by_name')"
        )
        return {(r["table_name"], r["column_name"]): r["is_nullable"] for r in rows}
    finally:
        await conn.close()


def test_upgrade_adds_the_columns_and_downgrade_removes_them(scratch):
    cfg = _cfg()
    command.upgrade(cfg, "0045")
    assert _run(_columns(scratch)) == {}
    command.upgrade(cfg, "0046")
    got = _run(_columns(scratch))
    assert set(got) == COLUMNS and set(got.values()) == {"YES"}
    command.downgrade(cfg, "0045")
    assert _run(_columns(scratch)) == {}
    command.upgrade(cfg, "head")
    command.check(cfg)
