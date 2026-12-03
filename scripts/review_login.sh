#!/usr/bin/env bash
# SPDX-License-Identifier: AGPL-3.0-or-later
# The store-review account and its code (ADR-051; scripts/review_login_pod.py says what it refuses).
#
#   scripts/review_login.sh create    the account and its own workspace (idempotent)
#   scripts/review_login.sh mint      a new code: checks the account is alone, then writes
#                                     $REVIEW_CODE_FILE (the code, for the store's review notes) and
#                                     $REVIEW_ENV_FILE (REVIEW_LOGIN_* for the web app's secret store)
#   scripts/review_login.sh revoke    sign the account out everywhere (sessions, OAuth grants, MCP
#                                     tokens); mint does it too, delete removes them with the account
#   scripts/review_login.sh delete    the account and its workspace
#
# Environment (or a release.env, see scripts/release.env.example): KUBE_CONTEXT, REVIEW_NAMESPACE
# (the instance's namespace, production included), REVIEW_EMAIL (under .test, .invalid or .example)
# and, for mint, REVIEW_DAYS (default 90). The code is never printed: both files are mode 600 and
# fresh. Put the REVIEW_LOGIN_* values where the web app reads its secrets and restart it; a new
# mint replaces the old code as soon as the web app has the new hash.
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
set -a; [ -f "${RELEASE_ENV:-$here/release.env}" ] && . "${RELEASE_ENV:-$here/release.env}"; set +a
KUBE_CONTEXT="${KUBE_CONTEXT:?set KUBE_CONTEXT}"
NS="${REVIEW_NAMESPACE:?set REVIEW_NAMESPACE}"
EMAIL="${REVIEW_EMAIL:?set REVIEW_EMAIL (an address under .test, .invalid or .example)}"
DAYS="${REVIEW_DAYS:-90}"
CODE_FILE="${REVIEW_CODE_FILE:-${TMPDIR:-/tmp}/lightwake-review.code}"
ENV_FILE="${REVIEW_ENV_FILE:-${TMPDIR:-/tmp}/lightwake-review.env}"
action="${1:?usage: $0 create|mint|revoke|delete}"

pod="$(kubectl --context "$KUBE_CONTEXT" -n "$NS" get pods -l app.kubernetes.io/name=api \
  --field-selector=status.phase=Running -o jsonpath='{.items[0].metadata.name}')"
run() { kubectl --context "$KUBE_CONTEXT" -n "$NS" exec -i "$pod" -- python - "$@" < "$here/review_login_pod.py"; }

case "$action" in
  create|revoke|delete) run "$action" "$EMAIL" ;;
  mint)
    run check "$EMAIL"
    run revoke "$EMAIL"  # a new code leaves no old session or token behind
    set +x  # the code must not reach a trace
    umask 077
    rm -f -- "$CODE_FILE" "$ENV_FILE"
    # 20 characters from an alphabet without look-alikes (no 0/O, 1/I/L): ~99 bits, typed in groups.
    python3 - "$CODE_FILE" "$ENV_FILE" "$EMAIL" "$DAYS" <<'PY'
import hashlib, os, secrets, sys
from datetime import UTC, datetime, timedelta
code_file, env_file, email, days = sys.argv[1], sys.argv[2], sys.argv[3].strip().lower(), int(sys.argv[4])
alphabet = "ABCDEFGHJKMNPQRSTUVWXYZ23456789"
raw = "".join(secrets.choice(alphabet) for _ in range(20))
code = "-".join(raw[i : i + 5] for i in range(0, 20, 5))
expires = (datetime.now(UTC) + timedelta(days=days)).replace(microsecond=0).isoformat().replace("+00:00", "Z")
for path, text in (
    (code_file, code + "\n"),
    (env_file, f"REVIEW_LOGIN_EMAIL={email}\nREVIEW_LOGIN_CODE_SHA256={hashlib.sha256(raw.encode()).hexdigest()}\nREVIEW_LOGIN_EXPIRES={expires}\n"),
):
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(text)
print(f"code written to {code_file}; REVIEW_LOGIN_* (until {expires}) to {env_file}")
PY
    ;;
  *) echo "usage: $0 create|mint|revoke|delete" >&2; exit 2 ;;
esac
