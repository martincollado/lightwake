# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0072 (archive and delete a project) run for real on a scratch database: a deleted
project leaves its generations, the downgrade cascades again, and the models and the migrations
agree."""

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
    name = f"{make_url(OWNER).database}_project_deletion_mig"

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


async def _delete_a_project(dsn: str) -> list[asyncpg.Record]:
    """Adds a project with one generation, deletes the project; what is left of the generation."""
    ws, project = uuid.uuid4(), uuid.uuid4()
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
            "'[]'::jsonb, 'es', 'Europe/Madrid', 'idea', 'vision', '{}'::jsonb)",
            project,
            ws,
        )
        await conn.execute(
            "INSERT INTO generations (id, workspace_id, project_id, provider, kind, target, params, "
            "external_ids, cost_unit, status, actual_cost) VALUES ($1, $2, $3, 'test', 'image', "
            "'{}'::jsonb, '{}'::jsonb, '{}'::jsonb, 'USD', 'completed', 1.5)",
            uuid.uuid4(),
            ws,
            project,
        )
        await conn.execute("DELETE FROM projects WHERE id = $1", project)
        return await conn.fetch(
            "SELECT project_id, actual_cost FROM generations WHERE workspace_id = $1", ws
        )
    finally:
        await conn.close()


def test_a_deleted_project_leaves_what_it_spent(scratch):
    cfg = _cfg()
    command.upgrade(cfg, "0071")
    assert _run(_delete_a_project(scratch)) == []  # what this migration fixes
    command.upgrade(cfg, "0072")
    [left] = _run(_delete_a_project(scratch))
    assert left["project_id"] is None and float(left["actual_cost"]) == 1.5
    command.downgrade(cfg, "0071")  # with a generation already left without its project
    assert _run(_delete_a_project(scratch)) == []
    command.upgrade(cfg, "head")
    command.check(cfg)  # the models and the migrations describe the same schema
