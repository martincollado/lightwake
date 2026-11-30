#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Before promoting to pro (ADR-041): take the CNPG backup of the production database cluster when the api
# release that stg verified changes the database schema, and tell the promotion workflow about it.
#
# The GitHub runner cannot reach the cluster, so this runs on the owner's network. It reads the api
# candidate stg runs (the GitOps repository, stg overlay), takes the Backup `pre-api-vX-Y-Z` (method plugin,
# barman-cloud), waits until it is `completed` and sets the repo variable BACKUP_ACK_API=X.Y.Z, which
# the promotion workflow requires before it touches pro when api's alembic versions changed. Without migrations
# changes it still works (an extra backup is harmless) so it can be run unconditionally.
#
# Environment (required, see scripts/release.env.example): REGISTRY, GITOPS_DIR, GITOPS_STG_FILE, KUBE_CONTEXT,
# DB_CLUSTER, DB_NAMESPACE and REPO (owner/name of the repository whose promotion workflow reads
# BACKUP_ACK_API: your deployment repository); DRY_RUN=1 (print only).
set -euo pipefail
HERE="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
# Instance-specific values live outside git: copy scripts/release.env.example to scripts/release.env.
set -a; [ -f "${RELEASE_ENV:-$HERE/release.env}" ] && . "${RELEASE_ENV:-$HERE/release.env}"; set +a
: "${REGISTRY:?set REGISTRY (scripts/release.env.example): ci_pipeline.py matches the image names with it}"
GITOPS_DIR="${GITOPS_DIR:?set GITOPS_DIR (scripts/release.env.example)}"
KUBE_CONTEXT="${KUBE_CONTEXT:?set KUBE_CONTEXT (scripts/release.env.example)}"
DB_CLUSTER="${DB_CLUSTER:?set DB_CLUSTER (scripts/release.env.example)}"
DB_NAMESPACE="${DB_NAMESPACE:?set DB_NAMESPACE (scripts/release.env.example)}"
REPO="${REPO:?set REPO (scripts/release.env.example)}"
DRY_RUN="${DRY_RUN:-0}"
STG="${GITOPS_STG_FILE:?set GITOPS_STG_FILE (scripts/release.env.example)}"

git -C "$GITOPS_DIR" pull --rebase --quiet
tags="$(python3 "$(dirname "$0")/ci_pipeline.py" get-tags --file "$GITOPS_DIR/$STG")"
tag="$(printf '%s' "$tags" | python3 -c 'import json,sys; print(json.load(sys.stdin)["api"])')"
ver="$(printf '%s' "$tag" | sed -E 's/^v([0-9]+\.[0-9]+\.[0-9]+).*/\1/')"
[[ "$ver" =~ ^[0-9]+\.[0-9]+\.[0-9]+$ ]] || { echo "error: cannot read api's version from stg tag '$tag'" >&2; exit 1; }
name="pre-api-v${ver//./-}"
manifest="apiVersion: postgresql.cnpg.io/v1
kind: Backup
metadata:
  name: $name
  namespace: $DB_NAMESPACE
spec:
  cluster:
    name: $DB_CLUSTER
  method: plugin
  pluginConfiguration:
    name: barman-cloud.cloudnative-pg.io"
echo "==> stg runs api $tag: backup $name on $DB_CLUSTER ($KUBE_CONTEXT)"
if [ "$DRY_RUN" = 1 ]; then
  printf '[dry-run] kubectl apply:\n%s\n[dry-run] gh variable set BACKUP_ACK_API --body %s --repo %s\n' "$manifest" "$ver" "$REPO"
  exit 0
fi
if kubectl --context "$KUBE_CONTEXT" -n "$DB_NAMESPACE" get backup "$name" >/dev/null 2>&1; then
  echo "backup $name already exists: reusing it"
else
  printf '%s\n' "$manifest" | kubectl --context "$KUBE_CONTEXT" apply -f -
fi
deadline=$((SECONDS + 900))
while :; do
  phase="$(kubectl --context "$KUBE_CONTEXT" -n "$DB_NAMESPACE" get backup "$name" -o jsonpath='{.status.phase}' 2>/dev/null || true)"
  [ "$phase" = completed ] && break
  [ "$phase" = failed ] && { echo "error: backup $name failed" >&2; exit 1; }
  [ "$SECONDS" -lt "$deadline" ] || { echo "error: backup $name not completed after 15 min (phase: ${phase:-none})" >&2; exit 1; }
  sleep 10
done
echo "backup $name completed"
gh variable set BACKUP_ACK_API --body "$ver" --repo "$REPO"
echo "BACKUP_ACK_API=$ver set: the promotion may now touch pro"
