#!/usr/bin/env bash
# Drops the per-checkout test databases (lightwake_test_*_w<8 hex>, see lightwake_domain.testing)
# whose checkout/worktree no longer exists. Databases of live worktrees (`git worktree list`) and
# the unsuffixed legacy ones are left alone. Local only; DRY_RUN=1 lists without dropping.
# Same PSQL override as test_dbs.sh.
set -euo pipefail
cd "$(dirname "$0")/.."

PSQL="${PSQL:-docker compose exec -T postgres psql -U lightwake -d postgres -v ON_ERROR_STOP=1 -qtA}"
# shellcheck disable=SC2086
psql_() { $PSQL "$@"; }

live=" "
while read -r _ path; do
  [ -d "$path" ] || continue
  live+="$(uv run --quiet python -m lightwake_domain.testing suffix "$path") "
done < <(git worktree list --porcelain | grep '^worktree ')

dropped=0
while read -r db; do
  [ -n "$db" ] || continue
  suffix="${db##*_}"
  case "$live" in *" $suffix "*) continue ;; esac
  if [ -n "${DRY_RUN:-}" ]; then
    echo "would drop $db"
  else
    psql_ -c "DROP DATABASE \"$db\" WITH (FORCE)" </dev/null
    echo "dropped $db"
  fi
  dropped=$((dropped + 1))
done < <(psql_ -c "SELECT datname FROM pg_database WHERE datname ~ '^lightwake_test_.*_w[0-9a-f]{8}\$' ORDER BY 1")
echo "${dropped} stale test database(s)${DRY_RUN:+ (dry run)}"
