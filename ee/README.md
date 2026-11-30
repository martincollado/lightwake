# Lightwake Enterprise (`ee/`)

The Enterprise edition of Lightwake (ADR-046). **This directory is not AGPL**: see `ee/LICENSE`
(a provisional notice; the final text comes after legal review). Using it in production
needs a commercial licence. The rest of the repository stays AGPL-3.0 and never imports `lightwake_ee`.

`ee/lightwake_ee` is a separate uv workspace package. The base finds it through the
`lightwake.extensions` entry point (see `docs/extension-points.md`) and it replaces the extension
points only when a valid signed licence is present.

| Point | Enterprise |
| --- | --- |
| `Edition` | `enterprise`; editor seats from the licence; several workspaces (no workspace limit) |
| `Entitlements` | seat limit and features from the licence |
| `AuthProviders` | Community methods plus `saml` and `scim` when the licence grants them (skeletons, see below) |
| `AuditSink` | structlog like Community, plus a JSONL file and/or a signed webhook (`audit_export` feature) |

## Licence key (proposal in ADR-046, pending the owner's approval)

A licence is a token `LW1.<payload>.<signature>`: the payload is JSON (`customer`, `editor_seats`,
`expires_at`, `features`, `issued_at`) and the signature is Ed25519 over those exact bytes. Checking
is offline with the public key embedded in `lightwake_ee/keys.py`.

- Configure it with `LIGHTWAKE_LICENSE` (the token) or `LIGHTWAKE_LICENSE_FILE` (a file holding it).
  The token is never logged.
- Features: `saml`, `scim`, `audit_export`.
- **No valid licence (missing, expired, bad signature, malformed, no public key embedded): the
  instance runs as Community, logs a warning with the reason and never touches or blocks customer
  data.** Going over the seat count only stops new editors from being added.
- It is a legal and commercial boundary, not a technical one (ADR-046).

### Issuing licences (owner only)

```bash
# once: creates the private key where you say (mode 0600, never inside this repo) and prints the public key
uv run python ee/scripts/license_tool.py keygen --private-key ~/secure/lightwake-license-signing.key
# paste the printed public key into PUBLIC_KEY_B64 in ee/lightwake_ee/src/lightwake_ee/keys.py and commit that

uv run python ee/scripts/license_tool.py sign --private-key ~/secure/lightwake-license-signing.key \
  --customer "Acme" --seats 25 --expires 2027-12-31 \
  --features saml,scim,audit_export --out acme.license
```

Until `PUBLIC_KEY_B64` is set no licence verifies. Losing the private key means re-issuing every
licence with a new key and a new release.

## Audit export

With the `audit_export` feature, set either or both:

- `LIGHTWAKE_AUDIT_JSONL`: file that gets one JSON object per audited action.
- `LIGHTWAKE_AUDIT_WEBHOOK_URL` (http or https), optionally `LIGHTWAKE_AUDIT_WEBHOOK_SECRET`: each
  record is POSTed as JSON with `X-Lightwake-Signature: sha256=<hmac of the body>`. Delivery runs in
  a background thread with a bounded queue; a dead endpoint never slows a request (records are
  dropped with a warning, the `audit_log` table remains the source of truth).

## Not implemented yet

- **SAML** (`lightwake_ee/saml.py`) and **SCIM** (`lightwake_ee/scim.py`) are declared available by
  `AuthProviders` but their implementations raise `NotImplementedFeatureError`. The TODOs in those
  modules list what is missing.
- Add-on of seats for Community with the same key.
- Optional online renewal notice (ADR-046, open question 2).

## Development

```bash
task ee:test        # pytest ee/lightwake_ee
```
