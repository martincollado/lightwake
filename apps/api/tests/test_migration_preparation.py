# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0071 (`checklist_items.done`, `permits.requested_on`) run for real on a scratch
database: existing rows are left as they were, an insert that names neither column (the previous
image, still serving while the new one rolls out) works, downgrade, upgrade again, and that models
and migrations agree."""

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
    name = f"{make_url(OWNER).database}_preparation_mig"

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


async def _old_insert(conn, ws: uuid.UUID, project: uuid.UUID, text: str) -> uuid.UUID:
    """A checklist line and a permit as the image before 0071 writes them."""
    item = uuid.uuid4()
    await conn.execute(
        'INSERT INTO checklist_items (id, workspace_id, project_id, list, text, "order") '
        "VALUES ($1, $2, $3, 'before_leaving', $4, 1)",
        item,
        ws,
        project,
        text,
    )
    await conn.execute(
        "INSERT INTO permits (id, workspace_id, project_id, entity, scope, kind, status) "
        "VALUES ($1, $2, $3, $4, '', 'place', 'requested')",
        uuid.uuid4(),
        ws,
        project,
        text,
    )
    return item


async def _seed(dsn: str) -> tuple[uuid.UUID, uuid.UUID]:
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
        await _old_insert(conn, ws, project, "before")
        return ws, project
    finally:
        await conn.close()


async def _rows(dsn: str) -> list[dict]:
    conn = await asyncpg.connect(dsn)
    try:
        lines = await conn.fetch("SELECT * FROM checklist_items ORDER BY text")
        permits = await conn.fetch("SELECT * FROM permits ORDER BY entity")
        return [dict(r) for r in (*lines, *permits)]
    finally:
        await conn.close()


async def _insert_after(dsn: str, ws: uuid.UUID, project: uuid.UUID) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        item = await _old_insert(conn, ws, project, "after")
        done = await conn.fetchval("SELECT done FROM checklist_items WHERE id = $1", item)
        assert done is False
        assert (
            await conn.fetchval("SELECT requested_on FROM permits WHERE entity = 'after'") is None
        )
    finally:
        await conn.close()


def test_upgrade_keeps_rows_takes_old_inserts_downgrades_and_matches_the_models(scratch):
    dsn = _dsn(OWNER, scratch)
    cfg = _cfg()
    command.upgrade(cfg, "0070")
    ws, project = _run(_seed(dsn))
    before = _run(_rows(dsn))

    command.upgrade(cfg, "0071")
    after = _run(_rows(dsn))
    assert [r.pop("done", None) for r in after] == [False, None]
    assert [r.pop("requested_on", None) for r in after] == [None, None]
    assert after == before
    _run(_insert_after(dsn, ws, project))

    command.downgrade(cfg, "0070")
    assert [
        r for r in _run(_rows(dsn)) if r.get("text") == "before" or r.get("entity") == "before"
    ] == before

    command.upgrade(cfg, "head")
    command.check(cfg)  # the models and the migrations describe the same schema
