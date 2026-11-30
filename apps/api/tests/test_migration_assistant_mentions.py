# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0045 (assistant message mentions) run for real on a scratch database: the nullable
JSONB column, the downgrade, that an old row keeps working, and that the models and the
migrations agree."""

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
    name = f"{make_url(OWNER).database}_mentions_mig"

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


async def _column(dsn: str) -> tuple[str, str] | None:
    conn = await asyncpg.connect(dsn)
    try:
        row = await conn.fetchrow(
            "SELECT data_type, is_nullable FROM information_schema.columns "
            "WHERE table_name = 'assistant_messages' AND column_name = 'mentions'"
        )
        return (row["data_type"], row["is_nullable"]) if row else None
    finally:
        await conn.close()


async def _old_row_and_new_row(dsn: str) -> None:
    ws, project, thread = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(
            "INSERT INTO workspaces (id, name, default_language, settings) "
            "VALUES ($1, 'W', 'es', '{}'::jsonb)",
            ws,
        )
        await conn.execute(
            "INSERT INTO projects (id, workspace_id, slug, title, kind, privacy, fps, resolution, "
            "frame_style, contrasts, language, timezone, status, current_stage, guide_theme) "
            "VALUES ($1, $2, 'p', 'P', 'video', 'private', 25, '1920x1080', '', "
            "'[]'::jsonb, 'es', 'Europe/Madrid', 'draft', 'idea', '{}'::jsonb)",
            project,
            ws,
        )
        await conn.execute(
            "INSERT INTO assistant_threads (id, workspace_id, project_id, user_id, specialist) "
            "VALUES ($1, $2, $3, 'u', 'director')",
            thread,
            ws,
            project,
        )
        for text, mentions in (
            ("old", None),
            ("new", '[{"kind":"shot","ref":"1.1","label":"1.1"}]'),
        ):
            await conn.execute(
                "INSERT INTO assistant_messages (id, workspace_id, thread_id, role, content, "
                "cards, status, held, superseded, mentions) VALUES ($1, $2, $3, 'user', $4, "
                "'[]'::jsonb, 'ok', false, false, $5::jsonb)",
                uuid.uuid4(),
                ws,
                thread,
                text,
                mentions,
            )
        got = {
            r["content"]: r["mentions"]
            for r in await conn.fetch("SELECT content, mentions FROM assistant_messages")
        }
        assert got["old"] is None and "1.1" in got["new"]
    finally:
        await conn.close()


def test_upgrade_adds_the_column_and_downgrade_removes_it(scratch):
    cfg = _cfg()
    command.upgrade(cfg, "0044")
    assert _run(_column(scratch)) is None
    command.upgrade(cfg, "0045")
    assert _run(_column(scratch)) == ("jsonb", "YES")
    _run(_old_row_and_new_row(scratch))
    command.downgrade(cfg, "0044")
    assert _run(_column(scratch)) is None
    command.upgrade(cfg, "head")
    command.check(cfg)  # the models and the migrations describe the same schema
