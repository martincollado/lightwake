# Space keys (F5b)

A space key lets another product (Aerset today) create projects in one workspace from a brief. The
owner makes it in **Settings → Integrations → Keys for other products**; the clear key (`lws_…`) is
shown once.

- **Storage**: like an MCP token (public prefix, salt, `sha256(salt + key)`), in its own table
  `space_keys` with its own prefix, so it is never a login, an MCP token or the runner's.
- **Scope**: only `projects:create`. It acts as the owner who made it, but as an **editor**, and reads
  nothing. If that person stops being an owner the key stops working. Revoking takes effect on the
  next call (nothing is cached).
- **Quota**: per key and per calendar month (UTC), default 30, at most 1000. The ledger
  (`space_key_projects`) counts what was created and survives deleting the project. The edition can
  also cap all keys together (`Entitlements.space_key_monthly_limit`, see `extension-points.md`).
- **Rate limit**: 30 requests a minute per key; unknown keys share one bucket.
- **Audit**: `space_key.created`, `space_key.revoked` and `space_key.project_created`
  (`actor` is `space_key:<user id>`, the key's prefix in the detail).
- Everything else in the API answers a key with 403 (`auth.refuse_space_key`); a test walks the
  router and pins the two routes below.

## Routes

`Authorization: Bearer lws_…` (never a cookie).

| Route | What |
| --- | --- |
| `GET /v1/external/whoami` | The «test connection»: `{workspace, scopes, prefix, quota}`. Spends nothing. |
| `POST /v1/external/projects` | Creates a project (private, video) and its place, as advice «por comprobar». `201` with `created: true`; the same `external_ref` again answers `200` with `created: false` and the same project, spending nothing. |

Brief (JSON, at most 64 KiB; only these fields are read, each typed and clipped, the rest is
ignored): `source` (must be `"aerset"`), `title` (required), `external_ref` (`[A-Za-z0-9._:-]{1,120}`),
`locale` (`es`|`en`), `place {name, lat, lon}`, `date` (`YYYY-MM-DD`), `is_night`,
`window {start, end}` (`HH:MM`), `max_height_m`, `drones [{brand, model}]`,
`restrictions [{title, authority, status, deadline}]`, `checked_at`, `disclaimer`. It is the same
allow-list as the link flow (`apps/web/src/lib/aersetBrief.ts`).

Answer: `{created, project: {id, slug}, path: "/p/<slug>", quota: {monthly, used, remaining, resets_at}}`.
Errors: `401` bad or revoked key, `403` wrong scope, `410` the project that reference made was
deleted, `413`, `422` not a brief, `429` quota (`code: quota_exceeded`) or rate limit (`Retry-After`).
