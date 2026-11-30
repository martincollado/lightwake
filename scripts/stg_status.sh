#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# Verify stg from the owner's network (the CI runner cannot see the cluster): the images the pods run,
# the migration Job, the public-looking healthz through the internal gateway, and error lines in the logs.
# Exit 1 when the pods do not run the tags pinned in the GitOps repository's stg overlay.
# Environment (required, see scripts/release.env.example): REGISTRY, GITOPS_DIR, GITOPS_STG_FILE, KUBE_CONTEXT,
# STG_NAMESPACE, STG_HOST, STG_GATEWAY_IP.
set -uo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
set -a; [ -f "${RELEASE_ENV:-$here/release.env}" ] && . "${RELEASE_ENV:-$here/release.env}"; set +a
: "${REGISTRY:?set REGISTRY (scripts/release.env.example): ci_pipeline.py matches the image names with it}"
GITOPS_DIR="${GITOPS_DIR:?set GITOPS_DIR (scripts/release.env.example)}"
KUBE_CONTEXT="${KUBE_CONTEXT:?set KUBE_CONTEXT (scripts/release.env.example)}"
NS="${STG_NAMESPACE:?set STG_NAMESPACE (scripts/release.env.example)}"
HOST="${STG_HOST:?set STG_HOST (scripts/release.env.example)}"
GATEWAY_IP="${STG_GATEWAY_IP:?set STG_GATEWAY_IP (scripts/release.env.example)}"
STG="${GITOPS_STG_FILE:?set GITOPS_STG_FILE (scripts/release.env.example)}"
k() { kubectl --context "$KUBE_CONTEXT" -n "$NS" "$@"; }
git -C "$GITOPS_DIR" pull --rebase --quiet
want="$(python3 "$here/ci_pipeline.py" get-tags --file "$GITOPS_DIR/$STG")"
rc=0
for svc in api mcp worker web; do
  tag="$(printf '%s' "$want" | python3 -c "import json,sys; print(json.load(sys.stdin)['$svc'])")"
  k rollout status "deploy/$svc" --timeout=300s >/dev/null 2>&1 || { echo "FAIL $svc: rollout not complete"; rc=1; }
  img="$(k get "deploy/$svc" -o jsonpath='{.spec.template.spec.containers[*].image}')"
  pods="$(k get pods -l "app.kubernetes.io/name=$svc" -o jsonpath='{range .items[*]}{.spec.containers[*].image}{" "}{.status.phase}{"\n"}{end}' 2>/dev/null)"
  case "$img" in *":$tag") echo "ok   $svc deploy $img" ;; *) echo "FAIL $svc runs $img, gitops pins $tag"; rc=1 ;; esac
  [ -n "$pods" ] && printf '       pods: %s\n' "$pods"
done
echo "--- migrate job"
k get job lightwake-migrate 2>&1 | tail -2
echo "--- healthz"
for p in /api/healthz /healthz; do
  printf '%s -> ' "$p"
  curl -s -o /dev/stderr -w ' [%{http_code}]\n' --max-time 10 --resolve "$HOST:443:$GATEWAY_IP" "https://$HOST$p" 2>&1 || true
done
echo "--- error lines in the last 10 min of logs"
for svc in api mcp worker web; do
  n="$(k logs "deploy/$svc" --since=10m 2>&1 | grep -ciE 'traceback|exception|error' || true)"
  echo "$svc: $n line(s) matching traceback|exception|error"
done
exit $rc
