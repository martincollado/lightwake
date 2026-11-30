# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0047 (project briefs) run for real on a scratch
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
TABLES = ("project_briefs",)


def _dsn(url: str, database: str | None = None) -> str:
    u = make_url(url).set(drivername="postgresql")
    if database:
        u = u.set(database=database)
    return u.render_as_string(hide_password=False)


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture
def scratch(monkeypatch):
    name = f"{make_url(OWNER).database}_brief_mig"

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
        flags = await conn.fetchrow(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class "
            "WHERE relname = 'project_briefs'"
        )
        assert tuple(flags) == (True, True)
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM pg_policies WHERE tablename = 'project_briefs' "
                "AND policyname = 'workspace_isolation'"
            )
            == 1
        )
        ws, project = uuid.uuid4(), uuid.uuid4()
        await conn.execute(
            "INSERT INTO workspaces (id, name, default_language, settings) "
            "VALUES ($1, 'w', 'es', '{}'::jsonb)",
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
        await conn.execute(
            "INSERT INTO project_briefs (id, workspace_id, project_id) VALUES ($1, $2, $3)",
            uuid.uuid4(),
            ws,
            project,
        )
        row = await conn.fetchrow("SELECT * FROM project_briefs WHERE project_id = $1", project)
        assert row["objective"] == "" and row["self_initiated"] is False
        assert row["reference_ids"] == [] and row["created_at"] is not None
        with pytest.raises(asyncpg.UniqueViolationError):  # one brief per project
            await conn.execute(
                "INSERT INTO project_briefs (id, workspace_id, project_id) VALUES ($1, $2, $3)",
                uuid.uuid4(),
                ws,
                project,
            )
        other = uuid.uuid4()
        await conn.execute(
            "INSERT INTO projects (id, workspace_id, slug, title, kind, privacy, fps, "
            "resolution, frame_style, contrasts, language, timezone, status, current_stage, "
            "guide_theme) VALUES ($1, $2, 'q', 'q', 'video', 'private', 25, '1920x1080', '', "
            "'[]'::jsonb, 'es', 'Europe/Madrid', 'idea', 'vision', '{}'::jsonb)",
            other,
            ws,
        )
        with pytest.raises(asyncpg.CheckViolationError):  # a budget is never negative
            await conn.execute(
                "INSERT INTO project_briefs (id, workspace_id, project_id, budget_amount) "
                "VALUES ($1, $2, $3, -1)",
                uuid.uuid4(),
                ws,
                other,
            )
        # removing the project takes its brief along
        await conn.execute("DELETE FROM projects WHERE id = $1", project)
        assert await conn.fetchval("SELECT count(*) FROM project_briefs") == 0
    finally:
        await conn.close()


def test_upgrade_creates_with_rls_downgrade_removes_and_models_match(scratch):
    cfg = _cfg()
    command.upgrade(cfg, "0046")
    assert _run(_present(scratch)) == []
    command.upgrade(cfg, "0047")
    assert _run(_present(scratch)) == sorted(TABLES)
    _run(_check_schema(scratch))
    command.downgrade(cfg, "0046")
    assert _run(_present(scratch)) == []
    command.upgrade(cfg, "head")
    assert _run(_present(scratch)) == sorted(TABLES)
    command.check(cfg)  # the models and the migrations describe the same schema
