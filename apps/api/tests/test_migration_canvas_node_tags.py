# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0061 (free tags on canvas nodes, Pen E104) run for real on a scratch database: a node
from before starts untagged, the order of the tags is kept as written, the downgrade drops the
column, and the models and the migrations agree."""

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
    name = f"{make_url(OWNER).database}_canvas_tags_mig"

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


async def _columns(dsn: str) -> set[str]:
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'canvas_nodes'"
        )
        return {r["column_name"] for r in rows}
    finally:
        await conn.close()


async def _seed(dsn: str) -> uuid.UUID:
    conn = await asyncpg.connect(dsn)
    try:
        ws, project, canvas, node = (uuid.uuid4() for _ in range(4))
        await conn.execute(
            "INSERT INTO workspaces (id, name, default_language, settings) "
            "VALUES ($1, 'w', 'es', '{}'::jsonb)",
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
            "INSERT INTO canvases (id, workspace_id, project_id, name, viewport) "
            "VALUES ($1, $2, $3, 'Ideas', '{}'::jsonb)",
            canvas,
            ws,
            project,
        )
        await conn.execute(
            "INSERT INTO canvas_nodes (id, workspace_id, canvas_id, kind, x, y, origin) "
            "VALUES ($1, $2, $3, 'note', 0, 0, 'manual')",
            node,
            ws,
            canvas,
        )
        return node
    finally:
        await conn.close()


async def _check(dsn: str, node: uuid.UUID) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        assert await conn.fetchval("SELECT tags FROM canvas_nodes WHERE id = $1", node) == []
        await conn.execute(
            "UPDATE canvas_nodes SET tags = ARRAY['niebla', 'amanecer'] WHERE id = $1", node
        )
        # the first tag decides the column: the order is kept as written
        tags = await conn.fetchval("SELECT tags FROM canvas_nodes WHERE id = $1", node)
        assert tags == ["niebla", "amanecer"]
    finally:
        await conn.close()


def test_upgrade_adds_tags_downgrade_removes_and_models_match(scratch):
    owner_dsn, _app_dsn = scratch
    cfg = _cfg()
    command.upgrade(cfg, "0060")
    node = _run(_seed(owner_dsn))
    assert "tags" not in _run(_columns(owner_dsn))
    command.upgrade(cfg, "0061")
    assert "tags" in _run(_columns(owner_dsn))
    _run(_check(owner_dsn, node))
    command.downgrade(cfg, "0060")
    assert "tags" not in _run(_columns(owner_dsn))
    command.upgrade(cfg, "head")
    command.check(cfg)  # the models and the migrations describe the same schema
