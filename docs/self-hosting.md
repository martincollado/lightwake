# Self-hosting

A small server (2 vCPU, 4 GB RAM) is enough for a team. You need Docker with the Compose plugin
(v2.24 or newer), a DNS name pointing at the server, and ports 80 and 443 open.

This stack runs one instance for one team: one PostgreSQL, one object store and the four services
behind Caddy. It starts with a single workspace (ADR-002) and has no billing, plans or quotas: it is
the Community edition (AGPL-3.0, ADR-046). You bring your own domain, mail server and AI provider keys.

Status of this guide: every step marked **verified** was run end to end by
`scripts/smoke_deploy.sh` (see [Smoke test](#smoke-test)), on a throwaway stack, over plain HTTP
on one loopback origin. Steps marked **unverified** have not been run.

## 1. Images

The stack pulls signed Community images from Docker Hub: `docker.io/martincollado/lightwake-api`,
`-mcp`, `-worker` and `-web` (the namespace is the `LIGHTWAKE_REGISTRY` variable). The services are
versioned separately, so each has its own tag variable (`LIGHTWAKE_API_TAG`, `LIGHTWAKE_MCP_TAG`,
`LIGHTWAKE_WORKER_TAG`, `LIGHTWAKE_WEB_TAG`); `compose.yml` carries the latest stable version of
each as the default. To pin exactly what you run, use `tag@sha256:<digest>`. Verification of the
signature and the six-step quick start are in [deploy/README.md](../deploy/README.md). The first
publication has not happened yet (**unverified** until then): until it does, build the images.

To run images you built yourself (verified; the build context must be the repository root,
because the Python images need the uv workspace and the web image needs the pnpm workspace):

```sh
for app in api mcp worker web; do
  docker build -f apps/$app/Dockerfile -t myregistry/lightwake-$app:1 .
done
```

Then set `LIGHTWAKE_REGISTRY=myregistry` and the four `LIGHTWAKE_*_TAG=1` in `deploy/.env`. All
four images are multi-stage, run as uid 1001 and carry no secrets (configuration is read from the
environment at run time). Their base images are pinned by tag and digest. Sizes on arm64: api
376 MB, mcp 463 MB, web 797 MB, worker 923 MB (the worker includes ffmpeg). They are multi-arch
friendly (no architecture-specific steps).

## 2. Configure and start

```sh
git clone <repository-url> lightwake && cd lightwake/deploy
cp .env.example .env
chmod 600 .env
```

Edit `.env`: `PUBLIC_HOST`, `PUBLIC_URL`, `ACME_EMAIL` (required: Caddy refuses an empty one),
`OWNER_EMAIL`, and generate every secret (the template leaves them empty; the block in
[deploy/README.md](../deploy/README.md) step 4 does it without printing them): the three database
passwords (`openssl rand -hex 24`, all different) and `SECRETS_KEY`, `BETTER_AUTH_SECRET`,
`MCP_API_KEY`, `MCP_JWT_SECRET` (`openssl rand -base64 32` each). The one-shot `preflight` service
refuses to start the stack when a secret is empty, shorter than 24 characters, a placeholder
(`changeme`, `example`, `dev-...`, `your-...`, `password`, `secret`) or repeated, or while
`PUBLIC_URL` keeps `example.com`; it never prints a value. Every variable is explained in
[configuration.md](configuration.md).

```sh
docker compose up -d --wait
```

What starts, in order (verified): `preflight` (one-shot gate), `postgres` (creates `lightwake_owner` and the restricted
`lightwake_app` on the first start of an empty volume), `migrate` (one-shot `alembic upgrade head`
as `lightwake_owner`), then `api`, `mcp`, `worker`, `web` and `caddy`. Files live in the
`storage_data` volume (`STORAGE_BACKEND=local`). `DEV_AUTH_BYPASS` is hard-coded to `false`.

Verify through the single origin: `/api/healthz` answers 200, `/api/v1/me` answers 401 without a
session, `/mcp` answers 401 with a `WWW-Authenticate` header, and
`/.well-known/oauth-authorization-server` answers 200.

Let's Encrypt certificates for `PUBLIC_HOST` are **unverified** (the smoke test serves plain HTTP).

## 3. First owner

Open `https://<PUBLIC_HOST>` and sign in with a provider you enabled. **Set `OWNER_EMAIL`**: only
that address can claim an empty instance; the person who does becomes the owner. After that,
people join by invitation or by `ALLOWED_EMAIL_DOMAINS`. Open sign-up is off. A person who joins
sees **no project** until the owner puts them on one, or invites them to a project or a team
(ADR-038); with more than one member, only the owner approves AI spend until the owner chooses
another `spend_policy` (`docs/configuration.md`).

Providers (configure at least one before you rely on the instance; register the redirect URI
`https://<PUBLIC_HOST>/api/auth/callback/<provider>` where the provider needs it):

- **Magic link** (verified offline with Mailpit): `SMTP_URL` (for example
  `smtps://user:pass@smtp.example.com:465`) and `SMTP_FROM`. This is the only provider that
  needs no external account, and what the smoke test uses.
- **Google** (`GOOGLE_CLIENT_ID`, `GOOGLE_CLIENT_SECRET`), **GitHub** (`GITHUB_CLIENT_ID`,
  `GITHUB_CLIENT_SECRET`) and **OIDC** (`OIDC_ISSUER`, `OIDC_CLIENT_ID`, `OIDC_CLIENT_SECRET`):
  **unverified**, they need real provider accounts.

Restart `web` after changing providers: `docker compose --env-file .env -f compose.yml up -d web`.

## AI with your own keys (optional)

The Community edition ships **no AI credentials and never calls a provider on its own**. Everything
that talks to a model (the assistant, frames, voice, music, gear search) is off until you set
`AI_NETWORK_ENABLED=true` in `.env` and give it a key you pay for. Nothing is sent anywhere while it is
`false`, and the rest of the app (canvas, guide export, MCP for your own Claude) works without any key.

Pick one backend with `AI_BACKEND` (details in [configuration.md](configuration.md#ai-calls)):

- **`keys` (default)**: the owner pastes each provider's API key in the app, under Ajustes → Integrations
  (Integraciones). Keys are stored encrypted with `SECRETS_KEY` and only their last characters are shown
  again. In this mode the assistant uses an Anthropic key, frames and image versions a Google Gemini
  key, and voice, music and effects an ElevenLabs key; Pexels and Unsplash keys (free) enable the
  reference search. Add only what you want to use.
- **`vertex`**: Gemini through Google Vertex AI in **your own Google Cloud project**, no keys in the
  app. Create a service account with the *Vertex AI User* role in that project, download its JSON key
  to the server outside the repository, and make it readable only by the containers' user (uid 1001,
  the images run as that user, so a root-owned `600` file would be unreadable):

  ```sh
  sudo chown 1001:1001 /etc/lightwake/gcp-credentials.json && sudo chmod 400 /etc/lightwake/gcp-credentials.json
  ```

  Then in `.env` set:

  ```sh
  AI_NETWORK_ENABLED=true
  AI_BACKEND=vertex
  VERTEX_PROJECT=your-gcp-project-id
  VERTEX_LOCATION=global
  GOOGLE_CREDENTIALS_FILE=/etc/lightwake/gcp-credentials.json
  ```

  then start with the extra file that mounts the credentials read-only into `api`, `mcp` and `worker`:

  ```sh
  docker compose --env-file .env -f compose.yml -f compose.vertex.yml up -d
  ```

  Use the same two `-f` files for every later `docker compose` command. Claude is not used in this mode
  and per-workspace Claude or Gemini keys are refused. This setup is **unverified** on the compose
  stack (the services read the standard `GOOGLE_APPLICATION_CREDENTIALS`, so a service account key file
  works through Application Default Credentials).
- In both modes the spend is yours. A paid model without a price is refused, so enter your model
  prices in the assistant settings; `monthly_cap_usd` and `spend_policy` limit who spends what (see
  [configuration.md](configuration.md#workspace-settings-that-decide-who-may-spend-and-who-sees-what-adr-038)). Model ids can be changed with
  `GEMINI_MODEL_ASSISTANT`, `GEMINI_MODEL_WRITER` and `GEMINI_MODEL_RESEARCH`.

Restart `api`, `mcp` and `worker` after changing any of these.

## Email (optional)

One setting pair serves everything that sends mail: `SMTP_URL` and `SMTP_FROM` in `deploy/.env`
(on Kubernetes, keys of the `lightwake-secrets` Secret, never a ConfigMap). The web app uses it for
magic links; the worker uses it for collaboration email: a notification goes by email only to a person
who turned on «Por correo» for that kind in Cuenta → Notificaciones, and an invitation is emailed to
the address the owner typed (the link is still shown to copy). Without `SMTP_URL` none of this is
queued and the screens say email is not configured. Restart `api`, `mcp`, `worker` and `web` after
changing it.

Examples of `SMTP_URL` (user and password percent-encoded):

- **Amazon SES** (SMTP interface, credentials created in the SES console, not your IAM keys):
  `smtps://SMTP_USERNAME:SMTP_PASSWORD@email-smtp.eu-west-1.amazonaws.com:465`. `SMTP_FROM` must be a
  verified identity; a new account starts in the sandbox (only verified recipients) until you ask AWS
  to lift it.
- **Google Workspace SMTP relay**: `smtp://smtp-relay.gmail.com:587` (authorised by IP in the Admin
  console, no password) or `smtps://user%40example.com:APP_PASSWORD@smtp.gmail.com:465` with an app
  password. `SMTP_FROM` should be an address of your domain.
- **Any provider** (Postmark, Mailgun, Brevo, your own server): the host, port and credentials they give
  for SMTP. Port 465 is `smtps://`; 587 is `smtp://` with STARTTLS.

Deliverability: send from a domain you control and publish **SPF** (authorise the provider), **DKIM**
(the provider gives the records to publish) and a **DMARC** policy; without them the mail lands in spam.
Emails carry no tracking pixel and no remote image. A temporary SMTP failure is retried with
backoff (up to 5 attempts); a refusal (bad address, bad credentials) is recorded on the job and
not retried: see the `send_email` jobs' result in the `jobs` table or the worker log.

## 4. Connecting Claude and agents

- **Agents and Claude Code**: `https://<PUBLIC_HOST>/mcp` with `Authorization: Bearer $MCP_API_KEY`
  (verified: initialize and tools/list).
- **claude.ai and Claude Desktop (OAuth connector)**: with `MCP_JWT_SECRET` set, add a custom
  connector at `https://<PUBLIC_HOST>/mcp`. The discovery metadata is served (verified); the full
  consent flow with a real client is **unverified**. OAuth needs https in production.
- **With a landing host** (`LANDING_HOST`, ADR-050): connectors, the clipper and the mobile app use
  the studio origin (`PUBLIC_URL`, the issuer), not the landing host. The landing redirects (308),
  but a client that checks the issuer rejects the redirected discovery document. The hosted
  instance works the same way: studio at `https://studio.lightwake.app`, landing at
  `https://lightwake.app`.

### The Mac runner

The Mac runner (`lightwake-local`: rushes stills, DaVinci Resolve conform and animatic) is served by
your own instance as a wheel index at `https://<PUBLIC_HOST>/runner/simple/`, so users run it with
`uvx --index https://<PUBLIC_HOST>/runner/simple/ lightwake-local@latest ...` and no PyPI or git remote.
Nothing to configure: the `web` image builds and serves it. See [runner.md](runner.md) for the user
steps (install uv, `login` with a token from Cuenta > Tokens del MCP, where the card folder is).

## 5. Object storage

`STORAGE_BACKEND=local` (default) works with no extra setup (verified: a guide export written by
the worker lands in the volume). For Google Cloud Storage set `STORAGE_BACKEND=gcs` and
`GCS_BUCKET`; credentials are Application Default Credentials: on GKE use Workload Identity
(annotate the pods' service account, no key file), elsewhere mount a service account key and set
`GOOGLE_APPLICATION_CREDENTIALS` in the services' environment. GCS is **unverified** on this
stack; see [configuration.md](configuration.md#google-cloud-storage).

## 6. Backups

Back up three things: the database dump, the `storage_data` volume and your `.env` (at least
`SECRETS_KEY`), kept apart from the dumps. A nightly entry in the server's crontab, run as a user
that can use Docker:

```sh
0 3 * * * cd /srv/lightwake/deploy && docker compose --env-file .env -f compose.yml exec -T postgres pg_dump -U lightwake -d lightwake -Fc > /srv/backups/lightwake-$(date +\%F).dump
```

Full commands, objects and restore steps: [backup-restore.md](backup-restore.md). The dump and the restore into a scratch database are
verified by the smoke test. Keep `SECRETS_KEY` somewhere safe: without it stored provider keys
cannot be decrypted.

## 7. Upgrades

1. Read the release notes and take a backup. Compare your `.env` with the new `deploy/.env.example`
   for variables that were added.
2. Set the new `LIGHTWAKE_<SERVICE>_TAG` values in `.env` and pull (or rebuild) the images.
3. Pull and restart. The `migrate` job runs by itself before the services start (verified: a
   plain `up -d` re-runs it on an existing database):

   ```sh
   docker compose pull
   docker compose up -d --wait
   ```

4. To roll back, restore the backup and the previous tags (migrations are not
   reversed automatically).

## Kubernetes

`deploy/kustomize/` has a base and an example overlay (migration Job, NetworkPolicy, no secrets in
git: it expects an external Secret named `lightwake-secrets`). Copy `overlays/example` and adapt it.
Run the worker as a single replica. The manifests are **unverified** against a cluster.

## Smoke test

```sh
scripts/smoke_deploy.sh
```

Builds the images, starts the stack as the compose project `lightwake-smoke` with random secrets
in a temporary file (never inside the repository, never on a command line), signs the owner in
through a magic link caught by Mailpit (`deploy/compose.smoke.yml`, smoke only), runs the checks
above through Caddy, exercises the backup steps and removes everything, volumes included. Ports
default to 18080 (Caddy) and 18025 (Mailpit); override with `SMOKE_HTTP_PORT` and `SMOKE_MAIL_PORT`.
A manual GitHub Actions workflow (`Deploy smoke`) runs it; that workflow has not been run yet (**unverified**).

## Hardening checklist

- `DEV_AUTH_BYPASS` is `false` (compose forces it).
- Strong, unique values for every password and secret (`preflight` enforces it); `.env` is not world-readable.
- Only Caddy publishes ports; Postgres stays on the internal network. The services run with a
  read-only root filesystem, no capabilities and `no-new-privileges`.
- `OWNER_EMAIL` is set.
- Backups tested by a real restore.
