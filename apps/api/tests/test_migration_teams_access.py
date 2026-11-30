# SPDX-License-Identifier: AGPL-3.0-or-later
"""Migration 0043 (teams and per-project access, ADR-038) run for real on a scratch database: the
backfill that keeps today's members seeing today's projects, RLS on the three new tables, the
constraints, the downgrade, and that the models and the migrations agree."""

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
TABLES = ("teams", "team_members", "project_members")


def _dsn(url: str, database: str | None = None) -> str:
    u = make_url(url).set(drivername="postgresql")
    if database:
        u = u.set(database=database)
    return u.render_as_string(hide_password=False)


def _run(coro):
    return asyncio.run(coro)


@pytest.fixture
def scratch(monkeypatch):
    name = f"{make_url(OWNER).database}_teams_mig"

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


async def _seed(dsn: str) -> dict[str, uuid.UUID]:
    """Two workspaces: A has an owner, an editor, a viewer, a client and two projects; B has an
    editor and one project (the backfill must not cross workspaces)."""
    ids: dict[str, uuid.UUID] = {}
    conn = await asyncpg.connect(dsn)
    try:
        for ws in ("a", "b"):
            ids[f"ws_{ws}"] = uuid.uuid4()
            await conn.execute(
                "INSERT INTO workspaces (id, name, default_language, settings) "
                "VALUES ($1, $2, 'es', '{}'::jsonb)",
                ids[f"ws_{ws}"],
                ws,
            )
        people = [
            ("a", "owner"),
            ("a", "editor"),
            ("a", "viewer"),
            ("a", "client"),
            ("b", "editor"),
        ]
        for ws, role in people:
            uid = f"u-{ws}-{role}"
            await conn.execute(
                'INSERT INTO "user" (id, name, email, "emailVerified") VALUES ($1, $1, $2, true)',
                uid,
                f"{uid}@example.org",
            )
            ids[uid] = uuid.uuid4()
            await conn.execute(
                "INSERT INTO members (id, workspace_id, user_id, email, role, theme) "
                "VALUES ($1, $2, $3, $4, $5, 'system')",
                ids[uid],
                ids[f"ws_{ws}"],
                uid,
                f"{uid}@example.org",
                role,
            )
        for ws, slug in (("a", "p1"), ("a", "p2"), ("b", "q1")):
            ids[slug] = uuid.uuid4()
            await conn.execute(
                "INSERT INTO projects (id, workspace_id, slug, title, kind, privacy, fps, "
                "resolution, frame_style, contrasts, language, timezone, status, current_stage, "
                "guide_theme) VALUES ($1, $2, $3, $3, 'video', 'private', 25, '1920x1080', '', "
                "'[]'::jsonb, 'es', 'Europe/Madrid', 'idea', 'vision', '{}'::jsonb)",
                ids[slug],
                ids[f"ws_{ws}"],
                slug,
            )
    finally:
        await conn.close()
    return ids


async def _after_upgrade(dsn: str, ids: dict[str, uuid.UUID]) -> None:
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT p.slug, m.user_id, pm.role FROM project_members pm "
            "JOIN projects p ON p.id = pm.project_id JOIN members m ON m.id = pm.member_id"
        )
        got = {(r["slug"], r["user_id"]): r["role"] for r in rows}
        # every non-owner member of the workspace is on every project of it, role capped; none for
        # the owner (who sees everything) and none across workspaces: 3 members x 2 projects + 1
        assert len(rows) == 7, got
        assert got[("p1", "u-a-editor")] == "editor" and got[("p2", "u-a-editor")] == "editor"
        assert got[("p1", "u-a-viewer")] == "viewer"
        assert got[("p2", "u-a-client")] == "client"
        assert got[("q1", "u-b-editor")] == "editor"
        assert not [k for k in got if k[1] == "u-a-owner"]
        assert not [k for k in got if k[0] == "q1" and k[1].startswith("u-a-")]

        # RLS is on, forced and has its policy on each new table
        for table in TABLES:
            flags = await conn.fetchrow(
                "SELECT relrowsecurity, relforcerowsecurity FROM pg_class WHERE relname = $1", table
            )
            assert tuple(flags) == (True, True), table
            assert (
                await conn.fetchval(
                    "SELECT count(*) FROM pg_policies WHERE tablename = $1 "
                    "AND policyname = 'workspace_isolation'",
                    table,
                )
                == 1
            ), table
        # the app role may use them
        assert await conn.fetchval(
            "SELECT bool_and(has_table_privilege('lightwake_app', t, 'SELECT,INSERT,UPDATE,DELETE')) "
            "FROM unnest($1::text[]) t",
            list(TABLES),
        )

        # one entry per person and per team and project; a row is a person XOR a team
        team = uuid.uuid4()
        await conn.execute(
            "INSERT INTO teams (id, workspace_id, name) VALUES ($1, $2, 'Crew')", team, ids["ws_a"]
        )
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute(
                "INSERT INTO teams (id, workspace_id, name) VALUES ($1, $2, 'Crew')",
                uuid.uuid4(),
                ids["ws_a"],
            )
        with pytest.raises(asyncpg.UniqueViolationError):  # backfilled already
            await conn.execute(
                "INSERT INTO project_members (id, workspace_id, project_id, member_id, role) "
                "VALUES ($1, $2, $3, $4, 'viewer')",
                uuid.uuid4(),
                ids["ws_a"],
                ids["p1"],
                ids["u-a-editor"],
            )
        for member, team_id in ((ids["u-a-owner"], team), (None, None)):  # both, and neither
            with pytest.raises(asyncpg.CheckViolationError):
                await conn.execute(
                    "INSERT INTO project_members (id, workspace_id, project_id, member_id, "
                    "team_id, role) VALUES ($1, $2, $3, $4, $5, 'viewer')",
                    uuid.uuid4(),
                    ids["ws_a"],
                    ids["p2"],
                    member,
                    team_id,
                )
        with pytest.raises(asyncpg.CheckViolationError):  # owner is not a project role
            await conn.execute(
                "INSERT INTO project_members (id, workspace_id, project_id, team_id, role) "
                "VALUES ($1, $2, $3, $4, 'owner')",
                uuid.uuid4(),
                ids["ws_a"],
                ids["p2"],
                team,
            )
        await conn.execute(  # a team on a project, once
            "INSERT INTO project_members (id, workspace_id, project_id, team_id, role) "
            "VALUES ($1, $2, $3, $4, 'viewer')",
            uuid.uuid4(),
            ids["ws_a"],
            ids["p2"],
            team,
        )
        with pytest.raises(asyncpg.UniqueViolationError):
            await conn.execute(
                "INSERT INTO project_members (id, workspace_id, project_id, team_id, role) "
                "VALUES ($1, $2, $3, $4, 'editor')",
                uuid.uuid4(),
                ids["ws_a"],
                ids["p2"],
                team,
            )
        # the invitations carry an optional landing spot, SET NULL when its target goes away
        inv = uuid.uuid4()
        await conn.execute(
            "INSERT INTO invitations (id, workspace_id, email, role, token_hash, expires_at, "
            "team_id, project_id, project_role) VALUES ($1, $2, 'x@y.z', 'viewer', 'h', now(), "
            "$3, $4, 'viewer')",
            inv,
            ids["ws_a"],
            team,
            ids["p1"],
        )
        await conn.execute("DELETE FROM teams WHERE id = $1", team)
        assert await conn.fetchval("SELECT team_id FROM invitations WHERE id = $1", inv) is None
        assert await conn.fetchval("SELECT project_id FROM invitations WHERE id = $1", inv)
        # deleting a project or a member cleans the access rows
        await conn.execute("DELETE FROM projects WHERE id = $1", ids["p2"])
        await conn.execute("DELETE FROM members WHERE id = $1", ids["u-a-viewer"])
        left = await conn.fetchval(
            "SELECT count(*) FROM project_members WHERE workspace_id = $1", ids["ws_a"]
        )
        assert left == 2  # p1: editor and client
    finally:
        await conn.close()


async def _tables(dsn: str) -> list[str]:
    conn = await asyncpg.connect(dsn)
    try:
        rows = await conn.fetch(
            "SELECT table_name FROM information_schema.tables WHERE table_name = ANY($1::text[])",
            list(TABLES),
        )
        cols = await conn.fetch(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'invitations' "
            "AND column_name IN ('team_id', 'project_id', 'project_role')"
        )
        return sorted([r["table_name"] for r in rows] + [r["column_name"] for r in cols])
    finally:
        await conn.close()


def test_upgrade_backfills_downgrade_removes_and_models_match(scratch):
    cfg = _cfg()
    command.upgrade(cfg, "0042")
    assert _run(_tables(scratch)) == []
    ids = _run(_seed(scratch))
    command.upgrade(cfg, "0043")
    _run(_after_upgrade(scratch, ids))
    command.downgrade(cfg, "0042")
    assert _run(_tables(scratch)) == []
    command.upgrade(cfg, "head")
    command.check(cfg)  # the models and the migrations describe the same schema
