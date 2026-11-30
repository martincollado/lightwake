# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0052 (workspace integrations, ADR-047) run for real on a scratch database: upgrade, RLS
forced with its policy and a policy that hides and rejects another workspace's rows, the unique
key, ON DELETE CASCADE, the downgrade, and that the models and the migrations agree."""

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
    name = f"{make_url(OWNER).database}_integrations_mig"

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
        return bool(
            await conn.fetchval(
                "SELECT count(*) FROM information_schema.tables "
                "WHERE table_name = 'workspace_integrations'"
            )
        )
    finally:
        await conn.close()


async def _check_schema(owner_dsn: str, app_dsn: str) -> None:
    conn = await asyncpg.connect(owner_dsn)
    try:
        flags = await conn.fetchrow(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
            "WHERE relname = 'workspace_integrations'"
        )
        assert tuple(flags) == (True, True)
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM pg_policies WHERE tablename = 'workspace_integrations' "
                "AND policyname = 'workspace_isolation'"
            )
            == 1
        )
        a, b = uuid.uuid4(), uuid.uuid4()
        for ws in (a, b):
            await conn.execute(
                "INSERT INTO workspaces (id, name, default_language, settings) "
                "VALUES ($1, 'w', 'es', '{}'::jsonb)",
                ws,
            )
        insert = (
            "INSERT INTO workspace_integrations (id, workspace_id, integration_id, enabled) "
            "VALUES ($1, $2, $3, true)"
        )
        await conn.execute(insert, uuid.uuid4(), a, "elevenlabs")
        await conn.execute(insert, uuid.uuid4(), b, "elevenlabs")  # same integration, other space
        with pytest.raises(asyncpg.UniqueViolationError):  # one row per (workspace, integration)
            await conn.execute(insert, uuid.uuid4(), a, "elevenlabs")
        defaults = await conn.fetchrow(
            "INSERT INTO workspace_integrations (id, workspace_id, integration_id) "
            "VALUES ($1, $2, 'pexels') RETURNING enabled, config",
            uuid.uuid4(),
            a,
        )
        assert defaults["enabled"] is None and defaults["config"] in ("{}", {})
    finally:
        await conn.close()

    # the app role (NOBYPASSRLS), bound to workspace A, sees only A and cannot write into B
    app = await asyncpg.connect(app_dsn)
    try:
        async with app.transaction():
            await app.execute("SELECT set_config('app.workspace_id', $1, true)", str(a))
            rows = await app.fetch("SELECT workspace_id FROM workspace_integrations")
            assert {r["workspace_id"] for r in rows} == {a} and len(rows) == 2
            with pytest.raises(asyncpg.PostgresError):
                await app.execute(
                    "INSERT INTO workspace_integrations (id, workspace_id, integration_id) "
                    "VALUES ($1, $2, 'unsplash')",
                    uuid.uuid4(),
                    b,
                )
        async with app.transaction():  # no context: fails closed
            assert await app.fetchval("SELECT count(*) FROM workspace_integrations") == 0
    finally:
        await app.close()

    conn = await asyncpg.connect(owner_dsn)
    try:  # deleting the workspace takes its switches with it
        await conn.execute("DELETE FROM workspaces WHERE id = $1", a)
        assert await conn.fetchval("SELECT count(*) FROM workspace_integrations") == 1
    finally:
        await conn.close()


def test_upgrade_creates_with_rls_downgrade_removes_and_models_match(scratch):
    owner_dsn, app_dsn = scratch
    cfg = _cfg()
    command.upgrade(cfg, "0051")
    assert not _run(_exists(owner_dsn))
    command.upgrade(cfg, "0052")
    assert _run(_exists(owner_dsn))
    _run(_check_schema(owner_dsn, app_dsn))
    command.downgrade(cfg, "0051")
    assert not _run(_exists(owner_dsn))
    command.upgrade(cfg, "head")
    assert _run(_exists(owner_dsn))
    command.check(cfg)  # the models and the migrations describe the same schema
