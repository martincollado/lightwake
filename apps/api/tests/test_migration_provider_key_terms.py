# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0060 (BYOK notice accepted with a provider key) run for real on a scratch database: a
key from before keeps working and reads as without acceptance, the columns take one, deleting the
user clears who accepted but keeps the version and the date, the downgrade drops the columns, and
the models and the migrations agree."""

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
    name = f"{make_url(OWNER).database}_byok_terms_mig"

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


COLS = ("terms_version", "terms_accepted_at", "terms_accepted_by")


async def _columns(dsn: str) -> set[str]:
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'provider_keys'"
        )
        return {r["column_name"] for r in rows}
    finally:
        await conn.close()


async def _seed(dsn: str) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        ws = uuid.uuid4()
        await conn.execute(
            "INSERT INTO workspaces (id, name, default_language, settings) "
            "VALUES ($1, 'w', 'es', '{}'::jsonb)",
            ws,
        )
        await conn.execute(
            "INSERT INTO provider_keys (id, workspace_id, provider, ciphertext, last4) "
            "VALUES ($1, $2, 'gemini', $3, 'abcd')",
            uuid.uuid4(),
            ws,
            b"x",
        )
        await conn.execute(
            'INSERT INTO "user" (id, name, email, "emailVerified") '
            "VALUES ('u1', 'u', 'u1@example.org', true)"
        )
    finally:
        await conn.close()


async def _check(dsn: str) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        row = await conn.fetchrow(f"SELECT {', '.join(COLS)} FROM provider_keys")
        assert tuple(row) == (None, None, None)  # a key from before: no acceptance
        await conn.execute(
            "UPDATE provider_keys SET terms_version = 'byok-2026-12-05', "
            "terms_accepted_at = now(), terms_accepted_by = 'u1'"
        )
        await conn.execute("DELETE FROM \"user\" WHERE id = 'u1'")
        row = await conn.fetchrow(f"SELECT {', '.join(COLS)} FROM provider_keys")
        assert row["terms_accepted_by"] is None  # who accepted is cleared ...
        assert row["terms_version"] == "byok-2026-12-05"  # ... the version and the date stay
        assert row["terms_accepted_at"] is not None
    finally:
        await conn.close()


def test_upgrade_adds_terms_downgrade_removes_and_models_match(scratch):
    owner_dsn, _app_dsn = scratch
    cfg = _cfg()
    command.upgrade(cfg, "0059")
    _run(_seed(owner_dsn))
    assert not set(COLS) & _run(_columns(owner_dsn))
    command.upgrade(cfg, "0060")
    assert set(COLS) <= _run(_columns(owner_dsn))
    _run(_check(owner_dsn))
    command.downgrade(cfg, "0059")
    assert not set(COLS) & _run(_columns(owner_dsn))
    command.upgrade(cfg, "head")
    command.check(cfg)  # the models and the migrations describe the same schema
