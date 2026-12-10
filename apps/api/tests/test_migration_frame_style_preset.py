# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0062 (frame style preset, E101) run for real on a scratch database: a project with a
written style keeps it as custom, an empty one starts cinematic, a new project defaults to
cinematic, the CHECK refuses an unknown key, the downgrade drops the column, and the models and
the migrations agree."""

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
    name = f"{make_url(OWNER).database}_frame_style_mig"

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


INSERT = (
    "INSERT INTO projects (id, workspace_id, slug, title, kind, privacy, fps, resolution, "
    "frame_style, contrasts, language, timezone, status, current_stage, guide_theme) "
    "VALUES ($1, $2, $3, $3, 'video', 'private', 25, '1920x1080', $4, '[]'::jsonb, 'es', "
    "'Europe/Madrid', 'idea', 'vision', '{}'::jsonb)"
)


async def _has_column(dsn: str) -> bool:
    conn = await asyncpg.connect(dsn)
    try:
        return bool(
            await conn.fetchval(
                "SELECT count(*) FROM information_schema.columns "
                "WHERE table_name = 'projects' AND column_name = 'frame_style_preset'"
            )
        )
    finally:
        await conn.close()


async def _seed(dsn: str) -> uuid.UUID:
    """Three projects from before: no style, blank style, a written style."""
    conn = await asyncpg.connect(dsn)
    try:
        ws = uuid.uuid4()
        await conn.execute(
            "INSERT INTO workspaces (id, name, default_language, settings) "
            "VALUES ($1, 'w', 'es', '{}'::jsonb)",
            ws,
        )
        for slug, style in (("empty", ""), ("blank", "  \n"), ("written", "soft 35mm look")):
            await conn.execute(INSERT, uuid.uuid4(), ws, slug, style)
        return ws
    finally:
        await conn.close()


async def _check(dsn: str, ws: uuid.UUID) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch("SELECT slug, frame_style, frame_style_preset FROM projects")
        got = {r["slug"]: (r["frame_style_preset"], r["frame_style"]) for r in rows}
        # a written style keeps its text and becomes custom; an empty one starts cinematic
        assert got == {
            "empty": ("cinematic", ""),
            "blank": ("cinematic", "  \n"),
            "written": ("custom", "soft 35mm look"),
        }
        await conn.execute(INSERT, uuid.uuid4(), ws, "new", "")
        new = await conn.fetchval("SELECT frame_style_preset FROM projects WHERE slug = 'new'")
        assert new == "cinematic"  # a new project starts with the house look
        await conn.execute(
            "UPDATE projects SET frame_style_preset = 'watercolor' WHERE slug = 'new'"
        )
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute("UPDATE projects SET frame_style_preset = 'oil' WHERE slug = 'new'")
    finally:
        await conn.close()


def test_upgrade_backfills_preset_downgrade_removes_and_models_match(scratch):
    owner_dsn, _app_dsn = scratch
    cfg = _cfg()
    command.upgrade(cfg, "0061")
    ws = _run(_seed(owner_dsn))
    assert not _run(_has_column(owner_dsn))
    command.upgrade(cfg, "0062")
    _run(_check(owner_dsn, ws))
    command.downgrade(cfg, "0061")
    assert not _run(_has_column(owner_dsn))
    command.upgrade(cfg, "head")
    command.check(cfg)  # the models and the migrations describe the same schema
