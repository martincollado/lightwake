# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0048 (trace ids and feedback) run for real on a scratch database: the nullable
columns, the 0/1 check on the score, the downgrade, that an old row keeps working, and that the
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
    name = f"{make_url(OWNER).database}_trace_ids_mig"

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


async def _columns(dsn: str) -> set[tuple[str, str]]:
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT table_name, column_name FROM information_schema.columns "
            "WHERE (table_name = 'assistant_messages' AND column_name IN "
            "('trace_id', 'feedback_score', 'feedback_comment', 'feedback_at')) "
            "OR (table_name = 'generations' AND column_name = 'trace_id')"
        )
        return {(r["table_name"], r["column_name"]) for r in rows}
    finally:
        await conn.close()


async def _rows(dsn: str) -> None:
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
        insert = (
            "INSERT INTO assistant_messages (id, workspace_id, thread_id, role, content, cards, "
            "status, held, superseded{extra}) VALUES ($1, $2, $3, 'assistant', 'x', '[]'::jsonb, "
            "'ok', false, false{values})"
        )
        await conn.execute(insert.format(extra="", values=""), uuid.uuid4(), ws, thread)  # old row
        await conn.execute(
            insert.format(extra=", trace_id, feedback_score", values=", $4, 1"),
            uuid.uuid4(),
            ws,
            thread,
            "a" * 32,
        )
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                insert.format(extra=", feedback_score", values=", 7"), uuid.uuid4(), ws, thread
            )
        got = {r["trace_id"] for r in await conn.fetch("SELECT trace_id FROM assistant_messages")}
        assert got == {None, "a" * 32}
    finally:
        await conn.close()


def test_upgrade_adds_the_columns_and_downgrade_removes_them(scratch):
    cfg = _cfg()
    command.upgrade(cfg, "0047")
    assert _run(_columns(scratch)) == set()
    command.upgrade(cfg, "0048")
    assert len(_run(_columns(scratch))) == 5
    _run(_rows(scratch))
    command.downgrade(cfg, "0047")
    assert _run(_columns(scratch)) == set()
    command.upgrade(cfg, "head")
    command.check(cfg)  # the models and the migrations describe the same schema
