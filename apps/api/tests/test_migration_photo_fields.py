# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0039 (photo shot fields, ADR-007) run for real on a scratch database: upgrade from 0037
with legacy free-text values in it, check what is normalised and cleared, the CHECKs, then
downgrade and upgrade again.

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
    ws, video, photo = (uuid.uuid4() for _ in range(3))
    conn = await asyncpg.connect(dsn)
    try:
        await conn.execute(
            "INSERT INTO workspaces (id, name, default_language, settings) VALUES ($1, 'W', 'es', '{}'::jsonb)",
            ws,
        )
        for pid, slug, kind in ((video, "v", "video"), (photo, "p", "photo")):
            await conn.execute(
                "INSERT INTO projects (id, workspace_id, slug, title, kind, privacy, fps, resolution, "
                "frame_style, contrasts, language, timezone, status, current_stage, guide_theme) "
                "VALUES ($1, $2, $3, 'P', $4, 'private', 25, '1920x1080', '', '[]'::jsonb, "
                "'es', 'Europe/Madrid', 'draft', 'idea', '{}'::jsonb)",
                pid,
                ws,
                slug,
                kind,
            )
            part = uuid.uuid4()
            await conn.execute(
                "INSERT INTO parts (id, workspace_id, project_id, \"order\", name) VALUES ($1, $2, $3, 1, '1')",
                part,
                ws,
                pid,
            )
            rows = (
                ("portrait", 7, "Instagram story 9:16"),
                ("panorama", 500, "Entrega-10-fotos-JPEG"),
                (None, 0, "impresion 30x40"),
            )
            for order, (orientation, takes, delivery) in enumerate(rows, start=1):
                await conn.execute(
                    'INSERT INTO shots (id, workspace_id, project_id, part_id, "order", orientation, '
                    'takes_target, delivery, what, spoken, site, camera, height, light, sound, "when", '
                    "reality_status, frame_prompt, shoot_status, essential) VALUES ($1, $2, $3, $4, $5, "
                    "$6, $7, $8, '', false, '', '', '', '', '', '', 'to_check', '', 'pending', false)",
                    uuid.uuid4(),
                    ws,
                    pid,
                    part,
                    order,
                    orientation,
                    takes,
                    delivery,
                )
    finally:
        await conn.close()
    return {"video": video, "photo": photo}


def test_upgrade_normalises_photo_fields_and_downgrade_removes_the_column(scratch):
    cfg = _cfg()
    command.upgrade(cfg, "0037")
    ids = _run(_seed(scratch))
    command.upgrade(cfg, "0039")

    async def rows(pid: uuid.UUID):
        return await _fetch(
            scratch,
            "SELECT orientation, takes_target, delivery_target, delivery FROM shots "
            'WHERE project_id = $1 ORDER BY "order"',
            pid,
        )

    photo = [tuple(r.values()) for r in _run(rows(ids["photo"]))]
    assert photo == [
        ("portrait", 7, "instagram_story", "Instagram story 9:16"),
        (None, None, None, "Entrega-10-fotos-JPEG"),  # unknown orientation and takes dropped
        (None, None, "print", "impresion 30x40"),  # takes 0 is out of range
    ]
    # a video project keeps none of them
    assert all(v is None for r in _run(rows(ids["video"])) for v in r.values())

    # the CHECKs are real
    for column, value in (
        ("orientation", "'diagonal'"),
        ("takes_target", "100"),
        ("delivery_target", "'tv'"),
    ):
        with pytest.raises(asyncpg.CheckViolationError):
            _run(_exec(scratch, f"UPDATE shots SET {column} = {value}"))

    command.downgrade(cfg, "-1")
    columns = _run(
        _fetch(
            scratch,
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'shots'",
        )
    )
    assert "delivery_target" not in {c["column_name"] for c in columns}
    assert {"orientation", "takes_target", "delivery"} <= {c["column_name"] for c in columns}
    command.upgrade(cfg, "0039")  # and it goes up again
