#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Smoke test of the self-hosting stack (deploy/compose.yml) on a clean Docker host.
#
# Builds the four images, starts the whole stack under its own compose project with random
# throwaway secrets, signs the first owner in through Better Auth (magic link caught by Mailpit,
# so it works offline) and checks everything through Caddy, the single origin. Then it runs the
# backup/restore steps of docs/backup-restore.md and tears the stack down, volumes included.
#
# Idempotent: it removes its own compose project first and last. It never touches any other
# compose project. Secrets live in a mode-0600 temp directory and reach curl and docker only
# through files and the environment, never on a command line.
#
# Environment (all optional):
#   SMOKE_PROJECT    compose project name              (default lightwake-smoke)
#   SMOKE_HTTP_PORT  loopback port of Caddy            (default 18080)
#   SMOKE_MAIL_PORT  loopback port of Mailpit's API    (default 18025)
#   SMOKE_BUILD      0 = reuse images already tagged   (default 1)
#   SMOKE_KEEP       1 = leave the stack running       (default 0)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
PROJECT="${SMOKE_PROJECT:-lightwake-smoke}"
export SMOKE_HTTP_PORT="${SMOKE_HTTP_PORT:-18080}"
export SMOKE_MAIL_PORT="${SMOKE_MAIL_PORT:-18025}"
BUILD="${SMOKE_BUILD:-1}"
KEEP="${SMOKE_KEEP:-0}"
REGISTRY="lightwake-smoke"
VERSION="smoke"
OWNER_EMAIL_ADDR="owner@smoke.local"
BASE="http://localhost:${SMOKE_HTTP_PORT}"
MAIL="http://localhost:${SMOKE_MAIL_PORT}"

umask 077
WORK="$(mktemp -d)"
ENV_FILE="${WORK}/smoke.env"
JAR="${WORK}/cookies"
MCP_HDR="${WORK}/mcp.header"

dc() {
  docker compose -p "${PROJECT}" --env-file "${ENV_FILE}" \
    -f "${ROOT}/deploy/compose.yml" -f "${ROOT}/deploy/compose.smoke.yml" "$@"
}

pass=0
fail() { echo "FAIL: $*" >&2; exit 1; }
ok() { pass=$((pass + 1)); echo "ok   $*"; }
# expect <description> <actual> <expected>
expect() { [ "$2" = "$3" ] && ok "$1" || fail "$1 (got '$2', want '$3')"; }
status() { curl -s -o /dev/null -w '%{http_code}' "$@"; }

cleanup() {
  local code=$?
  if [ "${code}" -ne 0 ] && [ -f "${ENV_FILE}" ]; then
    echo "--- container status" >&2
    dc ps -a >&2 || true
    dc logs --tail 40 >&2 || true
  fi
  if [ "${KEEP}" != "1" ] && [ -f "${ENV_FILE}" ]; then
    dc down -v --remove-orphans >/dev/null 2>&1 || true
  fi
  rm -rf "${WORK}"
  exit "${code}"
}
trap cleanup EXIT

command -v docker >/dev/null || fail "docker is required"
command -v curl >/dev/null || fail "curl is required"
command -v openssl >/dev/null || fail "openssl is required"
command -v python3 >/dev/null || fail "python3 is required"

# --- 1. Throwaway configuration: deploy/.env.example plus random secrets, written outside the
# repository. Overrides replace the template's keys (awk reads them from a file, so no secret
# ever reaches a command line).
OVERRIDES="${WORK}/overrides.env"
{
  echo "PUBLIC_HOST=:80"
  echo "PUBLIC_URL=${BASE}"
  echo "ACME_EMAIL=smoke@smoke.test"
  echo "LIGHTWAKE_REGISTRY=${REGISTRY}"
  for svc in API MCP WORKER WEB; do echo "LIGHTWAKE_${svc}_TAG=${VERSION}"; done
  echo "POSTGRES_ADMIN_PASSWORD=$(openssl rand -hex 24)"
  echo "POSTGRES_OWNER_PASSWORD=$(openssl rand -hex 24)"
  echo "POSTGRES_APP_PASSWORD=$(openssl rand -hex 24)"
  echo "SECRETS_KEY=$(openssl rand -base64 32)"
  echo "BETTER_AUTH_SECRET=$(openssl rand -base64 32)"
  echo "MCP_API_KEY=$(openssl rand -base64 32)"
  echo "MCP_JWT_SECRET=$(openssl rand -base64 32)"
  echo "OWNER_EMAIL=${OWNER_EMAIL_ADDR}"
} >"${OVERRIDES}"
awk -F= 'NR==FNR { override[$1] = 1; next } !($1 in override)' "${OVERRIDES}" \
  "${ROOT}/deploy/.env.example" >"${ENV_FILE}"
cat "${OVERRIDES}" >>"${ENV_FILE}"
# curl reads the bearer header from a file (-H @file), so the key never appears in argv.
printf 'Authorization: Bearer %s\n' "$(grep '^MCP_API_KEY=' "${ENV_FILE}" | cut -d= -f2-)" >"${MCP_HDR}"

# --- 2. Images (multi-stage, non-root).
if [ "${BUILD}" = "1" ]; then
  for app in api mcp worker web; do
    echo "building lightwake-${app}"
    docker build -q -f "${ROOT}/apps/${app}/Dockerfile" -t "${REGISTRY}/lightwake-${app}:${VERSION}" "${ROOT}" >/dev/null
  done
fi
for app in api mcp worker web; do
  uid="$(docker image inspect -f '{{.Config.User}}' "${REGISTRY}/lightwake-${app}:${VERSION}")"
  expect "image lightwake-${app} runs as uid 1001" "${uid}" "1001:1001"
done

# --- 3. Start from a clean slate, then bring the stack up.
dc down -v --remove-orphans >/dev/null 2>&1 || true
dc up -d --wait --wait-timeout 240 >/dev/null
ok "stack is up"

# --- 4. Through Caddy only.
expect "GET / redirects to sign-in" "$(status "${BASE}/")" "302"
expect "GET /entrar renders" "$(status "${BASE}/entrar")" "200"
expect "GET /api/healthz" "$(status "${BASE}/api/healthz")" "200"
expect "GET /api/v1/me without a session is 401" "$(status "${BASE}/api/v1/me")" "401"
expect "GET /mcp without credentials is 401" "$(status "${BASE}/mcp")" "401"
curl -s -D - -o /dev/null "${BASE}/mcp" | grep -qi '^www-authenticate: *bearer' \
  && ok "/mcp 401 carries WWW-Authenticate" || fail "/mcp 401 lacks WWW-Authenticate"
expect "OAuth authorization-server metadata" "$(status "${BASE}/.well-known/oauth-authorization-server")" "200"
expect "OAuth protected-resource metadata" "$(status "${BASE}/.well-known/oauth-protected-resource/mcp")" "200"

# --- 5. Database: migrations at head, restricted roles, RLS everywhere.
psql_admin() { dc exec -T postgres psql -U lightwake -d "${1}" -Atq -c "${2}"; }
current="$(dc run --rm --no-deps -T migrate sh -c 'cd /app/apps/api && alembic current' 2>/dev/null | tail -1)"
heads="$(dc run --rm --no-deps -T migrate sh -c 'cd /app/apps/api && alembic heads' 2>/dev/null | tail -1)"
expect "alembic current = head" "${current}" "${heads}"
expect "lightwake_app is NOSUPERUSER NOBYPASSRLS" \
  "$(psql_admin lightwake "select rolsuper::text || rolbypassrls::text from pg_roles where rolname='lightwake_app'")" "falsefalse"
expect "lightwake_owner is not a superuser" \
  "$(psql_admin lightwake "select rolsuper::text from pg_roles where rolname='lightwake_owner'")" "false"
expect "every workspace_id table has ENABLE + FORCE RLS" \
  "$(psql_admin lightwake "select count(*) from pg_attribute a join pg_class c on c.oid=a.attrelid join pg_namespace n on n.oid=c.relnamespace where n.nspname='public' and c.relkind='r' and a.attname='workspace_id' and not (c.relrowsecurity and c.relforcerowsecurity)")" "0"

# --- 6. First owner: magic link caught by Mailpit.
expect "magic link request" "$(status -X POST "${BASE}/api/auth/sign-in/magic-link" \
  -H 'content-type: application/json' -H "origin: ${BASE}" \
  -d "{\"email\":\"${OWNER_EMAIL_ADDR}\",\"callbackURL\":\"/\"}")" "200"
link=""
for _ in $(seq 1 20); do
  id="$(curl -s "${MAIL}/api/v1/messages" | python3 -c 'import sys,json; m=json.load(sys.stdin)["messages"]; print(m[0]["ID"] if m else "")')"
  if [ -n "${id}" ]; then
    link="$(curl -s "${MAIL}/api/v1/message/${id}" | python3 -c 'import sys,json,re; print(re.search(r"http\S+verify\?\S+", json.load(sys.stdin)["Text"]).group(0))')"
    break
  fi
  sleep 1
done
[ -n "${link}" ] || fail "no magic-link email arrived in Mailpit"
# The one-time token is in the URL: hand it to curl through a config file, not argv.
printf 'url = "%s"\ncookie-jar = "%s"\n' "${link}" "${JAR}" >"${WORK}/verify.curl"
expect "magic link verifies (redirect with session cookie)" "$(status -K "${WORK}/verify.curl")" "302"
me="$(curl -s -b "${JAR}" "${BASE}/api/v1/me")"
expect "first sign-in becomes the owner" \
  "$(echo "${me}" | python3 -c 'import sys,json; d=json.load(sys.stdin); print(d["role"], d["email"])')" "owner ${OWNER_EMAIL_ADDR}"
expect "web renders / for the owner" "$(status -b "${JAR}" "${BASE}/")" "200"

# --- 7. Create a project through the API; the worker must pick up an export job.
project="$(curl -s -b "${JAR}" -X POST "${BASE}/api/v1/projects" -H 'content-type: application/json' -d '{"title":"Smoke project"}')"
slug="$(echo "${project}" | python3 -c 'import sys,json; print(json.load(sys.stdin)["slug"])')"
[ -n "${slug}" ] && ok "project created (${slug})" || fail "project creation failed"
expect "export job accepted" "$(status -b "${JAR}" -X POST "${BASE}/api/v1/projects/${slug}/exports" \
  -H 'content-type: application/json' -d '{"kind":"guide"}')" "202"
export_status=""
for _ in $(seq 1 30); do
  export_status="$(curl -s -b "${JAR}" "${BASE}/api/v1/projects/${slug}/exports" | python3 -c 'import sys,json; print(json.load(sys.stdin)[0]["status"])')"
  [ "${export_status}" = "done" ] && break
  sleep 1
done
expect "worker finished the guide export" "${export_status}" "done"

# --- 8. MCP with the API key (stateless HTTP, JSON-RPC).
mcp() {
  curl -s -X POST "${BASE}/mcp" -H @"${MCP_HDR}" -H 'content-type: application/json' \
    -H 'accept: application/json, text/event-stream' -d "$1"
}
mcp '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-06-18","capabilities":{},"clientInfo":{"name":"smoke","version":"0"}}}' \
  | grep -q '"serverInfo"' && ok "MCP initialize with MCP_API_KEY" || fail "MCP initialize failed"
mcp '{"jsonrpc":"2.0","id":2,"method":"tools/list"}' | grep -q '"list_projects"' \
  && ok "MCP lists tools" || fail "MCP tools/list failed"

# --- 9. Backup and restore (docs/backup-restore.md): dump, restore into a scratch database.
dc exec -T postgres pg_dump -U lightwake -d lightwake -Fc >"${WORK}/lightwake.dump"
[ -s "${WORK}/lightwake.dump" ] && ok "pg_dump produced a dump" || fail "empty dump"
psql_admin postgres "CREATE DATABASE scratch OWNER lightwake_owner" >/dev/null
psql_admin postgres "GRANT CONNECT ON DATABASE scratch TO lightwake_app" >/dev/null
psql_admin scratch "CREATE EXTENSION IF NOT EXISTS vector" >/dev/null  # not a trusted extension (ADR-030)
dc exec -T postgres pg_restore -U lightwake -d scratch --no-owner --no-comments --role=lightwake_owner <"${WORK}/lightwake.dump"
expect "restored database has the project" "$(psql_admin scratch "select count(*) from projects")" "1"
expect "restored tables belong to lightwake_owner" \
  "$(psql_admin scratch "select count(distinct tableowner) || min(tableowner) from pg_tables where schemaname='public'")" "1lightwake_owner"
psql_admin postgres "DROP DATABASE scratch" >/dev/null
volume="$(docker volume ls -q --filter "label=com.docker.compose.project=${PROJECT}" --filter 'label=com.docker.compose.volume=storage_data')"
objects="$(docker run --rm -v "${volume}:/data:ro" --entrypoint sh "${REGISTRY}/lightwake-api:${VERSION}" -c 'find /data -type f | wc -l' | tr -d ' ')"
[ "${objects}" -ge 1 ] && ok "storage volume holds the exported guide (${objects} object)" || fail "storage volume is empty"

echo "smoke passed (${pass} checks)"
