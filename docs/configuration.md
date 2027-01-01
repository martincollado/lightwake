# Configuration

All configuration is through environment variables. There are no config files and no telemetry.
Secrets belong in your secret manager (or in an untracked `deploy/.env`), never in git.

Variables marked **web** are read by `apps/web` (Better Auth); the rest are read by the Python
services (`api`, `mcp`, `worker`). The compose file at `deploy/compose.yml` wires them for you.

## Database

| Variable | Used by | Description |
| --- | --- | --- |
| `DATABASE_URL` | api, mcp, worker | Connection URL for the **application role** `lightwake_app` (`NOSUPERUSER NOBYPASSRLS`). Every request runs as this role, so row-level security applies. Uses `postgresql+asyncpg://...`. Never point this at the owner role: the owner skips RLS. |
| `WEB_DATABASE_URL` | web | Plain `postgresql://...` URL of the **application role** `lightwake_app` (the compose file sets it). Better Auth reads and writes the `user`, `session`, `account` and `verification` tables, which Alembic owns and grants to `lightwake_app` (verified: sign-in works with it). The web app never reads workspace data. `apps/web/.env.example` uses a local superuser for development only. |
| `OWNER_DATABASE_URL` | api, mcp, worker, migration job | Connection URL for the **owner role** `lightwake_owner` (owns the schema, `BYPASSRLS`, **not** a superuser). Used to run Alembic migrations, to resolve sign-in (sessions, first owner) and for the worker's cross-workspace job claims. The MCP needs it too: it resolves the member behind an OAuth token or a session and stores OAuth grants, before any workspace is known. Never use the Postgres superuser here. Keep it out of the web app. |
| `POSTGRES_DB` | compose | Database name (default `lightwake`). |
| `POSTGRES_ADMIN_PASSWORD` | compose | Password of the bootstrap superuser `lightwake`. Used by the init script and backups only; no service receives it. |
| `POSTGRES_OWNER_PASSWORD` | compose | Password given to `lightwake_owner` by `deploy/postgres/init-roles.sh` on first start. |
| `POSTGRES_APP_PASSWORD` | compose | Password given to `lightwake_app` by `deploy/postgres/init-roles.sh` on first start. |

## Authentication

| Variable | Used by | Description |
| --- | --- | --- |
| `DEV_AUTH_BYPASS` | api | `true` skips sign-in entirely. **For local development only. Never enable it on an instance that is reachable from a network you do not control.** Default `false`; the compose file hard-codes `false`. |
| `BETTER_AUTH_SECRET` | web | Signs sessions. Random, at least 32 bytes: `openssl rand -base64 32`. Rotating it signs everyone out. |
| `BETTER_AUTH_URL` | web | Public base URL of the instance, for example `https://lightwake.example.com`. Must match the redirect URIs you register with providers. |
| `REVIEW_LOGIN_EMAIL` | web | Optional store-review sign-in (ADR-051): the ONE account, under `.test`, `.invalid` or `.example`, that may sign in with a code instead of a magic link (an app-store reviewer cannot receive mail). Set the three `REVIEW_LOGIN_*` together, as secrets, from `scripts/review_login.sh mint`; with any missing or malformed the sign-in is off and the web app logs why. Unset (the default): it does not exist. |
| `REVIEW_LOGIN_CODE_SHA256` | web | SHA-256 (hex) of the code, upper case without dashes. The instance never holds the code itself. |
| `REVIEW_LOGIN_EXPIRES` | web | ISO date after which the code stops working, for example `2027-03-01T00:00:00Z`. |
| `LANDING_HOST` | web | Optional hostname (no scheme), for example `lightwake.example.com`, that serves the public landing instead of the studio (ADR-050). On that host the web serves only the landing, `/legal/*`, `/ayuda/*` and static assets; every other request is redirected to `BETTER_AUTH_URL` with the same path (301 for `GET`/`HEAD`, 308 otherwise). It must differ from the host of `BETTER_AUTH_URL`. Point clients (the clipper, the mobile app, OAuth connectors) at the studio origin, never at this host: an OAuth client that checks the issuer rejects a discovery document reached through the redirect. Empty (the default) = no landing: nothing changes. |
| `CLOUD_URL` | web | Optional base URL of a plans service, reached from the web server (not from the browser), for example `http://cloud:8000`. The landing reads the plan catalogue from `GET {CLOUD_URL}/cloud/plans` and sends waitlist sign-ups to `POST {CLOUD_URL}/cloud/waitlist`. The waitlist form is drawn only when that catalogue carries `"waitlist": true`. Empty (the default) = the landing shows no prices and no waitlist: it presents the project as open source and links to sign-in. Only used when `LANDING_HOST` is set. |
| `TURNSTILE_SITE_KEY` | web | Optional [Cloudflare Turnstile](https://developers.cloudflare.com/turnstile/) site key (public). With the secret key it puts a «managed» human check, shown only when Cloudflare needs the person, on the sign-in link form and on the landing's waitlist form. **Empty (the default) = no check, no third-party script and no call to Cloudflare**: an instance never depends on it. Both keys or none (with one alone the check is off and the log says so). The widget must list every hostname that serves those forms (the studio and `LANDING_HOST`). For local tries use Cloudflare's test keys: `1x00000000000000000000AA` with secret `1x0000000000000000000000000000000AA` (passes) or `2x0000000000000000000000000000000AA` (fails). |
| `TURNSTILE_SECRET_KEY` | web (and the plans service, for the waitlist) | Turnstile secret key; keep it in a Secret or `.env`. The web verifies the sign-in link form (`POST /api/auth/sign-in/magic-link`, token in `x-captcha-response`, visitor address from `CF-Connecting-IP` when present) and **refuses if Cloudflare cannot be reached**; the other sign-in methods keep working. The waitlist token is forwarded to the plans service, which verifies it. |
| `BLOG_SANITY_PROJECT_ID` | web | Optional Sanity project id (lowercase letters and digits) of a **public** dataset that holds the landing's blog. The web reads it with no credential from Sanity's API CDN and serves `/blog`, `/blog/<slug>`, `/blog/rss.xml` and the articles in `/sitemap.xml`; covers are cropped and re-encoded by Sanity's image CDN, never in the web pod. Only published articles dated now or earlier are shown. Empty or malformed (the default) = no blog: those paths are 404 and the landing shows no Blog link. Only used when `LANDING_HOST` is set. |
| `BLOG_SANITY_DATASET` | web | Dataset of that project. Default `production`. |
| `LANDING_AUDIO_URL` | web | Optional base the browser fetches the landing's sound from: a public URL, for example `https://media.example.com/landing`, or a path on the landing host, for example `/landing/audio`. It must serve `plano-1-1.<locale>.opus` and `plano-1-1.<locale>.m4a` (a finished 24 s mix per language; the audio is not part of this repository). Empty: the landing has no sound control. Nothing is requested until a visitor turns the sound on. |
| `LANDING_AUDIO_VOICE` | web | `false` while the mix served has no voice yet: the landing then draws no voice track. Default `true`. |
| `OWNER_EMAIL` | api, mcp, web | Only this address can claim an empty instance. If empty, the first user to sign in becomes the owner, so **set it on any instance reachable from the internet**. |
| `MAX_WORKSPACES` | api, mcp (and worker, which builds the same registry) | Optional whole number of 1 or more: the most workspaces this instance holds. It can only lower the edition's limit (Community already holds one, so it changes nothing there; an edition without a limit becomes capped). Empty = the edition's limit. Read when the extension registry is built (first use); a bad value makes that call fail, loudly. |
| `ALLOWED_EMAIL_DOMAINS` | web | Optional, comma separated (`example.com,example.org`). Users with these domains may sign in without an invitation. Open sign-up is off by default. |
| `TRUSTED_PROXIES` | web, api, mcp | Comma-separated CIDRs of the proxies in front of the instance (load balancer, gateway, Caddy). Empty = the private ranges (`10/8`, `172.16/12`, `192.168/16`, `100.64/10`, loopback, link-local, `fc00::/7`). The client address for rate limits is the first `X-Forwarded-For` hop from the right that is not one of these, so a forged header cannot pick its own bucket. |
| `WEB_ORIGIN` | api | Public origin of the web app (CORS and redirects). Same as `PUBLIC_URL` in compose. |

### Who gets a login, and rate limits

Sign-up is closed: before Better Auth writes a `user` row, the web app asks the API
(`POST /internal/auth/admission`, never forwarded by the public routes) whether the email may
get a login: the `OWNER_EMAIL` claiming an empty instance, an allowed domain, or a pending
invitation for that address. Anyone else is refused with "not allowed" and leaves no row; the
magic-link form mails only known or admissible addresses (and answers the same either way). The
API still checks membership on every request, and an invitation's token before the person joins.

Rate limits are in the apps, per process and in memory (no Redis; with N replicas the ceiling is
N times higher), so they work the same behind Caddy or a Kubernetes gateway:

- `/api/auth/*` (Better Auth, counted per address and path): 100 requests a minute, 10 a minute for sign-in
  starts, the magic link and One Tap, 20 for provider callbacks; the session read is not limited.
- `/oauth/*` (MCP): per address, 20 client registrations an hour, 60 authorizations, 120 token
  calls and 60 revocations a minute. There is no global bucket on purpose: claude.ai registers
  and refreshes from its own servers, and a flood from many addresses must not lock it out.
- Dynamic client registration stays open (claude.ai registers before anyone signs in). Clients
  that never got a grant are dropped after 7 days; at the cap of 1000, the oldest never-used
  clients older than 10 minutes make room, so a full table cannot block a real connection.

These stop floods and runaway clients, not a distributed attack: put a WAF or the gateway's own
rate limiting in front if the instance needs that.

### Sign-in providers

Configure only the providers you want. A provider with empty variables is disabled.

| Variable | Description |
| --- | --- |
| `GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET` | Google OAuth client. Redirect URI: `$BETTER_AUTH_URL/api/auth/callback/google`. |
| `GITHUB_CLIENT_ID`, `GITHUB_CLIENT_SECRET` | GitHub OAuth app. Redirect URI: `$BETTER_AUTH_URL/api/auth/callback/github`. |
| `OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET` | Generic OpenID Connect (Keycloak, Authentik, Okta, Entra ID). `OIDC_ISSUER` is the issuer URL that serves `/.well-known/openid-configuration`. |
| `SMTP_URL`, `SMTP_FROM` | Optional, **one mail configuration per instance**, read by `web`, `api`, `mcp` and `worker`. `SMTP_URL` (for example `smtps://user:pass@smtp.example.com:465`; `smtp://host:587` upgrades with STARTTLS when the server offers it; `smtp://host:1025` for a local catcher) enables magic-link sign-in **and** collaboration email (notifications for people who turned them on, and invitations). `SMTP_FROM` is the sender address. Empty `SMTP_URL` = no email at all: nothing is queued, the switches in Cuenta → Notificaciones stay off, invitations only show their link. The URL carries the password: keep it in a Secret or `.env`, never in a ConfigMap or on a command line (percent-encode special characters in the user and password). Credentials are never sent without TLS unless the host is `localhost`. See `docs/self-hosting.md` § Email. |

### Editions and extensions

| Variable | Used by | Description |
| --- | --- | --- |
| `LIGHTWAKE_EXTENSIONS` | api, mcp, worker | Optional, comma-separated importable modules that register edition extensions (`ee/`, Cloud). Empty = Community: one workspace, 5 editor seats (owners and editors; viewers and clients are free). See `docs/extension-points.md`. |
| `LIGHTWAKE_LICENSE` / `LIGHTWAKE_LICENSE_FILE` | api, mcp, worker | Enterprise (`ee/`) only: the signed licence token, or a file holding it. No valid licence = Community. See `ee/README.md`. |
| `LIGHTWAKE_AUDIT_JSONL`, `LIGHTWAKE_AUDIT_WEBHOOK_URL`, `LIGHTWAKE_AUDIT_WEBHOOK_SECRET` | api, mcp, worker | Enterprise audit export (`audit_export` feature): JSONL file and/or signed webhook. See `ee/README.md`. |

## Audit trail

Every instance keeps a platform audit trail (`audit_events`), apart from the project activity feed (`audit_log`): sign-ins and refusals, failures (5xx, jobs, AI calls, mail), and the changes the activity feed also records. It stores user ids, never email addresses; credentials are censored. The app roles can only add rows; the owner role reads and deletes them.

| Variable | Used by | Meaning |
| --- | --- | --- |
| `AUDIT_ENV` | web, api, mcp, worker | Label stored in every row: `pro`, `stg`, `dev` (default) or `selfhost`. |
| `AUDIT_RETENTION_DAYS` | worker | Days the rows are kept (default `90`, minimum `1`). The worker deletes older ones once a day, in batches of 5000, and writes one `audit.retention` row with the count. |

The product label is fixed (`lightwake`). Requests carry an `X-Request-ID` (a valid incoming one is kept, else one is made) that is echoed back and stored with the events of that request; the client address uses `TRUSTED_PROXIES`.

## Content Security Policy

The web app sends no `Content-Security-Policy` header. If your proxy adds one and Turnstile is on, allow
`https://challenges.cloudflare.com` in both `script-src` and `frame-src`.

## Legal documents (terms, privacy, cookies, legal notice)

The base ships **no legal text** and holds no data about whoever runs the instance (tax ID,
address, controller): that is yours to supply. The web app serves public pages at `/legal/<doc>`
from a directory you mount.

| Variable | Used by | Description |
| --- | --- | --- |
| `LEGAL_DIR` | web | Absolute path of a directory with the documents, as seen by the web container. Empty or unset = no legal pages and no links (every `/legal/*` is a 404). Read on each request, so changing a file needs no restart. |
| `CONTACT_EMAIL` | web | Address people write to about their account, shown by the account deletion dialog (Account › Profile) when something stands in the way, by the public help and by Account › Support on an instance without a support desk. Unset = no address is shown. |
| `SUPPORT_DESK` | web | `true` on an edition with a support desk (Cloud). Only the PUBLIC help reads it, to offer «My requests» and «Write to support» to someone not signed in yet (they go through sign-in and come back). Signed-in pages ask the API (`GET /v1/support`). Unset = the help shows `CONTACT_EMAIL`. |

Files are `<LEGAL_DIR>/<doc>.<locale>.md`: `doc` in lowercase letters and digits with single
hyphens (`terminos`, `privacidad`, `cookies`, `aviso-legal`) and `locale` `es` or `en`. The page
answers in the visitor's language (the language cookie, then `Accept-Language`) and falls back to
the other language when that file is missing, with a notice. A name that does not match the
pattern, or has no file, is a real 404. The title of the page and of the footer link is, in this
order: the `title:` of an optional front matter (`---` block at the top), a first line `# Title`
(removed from the body so it is not repeated), or the file name with hyphens as spaces. The body is
Markdown rendered without raw HTML; links are checked and external ones open without opener or
referrer. Files over 512 KiB are ignored.

The documents that exist are linked in a discreet footer of the sign-in page and of Settings. With
Docker Compose, mount the directory read-only and point the variable at it, for example in a
`compose.override.yml`:

```yaml
services:
  web:
    environment:
      LEGAL_DIR: /etc/lightwake/legal
    volumes:
      - ./legal:/etc/lightwake/legal:ro
```

On Kubernetes a ConfigMap mounted as a directory works as is (its files are symlinks, which are read).

## Storage

| Variable | Used by | Description |
| --- | --- | --- |
| `STORAGE_BACKEND` | api, worker | `local` (a folder, the default everywhere: compose mounts a volume, Kubernetes a shared claim) or `gcs` (Google Cloud Storage). |
| `STORAGE_LOCAL_PATH` | api, worker | Folder for `local`. Compose mounts the `storage_data` volume there; Kubernetes uses the shared `lightwake-storage` claim. Include it in backups. |
| `GCS_BUCKET` | api, worker, compose | Bucket name for `gcs`, one per environment (for example `my-lightwake-media-dev`). |
| `GCS_ENDPOINT` | api, worker | Emulator URL (for example `http://127.0.0.1:4443`). Leave empty for the real service. Disables authentication. |
| `GOOGLE_APPLICATION_CREDENTIALS` | api, worker | Standard Google variable: path of a service account key file. On-prem fallback only; on GKE use Workload Identity and leave it unset. Never logged, never in git or a ConfigMap. |

### Worker memory

Image renditions (libvips + AVIF/WebP + SSIMULACRA2) and the client dossier PDF are the only heavy
jobs of the worker. These variables keep its memory flat; `scripts/bench_worker_memory.py` measures them.

| Variable | Used by | Description |
| --- | --- | --- |
| `ISOLATE_RENDERS` | worker | Default `true`: image renditions and the dossier PDF run in a short-lived child process, so the memory of a big job returns to the system when it ends (and the worker's own process stays small). `false` runs them in the worker's process (laptops, debugging). A child killed for memory or past the timeout is an ordinary failure: the job is retried. |
| `ISOLATED_JOB_TIMEOUT_S` | worker | Default `600`. A child that runs longer is killed. Must be below `STALE_AFTER_S` (900), after which a running job is claimed again. |
| `VIPS_CONCURRENCY` | worker | Default `2` (1 to 16). Threads libvips uses per image operation, which also bound the AVIF encoder's. Each thread holds its own buffers: more threads are faster and use more memory. The AVIF bytes depend on it (the quality search still meets the SSIMULACRA2 target). |

The worker image preloads jemalloc (`LD_PRELOAD`, `MALLOC_CONF`), which hands freed pages back to the kernel;
unset `LD_PRELOAD` to fall back to glibc's malloc.

### Google Cloud Storage

Objects are content-addressed: the key is `{workspace_id}/{sha256[:2]}/{sha256}{.ext}`, so the same
bytes are stored once per workspace, and the server never accepts a key from a client.
The backend talks to the bucket with [obstore](https://github.com/developmentseed/obstore) (MIT/Apache-2.0)
and only ever uses Application Default Credentials; there is no credential setting of our own.

- **Local development against the real dev bucket**: `gcloud auth application-default login`, then
  `STORAGE_BACKEND=gcs` and `GCS_BUCKET=my-lightwake-media-dev`. Re-run the login when the
  token expires (`invalid_rapt` errors).
- **GKE**: Workload Identity, no keys. Annotate the pods' Kubernetes ServiceAccount with
  `iam.gke.io/gcp-service-account=<gsa>@<project>.iam.gserviceaccount.com`, allow it with
  `roles/iam.workloadIdentityUser` on the GSA, and grant the GSA `roles/storage.objectAdmin` on the
  bucket.
- **On-prem or self-hosted with GCP**: mount a service account key file and point the standard
  `GOOGLE_APPLICATION_CREDENTIALS` at it. Without GCP, keep `local`.
- **Presigned URLs** (V4, up to 7 days): signing needs a service account key or Workload Identity
  through IAM `signBlob`, which requires `roles/iam.serviceAccountTokenCreator` granted to the GSA on
  itself. User ADC (`gcloud auth application-default login`) cannot sign. When signing is
  unavailable, `presigned_get` raises `PresignUnavailableError` (a `DomainError`, code
  `presign_unavailable`) and callers stream through the API (`/v1/assets/{id}`). Nothing uses
  presigned URLs yet.
- **Emulator** (`docker compose up fake-gcs-server`, port 4443): used by the storage tests with
  `TEST_GCS_ENDPOINT=http://127.0.0.1:4443`. They start the container themselves when docker is
  available, skip when it is not, and fail under `CI`. fake-gcs-server does not implement the XML
  upload API that obstore uses, so the app cannot write to it directly; the tests put a small
  forwarding shim in front of it.

Uploads accept only images (png, jpeg, webp), audio (wav, mpeg, mp4, aac, flac), video (mp4,
quicktime), PDF, JSON and plain text; anything else (HTML, SVG...) is refused. Files are served
with `nosniff` and a sandbox policy, and as downloads unless they are images, audio or video.

## Live collaboration (WebSocket)

The project pages open one WebSocket per project, `GET /api/v1/projects/<slug>/live` (ADR-038 §3):
who else is in the project, their cursors on the canvas, and a short message each time somebody (or
the MCP, the worker, an accepted proposal) changes something. Nothing about it needs configuring on
a single-server install; these are the knobs.

After a reconnection the page asks `GET /api/v1/projects/<slug>/changes?since=<ISO time>` (the
server clock, taken from the `t` of `hello` and `ping`) for the count, live kinds and people of what
others changed meanwhile, read from the audit trail: that is the «Reconnected · 3 new changes» badge.

| Variable | Used by | Description |
| --- | --- | --- |
| `LIVE_ENABLED` | api | Default `true`. `false` turns the socket off (it answers 4404) and nothing listens to Postgres; pages then only refresh on reload. |
| `LIVE_ORIGINS` | api | Extra origins allowed to open the socket, comma separated. `WEB_ORIGIN` always is. A browser sends `Origin` on every WebSocket, and anything else is refused at the handshake, so a page of another site cannot use a visitor's cookie. |
| `LIVE_HEARTBEAT_S` | api | Default `25`. The server sends a JSON ping this often; a pong (or any message) keeps the socket alive. It is below the 30 s idle timeout common in load balancers and far below Envoy's default, so no proxy setting is needed. |
| `LIVE_IDLE_TIMEOUT_S` | api | Default `70`. A socket that sent nothing for this long is closed as dead (the client reconnects and refetches). |
| `LIVE_MAX_MESSAGE_BYTES` | api | Default `8192`. A bigger client message closes the socket (1009). |
| `LIVE_SESSION_RECHECK_S` | api | Default `60`. An open socket re-reads its session from the database this often (the 15 s actor cache is bypassed); a sign-out, an expiry, a revocation from another device or a move to another workspace closes it with 4401. A database error is retried on the next tick, never taken as a verdict. |
| `LIVE_MAX_SOCKETS_PER_USER` | api | Default `16`. Sockets one person may hold open in one API process across projects; the next one is closed with 4429 before it joins the room. |
| `LIVE_MAX_MESSAGES_PER_S` | api | Default `50`. Inbound messages per second a peer may sustain (token bucket); beyond it the socket is closed with 1008. A normal client sends about 10 presence updates a second at most. |
| `LIVE_MESSAGE_BURST` | api | Default `100`. How many messages a peer may send at once before the rate above applies. |
| `LIVE_PRESENCE_FANOUT` | api | Default `true`. Share cursors between API replicas through `NOTIFY lightwake_presence`. With `false`, people on different replicas do not see each other's cursors (data events always reach every replica). |

How it fits together:

- **Events** are written by the services inside the transaction with `pg_notify('lightwake_live', ...)`,
  so they leave at commit and never on rollback, whoever wrote (web, MCP, worker). The payload is the
  kind of change and the ids only, never content. **NOTIFY is not scoped by row-level security**: the
  socket authorises each person when it joins (the same `get_project` check as every other route) and
  the hub only forwards an event to the room of the workspace and the project it names.
- **Every API process** (a pod, or a Granian worker with `--workers N`) keeps one LISTEN connection
  with the app role and fans events out to the sockets joined to it. Presence lives in memory only.
  `DATABASE_URL` must therefore reach Postgres through a session-level connection (like the
  worker's `LISTEN lightwake_jobs`), not through a transaction-mode pooler, which cannot LISTEN: the
  hub would retry in the background and the pages would fall back to refreshing on reload.
- **Closing sockets**: a rolling update closes them with 1001 (the client reconnects with backoff and
  refetches). Losing access closes them with 4403 through `NOTIFY` (`lightwake_domain.live.emit_access_revoked`
  reaches `hub.revoke` in every process).
- **Close codes** the browser treats as final (no retry): 4401 not signed in, 4403 may not see the
  project, 4404 no such project.

### Routing

The socket is an ordinary upgrade on the `/api/v1` rule, so no extra route is needed:

- **Gateway API / Istio** (`deploy/kustomize/overlays/pro/httproute.yaml`): the `PathPrefix /api/v1`
  rule rewrites to `/v1` and Envoy upgrades `Connection: Upgrade` requests by default. The rule sets
  no `timeouts`, so no request timeout cuts a long-lived socket; the 25 s heartbeat is traffic in both
  directions, which is what an idle timeout looks at.
- **Caddy** (`deploy/Caddyfile`): `reverse_proxy` proxies WebSocket as it is.
- **Granian**: WebSocket handling is on by default (`--ws`); the image runs one worker per pod,
  which is enough (with several, each worker is another LISTEN connection and presence still crosses
  them through `NOTIFY`).
- **`astro dev`**: `/api/v1/*` there is a fetch proxy that cannot upgrade, so `astro.config.ts` hands
  the one socket path to Vite's proxy (target `API_URL`). The browser opens the socket on the page's
  own origin in every environment.

**Checking it after a deploy** (not verified from this repository: it needs the cluster): open a
project in two browsers, see the other person's avatar, then leave both idle for ten minutes and move
a canvas node in one; it must appear in the other without a reload. `websocat -H 'Cookie: ...' -H 'Origin: https://<host>' wss://<host>/api/v1/projects/<slug>/live`
should print a `hello` message and then a `ping` every 25 s. If an intermediary still cut idle
sockets, lower `LIVE_HEARTBEAT_S`; the alternative in the ADR (SSE plus POST) is not needed unless
the upgrade itself is refused.

## Snapshots

| Variable | Used by | Description |
| --- | --- | --- |
| `AUTO_SNAPSHOTS_KEEP` | api, mcp | Automatic snapshots (label starts with `auto:`, taken before a delete) kept per project; the oldest are pruned in the same transaction. Default `20`, minimum `1`. Manual snapshots are never pruned (ADR-036). |

## Reference search

| Variable | Used by | Description |
| --- | --- | --- |
| `REFERENCES_NETWORK_ENABLED` | api, mcp | `false` (default): the visual reference search answers `offline` for Wikimedia, Pexels and Unsplash and nothing leaves the instance; the workspace's own library always searches. `true` lets the web app and the MCP tools (`search_references`, `save_reference_result`) reach them. Pexels and Unsplash also need the workspace's key (ADR-026). |
| `REFERENCES_USER_AGENT` | api, mcp | User-Agent of those requests. Wikimedia asks for a contact: a public instance should set its own. |

## AI calls

| Variable | Used by | Description |
| --- | --- | --- |
| `AI_NETWORK_ENABLED` | api | `false` (default) means no request ever reaches an AI provider. |
| `AI_BACKEND` | api, worker, mcp | `keys` (default): Claude and Gemini with the per-workspace API keys (ADR-024). `vertex`: Gemini only, through Google Vertex AI with the pods' federated identity (`GOOGLE_APPLICATION_CREDENTIALS` pointing to an `external_account` file), no keys; Claude is not used and Claude/Gemini keys are refused (409 `vertex_managed`). `litellm`: Gemini through the team's LiteLLM gateway, Lyria and frames through its Vertex pass-through and native routes, with its virtual key, no workspace keys; same restrictions as `vertex`. ADR-033 and its 2026-11-26 amendment. The assistant (chat specialists and the canvas bar) runs on Pydantic AI in every backend (ADR-040): OpenAI format through the gateway for `litellm`, Pydantic AI's Google provider for `vertex`, its Anthropic provider with the workspace key for `keys`. |
| `VERTEX_PROJECT` | api, worker, mcp | GCP project that serves and bills Vertex AI. Required when `AI_BACKEND=vertex`. |
| `VERTEX_LOCATION` | api, worker, mcp | Vertex location. Default `global`; a region such as `europe-west4` uses its regional host. |
| `LITELLM_BASE_URL` | api, worker, mcp | Gateway base URL (e.g. `http://litellm:4000`). Required when `AI_BACKEND=litellm`. |
| `LITELLM_API_KEY` | api, worker, mcp | Virtual key of the gateway: `Authorization: Bearer` on the assistant's OpenAI route (`/v1/chat/completions`), `x-litellm-api-key` on the native routes. Required when `AI_BACKEND=litellm`. Secret only (`lightwake-litellm`), never a ConfigMap. |
| `LITELLM_MODEL_PREFIX` | api, worker, mcp | Prepended to our model ids: the assistant's model name in the OpenAI route and the native Gemini route. Default `vertex_ai/` (the gateway registers `vertex_ai/gemini-4-argon`, etc.). |
| `LENS_TRACING_ENABLED` | api, worker | `false` (default). `true` sends the assistant's OpenTelemetry traces to Lens through the gateway (`{LITELLM_BASE_URL}/v1/traces`, `Authorization: Bearer` with `LITELLM_API_KEY`). Only active with `AI_BACKEND=litellm`. Export is asynchronous and never fails a turn; a failure is logged once. ADR-040 addendum. |
| `OTEL_EXPORTER_OTLP_ENDPOINT` | api | Empty (default) = off. Set (e.g. `http://alloy.monitoring:4318`) to export one OpenTelemetry span per HTTP request (method, route, status, duration; never bodies, headers or query strings) over OTLP/HTTP to your own collector. Health checks and the live WebSocket are excluded; sample in the collector. Separate from the Lens tracing: assistant spans never go here. `OTEL_SERVICE_NAME` (default `lightwake-api`) and the other standard `OTEL_EXPORTER_OTLP_*` variables apply; `OTEL_SDK_DISABLED=true` turns it off. |
| `LENS_INCLUDE_CONTENT` | api | `true` (default when tracing is on): the traces carry the prompts, the data the read tools return (project content) and the replies, to the owner's own Lens. `false`: ids, model names, token counts and timings only. Ids are project, person and thread, never an email or a name. |
| `LENS_UI_URL` | api | Base URL of the Lens web UI (for example `https://llm.example.com`). Empty (default): no link. Set, the workspace owner (only) gets `lens_url` on each assistant answer that has a `trace_id`: `{LENS_UI_URL}/lens/ui/?trace=<trace id>`. |
| `LITELLM_MANAGED_PROMPTS` | api | `false` (default): every request carries its code prompt. `true`: the chat specialists, the whole-board run, the brief organizer and the canvas bar name a prompt managed in LiteLLM (`prompt_id`, `prompt_variables`, pinned `prompt_version`) and send **no** system text. LiteLLM gives no error for an unknown prompt id or version (the request runs without the ADR-025 rules), so this is an explicit switch, never an automatic fallback: switch it on only after `deploy/litellm/check_prompts.py` passes, and off to return to the code prompts. A canvas-bar call whose variables would split the message uses the code prompt. ADR-040 addendum. |
| `LITELLM_PROMPTS` | api | JSON, path to prompt id, merged over the built-in names (`director` is `lightwake-director`, ...). `id@N` pins version N (recommended: a UI edit then changes nothing silently). Paths: `writer`, `writer_from_sentence`, `director`, `location_scout`, `art_director`, `sound_editor`, `first_ad`, `brief`, `canvas`. |
| `LITELLM_GUARDRAILS` | api | JSON, path to the guardrails asked for on every request of that path (`"guardrails": [...]` in the body), e.g. `{"brief": ["lightwake-pii-contact"]}`. Empty (default): none beyond what the gateway applies by tag. The guardrail must exist in LiteLLM (an unknown name is an error there). |
| `LITELLM_MCP_URL` | api | LiteLLM's MCP gateway (Streamable HTTP, `Authorization: Bearer` with the key). Default `{LITELLM_BASE_URL}/mcp/`. |
| `LITELLM_MCP_TOOLS` | api | JSON, path to the MCP tools that path may use: `{"director": ["server/tool"]}` (LiteLLM names a tool `server-tool`) or `server/*`. Default empty: nothing is exposed and no connection is made. Only tools that declare `readOnlyHint: true` are ever offered, even when named (ADR-025: what writes must be a proposal), their results come back fenced as untrusted data, and a dead or empty MCP gateway never fails a turn. Chat paths only (never the one-shot runs). |
| `LITELLM_ELEVENLABS_VOICE` | api | `true`: the gateway also serves ElevenLabs text to speech (ADR-053), as `elevenlabs/<model>` entries for `eleven_multilingual_v2`, `eleven_v3` and `eleven_v4` with the instance's ElevenLabs key and a pinned `input_cost_per_character`. Voice then needs no workspace key (the workspace's virtual key pays and the gateway reports the cost); music and sound effects keep the workspace key. Default `false`; only with `AI_BACKEND=litellm`. |
| `LENS_FEEDBACK_URL` | api | The LiteLLM **backend** (admin) service, where Lens takes feedback (`PUT {url}/lens/feedback`), e.g. `http://litellm-backend:4001`; not the gateway's. The virtual key must be allowed that route (`allowed_routes`). Empty (default): the thumbs stays on the answer and is not forwarded. Forwarding is in the background (never blocks the request) and its outcome is kept on the answer (`feedback_lens_status`: `sent`, `failed`, `skipped`). |
| `ENVIRONMENT` | api, mcp, worker | `pro` or `stg`; the trace resource's `deployment.environment`. Empty (default) omits it. Anything but empty, `dev`, `local` or `test` also makes the start-up check `SECRETS_KEY` strictly. |
| `GEMINI_MODEL_ASSISTANT` | api | Gemini model for the canvas assistant and the specialists other than the writer, and for the key test. Default `gemini-4-argon`. |
| `GEMINI_MODEL_WRITER` | api | Gemini model for the writer specialist (including «from a sentence»). Default `gemini-4-argon`. |
| `GEMINI_MODEL_RESEARCH` | api, worker, mcp | Gemini model for the gear spec search (Google Search grounding), also used to price its estimate. Default `gemini-4-argon`. |
| `WEATHER_NETWORK_ENABLED` | api, worker | `false` (default) means no request ever reaches the weather provider; see Weather forecast below. |
| `TIDES_NETWORK_ENABLED` | api, worker | `false` (default) means no request ever reaches the tide service; see Tides below. |
| `GEAR_PHOTO_NETWORK_ENABLED` | api, worker | `false` (default): a pasted link to a gear photo is refused. On, the worker downloads it (http/https, public addresses only, redirects re-checked, size capped at the upload limit) and keeps it only if the bytes decode as a PNG, JPEG or WebP image. |
| `DRONES_NETWORK_ENABLED` | api | `false` (default): no workspace's Aerset key leaves the instance, even with the `aerset` integration switched on. On, the drone briefing of a location is asked to Aerset from the server, with the location's coordinates and a date only (ADR-047). Each answer spends one briefing of that studio's Aerset allowance, so answers are kept per workspace for 6 hours. |
| `AERSET_BASE_URL` | api | `https://api.aerset.com`. Aerset's API host. Instance config, never per workspace. |
| `AERSET_BRIEF_URL` | web | Unset (default): the instance takes no brief from Aerset and `/nuevo/brief` is a 404. Set to Aerset's API address (`https://…`; plain `http` only for localhost and `*.svc.cluster.local`): the page redeems, from the server, the opaque code Aerset's «Pensar ideas en Lightwake» button sends, shows it for confirmation and creates the project only after that (aerset#615). The address is instance config on purpose: a link can never point the server somewhere else. |
| `DOWNLOAD_ALLOWED_HOSTS` | worker | JSON per provider, for example `{"gemini": ["storage.example.com"], "elevenlabs": ["*.cdn.example.com"]}`. The worker only downloads a provider's result from these hosts, over https, to public addresses (private, loopback and link-local addresses are refused after DNS resolution), following at most 3 redirects, each checked again. Empty (default) refuses every download. |

With `AI_BACKEND=litellm`, the assistant calls `{LITELLM_BASE_URL}/v1/chat/completions` with the model `{LITELLM_MODEL_PREFIX}{model}` (for example `vertex_ai/gemini-4-argon`) through Pydantic AI; each request carries the person id as `user` and `metadata` with `project_id`, `specialist`, `person_id` and `tags` (`lightwake`, `specialist:<id>`), never an email or a name, so LiteLLM and Lens can filter by them. The OpenAI client never retries by itself (a retry would be an uncounted charge). A guardrail of the gateway that refuses a message (HTTP 400 naming the guardrail) reaches the chat as the `guardrail_blocked` error event, with its text in both catalogues; the request is refused before a model runs, so the message slot is given back unless tokens were counted. The other Gemini calls (key test, spec search with Google Search grounding, frames) go to `{LITELLM_BASE_URL}/v1beta/models/{LITELLM_MODEL_PREFIX}{model}:{method}` (the gateway's model config decides project and location), and `VERTEX_PROJECT` and `VERTEX_LOCATION` only route Lyria through the Vertex pass-through (`VERTEX_MUSIC_LOCATION` is ignored). Every model in use (`GEMINI_MODEL_*`, the frame image model `gemini-nano-banana-3`, served only on `global`, `lyria-002`) must be registered in LiteLLM and allowed for the key; if the gateway refuses Lyria, music generation fails with a clear error.

Heavy camera media (RAW, proxies) never goes to storage: it stays on the machine running
`lightwake-local` (ADR-010).

## MCP and secrets

| Variable | Used by | Description |
| --- | --- | --- |
| `MCP_API_KEY` | mcp | Long-lived key for agents and Claude Code (`Authorization: Bearer ...`). Generate with `openssl rand -base64 32`. Interactive clients use OAuth instead. |
| `MCP_JWT_SECRET` | mcp, api | HS256 key that signs the OAuth access tokens, at least 32 bytes: `openssl rand -base64 32`. **Required by `deploy/compose.yml`** (the stack refuses it empty or weak); outside that stack, unset = OAuth is off (the API key still works). There is no default. Rotating it signs every connector out. The API reads the same key to verify the capture tokens of the clipper and the mobile app (ADR-044). Env only, never on a command line. |
| `MCP_PUBLIC_URL` | mcp, api | Public origin of the instance, no path (compose sets it from `PUBLIC_URL`). Issuer of the tokens and base of `/oauth/*`; must be https. |
| `OAUTH_NATIVE_SCHEMES` | mcp | Comma separated private-use URI schemes a native app may use as its OAuth redirect (RFC 8252), e.g. `lightwake` for the mobile capture app. Empty (default) = only `https` and loopback redirects. |
| `OAUTH_KNOWN_REDIRECT_ORIGINS` | mcp | Comma separated exact origins the consent screen shows as a known return address (display only: what a client may use is its registered redirect URI). Default `https://claude.ai,https://claude.com`. Loopback and the Lightwake app's address always count; any other address is shown with a warning. A browser extension (the clipper) needs its exact `https://<extension id>.chromiumapp.org`. |
| `MCP_ACCESS_TOKEN_TTL` | mcp | Access token lifetime in seconds. Default 900. Refresh tokens last 30 days and rotate on every use. |
| `WEB_SIGNIN_PATH` | mcp | Where the consent screen sends people who are not signed in. Default `/entrar`. |
| `SECRETS_KEY` | api, mcp, worker | Encrypts the provider API keys stored per workspace (ADR-024). Random, `openssl rand -base64 48`; at least 32 characters. With `ENVIRONMENT` set to anything but `dev`, `local` or `test`, an empty, short or sample value stops the start-up (in development it is a warning). **Losing it makes stored provider keys unreadable**; back it up with the database. |
| `SECRETS_KEY_PREVIOUS` | api, mcp, worker | Only while rotating `SECRETS_KEY`: the value it replaces. Stored keys under it stay readable; new ones always use `SECRETS_KEY`. Run `python -m lightwake_api.scripts.rotate_secrets_key` (idempotent) to re-encrypt what is stored, then remove it. |

**Rotating `SECRETS_KEY` safely.** Deploy `SECRETS_KEY_PREVIOUS` (the current value) to every pod first (api, mcp and worker, in the deployment overlay too), wait until no old pod is left, and only then change `SECRETS_KEY` to the new value. Changing both in one step lets a pod that still runs the old configuration fail to read what a pod with the new one has stored. Then run the re-encrypt command and remove `SECRETS_KEY_PREVIOUS`.

### Connecting claude.ai or Claude Desktop

With `MCP_JWT_SECRET` set, the MCP serves an OAuth 2.1 server on the same origin as the web app
(`/oauth/*` and `/.well-known/oauth-*`, routed by the Caddyfile). In claude.ai open Settings,
Connectors, Add custom connector, and enter `https://<your host>/mcp`. Claude registers itself,
sends you to the sign-in of the web app if you are not signed in, and shows a consent screen with
the scopes: `lightwake:read` (viewer), `lightwake:write` (editor) and `lightwake:admin` (owner). What a
connector can do is capped by your role at all times. Agents and Claude Code keep using
`MCP_API_KEY`.

## Weather forecast

The shoot forecast comes from one provider, picked with `WEATHER_PROVIDER`. Both give data under
CC BY 4.0, so the interface and the guide credit the provider of each forecast they show. Nothing
leaves the instance unless `WEATHER_NETWORK_ENABLED` is on: with it off the answer is `offline`,
honestly. Settings → Integraciones lists both, marks the one in use as served by the instance and
the other as not used, and «Probar conexión» asks one forecast from the one in use (a success is
reused until the forecast's `Expires`, so pressing again does not ask the provider again).

**MET Norway** (`metno`, the default): [Locationforecast 2.0](https://api.met.no/weatherapi/locationforecast/2.0/documentation)
from the Norwegian Meteorological Institute. It is free, also for commercial use, under CC BY 4.0
and NLOD ([licence](https://api.met.no/doc/License)). Its [terms of service](https://docs.api.met.no/doc/TermsOfService)
ask every client to name itself: set `WEATHER_USER_AGENT` to your instance's name and a contact
that is not a person's private address (a site or a repository URL), for example
`MyStudio/1.0 (+https://studio.example)`. A missing or generic agent gets `403`, and repeated
abuse gets the instance blocked. They also limit traffic (under 20 requests a second) and ask
clients not to repeat a request before its `Expires`: a cell fetched less than an hour ago is
never asked again, whatever the workspace's cache settings. Read
them before switching the network on. Hourly steps cover about the first 60 hours, then 6-hour
steps reach about nine days. A 6-hour step is shown as low confidence and never split into hours.
MET Norway gives no visibility and no sunrise or sunset, and outside the Nordic area no gusts and
no chance of rain: those show as unknown.

**Open-Meteo** (`openmeteo`): [Open-Meteo](https://open-meteo.com) (hourly temperature, rain
probability and amount, total/low/mid/high cloud, wind and gusts, visibility, weather code, 16
days). Its free endpoint is for **non-commercial use** only, and its terms count any site or app
with subscriptions or ads as commercial. An instance that sells plans needs one of its API plans:
set `WEATHER_BASE_URL` to `https://customer-api.open-meteo.com/v1/forecast` and put the key in
`WEATHER_API_KEY` (a Secret, never a ConfigMap). An instance that set either of those before MET
Norway existed keeps Open-Meteo when `WEATHER_PROVIDER` is unset, so an upgrade never changes its
source.

| Variable | Used by | Description |
| --- | --- | --- |
| `WEATHER_NETWORK_ENABLED` | api, worker | `false` by default (dev and tests never call the provider). |
| `WEATHER_PROVIDER` | api, worker | `metno` or `openmeteo`. Unset: MET Norway, or Open-Meteo when `WEATHER_BASE_URL` or `WEATHER_API_KEY` is set. |
| `WEATHER_USER_AGENT` | api, worker | How the instance names itself to the provider (MET Norway requires it). Default names a self-hosted Lightwake. |
| `WEATHER_BASE_URL` | api, worker | Optional; the provider's own host when unset. A commercial Open-Meteo plan uses its customer host. |
| `WEATHER_API_KEY` | api, worker | Optional; Open-Meteo's commercial key, sent as `apikey`. Never sent to MET Norway. |

Forecasts are cached per ~1 km grid cell in the instance-level `weather_cache` table (UNLOGGED:
recomputable, no workspace data). Fresher than 3 h is served without asking again; older than 6 h
is shown as out of date. The 3 h and 6 h, and every warning threshold (rain, wind and gusts for
drones, wind for sound, visibility, cloud, cold and heat), are generic defaults overridable per
workspace under `workspaces.settings -> 'weather_thresholds'` (keys of `lightwake_domain.weather.Thresholds`,
for example `{"weather_thresholds": {"gust_limit_ms": 15}}`; Settings, weather section). Days 8 to 15 ahead are marked low confidence;
from day 16 on there is «no forecast yet», never an extrapolation.

**Keeping forecasts warm.** The app has no cron. The `refresh_weather` job refetches the cells of
projects shooting within the provider's horizon; it is enqueued by `POST /v1/weather/refresh` (editor role;
body `{}` for the whole workspace or `{"project": "<slug>"}`). Schedule that call outside the app,
about every 3 hours, for example from a Kubernetes CronJob or `cron` with the instance's key:

```
0 */3 * * *  curl -fsS -X POST https://your-host/api/v1/weather/refresh -H 'Authorization: Bearer <key>' -d '{}' -H 'content-type: application/json'
```

Without it the forecast is still fetched on demand when a page asks for it and the cache is stale.

## Workspace settings that decide who may spend and who sees what (ADR-038)

These are not environment variables: they live in the workspace (Settings, or `PUT /v1/settings/...`)
and only the owner changes them.

| Section | Key in `workspaces.settings` | Meaning |
| --- | --- | --- |
| `spend_policy` | `spend_policy` | `{"policy": "owner_only" \| "per_user_cap" \| "open", "per_user_daily_usd": 5, "assistant_per_user_daily": 20}`. **Unset means automatic: `owner_only` when the workspace has more than one member, `open` when it has one** (a solo workspace behaves as it always did). `owner_only`: only the owner approves a generation or a batch and talks to the assistant. `per_user_cap`: everyone may, up to `per_user_daily_usd` a day (generations approved plus assistant cost, UTC day, the same person on the web and on the MCP) and `assistant_per_user_daily` assistant messages a day; set at least one. The owner is never limited by it, and the monthly cap (`monthly_cap_usd`) still applies to everyone. |

Refusals: `403 spend_owner_only` and `402 spend_user_cap` (MCP: `forbidden`/`budget` style
`spend_owner_only: ...`, `spend_user_cap: ...`); the web shows them in Spanish and English.

Who sees a project is not a setting but data: the owner of the workspace sees every project; anyone
else sees only the projects they are on (directly or through a team), with a role per project.
`GET /v1/projects/{ref}/members` says who has it; the owner manages teams and members with
`/v1/teams`, `/v1/projects/{ref}/members` and `POST /v1/invitations` (`team_id`, `project_id`,
`project_role`).

## Compose-only variables

| Variable | Description |
| --- | --- |
| `PUBLIC_HOST` | Hostname Caddy serves and gets a certificate for. |
| `PUBLIC_URL` | Full public URL (`https://` + host). Feeds `WEB_ORIGIN` and `BETTER_AUTH_URL`. |
| `ACME_EMAIL` | Contact email for Let's Encrypt. |
| `LIGHTWAKE_REGISTRY` | Registry namespace of the images (default `docker.io/mcolladodev`), or the prefix of images you built yourself. |
| `LIGHTWAKE_API_TAG`, `LIGHTWAKE_MCP_TAG`, `LIGHTWAKE_WORKER_TAG`, `LIGHTWAKE_WEB_TAG` | Image tag of each service (they are versioned separately; the defaults are the latest stable versions). Pin by digest with `<tag>@sha256:<digest>`. |

## Local development

`.env.example` at the repository root has development defaults (`DEV_AUTH_BYPASS=true`, local ports
5440 and 9100). `deploy/.env.example` is the template for self-hosting.

## Session caches

The API and the MCP server cache a resolved session for 15 seconds per process (down from 60),
so revoking a session (sign-out, removing a member's access) takes at most that long to take
effect on a running instance.

## Tides

Tides are the **official predictions of the Instituto Hidrográfico de la Marina (IHM)**, read from
its public, keyless `getmarea` service (`https://ideihm.covam.es/api-ihm/getmarea`, ADR-037):
the predicted high and low waters of a Spanish port for one day, with their heights. They are a
**table prediction for a port**, not a measurement and not the sea at the exact place: every
answer says so and carries the attribution «© Instituto Hidrográfico de la Marina».

A location uses its `tide_station` (the IHM port id, code or name, for example `Puerto Norte`) or,
without one, the nearest IHM port when it is within 25 km; farther than that there is no figure.
Without a port, without the network or with the provider down, the answer is «compruébalo».
Times are shown in the location's own IANA time zone (never a fixed offset), so a clock-change
day is right; the state at a shot's time (rising or falling, approximate height) is interpolated
between the two surrounding extremes. Heights are metres above the port's table datum, not mean
sea level.

| Variable | Used by | Description |
| --- | --- | --- |
| `TIDES_NETWORK_ENABLED` | api, worker | `false` by default (dev and tests never call the service). The API fills the cache when it builds a day plan; the worker's `refresh_weather` job also warms it for the next shoot days. The MCP and the guide only read the cache. |
| `TIDES_BASE_URL` | api, worker | Default `https://ideihm.covam.es/api-ihm/getmarea`. |
| `TIDES_USER_AGENT` | api, worker | Default `lightwake/0.1 (self-hosted tide lookup)`; a public instance should put a contact in it. |

Predictions are cached per port and UTC day in the instance-level `tide_cache` table (UNLOGGED:
recomputable, no workspace data) for 30 days, and the list of ports with them. The workspace
setting `tides.provider` (Settings, tides section) is empty for the instance's source, `ihm` to
name it, and any other value turns tides off for that workspace.

### Per-environment configuration on the owner's instance

With Argo CD and a GitOps repository, `deploy/gitops-sync.sh` vendors a copy of this repository's `overlays/pro` into it, and that copy is **shared by every environment built on it** (for example stg and pro). Anything written in the vendored overlay therefore changes all of them. The rule: the vendored overlay holds only what is common and unlikely to be tried first; what differs, or must be proven on stg before pro, is set in each environment's own hand-written overlay with a `configMapGenerator` `behavior: merge` on `lightwake-config`. The LiteLLM switches above are set there, per environment. Instance values (hosts, registry, project) live in a hand-written Component of the GitOps repository (`<APP_DIR>/instance/`), which `deploy/gitops-sync.sh` includes in the thin overlay and never overwrites. Secrets are per environment as well: each one has its own virtual key, delivered by an ExternalSecret.
