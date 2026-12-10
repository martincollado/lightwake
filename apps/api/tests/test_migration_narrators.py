# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0063 (narrators registry and `narrator_id` on voice blocks and cues) run for real on a
scratch database: upgrade, RLS forced with its policy, the kind and AI-voice CHECKs, one live
narrator per name (case-insensitive, archived ones free it), ON DELETE SET NULL on the links and
the sample asset, the cascade with the workspace, the downgrade, and that the models and the
migrations agree."""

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
    name = f"{make_url(OWNER).database}_narrators_mig"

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


async def _exists(dsn: str) -> bool:
    conn = await asyncpg.connect(dsn)
    try:
        return bool(
            await conn.fetchval(
                "SELECT count(*) FROM information_schema.tables WHERE table_name = 'narrators'"
            )
        )
    finally:
        await conn.close()


async def _narrator_columns(dsn: str) -> int:
    conn = await asyncpg.connect(dsn)
    try:
        return await conn.fetchval(
            "SELECT count(*) FROM information_schema.columns "
            "WHERE column_name = 'narrator_id' AND table_name IN ('voice_blocks', 'voice_cues')"
        )
    finally:
        await conn.close()


async def _check_schema(dsn: str) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        flags = await conn.fetchrow(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = 'narrators'"
        )
        assert tuple(flags) == (True, True)
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM pg_policies WHERE tablename = 'narrators' "
                "AND policyname = 'workspace_isolation'"
            )
            == 1
        )
        ws, other = uuid.uuid4(), uuid.uuid4()
        for w in (ws, other):
            await conn.execute(
                "INSERT INTO workspaces (id, name, default_language, settings) "
                "VALUES ($1, 'w', 'es', '{}'::jsonb)",
                w,
            )
        insert = "INSERT INTO narrators (id, workspace_id, name, kind, ai_voice_id) VALUES ($1, $2, $3, $4, $5)"
        first = uuid.uuid4()
        await conn.execute(insert, first, ws, "Ana", "human", None)
        assert await conn.fetchval("SELECT kind FROM narrators WHERE id = $1", first) == "human"
        with pytest.raises(asyncpg.UniqueViolationError):  # case-insensitive among the live
            await conn.execute(insert, uuid.uuid4(), ws, "ANA", "human", None)
        await conn.execute(insert, uuid.uuid4(), other, "Ana", "human", None)  # another workspace
        with pytest.raises(asyncpg.CheckViolationError):  # an AI narrator needs a voice id
            await conn.execute(insert, uuid.uuid4(), ws, "Bot", "ai", None)
        with pytest.raises(asyncpg.CheckViolationError):  # unknown kind
            await conn.execute(insert, uuid.uuid4(), ws, "Odd", "robot", None)
        await conn.execute(insert, uuid.uuid4(), ws, "Bot", "ai", "voice_123")
        # archiving frees the name
        await conn.execute("UPDATE narrators SET archived_at = now() WHERE id = $1", first)
        await conn.execute(insert, uuid.uuid4(), ws, "Ana", "human", None)

        # the links: ON DELETE SET NULL on blocks and cues, and on the sample asset
        project, block, cue, asset = (uuid.uuid4() for _ in range(4))
        await conn.execute(
            "INSERT INTO projects (id, workspace_id, slug, title, kind, privacy, fps, resolution, "
            "frame_style, contrasts, language, timezone, status, current_stage, guide_theme) "
            "VALUES ($1, $2, 'p', 'p', 'video', 'private', 25, '1920x1080', '', '[]'::jsonb, "
            "'es', 'Europe/Madrid', 'idea', 'vision', '{}'::jsonb)",
            project,
            ws,
        )
        await conn.execute(
            'INSERT INTO voice_blocks (id, workspace_id, project_id, "order", text, narrator_id) '
            "VALUES ($1, $2, $3, 1, 'hola', $4)",
            block,
            ws,
            project,
            first,
        )
        await conn.execute(
            'INSERT INTO voice_cues (id, workspace_id, block_id, "order", text_start, text_end, '
            "narrator_id) VALUES ($1, $2, $3, 1, 0, 4, $4)",
            cue,
            ws,
            block,
            first,
        )
        await conn.execute(
            "INSERT INTO assets (id, workspace_id, project_id, kind, storage, key, mime, origin) "
            "VALUES ($1, $2, $3, 'audio', 'object', 'k', 'audio/mpeg', 'upload')",
            asset,
            ws,
            project,
        )
        await conn.execute("UPDATE narrators SET sample_asset_id = $1 WHERE id = $2", asset, first)
        await conn.execute("DELETE FROM assets WHERE id = $1", asset)
        assert (
            await conn.fetchval("SELECT sample_asset_id FROM narrators WHERE id = $1", first)
            is None
        )
        await conn.execute("DELETE FROM narrators WHERE id = $1", first)
        assert (
            await conn.fetchval("SELECT narrator_id FROM voice_blocks WHERE id = $1", block) is None
        )
        assert await conn.fetchval("SELECT narrator_id FROM voice_cues WHERE id = $1", cue) is None

        await conn.execute("DELETE FROM workspaces WHERE id = $1", ws)
        assert await conn.fetchval("SELECT count(*) FROM narrators") == 1  # only the other one's
    finally:
        await conn.close()


def test_upgrade_creates_with_rls_downgrade_removes_and_models_match(scratch):
    cfg = _cfg()
    command.upgrade(cfg, "0062")
    assert not _run(_exists(scratch))
    assert _run(_narrator_columns(scratch)) == 0
    command.upgrade(cfg, "0063")
    assert _run(_exists(scratch))
    assert _run(_narrator_columns(scratch)) == 2
    _run(_check_schema(scratch))
    command.downgrade(cfg, "0062")
    assert not _run(_exists(scratch))
    assert _run(_narrator_columns(scratch)) == 0
    command.upgrade(cfg, "head")
    assert _run(_exists(scratch))
    command.check(cfg)  # the models and the migrations describe the same schema
