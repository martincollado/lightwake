#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Self-hosting: creates the two non-superuser roles on first start of an empty data volume.
#
#   lightwake_owner  owns the database and the public schema; BYPASSRLS because sign-in resolution
#                  and the worker's job claims read across workspaces. Used by the migration job,
#                  the API's sign-in lookup, the MCP's sign-in lookup and the worker's claims.
#                  Not a superuser: it cannot touch other databases or the server.
#   lightwake_app    serves every request; NOBYPASSRLS, so row-level security applies.
#
# POSTGRES_USER (the bootstrap superuser) stays for this script and for backups; no service
# receives its password. Passwords come from the environment through psql's \getenv and are
# quoted by psql (:'name'), so they never touch the shell, the command line or SQL text.
set -eu

psql -v ON_ERROR_STOP=1 --username "$POSTGRES_USER" --dbname "$POSTGRES_DB" <<'SQL'
\getenv app_pw POSTGRES_APP_PASSWORD
\getenv owner_pw POSTGRES_OWNER_PASSWORD
\getenv db POSTGRES_DB

CREATE ROLE lightwake_app LOGIN PASSWORD :'app_pw' NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE;
CREATE ROLE lightwake_owner LOGIN PASSWORD :'owner_pw' NOSUPERUSER BYPASSRLS NOCREATEDB NOCREATEROLE;

ALTER DATABASE :"db" OWNER TO lightwake_owner;
GRANT CONNECT ON DATABASE :"db" TO lightwake_app;

\connect :"db"
ALTER SCHEMA public OWNER TO lightwake_owner;
-- pgvector is not a trusted extension: created here as the superuser (ADR-030).
CREATE EXTENSION IF NOT EXISTS vector;
SQL
