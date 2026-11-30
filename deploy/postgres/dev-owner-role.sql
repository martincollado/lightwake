-- Local development, EXISTING data volume only (init-roles.sql runs just once, on an empty one).
-- Idempotent: creates `lightwake_owner` and moves the ownership of the `lightwake` database and of
-- everything the migrations created in it from the superuser to that role. Test databases
-- (lightwake_test*) are left alone. Run it with:  task dev-owner-role
-- Then point OWNER_DATABASE_URL in your .env at lightwake_owner (see .env.example).
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'lightwake_owner') THEN
        CREATE ROLE lightwake_owner LOGIN PASSWORD 'lightwake_owner'
            NOSUPERUSER BYPASSRLS NOCREATEDB NOCREATEROLE;
    END IF;
END
$$;

ALTER DATABASE lightwake OWNER TO lightwake_owner;
\connect lightwake
ALTER SCHEMA public OWNER TO lightwake_owner;
-- Needs the pgvector image (docker-compose.yml): migration 0033 uses it (ADR-030).
CREATE EXTENSION IF NOT EXISTS vector;

DO $$
DECLARE
    r record;
BEGIN
    FOR r IN
        SELECT format('ALTER TABLE %I.%I OWNER TO lightwake_owner', schemaname, tablename) AS q
        FROM pg_tables WHERE schemaname = 'public'
        UNION ALL
        SELECT format('ALTER SEQUENCE %I.%I OWNER TO lightwake_owner', schemaname, sequencename)
        FROM pg_sequences WHERE schemaname = 'public'
        UNION ALL
        SELECT format('ALTER VIEW %I.%I OWNER TO lightwake_owner', schemaname, viewname)
        FROM pg_views WHERE schemaname = 'public'
        UNION ALL
        SELECT format('ALTER FUNCTION %s OWNER TO lightwake_owner', p.oid::regprocedure)
        FROM pg_proc p JOIN pg_namespace n ON n.oid = p.pronamespace
        WHERE n.nspname = 'public'
          AND NOT EXISTS (SELECT 1 FROM pg_depend d WHERE d.objid = p.oid AND d.deptype = 'e')
    LOOP
        EXECUTE r.q;
    END LOOP;
END
$$;
