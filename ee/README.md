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
| `AuthProviders` | Community methods plus `saml` and `scim` when the licence grants them (SCIM implemented, SAML a skeleton, see below) |
| `api_routers` | the SCIM endpoint and its token management, with the `scim` feature |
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

## SCIM 2.0 provisioning (`scim` feature)

An identity provider (Okta, Entra ID, ...) creates, updates and deprovisions the people of **one
workspace**. Base URL for the IdP: `https://<your host>/api/v1/scim/v2` (the gateway forwards
`/api/v1` to the API as `/v1`; `LIGHTWAKE_SCIM_BASE_URL` overrides the base used in `meta.location`).

- **Token**: a workspace owner creates one with `POST /v1/scim/tokens` (`name`, optional
  `default_role`, never `owner`), signed in as usual; the clear `scim_<prefix>_<secret>` token is shown
  once and only a salted hash is stored (`GET` lists, `DELETE /v1/scim/tokens/{id}` revokes). Give it
  to the IdP as a bearer token.
- **Endpoints** (`application/scim+json`, SCIM error schema): `GET /ServiceProviderConfig`,
  `/ResourceTypes`, `/Schemas`; `GET|POST /Users`, `GET|PUT|PATCH|DELETE /Users/{id}`. Filters:
  `userName`, `externalId`, `id` or `active` with `eq` (anything else: `invalidFilter`); `startIndex`
  and `count` paging (an unmatched filter is an empty list). PATCH takes `add`/`replace`/`remove`
  case-insensitively, with or without `path`, and `active` as a boolean or `"True"`/`"False"`.
  Unmapped attributes (phone numbers, title, enterprise extension...) are accepted and ignored.
- **Mapping**: `userName` is the person's email and cannot change. A new user is a member right away
  if that email already has a verified Lightwake login on this instance (the IdP is the authority
  for the workspace, so no acceptance step); otherwise an invitation is created and emailed, which
  **needs the instance's SMTP configured**: without it the invitation exists but nobody receives the
  link (the owner can still reissue one from the app). An email that is
  already a member is adopted and keeps their role. `roles[].value` (`editor`, `viewer`, `client`)
  or the token's default sets the role; SCIM never grants `owner`. Names (`displayName`,
  `name.givenName`, `name.familyName`) are stored; the member's display name follows them.
- **Seats**: adding or promoting to editor goes through the same seat check as the app; without a free
  seat the call answers `409` (`scimType: tooMany`) and nothing is written.
- **Deprovisioning** (`active: false`, or `DELETE`): removes the membership through the app's own
  functions, so an owner is demoted first and **the last owner is never removed** (`409`, nothing
  changes); open invitations of that email are revoked. The SCIM `id` stays, with `active: false`
  (`DELETE` forgets it), so the IdP can reactivate the same person later. The people's work is untouched.
- **Gate**: every call checks the `scim` feature for the workspace (licence or plan) and answers
  `404` when it is off; without a valid licence the routes are not even mounted.
- Not supported: `Groups`, bulk, sort, ETags, `PATCH` filters inside paths, changing `userName`.

## Not implemented yet

- **SAML** (`lightwake_ee/saml.py`) is declared available by `AuthProviders` but raises
  `NotImplementedFeatureError`. The TODOs in that module list what is missing.
- Add-on of seats for Community with the same key.
- Optional online renewal notice (ADR-046, open question 2).

## Development

```bash
task ee:test        # pytest ee/lightwake_ee
```
