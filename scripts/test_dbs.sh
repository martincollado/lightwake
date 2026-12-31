#!/usr/bin/env bash
# Creates every test database the suites use on the local dev Postgres (docker compose). Idempotent.
# Names come from lightwake_domain.testing.database_urls: lightwake_test_<package>[_<module>].
# The suites reset the schema themselves (DROP SCHEMA public CASCADE), so the databases only have
# to exist, be owned by the superuser `lightwake` and allow `lightwake_app` to connect.
# CI uses it too (ci.yaml), so the list lives here only: there PSQL points at the service container,
# e.g. PSQL="psql -h localhost -U lightwake -d postgres -v ON_ERROR_STOP=1 -qtA" with PGPASSWORD set.
# Every package/module has its own database so the suites can run in parallel (task test).
# Locally each checkout/worktree gets its own set: names end in _<suffix> (see db_suffix in
# lightwake_domain.testing: TEST_DB_SUFFIX, else a hash of the repo path; none under CI or when
# TEST_DATABASE_URL / TEST_OWNER_DATABASE_URL are set). `task test-dbs-prune` drops stale ones.
set -euo pipefail
cd "$(dirname "$0")/.."

DBS=(
  lightwake_test_shared_domain
  lightwake_test_ee
  lightwake_test_api
  lightwake_test_api_audio
  lightwake_test_api_dayplan
  lightwake_test_api_harden
  lightwake_test_api_scout
  lightwake_test_api_share
  lightwake_test_api_dossier
  lightwake_test_api_assetacl
  lightwake_test_api_montage
  lightwake_test_api_batch
  lightwake_test_api_gensets
  lightwake_test_api_import
  lightwake_test_api_studio
  lightwake_test_api_narrators
  lightwake_test_api_gear
  lightwake_test_api_deletes
  lightwake_test_api_documents
  lightwake_test_api_sitios
  lightwake_test_api_runner
  lightwake_test_api_live
  lightwake_test_api_stale
  lightwake_test_api_access_walk
  lightwake_test_api_live_access
  lightwake_test_api_owner_access
  lightwake_test_api_collab
  lightwake_test_api_captures
  lightwake_test_api_mobile
  lightwake_test_api_admission
  lightwake_test_api_extroutes
  lightwake_test_api_support
  lightwake_test_api_isolation
  lightwake_test_api_workspaces
  lightwake_test_api_account
  lightwake_test_api_spacekeys
  lightwake_test_mcp
  lightwake_test_worker
)

# Same decision as the Python side. CI and explicit URLs never use a suffix (and need no uv).
if [ -n "${CI:-}" ] || [ -n "${TEST_DATABASE_URL:-}" ] || [ -n "${TEST_OWNER_DATABASE_URL:-}" ]; then
  SUFFIX=""
else
  SUFFIX="$(uv run --quiet python -m lightwake_domain.testing suffix)"
fi
[ -z "$SUFFIX" ] || DBS=("${DBS[@]/%/_$SUFFIX}")

PSQL="${PSQL:-docker compose exec -T postgres psql -U lightwake -d postgres -v ON_ERROR_STOP=1 -qtA}"
# shellcheck disable=SC2086  # PSQL is a command line: word splitting is the point
psql_() { $PSQL "$@"; }

for db in "${DBS[@]}"; do
  if [ "$(psql_ -c "SELECT 1 FROM pg_database WHERE datname = '$db'")" != "1" ]; then
    psql_ -c "CREATE DATABASE $db OWNER lightwake"
    echo "created $db"
  fi
  psql_ -c "GRANT CONNECT ON DATABASE $db TO lightwake_app"
done
echo "test databases ready (${#DBS[@]})${SUFFIX:+ suffix $SUFFIX}"
