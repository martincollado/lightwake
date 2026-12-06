# Backup and restore

State lives in three places: PostgreSQL, the object store (vignettes, voice takes, music, exported
guides) and your secrets (`SECRETS_KEY` above all: without it, stored provider keys cannot be
decrypted). Heavy camera media is not stored by the app and is out of scope.

The commands assume the compose stack from `deploy/` (run them from that folder with
`--env-file .env -f compose.yml`).

## PostgreSQL

Dump as the bootstrap superuser `lightwake` (it is only used for this and for init), in custom format:

```sh
docker compose --env-file .env -f compose.yml exec -T postgres \
  pg_dump -U lightwake -d lightwake -Fc > lightwake-$(date +%F).dump
```

Schedule it (cron or a systemd timer), keep several generations, and copy the files off the server.

## Objects

Files live in the `storage_data` volume (`STORAGE_BACKEND=local`):

```sh
# The volume is named <compose project>_storage_data (the project is `lightwake` in compose.yml).
docker run --rm -v lightwake_storage_data:/data:ro -v "$PWD:/out" alpine \
  tar czf /out/lightwake-storage-$(date +%F).tar.gz -C /data .
```

On Kubernetes, back up the `lightwake-storage` claim with your volume snapshots. With
`STORAGE_BACKEND=gcs`, the bucket's soft delete (7 days on the dev bucket), object versioning or `gcloud storage rsync` cover it.

## Secrets

Store `.env` (or at least `SECRETS_KEY`, `BETTER_AUTH_SECRET`, `MCP_API_KEY`) in your password
manager. Do not keep it next to the dumps.

## Restore

1. Stop the apps, keep the database running:
   `docker compose --env-file .env -f compose.yml stop api mcp worker web`.
2. Recreate the database **owned by `lightwake_owner`** and load the dump (the roles already exist
   from first boot; on a brand new server, start the stack once first so they are created).
   The owner matters: migrations run as `lightwake_owner` and cannot alter tables owned by anyone
   else.

   ```sh
   docker compose --env-file .env -f compose.yml exec -T postgres \
     psql -U lightwake -d postgres -c 'DROP DATABASE IF EXISTS lightwake' -c 'CREATE DATABASE lightwake OWNER lightwake_owner' -c 'GRANT CONNECT ON DATABASE lightwake TO lightwake_app'
   # pgvector is not a trusted extension: the superuser creates it before the restore (ADR-030),
   # and --no-comments skips the comment on it, which only its owner may set
   docker compose --env-file .env -f compose.yml exec -T postgres \
     psql -U lightwake -d lightwake -c 'CREATE EXTENSION IF NOT EXISTS vector'
   docker compose --env-file .env -f compose.yml exec -T postgres \
     pg_restore -U lightwake -d lightwake --no-owner --no-comments --role=lightwake_owner < lightwake-YYYY-MM-DD.dump
   ```

   Table grants and row-level-security policies are part of the dump. (Verified on the smoke
   stack by restoring into a scratch database: 51 tables owned by `lightwake_owner`, rows and grants
   intact.)
3. Restore objects by extracting the tarball into the volume:
   `docker run --rm -v lightwake_storage_data:/data -v "$PWD:/in" alpine tar xzf /in/lightwake-storage-YYYY-MM-DD.tar.gz -C /data`
   (the archive step is verified, the extraction is not).
4. Start everything: `docker compose --env-file .env -f compose.yml up -d`.
5. Sign in and open a project to confirm data and images load.

Test this procedure on a spare machine before you need it.
