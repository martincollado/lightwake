-- Local development roles. Runs once, on first start of an empty data volume, as the bootstrap
-- superuser `lightwake` (POSTGRES_USER). In production deploy/postgres/init-roles.sh does the same
-- with passwords from the environment, or the platform provisions the roles (for example CNPG).
--
--   lightwake_owner  owns the schema, BYPASSRLS: migrations and sign-in resolution. Not a superuser.
--   lightwake_app    serves requests, NOBYPASSRLS: row-level security applies.
--
-- The test databases stay owned by the superuser: the test suites drop and recreate everything.
--
-- Existing dev volume (this file does not run again)? Run `task dev-owner-role` once instead.
CREATE ROLE lightwake_app LOGIN PASSWORD 'lightwake_app' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
CREATE ROLE lightwake_owner LOGIN PASSWORD 'lightwake_owner' NOSUPERUSER BYPASSRLS NOCREATEDB NOCREATEROLE;

GRANT CONNECT ON DATABASE lightwake TO lightwake_app;
ALTER DATABASE lightwake OWNER TO lightwake_owner;
\connect lightwake
ALTER SCHEMA public OWNER TO lightwake_owner;
-- pgvector is not a trusted extension: the superuser creates it, migration 0033 needs it (ADR-030).
CREATE EXTENSION IF NOT EXISTS vector;
\connect postgres

CREATE DATABASE lightwake_test OWNER lightwake;
GRANT CONNECT ON DATABASE lightwake_test TO lightwake_app;
