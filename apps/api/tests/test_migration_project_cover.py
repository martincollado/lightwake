# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0040 (project cover) run for real on a scratch database: the column and its
ON DELETE SET NULL key, the downgrade, and that the models and the migrations agree."""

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
    name = f"{make_url(OWNER).database}_cover_mig"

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


async def _columns(dsn: str) -> list[str]:
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT column_name FROM information_schema.columns "
            "WHERE table_name = 'projects' AND column_name = 'cover_asset_id'"
        )
        return [r["column_name"] for r in rows]
    finally:
        await conn.close()


async def _cover_survives_deleting_its_asset(dsn: str) -> None:
    ws, project, asset = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(
            "INSERT INTO workspaces (id, name, default_language, settings) "
            "VALUES ($1, 'W', 'es', '{}'::jsonb)",
            ws,
        )
        await conn.execute(
            "INSERT INTO assets (id, workspace_id, kind, storage, key, mime, origin) "
            "VALUES ($1, $2, 'frame', 'object', 'k', 'image/png', 'uploaded')",
            asset,
            ws,
        )
        await conn.execute(
            "INSERT INTO projects (id, workspace_id, slug, title, kind, privacy, fps, resolution, "
            "frame_style, contrasts, language, timezone, status, current_stage, guide_theme, "
            "cover_asset_id) VALUES ($1, $2, 'p', 'P', 'video', 'private', 25, '1920x1080', '', "
            "'[]'::jsonb, 'es', 'Europe/Madrid', 'draft', 'idea', '{}'::jsonb, $3)",
            project,
            ws,
            asset,
        )
        await conn.execute("DELETE FROM assets WHERE id = $1", asset)
        assert (
            await conn.fetchval("SELECT cover_asset_id FROM projects WHERE id = $1", project)
            is None
        )
    finally:
        await conn.close()


def test_upgrade_adds_the_cover_and_downgrade_removes_it(scratch):
    cfg = _cfg()
    command.upgrade(cfg, "0039")
    assert _run(_columns(scratch)) == []
    command.upgrade(cfg, "0040")
    assert _run(_columns(scratch)) == ["cover_asset_id"]
    _run(_cover_survives_deleting_its_asset(scratch))
    command.downgrade(cfg, "0039")
    assert _run(_columns(scratch)) == []
    command.upgrade(cfg, "head")
    command.check(cfg)  # the models and the migrations describe the same schema
