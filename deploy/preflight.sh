#!/bin/sh
# SPDX-License-Identifier: AGPL-3.0-or-later
# Gate of the self-hosting stack (the `preflight` service of compose.yml): refuses to let anything
# start while a secret is missing, short, a well-known placeholder or reused, or while the public
# address still holds the template's example. It runs before PostgreSQL is initialised because the
# role passwords are baked into the data volume on the first start.
#
# It prints the NAMES of the variables that fail and why, never a value (not even a length).
# POSIX sh only: it runs in the PostgreSQL image, with no network.
set -u

fail=0
bad() { echo "preflight: $1: $2" >&2; fail=1; }

MIN=24

# weak <value>: the value looks like a placeholder (case-insensitive match on the lowercased copy).
weak() {
  v=$(printf '%s' "$1" | tr '[:upper:]' '[:lower:]')
  case "$v" in
    *changeme* | *change-me* | *change_me* | *example* | *replace-me* | *replaceme* | \
    dev-* | your-* | your_* | password* | *password | secret* | *secret | test* | admin* | \
    *12345678* | aaaaaaaa* | xxxxxxxx*) return 0 ;;
  esac
  # one character repeated all the way
  first=$(printf '%s' "$v" | cut -c1)
  rep=$(printf '%s' "$v" | tr -d "$first")
  [ -z "$rep" ]
}

# check <name> [urlsafe]: required, long enough, not a placeholder.
check() {
  name=$1
  eval "val=\${$name:-}"
  if [ -z "$val" ]; then
    bad "$name" "is empty"
    return
  fi
  if [ "${#val}" -lt "$MIN" ]; then
    bad "$name" "is shorter than $MIN characters"
  fi
  if weak "$val"; then
    bad "$name" "looks like a placeholder or example value"
  fi
  if [ "${2:-}" = "urlsafe" ]; then
    # the database passwords travel inside connection URLs: only unreserved characters
    case "$val" in
      *[!A-Za-z0-9._~-]*) bad "$name" "has characters that break connection URLs (use: openssl rand -hex 24)" ;;
    esac
  fi
}

for n in POSTGRES_ADMIN_PASSWORD POSTGRES_OWNER_PASSWORD POSTGRES_APP_PASSWORD; do
  check "$n" urlsafe
done
for n in SECRETS_KEY BETTER_AUTH_SECRET MCP_API_KEY MCP_JWT_SECRET; do
  check "$n"
done

# Each secret is its own: the three database roles must differ (a leaked app password must not open
# the owner or the superuser role), and no key may double as another.
names="POSTGRES_ADMIN_PASSWORD POSTGRES_OWNER_PASSWORD POSTGRES_APP_PASSWORD SECRETS_KEY BETTER_AUTH_SECRET MCP_API_KEY MCP_JWT_SECRET"
for a in $names; do
  eval "va=\${$a:-}"
  [ -n "$va" ] || continue
  seen=0
  for b in $names; do
    if [ "$b" = "$a" ]; then seen=1; continue; fi
    [ "$seen" = 1 ] || continue
    eval "vb=\${$b:-}"
    [ "$va" = "$vb" ] && bad "$a" "has the same value as $b (every secret must be different)"
  done
done

# Public address: the template's example must be replaced.
case "${PUBLIC_URL:-}" in
  http://* | https://*) ;;
  *) bad PUBLIC_URL "must start with https:// (or http:// for a local test)" ;;
esac
case "${PUBLIC_URL:-}" in *example.com* | *example.org*) bad PUBLIC_URL "still holds the example host" ;; esac
case "${PUBLIC_HOST:-}" in *example.com* | *example.org*) bad PUBLIC_HOST "still holds the example host" ;; esac
case "${ACME_EMAIL:-}" in *@example.com | *@example.org) bad ACME_EMAIL "still holds the example address" ;; esac

if [ -z "${OWNER_EMAIL:-}" ]; then
  echo "preflight: warning: OWNER_EMAIL is empty, so the first person to sign in becomes the owner. Set it on any instance reachable from the internet." >&2
fi

if [ "$fail" -ne 0 ]; then
  echo "preflight: refusing to start. Fix deploy/.env (README: step 4 generates every secret) and run again." >&2
  exit 1
fi
echo "preflight: ok"
