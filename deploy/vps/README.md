# Quenya API on the VPS

The API container listens on port 8000 and is published only to `127.0.0.1:8100`; Nginx handles public HTTP(S). The frontend remains on Vercel.

## Cloudflare R2 display images

Display images continue to use Supabase by default. To use R2, create the `quenya` bucket, set `QUENYA_IMAGE_STORE=r2`, the account ID, access key, secret key and public URL in the env file, then run `python scripts/backfill_full_res_images.py` from `backend/`. User-uploaded inspiration photos remain in Supabase.

## Deploy

1. Install Docker Compose, Nginx and Certbot on the host. Create `/etc/quenya/quenya.env` from `quenya.env.example`, fill in the Supabase and Cursor settings, and restrict it:

   ```sh
   sudo install -d -m 700 /etc/quenya
   sudo install -m 600 deploy/vps/quenya.env.example /etc/quenya/quenya.env
   sudoedit /etc/quenya/quenya.env
   ```

   Keep the env file as plain `KEY=value` lines without quotes; Docker's `env_file` parser preserves quote characters. The example already sets the CLIP text ONNX URL and SHA-256. The image sets `TMPDIR=/cache/tmp` and `HF_HOME=/cache/hf`, so downloaded model/cache files persist in the named volume.

2. Install the Nginx site, deploy the API with the migration runner, then request the TLS certificate:

   ```sh
   sudo install -m 644 deploy/vps/nginx-quenya-api.conf /etc/nginx/sites-available/quenya-api
   sudo ln -s /etc/nginx/sites-available/quenya-api /etc/nginx/sites-enabled/quenya-api
   sudo nginx -t && sudo systemctl reload nginx
   QUENYA_RELEASE=<git sha> sh deploy/vps/deploy.sh
   sudo certbot --nginx -d srv948389.hstgr.cloud
   ```

   The deploy script builds the tagged image, applies pending migrations in a
   one-off container, then replaces the API and worker and waits for
   `/api/health`. If the new release does not become healthy, it restores the
   previous image. Migrations must remain backward compatible and additive
   because the old API continues serving while migrations run.
   The `:latest` image tag always points at the current healthy release.

   To add a migration, append a new ordered `("000N_name", function)` entry to
   `MIGRATIONS` in `backend/app/migrate.py`. Never edit a migration that has
   already been applied.

   Roll back to the previous healthy release with
   `sh deploy/vps/rollback.sh`; use `sh deploy/vps/rollback.sh <tag>` to select a
   specific image and `sh deploy/vps/rollback.sh --list` to show release history
   newest first (`*` marks the current release). Rollback does not run
   migrations; additive migrations keep prior API releases compatible.

3. Check `https://srv948389.hstgr.cloud/health` and confirm `llm_provider` is `cursor` and `llm_ready` is `true`. `QUENYA_CORS_ORIGINS` is a comma-separated exact-origin allowlist; add each Vercel preview origin explicitly if needed.

Rollback: point the `/api/:path*` and `/img/:path*` rewrites back to `https://quenya-api.vercel.app`.

## Background catalogue ingestion

Ingestion runs in a separate, resource-limited container so tagging and embedding
cannot consume the API container's memory or CPU. Vinted uses the proxy configured
in `/etc/quenya/quenya.env`; Louis Vuitton uses only its public UK sitemap and
product pages.

Install the wrapper and timer units on the VPS:

```sh
sudo install -m 755 deploy/vps/ingest.sh /usr/local/sbin/quenya-ingest
sudo install -m 644 deploy/vps/quenya-ingest-vinted.service /etc/systemd/system/
sudo install -m 644 deploy/vps/quenya-ingest-vinted.timer /etc/systemd/system/
sudo install -m 644 deploy/vps/quenya-ingest-retail.service /etc/systemd/system/
sudo install -m 644 deploy/vps/quenya-ingest-retail.timer /etc/systemd/system/
sudo install -m 644 deploy/vps/quenya-ingest-lv.service /etc/systemd/system/
sudo install -m 644 deploy/vps/quenya-ingest-lv.timer /etc/systemd/system/
sudo install -m 644 deploy/vps/quenya-vinted-retention.service /etc/systemd/system/
sudo install -m 644 deploy/vps/quenya-vinted-retention.timer /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable --now quenya-ingest-vinted.timer quenya-ingest-retail.timer \
    quenya-ingest-lv.timer quenya-vinted-retention.timer
```

Vinted runs every three hours with a 40-query sample and a ten-minute
randomized delay. Retail runs daily at 04:00 UTC. Vinted retention runs daily
around 05:30 UTC and deletes aged/sold rows (plus clears leftover raw_json /
image_preview); the same unit also runs `python -m app.telemetry_retention
--execute`, which trims `llm_calls` (90d), `deck_events` (30d) and
`rate_limit_events` (1d). Dry-run first with
`docker run ... python -m app.vinted_retention --dry-run` and
`docker run ... python -m app.telemetry_retention` before enabling the
timer if you have not already verified the match count. Ingest jobs use
`Nice=10` and the wrapper's 2560 MiB memory limit, equal memory-plus-swap
limit (no extra swap), and 0.75 CPU Docker limit. Tagging uses concurrency 1
and embeddings use batches of 8. Each scheduled run embeds up to 2,000 newest
items with missing vectors, ensuring fresh listings are covered while bounding
backlog work. Run one job manually with:

```sh
sudo /usr/local/sbin/quenya-ingest vinted --per-query 20 --sample 2 --tag --embed --tag-concurrency 1 --embed-batch-size 8 --embed-limit 2000
```

Louis Vuitton runs every two hours, with at most 25 public product pages per
run (about 300 per day maximum). Product-page requests are separated by
20–60 seconds; ingestion stops after three consecutive blocked responses.

## Update, logs and rollback

Pushing to `main` does **not** deploy this server. It redeploys Vercel only,
and `frontend/vercel.json` sends `/api/*` and `/img/*` here, so the app keeps
running the previous release until the step below is run on the host.

Sync the approved branch/revision to the host, then deploy a release:

```sh
QUENYA_RELEASE=<git sha> sh deploy/vps/deploy.sh
docker compose -f deploy/vps/docker-compose.yml logs -f quenya-api quenya-worker
```

Confirm which code is live (the deploy passes its tag through as
`QUENYA_RELEASE`, and the API reports it):

```sh
curl -fsS http://127.0.0.1:8100/api/health | python3 -c 'import json,sys; print(json.load(sys.stdin)["release"])'
```

Outfit generation runs in the `quenya-worker` container; the API enqueues
requests and keeps the synchronous endpoint available for existing iPhone
builds. The worker claims jobs independently and finishes active jobs before
exiting on SIGTERM.

Roll back to the previous release or list available releases with:

```sh
sh deploy/vps/rollback.sh
sh deploy/vps/rollback.sh --list
```

Do not remove the `quenya-cache` volume during an update or rollback.
