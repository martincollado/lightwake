# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0070 (`projects.default_narrator_id`) run for real on a scratch database: an existing
project is left as it was, deleting the narrator clears the column and keeps the project,
downgrade, upgrade again, and that models and migrations agree."""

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

OWNER, _APP = database_urls("api")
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
    name = f"{make_url(OWNER).database}_default_narrator_mig"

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
    yield name
    _run(admin(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))


def _cfg() -> Config:
    cfg = Config(str(INI))
    cfg.set_main_option("script_location", str(INI.parent / "alembic"))
    return cfg


async def _seed_project(dsn: str) -> tuple[uuid.UUID, dict]:
    """A workspace with a project, as it is before the migration."""
    conn = await asyncpg.connect(dsn)
    try:
        ws, project = uuid.uuid4(), uuid.uuid4()
        await conn.execute(
            "INSERT INTO workspaces (id, name, default_language, settings) "
            "VALUES ($1, 'w', 'es', '{}'::jsonb)",
            ws,
        )
        await conn.execute(
            "INSERT INTO projects (id, workspace_id, slug, title, kind, privacy, fps, resolution, "
            "frame_style, contrasts, language, timezone, status, current_stage, guide_theme) "
            "VALUES ($1, $2, 'p', 'p', 'video', 'private', 25, '1920x1080', '', '[]'::jsonb, "
            "'es', 'Europe/Madrid', 'idea', 'vision', '{}'::jsonb)",
            project,
            ws,
        )
        row = await conn.fetchrow("SELECT * FROM projects WHERE id = $1", project)
        return ws, dict(row)
    finally:
        await conn.close()


async def _project(dsn: str, project_id: uuid.UUID) -> dict:
    conn = await asyncpg.connect(dsn)
    try:
        return dict(await conn.fetchrow("SELECT * FROM projects WHERE id = $1", project_id))
    finally:
        await conn.close()


async def _check_link(dsn: str, ws: uuid.UUID, project: uuid.UUID) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        link = "UPDATE projects SET default_narrator_id = $1 WHERE id = $2"
        with pytest.raises(asyncpg.ForeignKeyViolationError):
            await conn.execute(link, uuid.uuid4(), project)
        narrator = uuid.uuid4()
        await conn.execute(
            "INSERT INTO narrators (id, workspace_id, name) VALUES ($1, $2, 'Narrator')",
            narrator,
            ws,
        )
        await conn.execute(link, narrator, project)
        await conn.execute("DELETE FROM narrators WHERE id = $1", narrator)
        row = await conn.fetchrow(
            "SELECT title, default_narrator_id FROM projects WHERE id = $1", project
        )
        assert tuple(row) == ("p", None)
    finally:
        await conn.close()


def test_upgrade_keeps_projects_clears_the_link_downgrades_and_matches_the_models(scratch):
    dsn = _dsn(OWNER, scratch)
    cfg = _cfg()
    command.upgrade(cfg, "0069")
    ws, before = _run(_seed_project(dsn))

    command.upgrade(cfg, "0070")
    assert _run(_project(dsn, before["id"])) == {**before, "default_narrator_id": None}

    command.downgrade(cfg, "0069")
    assert _run(_project(dsn, before["id"])) == before

    command.upgrade(cfg, "head")
    command.check(cfg)  # the models and the migrations describe the same schema
    _run(_check_link(dsn, ws, before["id"]))
