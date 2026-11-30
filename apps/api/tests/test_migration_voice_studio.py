# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0032 (voice studio, ADR-029) run for real on a scratch database: upgrade from 0031 with
data in it, check the backfill, the RLS and the partial indexes, then downgrade and upgrade again.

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


async def _seed(dsn: str) -> dict[str, uuid.UUID]:
    ws, project, block, other = (uuid.uuid4() for _ in range(4))
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(
            "INSERT INTO workspaces (id, name, default_language, settings) VALUES ($1, 'W', 'es', '{}'::jsonb)",
            ws,
        )
        await conn.execute(
            "INSERT INTO projects (id, workspace_id, slug, title, kind, privacy, fps, resolution, "
            "frame_style, contrasts, language, timezone, status, current_stage, guide_theme) "
            "VALUES ($1, $2, 'p', 'P', 'video', 'private', 25, '1920x1080', '', '[]'::jsonb, "
            "'es', 'Europe/Madrid', 'draft', 'idea', '{}'::jsonb)",
            project,
            ws,
        )
        for bid, order, text in ((block, 1, "Hola mundo"), (other, 2, "")):
            await conn.execute(
                'INSERT INTO voice_blocks (id, workspace_id, project_id, "order", text) '
                "VALUES ($1, $2, $3, $4, $5)",
                bid,
                ws,
                project,
                order,
                text,
            )
        for i in range(3):
            await conn.execute(
                "INSERT INTO voice_takes (id, workspace_id, block_id, voice, duration_s, active, "
                "created_at) VALUES ($1, $2, $3, 'V', 5, $4, now() + ($5 || ' seconds')::interval)",
                uuid.uuid4(),
                ws,
                block,
                i == 1,
                str(i),
            )
    finally:
        await conn.close()
    return {"ws": ws, "block": block, "other": other}


def test_upgrade_backfills_and_downgrade_restores(scratch):
    cfg = _cfg()
    command.upgrade(cfg, "0031")
    ids = _run(_seed(scratch))
    command.upgrade(cfg, "0032")

    cues = _run(
        _fetch(
            scratch,
            'SELECT block_id, "order", text_start, text_end FROM voice_cues ORDER BY text_end',
        )
    )
    assert [(c["order"], c["text_start"], c["text_end"]) for c in cues] == [(1, 0, 0), (1, 0, 10)]

    takes = _run(
        _fetch(
            scratch,
            "SELECT take_number, source, placement, cue_id, active FROM voice_takes "
            "ORDER BY take_number",
        )
    )
    assert [t["take_number"] for t in takes] == [1, 2, 3]  # by creation time, per block
    assert {(t["source"], t["placement"], t["cue_id"]) for t in takes} == {
        ("uploaded", "measured", None)
    }

    # RLS is forced with the standard policy
    rls = _run(
        _fetch(
            scratch,
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = 'voice_cues'",
        )
    )
    assert (rls[0][0], rls[0][1]) == (True, True)
    pol = _run(_fetch(scratch, "SELECT policyname FROM pg_policies WHERE tablename = 'voice_cues'"))
    assert [p[0] for p in pol] == ["workspace_isolation"]

    # the partial indexes: one active per block among block takes, one per cue
    async def second_active_block_take():
        await _exec(
            scratch,
            "INSERT INTO voice_takes (id, workspace_id, block_id, voice, duration_s, active) "
            "VALUES ($1, $2, $3, 'V', 1, true)",
            uuid.uuid4(),
            ids["ws"],
            ids["block"],
        )

    with pytest.raises(asyncpg.UniqueViolationError):
        _run(second_active_block_take())

    async def two_active_in_cue():
        cue_id = (
            await _fetch(scratch, "SELECT id FROM voice_cues WHERE block_id = $1", ids["block"])
        )[0]["id"]
        for n in (1, 2):
            await _exec(
                scratch,
                "INSERT INTO voice_takes (id, workspace_id, block_id, cue_id, voice, duration_s, "
                "active, take_number) VALUES ($1, $2, $3, $4, 'V', 1, true, $5)",
                uuid.uuid4(),
                ids["ws"],
                ids["block"],
                cue_id,
                n,
            )

    with pytest.raises(asyncpg.UniqueViolationError):
        _run(two_active_in_cue())

    # a punch-in child can never be active and the punch columns go together
    async def bad_child(active: bool, with_in: bool):
        parent = (await _fetch(scratch, "SELECT id FROM voice_takes LIMIT 1"))[0]["id"]
        await _exec(
            scratch,
            "INSERT INTO voice_takes (id, workspace_id, block_id, voice, duration_s, active, "
            "punch_of_take_id, punch_in_s, punch_out_s) VALUES ($1, $2, $3, 'V', 1, $4, $5, $6, 1)",
            uuid.uuid4(),
            ids["ws"],
            ids["other"],
            active,
            parent,
            1 if with_in else None,
        )

    with pytest.raises(asyncpg.CheckViolationError):
        _run(bad_child(True, True))
    with pytest.raises(asyncpg.CheckViolationError):
        _run(bad_child(False, False))

    command.downgrade(cfg, "0031")
    gone = _run(_fetch(scratch, "SELECT to_regclass('voice_cues') AS t"))
    assert gone[0]["t"] is None
    cols = _run(
        _fetch(
            scratch,
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'voice_takes'",
        )
    )
    assert {c[0] for c in cols} == {
        "id", "created_at", "updated_at", "workspace_id", "block_id", "voice", "asset_id",
        "duration_s", "active", "generation_id",
    }  # fmt: skip
    # no take was lost (3 seeded + the cue take the index test let through), one active per block
    assert len(_run(_fetch(scratch, "SELECT 1 FROM voice_takes"))) == 4
    assert len(_run(_fetch(scratch, "SELECT 1 FROM voice_takes WHERE active"))) == 1
    command.upgrade(cfg, "0032")  # and it can go up again
    command.upgrade(cfg, "head")  # later migrations too: `check` compares against the whole model
    command.check(cfg)  # the models and the migrations describe the same schema
