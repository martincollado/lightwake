# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0050 (`shots.is_example`, ADR-043) run for real on a scratch database: upgrade from 0049
with a shot in it, check the old shot is a real one (false), the column is NOT NULL, then downgrade
and upgrade again.

The ORM-built schema of the other suites never runs a migration, so this is the only test that does.
It makes its own database next to the test one and drops it afterwards.
"""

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
    name = f"{make_url(OWNER).database}_mig"

    async def admin(sql: str) -> None:
        conn = await asyncpg.connect(_dsn(OWNER, "postgres"))
        try:
            await conn.execute(sql)
        finally:
            await conn.close()

    try:
        _run(admin(f'DROP DATABASE IF EXISTS "{name}"'))
        _run(admin(f'CREATE DATABASE "{name}"'))
    except (OSError, asyncpg.PostgresError) as exc:  # no database: skip, as the other suites do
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


async def _fetch(dsn: str, sql: str, *args):
    conn = await asyncpg.connect(dsn)
    try:
        return await conn.fetch(sql, *args)
    finally:
        await conn.close()


async def _exec(dsn: str, sql: str, *args):
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(sql, *args)
    finally:
        await conn.close()


async def _seed(dsn: str) -> None:
    ws, pid, part = (uuid.uuid4() for _ in range(3))
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(
            "INSERT INTO workspaces (id, name, default_language, settings) VALUES ($1, 'W', 'es', '{}'::jsonb)",
            ws,
        )
        await conn.execute(
            "INSERT INTO projects (id, workspace_id, slug, title, kind, privacy, fps, resolution, "
            "frame_style, contrasts, language, timezone, status, current_stage, guide_theme) "
            "VALUES ($1, $2, 'v', 'P', 'video', 'private', 25, '1920x1080', '', '[]'::jsonb, "
            "'es', 'Europe/Madrid', 'draft', 'idea', '{}'::jsonb)",
            pid,
            ws,
        )
        await conn.execute(
            "INSERT INTO parts (id, workspace_id, project_id, \"order\", name) VALUES ($1, $2, $3, 1, '1')",
            part,
            ws,
            pid,
        )
        await conn.execute(
            'INSERT INTO shots (id, workspace_id, project_id, part_id, "order", what, spoken, site, '
            'camera, height, light, sound, "when", reality_status, frame_prompt, shoot_status, '
            "essential) VALUES ($1, $2, $3, $4, 1, '', false, '', '', '', '', '', '', 'to_check', "
            "'', 'pending', false)",
            uuid.uuid4(),
            ws,
            pid,
            part,
        )
    finally:
        await conn.close()


def test_upgrade_adds_a_false_flag_and_downgrade_drops_it(scratch):
    cfg = _cfg()
    command.upgrade(cfg, "0049")
    _run(_seed(scratch))
    command.upgrade(cfg, "0050")
    rows = _run(_fetch(scratch, "SELECT is_example FROM shots"))
    assert [r["is_example"] for r in rows] == [False]  # what was there is a real shot
    info = _run(
        _fetch(
            scratch,
            "SELECT is_nullable FROM information_schema.columns "
            "WHERE table_name = 'shots' AND column_name = 'is_example'",
        )
    )
    assert info[0]["is_nullable"] == "NO"
    with pytest.raises(asyncpg.NotNullViolationError):
        _run(_exec(scratch, "UPDATE shots SET is_example = NULL"))

    command.downgrade(cfg, "-1")
    columns = _run(
        _fetch(
            scratch,
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'shots'",
        )
    )
    assert "is_example" not in {c["column_name"] for c in columns}
    command.upgrade(cfg, "0050")  # and it goes up again
