# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0068 (the audit trail) run for real on a scratch database: the app role can INSERT
and nothing else (grants AND forced RLS), a later blanket grant does not change that, the
downgrade, and that the models and the migrations agree."""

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
    name = f"{make_url(OWNER).database}_audit_mig"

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
        return bool(await conn.fetchval("SELECT to_regclass('audit_events') IS NOT NULL"))
    finally:
        await conn.close()


async def _check_insert_only(owner_dsn: str, app_dsn: str) -> None:
    owner = await asyncpg.connect(owner_dsn)
    app = await asyncpg.connect(app_dsn)
    try:
        flags = await owner.fetchrow(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = 'audit_events'"
        )
        assert tuple(flags) == (True, True)
        assert await owner.fetchval(
            "SELECT array_agg(cmd) FROM pg_policies WHERE tablename = 'audit_events'"
        ) == ["INSERT"]
        insert = (
            "INSERT INTO audit_events (id, product, env, category, action, actor_type) "
            "VALUES ($1, 'lightwake', 'dev', 'user', 'x.y', 'user')"
        )
        await app.execute(insert, uuid.uuid4())  # no workspace context at all
        with pytest.raises(asyncpg.InsufficientPrivilegeError):
            await app.fetchval("SELECT count(*) FROM audit_events")
        # a later migration's blanket grant (rls.grant_statements) re-grants and re-revokes
        await owner.execute("GRANT ALL ON audit_events TO lightwake_app")
        assert await app.fetchval("SELECT count(*) FROM audit_events") == 0  # RLS: no SELECT policy
        assert await app.execute("DELETE FROM audit_events") == "DELETE 0"
        assert await owner.fetchval("SELECT count(*) FROM audit_events") == 1
        with pytest.raises(asyncpg.CheckViolationError):
            await owner.execute(insert.replace("'user')", "'nobody')"), uuid.uuid4())
    finally:
        await owner.close()
        await app.close()


def test_upgrade_creates_an_insert_only_table_downgrade_removes_and_models_match(scratch):
    owner_dsn, app_dsn = scratch
    cfg = _cfg()
    command.upgrade(cfg, "0067")
    assert _run(_exists(owner_dsn)) is False
    command.upgrade(cfg, "0068")
    assert _run(_exists(owner_dsn)) is True
    _run(_check_insert_only(owner_dsn, app_dsn))
    command.downgrade(cfg, "0067")
    assert _run(_exists(owner_dsn)) is False
    command.upgrade(cfg, "head")
    assert _run(_exists(owner_dsn)) is True
    command.check(cfg)  # the models and the migrations describe the same schema
