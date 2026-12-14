# SPDX-License-Identifier: AGPL-3.0-or-later
"""Workspace isolation enforced by PostgreSQL, not by the application remembering a WHERE.

Same design as Aerset (its ADR-006):

- The app connects as a NOSUPERUSER / NOBYPASSRLS role (`lightwake_app`) and sets
  `app.workspace_id` per transaction with `set_config(..., true)`.
- Every workspace table has ENABLE + FORCE row level security and one policy. FORCE binds the
  table owner too, so a misconfigured connection cannot quietly turn isolation off.
- `current_setting(..., true)` is NULL when unset, so every policy FAILS CLOSED:
  no context, no rows.
- Migrations and the sign-in path (resolving who is a member before any workspace is known) run
  as the owner role, which is why the two roles are separate.

The SQL lives here so the migration and the test suite apply exactly the same statements.
"""

from collections.abc import Sequence

from lightwake_domain.persistence.base import Base

APP_ROLE = "lightwake_app"

CURRENT_WORKSPACE_FN = """
CREATE OR REPLACE FUNCTION app_current_workspace() RETURNS uuid
LANGUAGE sql STABLE AS $$
    SELECT nullif(current_setting('app.workspace_id', true), '')::uuid
$$;
"""


#: Tables that carry a `workspace_id` but are NOT isolated per workspace: the app role may only
#: INSERT into them (the audit trail). They have their own policy (`insert_only_statements`).
INSERT_ONLY_TABLES = ("audit_events",)


def workspace_tables() -> list[str]:
    """Every table with a workspace_id column, read from the ORM metadata (never transcribed)."""
    return sorted(
        t.name
        for t in Base.metadata.sorted_tables
        if "workspace_id" in t.c and t.name not in INSERT_ONLY_TABLES
    )


def enable_statements(tables: Sequence[str] | None = None, *, core: bool = True) -> list[str]:
    """RLS for `tables` (default: every workspace table in the metadata).

    A migration passes the literal list of the tables it owns: the metadata keeps growing, and a
    migration that read it live would try to protect tables created by a later one. `core` adds
    the `app_current_workspace()` function; the `workspaces` policy is only added for the
    metadata-wide call (the first migration asks for it with `workspaces_statements()`).
    """
    stmts = [CURRENT_WORKSPACE_FN] if core else []
    for table in workspace_tables() if tables is None else tables:
        stmts += [
            f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY',
            f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY',
            f'DROP POLICY IF EXISTS workspace_isolation ON "{table}"',
            f'CREATE POLICY workspace_isolation ON "{table}" '
            "USING (workspace_id = app_current_workspace()) "
            "WITH CHECK (workspace_id = app_current_workspace())",
        ]
    if tables is None:
        stmts += workspaces_statements()
    return stmts


def workspaces_statements() -> list[str]:
    """The `workspaces` table is scoped by its own id, not by a workspace_id column."""
    return [
        'ALTER TABLE "workspaces" ENABLE ROW LEVEL SECURITY',
        'ALTER TABLE "workspaces" FORCE ROW LEVEL SECURITY',
        'DROP POLICY IF EXISTS workspace_self ON "workspaces"',
        'CREATE POLICY workspace_self ON "workspaces" '
        "USING (id = app_current_workspace()) WITH CHECK (id = app_current_workspace())",
    ]


def grant_statements() -> list[str]:
    """Idempotent and conditional: runs where the role exists, skips where it does not."""
    return [
        f"""
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = '{APP_ROLE}') THEN
                GRANT USAGE ON SCHEMA public TO {APP_ROLE};
                GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA public TO {APP_ROLE};
                GRANT USAGE, SELECT ON ALL SEQUENCES IN SCHEMA public TO {APP_ROLE};
                GRANT EXECUTE ON FUNCTION app_current_workspace() TO {APP_ROLE};
                IF to_regclass('public.audit_events') IS NOT NULL THEN
                    -- the blanket grant above must not reach the audit trail: INSERT only
                    REVOKE ALL ON TABLE audit_events FROM {APP_ROLE};
                    GRANT INSERT ON TABLE audit_events TO {APP_ROLE};
                END IF;
            END IF;
        END
        $$;
        """
    ]


#: Instance-level, read-only tables (ADR-030): no workspace_id, every row readable, none writable
#: by the app role. A grant cannot be the guarantee, since `grant_statements()` re-grants writes on
#: ALL TABLES in every migration: the guarantee is FORCE RLS with a SELECT-only policy (no INSERT,
#: UPDATE or DELETE policy, so those fail closed for every role without BYPASSRLS).
READ_ONLY_TABLES = ("cine_sources", "cine_chunks")

#: pgvector is not a trusted extension: only a superuser can create it. Production creates it
#: from the CNPG `Database` resource and local dev from deploy/postgres/init-roles.sql; this only
#: says so clearly when it is missing instead of failing later on the `vector` type.
REQUIRE_VECTOR = """
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_extension WHERE extname = 'vector') THEN
        IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = current_user AND rolsuper) THEN
            CREATE EXTENSION vector;
        ELSE
            RAISE EXCEPTION 'the pgvector extension is missing: a superuser must run '
                '"CREATE EXTENSION vector" in this database (CNPG: Database resource, ADR-030)';
        END IF;
    END IF;
END
$$;
"""


def read_only_statements(tables: Sequence[str] = READ_ONLY_TABLES) -> list[str]:
    stmts = []
    for table in tables:
        stmts += [
            f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY',
            f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY',
            f'DROP POLICY IF EXISTS read_only ON "{table}"',
            f'CREATE POLICY read_only ON "{table}" FOR SELECT USING (true)',
        ]
    return stmts


#: Instance-level tables only the owner role may touch: FORCE RLS with NO policy at all, so the app
#: role reads and writes nothing even though `grant_statements()` grants it writes on ALL TABLES.
OWNER_ONLY_TABLES = ("storage_purges", "generation_pacing")


def owner_only_statements(tables: Sequence[str] = OWNER_ONLY_TABLES) -> list[str]:
    stmts = []
    for table in tables:
        stmts += [
            f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY',
            f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY',
        ]
    return stmts


def insert_only_statements(tables: Sequence[str] = INSERT_ONLY_TABLES) -> list[str]:
    """Forced RLS with ONE policy, `FOR INSERT WITH CHECK (true)`: whoever may INSERT (the app role)
    can add rows whatever the workspace context (a sign-in or a 500 has none) and nobody without
    BYPASSRLS can SELECT, UPDATE or DELETE them, whatever the grants say. The owner role
    (BYPASSRLS) reads and deletes them. The grants are `grant_statements()`'s: INSERT only."""
    stmts = []
    for table in tables:
        stmts += [
            f'ALTER TABLE "{table}" ENABLE ROW LEVEL SECURITY',
            f'ALTER TABLE "{table}" FORCE ROW LEVEL SECURITY',
            f'DROP POLICY IF EXISTS insert_only ON "{table}"',
            f'CREATE POLICY insert_only ON "{table}" FOR INSERT WITH CHECK (true)',
        ]
    return stmts


def disable_statements(tables: Sequence[str] | None = None, *, core: bool = True) -> list[str]:
    stmts = []
    for table in workspace_tables() if tables is None else tables:
        stmts += [
            f'DROP POLICY IF EXISTS workspace_isolation ON "{table}"',
            f'ALTER TABLE IF EXISTS "{table}" DISABLE ROW LEVEL SECURITY',
        ]
    if core:
        stmts += [
            'DROP POLICY IF EXISTS workspace_self ON "workspaces"',
            'ALTER TABLE IF EXISTS "workspaces" DISABLE ROW LEVEL SECURITY',
            "DROP FUNCTION IF EXISTS app_current_workspace()",
        ]
    return stmts
