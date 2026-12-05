# Self-host Lightwake with Docker Compose

One server, one command. The stack runs PostgreSQL (with pgvector), the API, the MCP server, the
worker and the web app behind Caddy, which gets the TLS certificate and is the only thing that
listens on the network (ports 80 and 443). Nothing is published for the database.

Images are pulled from Docker Hub: `docker.io/martincollado/lightwake-{api,mcp,worker,web}`. The
four services are versioned separately, so the compose file has one tag per service
(`LIGHTWAKE_API_TAG`, `LIGHTWAKE_MCP_TAG`, `LIGHTWAKE_WORKER_TAG`, `LIGHTWAKE_WEB_TAG`).

## 1. Requirements

- A Linux server with 2 vCPU and 4 GB of RAM, Docker with the Compose plugin v2.24 or
  newer (`docker compose version`).
- A DNS name (A/AAAA record) that points at the server, and ports 80 and 443 open: Caddy needs
  them to obtain the certificate.
- `openssl` and `awk` on the machine where you prepare the configuration.

## 2. Download only `deploy/`

```sh
git clone --depth 1 --filter=blob:none --sparse https://github.com/martincollado/lightwake.git
cd lightwake
git sparse-checkout set deploy
cd deploy
```

## 3. Copy the template

```sh
umask 077
cp .env.example .env
```

Open `.env` and set `PUBLIC_HOST` (your DNS name), `PUBLIC_URL` (`https://` plus the same name),
`ACME_EMAIL` and `OWNER_EMAIL`. Set `OWNER_EMAIL` on any instance reachable from the internet: only
that address can claim an empty instance. The example values (`example.com`) are refused at start.

## 4. Generate the secrets (they are never printed)

Every secret in `.env.example` is empty on purpose. This block writes fresh random values to a
temporary file, merges them into `.env` and deletes the file. The values are produced inside the
shell, so they do not appear on the screen, in a process list or in your shell history.

```sh
umask 077
{
  echo "POSTGRES_ADMIN_PASSWORD=$(openssl rand -hex 24)"
  echo "POSTGRES_OWNER_PASSWORD=$(openssl rand -hex 24)"
  echo "POSTGRES_APP_PASSWORD=$(openssl rand -hex 24)"
  echo "SECRETS_KEY=$(openssl rand -base64 32)"
  echo "BETTER_AUTH_SECRET=$(openssl rand -base64 32)"
  echo "MCP_API_KEY=$(openssl rand -base64 32)"
  echo "MCP_JWT_SECRET=$(openssl rand -base64 32)"
} > .secrets.tmp
awk -F= 'NR==FNR { k[$1] = 1; next } !($1 in k)' .secrets.tmp .env > .env.new
cat .secrets.tmp >> .env.new
mv .env.new .env && rm -f .secrets.tmp
chmod 600 .env
```

Back up `SECRETS_KEY` (it encrypts the provider keys stored in the app) somewhere safe: without it
they cannot be decrypted. The database passwords are hex because they travel inside connection
URLs. The stack refuses to start if a secret is empty, shorter than 24 characters, a placeholder
(`changeme`, `example`, `dev-...`, `your-...`, `password`, `secret`), repeated, or if the three
database passwords are not all different (service `preflight`, `preflight.sh`).

## 5. Start

```sh
docker compose up -d --wait
```

The first start pulls the images, creates the database roles, applies the migrations and waits
until every service reports healthy. Check it:

```sh
docker compose ps
curl -fsS https://<your host>/api/healthz
```

Then open `https://<your host>` and sign in with the address you set in `OWNER_EMAIL`: the first
sign-in claims the instance and becomes the owner. Configure at least one sign-in provider first
(magic link needs `SMTP_URL`, see [docs/self-hosting.md](../docs/self-hosting.md) section 3).

## 6. Verify the image signature (after the first publication)

> This step applies once the first signed images have been published; until then there is nothing
> to verify.

Images are signed keyless with cosign by the publishing workflow. Verify an image before you run
it, using its tag or, better, its digest:

```sh
cosign verify docker.io/martincollado/lightwake-api:2.6.0 \
  --certificate-identity "https://github.com/martincollado/lightwake-deploy/.github/workflows/publish-oss-images.yaml@refs/heads/main" \
  --certificate-oidc-issuer "https://token.actions.githubusercontent.com"
```

Repeat for `lightwake-mcp`, `lightwake-worker` and `lightwake-web` with their tags. To pin exactly
what you verified, put `<tag>@sha256:<digest>` in `LIGHTWAKE_<SERVICE>_TAG`.

## Update

1. Read the release notes and take a backup (below). Compare your `.env` with the new
   `.env.example` for variables that were added.
2. Change the tags in `.env` (or pull a newer `compose.yml`), then:

   ```sh
   docker compose pull
   docker compose up -d --wait
   ```

   The `migrate` job runs before the services restart. Migrations are not reversed
   automatically: to roll back, restore the backup and the previous tags.

## Backup

```sh
docker compose exec -T postgres pg_dump -U lightwake -d lightwake -Fc > "lightwake-$(date +%F).dump"
```

Files live in the `storage_data` volume, and `SECRETS_KEY` must be kept with the backup. Full
commands, restore steps and what to copy: [docs/backup-restore.md](../docs/backup-restore.md).

## What the stack does for you

- Required secrets use `${VAR:?}`: starting without them fails with the name of the variable.
- The `preflight` service gates PostgreSQL, the migrations and every service.
- Only Caddy publishes ports. PostgreSQL stays on the compose network, with a named volume.
- Every service has a health check and `restart: unless-stopped`. The worker has no port, so its
  check only confirms that the worker process runs and the database answers.
- Services run with a read-only root filesystem, no Linux capabilities and `no-new-privileges`
  (PostgreSQL keeps the five it needs to drop privileges, Caddy keeps `NET_BIND_SERVICE`).
- `DEV_AUTH_BYPASS` is fixed to `false`.
- To run images you built yourself, set `LIGHTWAKE_REGISTRY` and the four tags (docs/self-hosting.md).
