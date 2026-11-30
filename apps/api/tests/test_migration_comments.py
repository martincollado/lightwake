# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0044 (comments, notifications and preferences, ADR-038 v2) run for real on a scratch
database: upgrade, RLS forced with its policy on each table, the constraints, the downgrade that
removes everything, and that the models and the migrations agree."""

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
TABLES = ("comment_threads", "comments", "notifications", "notification_prefs")


def _dsn(url: str, database: str | None = None) -> str:
    u = make_url(url).set(drivername="postgresql")
    if database:
        u = u.set(database=database)
    return u.render_as_string(hide_password=False)


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture
def scratch(monkeypatch):
    name = f"{make_url(OWNER).database}_comments_mig"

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


async def _present(dsn: str) -> list[str]:
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT table_name FROM information_schema.tables WHERE table_name = ANY($1::text[])",
            list(TABLES),
        )
        return sorted(r["table_name"] for r in rows)
    finally:
        await conn.close()


async def _check_schema(dsn: str) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        for table in TABLES:
            flags = await conn.fetchrow(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = $1", table
            )
            assert tuple(flags) == (True, True), table
            assert (
                await conn.fetchval(
                    "SELECT count(*) FROM pg_policies WHERE tablename = $1 "
                    "AND policyname = 'workspace_isolation'",
                    table,
                )
                == 1
            ), table
        # a partial index keeps the unread query cheap
        assert await conn.fetchval(
            "SELECT count(*) FROM pg_indexes WHERE indexname = 'ix_notifications_unread' "
            "AND indexdef LIKE '%read_at IS NULL%'"
        )
        # the data constraints
        ws, member, project = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
        await conn.execute(
            "INSERT INTO workspaces (id, name, default_language, settings) "
            "VALUES ($1, 'w', 'es', '{}'::jsonb)",
            ws,
        )
        await conn.execute(
            'INSERT INTO "user" (id, name, email, "emailVerified") VALUES ($1, $1, $2, true)',
            "u1",
            "u1@example.org",
        )
        await conn.execute(
            "INSERT INTO members (id, workspace_id, user_id, email, role, theme) "
            "VALUES ($1, $2, 'u1', 'u1@example.org', 'editor', 'system')",
            member,
            ws,
        )
        await conn.execute(
            "INSERT INTO projects (id, workspace_id, slug, title, kind, privacy, fps, "
            "resolution, frame_style, contrasts, language, timezone, status, current_stage, "
            "guide_theme) VALUES ($1, $2, 'p', 'p', 'video', 'private', 25, '1920x1080', '', "
            "'[]'::jsonb, 'es', 'Europe/Madrid', 'idea', 'vision', '{}'::jsonb)",
            project,
            ws,
        )
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute(
                "INSERT INTO comment_threads (id, workspace_id, project_id, anchor_kind, status) "
                "VALUES ($1, $2, $3, 'canvas', 'bogus')",
                uuid.uuid4(),
                ws,
                project,
            )
        thread = uuid.uuid4()
        await conn.execute(
            "INSERT INTO comment_threads (id, workspace_id, project_id, anchor_kind, created_by) "
            "VALUES ($1, $2, $3, 'shot', $4)",
            thread,
            ws,
            project,
            member,
        )
        await conn.execute(
            "INSERT INTO comments (id, workspace_id, thread_id, author, body) "
            "VALUES ($1, $2, $3, $4, 'hola')",
            uuid.uuid4(),
            ws,
            thread,
            member,
        )
        await conn.execute(
            "INSERT INTO notification_prefs (id, workspace_id, member_id, kind) "
            "VALUES ($1, $2, $3, 'mention')",
            uuid.uuid4(),
            ws,
            member,
        )
        with pytest.raises(asyncpg.UniqueViolationError):  # one choice per person and kind
            await conn.execute(
                "INSERT INTO notification_prefs (id, workspace_id, member_id, kind) "
                "VALUES ($1, $2, $3, 'mention')",
                uuid.uuid4(),
                ws,
                member,
            )
        # a removed member leaves the thread and the comment, with no author
        await conn.execute("DELETE FROM members WHERE id = $1", member)
        assert (
            await conn.fetchval("SELECT created_by FROM comment_threads WHERE id = $1", thread)
            is None
        )
        assert (
            await conn.fetchval("SELECT count(*) FROM comments WHERE thread_id = $1", thread) == 1
        )
        # removing the project takes its threads along
        await conn.execute("DELETE FROM projects WHERE id = $1", project)
        assert await conn.fetchval("SELECT count(*) FROM comment_threads") == 0
    finally:
        await conn.close()


def test_upgrade_creates_with_rls_downgrade_removes_and_models_match(scratch):
    cfg = _cfg()
    command.upgrade(cfg, "0043")
    assert _run(_present(scratch)) == []
    command.upgrade(cfg, "0044")
    assert _run(_present(scratch)) == sorted(TABLES)
    _run(_check_schema(scratch))
    command.downgrade(cfg, "0043")
    assert _run(_present(scratch)) == []
    command.upgrade(cfg, "head")
    assert _run(_present(scratch)) == sorted(TABLES)
    command.check(cfg)  # the models and the migrations describe the same schema
