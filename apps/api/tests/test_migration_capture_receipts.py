# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0051 (capture receipts, ADR-044) run for real on a scratch database: upgrade, RLS forced
with its policy, the unique key that makes a retry safe, ON DELETE SET NULL, the downgrade, and that
the models and the migrations agree. Migration 0056 (the app's idempotency, ADR-049 §9) only adds
the `status_code` and `response` columns: the key stays as it was, and the downgrade drops the
app's rows."""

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
    name = f"{make_url(OWNER).database}_capture_mig"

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
                "WHERE table_name = 'capture_receipts'"
            )
        )
    finally:
        await conn.close()


async def _check_schema(dsn: str) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        flags = await conn.fetchrow(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
            "WHERE relname = 'capture_receipts'"
        )
        assert tuple(flags) == (True, True)
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM pg_policies WHERE tablename = 'capture_receipts' "
                "AND policyname = 'workspace_isolation'"
            )
            == 1
        )
        ws, asset, ref = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        await conn.execute(
            "INSERT INTO workspaces (id, name, default_language, settings) "
            "VALUES ($1, 'w', 'es', '{}'::jsonb)",
            ws,
        )
        await conn.execute(
            "INSERT INTO assets (id, workspace_id, kind, storage, key, mime, origin) "
            "VALUES ($1, $2, 'reference', 'object', 'k', 'text/plain', 'uploaded')",
            asset,
            ws,
        )
        await conn.execute(
            'INSERT INTO "references" (id, workspace_id, asset_id, title, tags) '
            "VALUES ($1, $2, $3, 't', '[]'::jsonb)",
            ref,
            ws,
            asset,
        )
        insert = (
            "INSERT INTO capture_receipts (id, workspace_id, user_id, idempotency_key, "
            "request_hash, reference_id) VALUES ($1, $2, $3, $4, 'h', $5)"
        )
        await conn.execute(insert, uuid.uuid4(), ws, "u1", "key-12345678", ref)
        with pytest.raises(asyncpg.UniqueViolationError):  # one answer per (person, key)
            await conn.execute(insert, uuid.uuid4(), ws, "u1", "key-12345678", None)
        await conn.execute(insert, uuid.uuid4(), ws, "u2", "key-12345678", None)  # another person
        # deleting the reference keeps the receipt and forgets which reference it was
        await conn.execute('DELETE FROM "references" WHERE id = $1', ref)
        assert (
            await conn.fetchval(
                "SELECT reference_id FROM capture_receipts WHERE user_id = 'u1'",
            )
            is None
        )
    finally:
        await conn.close()


def test_upgrade_creates_with_rls_downgrade_removes_and_models_match(scratch):
    cfg = _cfg()
    command.upgrade(cfg, "0050")
    assert not _run(_exists(scratch))
    command.upgrade(cfg, "0051")
    assert _run(_exists(scratch))
    _run(_check_schema(scratch))
    command.downgrade(cfg, "0050")
    assert not _run(_exists(scratch))
    command.upgrade(cfg, "head")
    assert _run(_exists(scratch))
    command.check(cfg)  # the models and the migrations describe the same schema


async def _seed(dsn: str) -> uuid.UUID:
    conn = await asyncpg.connect(dsn)
    try:
        ws = uuid.uuid4()
        await conn.execute(
            "INSERT INTO workspaces (id, name, default_language, settings) "
            "VALUES ($1, 'w', 'es', '{}'::jsonb)",
            ws,
        )
        await conn.execute(
            "INSERT INTO capture_receipts (id, workspace_id, user_id, idempotency_key, "
            "request_hash) VALUES ($1, $2, 'u', 'key-12345678', 'h')",
            uuid.uuid4(),
            ws,
        )
        return ws
    finally:
        await conn.close()


async def _app_receipt(dsn: str, ws: uuid.UUID) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        insert = (
            "INSERT INTO capture_receipts (id, workspace_id, user_id, idempotency_key, "
            "request_hash, status_code, response) "
            "VALUES ($1, $2, 'u2', 'key-12345678', 'h', 201, '{\"id\": 1}'::jsonb)"
        )
        await conn.execute(insert, uuid.uuid4(), ws)
        with pytest.raises(asyncpg.UniqueViolationError):  # the key is still unique per person
            await conn.execute(insert, uuid.uuid4(), ws)
        row = await conn.fetchrow(
            "SELECT status_code, response FROM capture_receipts WHERE user_id='u2'"
        )
        assert row["status_code"] == 201
    finally:
        await conn.close()


async def _count_receipts(dsn: str) -> int:
    conn = await asyncpg.connect(dsn)
    try:
        return await conn.fetchval("SELECT count(*) FROM capture_receipts")
    finally:
        await conn.close()


def test_0056_adds_the_answer_columns_and_the_downgrade_drops_the_apps_rows(scratch):
    cfg = _cfg()
    command.upgrade(cfg, "0055")
    ws = _run(_seed(scratch))  # a capture's receipt from before: untouched by the migration
    command.upgrade(cfg, "0056")
    _run(_app_receipt(scratch, ws))
    assert _run(_count_receipts(scratch)) == 2
    command.downgrade(cfg, "0055")
    assert _run(_count_receipts(scratch)) == 1
    command.upgrade(cfg, "head")
    command.check(cfg)
