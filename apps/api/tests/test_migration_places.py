# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0069 (places, `locations.place_id` and `locations.setting`) run for real on a scratch
database: an existing location is left exactly as it was, RLS is forced with its policy (the app
role sees only its workspace), the CHECKs and the per-owner name, ON DELETE SET NULL on the link,
the cascade with the member, downgrade, upgrade again, and that models and migrations agree."""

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
    name = f"{make_url(OWNER).database}_places_mig"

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


async def _seed_location(dsn: str) -> tuple[uuid.UUID, dict]:
    """A workspace with a project and a location, as they are before the migration."""
    conn = await asyncpg.connect(dsn)
    try:
        ws, project, location = uuid.uuid4(), uuid.uuid4(), uuid.uuid4()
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
        await conn.execute(
            "INSERT INTO locations (id, workspace_id, project_id, name, lat, lon, timezone, "
            "public, notes) VALUES ($1, $2, $3, 'Old pier', 43.1, -3.2, 'Europe/Madrid', "
            "false, 'slippery')",
            location,
            ws,
            project,
        )
        row = await conn.fetchrow("SELECT * FROM locations WHERE id = $1", location)
        return ws, dict(row)
    finally:
        await conn.close()


async def _location(dsn: str, location_id: uuid.UUID) -> dict:
    conn = await asyncpg.connect(dsn)
    try:
        return dict(await conn.fetchrow("SELECT * FROM locations WHERE id = $1", location_id))
    finally:
        await conn.close()


async def _exists(dsn: str) -> bool:
    conn = await asyncpg.connect(dsn)
    try:
        return await conn.fetchval("SELECT to_regclass('public.places') IS NOT NULL")
    finally:
        await conn.close()


async def _check_schema(dsn: str, app_dsn: str, ws: uuid.UUID, location: uuid.UUID) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        flags = await conn.fetchrow(
            "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = 'places'"
        )
        assert tuple(flags) == (True, True)
        assert (
            await conn.fetchval(
                "SELECT count(*) FROM pg_policies WHERE tablename = 'places' "
                "AND policyname = 'workspace_isolation'"
            )
            == 1
        )
        user, member = "u1", uuid.uuid4()
        await conn.execute(
            "INSERT INTO \"user\" (id, name, email) VALUES ($1, $1, $1 || '@example.org')", user
        )
        await conn.execute(
            "INSERT INTO members (id, workspace_id, user_id, email, role, theme) "
            "VALUES ($1, $2, $3, 'u1@example.org', 'editor', 'system')",
            member,
            ws,
            user,
        )
        insert = (
            "INSERT INTO places (id, workspace_id, owner_member_id, name, timezone) "
            "VALUES ($1, $2, $3, $4, 'Europe/Madrid')"
        )
        place = uuid.uuid4()
        await conn.execute(insert, place, ws, member, "Kitchen")
        row = await conn.fetchrow("SELECT setting, shared FROM places WHERE id = $1", place)
        assert tuple(row) == ("interior", False)
        with pytest.raises(asyncpg.UniqueViolationError):  # case-insensitive per owner
            await conn.execute(insert, uuid.uuid4(), ws, member, "KITCHEN")
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute("UPDATE places SET setting = 'roof' WHERE id = $1", place)
        with pytest.raises(asyncpg.CheckViolationError):
            await conn.execute("UPDATE locations SET setting = 'roof' WHERE id = $1", location)

        app = await asyncpg.connect(app_dsn)
        try:
            assert await app.fetchval("SELECT count(*) FROM places") == 0  # no context, no rows
            for workspace, visible in ((ws, 1), (uuid.uuid4(), 0)):
                async with app.transaction():
                    await app.execute(
                        "SELECT set_config('app.workspace_id', $1, true)", str(workspace)
                    )
                    assert await app.fetchval("SELECT count(*) FROM places") == visible
        finally:
            await app.close()

        await conn.execute("UPDATE locations SET place_id = $1 WHERE id = $2", place, location)
        await conn.execute("DELETE FROM places WHERE id = $1", place)
        kept = await conn.fetchrow("SELECT name, place_id FROM locations WHERE id = $1", location)
        assert tuple(kept) == ("Old pier", None)
        await conn.execute(insert, uuid.uuid4(), ws, member, "Garage")
        await conn.execute("DELETE FROM members WHERE id = $1", member)
        assert await conn.fetchval("SELECT count(*) FROM places") == 0
    finally:
        await conn.close()


def test_upgrade_keeps_rows_protects_places_downgrades_and_matches_the_models(scratch):
    dsn = _dsn(OWNER, scratch)
    cfg = _cfg()
    command.upgrade(cfg, "0068")
    assert not _run(_exists(dsn))
    ws, before = _run(_seed_location(dsn))

    command.upgrade(cfg, "0069")
    assert _run(_exists(dsn))
    after = _run(_location(dsn, before["id"]))
    assert after == {**before, "place_id": None, "setting": None}

    command.downgrade(cfg, "0068")
    assert not _run(_exists(dsn))
    assert _run(_location(dsn, before["id"])) == before

    command.upgrade(cfg, "head")
    command.check(cfg)  # the models and the migrations describe the same schema
    _run(_check_schema(dsn, _dsn(APP, scratch), ws, before["id"]))
