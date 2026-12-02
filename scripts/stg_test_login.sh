#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# A test login on STAGING only (scripts/test_login_pod.py says what it does and what it refuses).
#
#   scripts/stg_test_login.sh create   the login and its own workspace (idempotent)
#   scripts/stg_test_login.sh link     a one-time sign-in link, written to a private file (never printed)
#   scripts/stg_test_login.sh delete   the account and its workspace
#
# Reads release.env (scripts/release.env.example): KUBE_CONTEXT, STG_NAMESPACE, STG_HOST and
# STG_TEST_EMAIL (an address under .test, .invalid or .example). There is no production variant on
# purpose: it only ever talks to STG_NAMESPACE.
#
# The link goes to $LINK_FILE (mode 600, default under $TMPDIR). Open it in the browser that
# should be signed in; it lasts 5 minutes and dies on first use, so a copy is worth nothing after.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
set -a; [ -f "${RELEASE_ENV:-$here/release.env}" ] && . "${RELEASE_ENV:-$here/release.env}"; set +a
KUBE_CONTEXT="${KUBE_CONTEXT:?set KUBE_CONTEXT (scripts/release.env.example)}"
NS="${STG_NAMESPACE:?set STG_NAMESPACE (scripts/release.env.example)}"
HOST="${STG_HOST:?set STG_HOST (scripts/release.env.example)}"
EMAIL="${STG_TEST_EMAIL:?set STG_TEST_EMAIL (scripts/release.env.example)}"
LINK_FILE="${LINK_FILE:-${TMPDIR:-/tmp}/lightwake-stg-login.url}"
action="${1:?usage: $0 create|link|delete}"
# Staging by name, both ends: the namespace ends in -stg/-staging and the host is a stg./staging. one.
case "$NS" in stg|staging|*-stg|*-staging) ;; *) echo "refused: $NS is not a staging namespace" >&2; exit 2 ;; esac
case "$HOST" in stg.*|staging.*|*.stg.*|*.staging.*) ;; *) echo "refused: $HOST is not a staging host" >&2; exit 2 ;; esac

pod="$(kubectl --context "$KUBE_CONTEXT" -n "$NS" get pods -l app.kubernetes.io/name=api \
  --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}')"
run() { kubectl --context "$KUBE_CONTEXT" -n "$NS" exec -i "$pod" -- python - "$@" < "$here/test_login_pod.py"; }

case "$action" in
  create|delete) run "$action" "$EMAIL" ;;
  link)
    set +x  # the token must not reach a trace
    token="$(run link "$EMAIL")"
    umask 077
    # A fresh file of ours: never follow a symlink or reuse someone else's (looser) file.
    rm -f -- "$LINK_FILE"
    (set -C; printf 'https://%s/api/auth/magic-link/verify?token=%s&callbackURL=/\n' "$HOST" "$token" > "$LINK_FILE")
    echo "one-time link written to $LINK_FILE (5 minutes, single use)" ;;
  *) echo "usage: $0 create|link|delete" >&2; exit 2 ;;
esac
