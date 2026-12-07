# SPDX-License-Identifier: AGPL-3.0-or-later
"""Two workspaces on one instance never see each other (ADR-002 phase B, issue #43).

The guarantee is PostgreSQL's, not the application's: these tests talk through the APP role
(`lightwake_app`, NOBYPASSRLS) and check, table by table, that nothing crosses.

- structure: every table that carries `workspace_id` has ENABLE + FORCE row level security and the
  standard policy, so a table added later without protection fails here;
- data: with rows in both workspaces, the app role bound to A sees exactly A's rows in every
  table, bound to nothing it sees none (fail closed), and it cannot write, update or delete B's;
- services: the same through the service layer (a project of B does not exist for A).
"""

import uuid

import pytest
from sqlalchemy import text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncSession

from lightwake_domain.auth import Actor
from lightwake_domain.db import bind_workspace
from lightwake_domain.errors import NotFoundError
from lightwake_domain.persistence import rls
from lightwake_domain.persistence.models import AuthUser, Member
from lightwake_domain.schemas import LocationIn, ProjectIn, ShotIn
from lightwake_domain.services import jobs, locations, mcp_tokens, teams, workspaces
from lightwake_domain.services import projects as svc
from lightwake_domain.services.common import get_project


async def _seed(engines, scope, actor: Actor, tag: str) -> str:
    """Rows in the main tables of the workspace of `actor`; returns the project slug."""
    owner, _ = engines
    async with AsyncSession(owner) as s, s.begin():
        if await s.get(AuthUser, actor.user_id) is None:  # the fixtures already made the row
            s.add(
                AuthUser(id=actor.user_id, email=f"{tag}@example.org", name=tag, emailVerified=True)
            )
            await s.flush()
        s.add(
            Member(
                workspace_id=actor.workspace_id,
                user_id=actor.user_id,
                email=f"{tag}@example.com",
                role="owner",
            )
        )
    async with scope(actor) as s:
        project = await svc.create_project(s, actor, ProjectIn(title=f"Project {tag}"))
        await svc.upsert_shots(s, actor, project.slug, [ShotIn(code="1.1", what=f"shot {tag}")])
        await locations.create_location(s, actor, project.slug, LocationIn(name=f"Place {tag}"))
        await teams.create_team(s, actor, f"Team {tag}")
        await workspaces.invite(s, actor, f"guest-{tag}@example.org", workspaces.Role.VIEWER)
        await mcp_tokens.create(s, actor, f"token {tag}")
        await jobs.enqueue(s, actor, "noop", {"tag": tag})
        return project.slug


@pytest.fixture
async def both(engines, scope, owner: Actor, stranger: Actor):
    a = await _seed(engines, scope, owner, "a")
    b = await _seed(engines, scope, stranger, "b")
    return owner, stranger, a, b


async def _policies(owner_engine) -> dict[str, dict]:
    async with AsyncSession(owner_engine) as s:
        rows = (
            await s.execute(
                text(
                    "SELECT c.relname, c.relrowsecurity, c.relforcerowsecurity, "
                    "coalesce(p.policyname, ''), coalesce(p.qual, ''), coalesce(p.with_check, '') "
                    "FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace "
                    "LEFT JOIN pg_policies p ON p.schemaname = n.nspname AND p.tablename = c.relname "
                    "WHERE n.nspname = 'public' AND c.relkind = 'r'"
                )
            )
        ).all()
    out: dict[str, dict] = {}
    for name, enabled, forced, policy, qual, check in rows:
        out.setdefault(name, {"enabled": enabled, "forced": forced, "policies": {}})
        if policy:
            out[name]["policies"][policy] = (qual, check)
    return out


async def test_every_workspace_table_forces_rls_with_the_standard_policy(engines):
    found = await _policies(engines[0])
    tables = rls.workspace_tables()
    assert len(tables) > 40  # the metadata is read, not transcribed: a regression to [] fails
    for table in tables:
        info = found[table]
        assert info["enabled"] and info["forced"], f"{table}: RLS is not ENABLE + FORCE"
        qual, check = info["policies"]["workspace_isolation"]
        assert "app_current_workspace()" in qual, table
        assert "app_current_workspace()" in check, table
    ws = found["workspaces"]
    assert ws["enabled"] and ws["forced"]
    assert "app_current_workspace()" in ws["policies"]["workspace_self"][0]


async def test_instance_level_tables_are_the_known_ones(engines):
    """A table without `workspace_id` is readable by every workspace unless it has a policy: the
    list of those is short and closed, so a new one has to be added here on purpose."""
    found = await _policies(engines[0])
    instance_level = {
        name
        for name, info in found.items()
        if name not in rls.workspace_tables() and name != "workspaces" and not info["forced"]
    }
    assert instance_level == {
        # Better Auth (a login belongs to a person, not to a workspace)
        "user",
        "session",
        "account",
        "verification",
        # OAuth clients (anonymous dynamic registration, nothing but a name and redirect URIs)
        "mcp_oauth_clients",
        # per-instance caches
        "weather_cache",
        "tide_cache",
    } | {n for n in found if n.startswith("alembic")}


#: one row each owner-only table accepts, to prove the app role cannot see or touch it
_OWNER_ONLY_ROWS = {
    "storage_purges": "INSERT INTO storage_purges (purged_workspace_id) VALUES (gen_random_uuid())",
    "generation_pacing": (
        "INSERT INTO generation_pacing (bucket, next_start_at) "
        "VALUES ('test/' || gen_random_uuid(), now())"
    ),
}


@pytest.mark.parametrize("table", rls.OWNER_ONLY_TABLES)
async def test_owner_only_tables_are_closed_to_the_app_role(engines, table):
    """`storage_purges` and `generation_pacing` have no `workspace_id`: forced RLS with no
    policy, so the app role neither reads nor writes them, whatever the blanket grant says."""
    owner_engine, app_engine = engines
    found = await _policies(owner_engine)
    assert found[table]["enabled"] and found[table]["forced"], table
    assert not found[table]["policies"], table
    insert = _OWNER_ONLY_ROWS[table]
    async with owner_engine.begin() as conn:
        await conn.execute(text(insert))
    async with app_engine.connect() as conn:
        assert (await conn.execute(text(f'SELECT count(*) FROM "{table}"'))).scalar_one() == 0
        deleted = await conn.execute(text(f'DELETE FROM "{table}"'))
        assert deleted.rowcount == 0
    with pytest.raises(DBAPIError, match="row-level security"):
        async with app_engine.begin() as conn:
            await conn.execute(text(insert))
    async with owner_engine.begin() as conn:
        await conn.execute(text(f'DELETE FROM "{table}"'))


async def test_each_workspace_sees_only_its_own_rows_in_every_table(engines, both):
    owner_engine, app_engine = engines
    a, b, *_ = both
    tables = rls.workspace_tables()
    async with AsyncSession(owner_engine) as s:
        mine = {
            ws.workspace_id: {
                t: (
                    await s.execute(
                        text(f'SELECT count(*) FROM "{t}" WHERE workspace_id = :w'),
                        {"w": ws.workspace_id},
                    )
                ).scalar_one()
                for t in tables
            }
            for ws in (a, b)
        }
    populated = [t for t in tables if mine[a.workspace_id][t] and mine[b.workspace_id][t]]
    assert {"projects", "shots", "members", "teams", "mcp_tokens", "jobs", "invitations"} <= set(
        populated
    )
    for ws in (a, b):
        async with AsyncSession(app_engine) as s, s.begin():
            await bind_workspace(s, ws.workspace_id)
            for t in tables:
                seen = (await s.execute(text(f'SELECT count(*) FROM "{t}"'))).scalar_one()
                assert seen == mine[ws.workspace_id][t], f"{t}: a workspace sees another's rows"
    # no context at all: every policy fails closed
    async with AsyncSession(app_engine) as s, s.begin():
        for t in tables:
            assert (await s.execute(text(f'SELECT count(*) FROM "{t}"'))).scalar_one() == 0, t
        assert (await s.execute(text("SELECT count(*) FROM workspaces"))).scalar_one() == 0


async def test_a_workspace_sees_only_itself_in_workspaces(engines, both):
    a, b, *_ = both
    async with AsyncSession(engines[1]) as s, s.begin():
        await bind_workspace(s, a.workspace_id)
        ids = (await s.execute(text("SELECT id FROM workspaces"))).scalars().all()
    assert ids == [a.workspace_id] and b.workspace_id not in ids


async def test_cannot_write_into_or_through_another_workspace(engines, both):
    a, b, _, b_slug = both
    async with AsyncSession(engines[1]) as s, s.begin():
        await bind_workspace(s, a.workspace_id)
        # UPDATE and DELETE of B's rows touch nothing
        for stmt in (
            "UPDATE projects SET title = 'hijacked' WHERE slug = :s",
            "DELETE FROM projects WHERE slug = :s",
            "UPDATE members SET role = 'owner' WHERE workspace_id = :w",
            "DELETE FROM jobs WHERE workspace_id = :w",
        ):
            result = await s.execute(text(stmt), {"s": b_slug, "w": b.workspace_id})
            assert result.rowcount == 0, stmt  # ty: ignore[unresolved-attribute]
    # INSERT with another workspace's id is refused by WITH CHECK
    for table, columns, values in (
        ("teams", "id, workspace_id, name", "gen_random_uuid(), :w, 'x'"),
        ("jobs", "id, workspace_id, kind", "gen_random_uuid(), :w, 'x'"),
    ):
        with pytest.raises(DBAPIError, match="row-level security"):
            async with AsyncSession(engines[1]) as s, s.begin():
                await bind_workspace(s, a.workspace_id)
                await s.execute(
                    text(f"INSERT INTO {table} ({columns}) VALUES ({values})"),
                    {"w": b.workspace_id},
                )
    async with AsyncSession(engines[0]) as s:  # nothing of B changed
        title = (
            await s.execute(text("SELECT title FROM projects WHERE slug = :s"), {"s": b_slug})
        ).scalar_one()
        assert title == "Project b"


async def test_services_do_not_see_the_other_workspace(scope, both):
    a, b, a_slug, b_slug = both
    async with scope(a) as s:
        assert [p.slug for p in await svc.list_projects(s, a)] == [a_slug]
        with pytest.raises(NotFoundError):
            await get_project(s, a, b_slug)
        assert [m.user_id for m in await workspaces.list_members(s, a)] == [a.user_id]
        assert [t.user_id for t in await mcp_tokens.list_own(s, a)] == [a.user_id]
    async with scope(b) as s:
        assert [p.slug for p in await svc.list_projects(s, b)] == [b_slug]
        with pytest.raises(NotFoundError):
            await get_project(s, b, a_slug)


async def test_a_workspace_actor_cannot_be_pointed_at_a_foreign_project_id(scope, both):
    """A raw project id of B, used with A's actor, is NotFound (RLS), never Forbidden."""
    a, b, _, b_slug = both
    async with scope(b) as s:
        b_id = (await get_project(s, b, b_slug)).id
    async with scope(a) as s:
        with pytest.raises(NotFoundError):
            await get_project(s, a, str(b_id))
        with pytest.raises(NotFoundError):
            await get_project(s, a, str(uuid.uuid4()))


#: Unique indexes of workspace tables that name no workspace and no parent row, on purpose: random
#: values (token hashes and public prefixes), never a name a person chooses.
RANDOM_UNIQUE = {
    ("invitations", "token_hash"),
    ("mcp_tokens", "prefix"),
    ("scim_tokens", "prefix"),
    ("space_keys", "prefix"),
    ("client_shares", "prefix"),
    ("mcp_oauth_codes", "code_hash"),
    ("mcp_oauth_refresh_tokens", "token_hash"),
}


async def test_no_unique_index_on_a_workspace_table_ignores_the_workspace(engines):
    """A unique key that does not include `workspace_id` (or a parent `*_id` that already scopes it)
    would make a name taken in one workspace collide in another, and the error would reveal it."""
    async with AsyncSession(engines[0]) as s:
        rows = (
            await s.execute(
                text(
                    "SELECT t.relname, array_agg(a.attname::text ORDER BY a.attname) "
                    "FROM pg_index i JOIN pg_class t ON t.oid = i.indrelid "
                    "JOIN pg_attribute a ON a.attrelid = t.oid AND a.attnum = ANY(i.indkey) "
                    "WHERE i.indisunique AND NOT i.indisprimary "
                    "AND t.relnamespace = 'public'::regnamespace GROUP BY t.relname, i.indexrelid"
                )
            )
        ).all()
    tables = set(rls.workspace_tables())
    loose = []
    for table, columns in rows:
        if table not in tables or "workspace_id" in columns:
            continue
        if any(c.endswith("_id") for c in columns):  # scoped through its parent row
            continue
        if len(columns) == 1 and (table, columns[0]) in RANDOM_UNIQUE:
            continue
        loose.append((table, columns))
    assert loose == []
