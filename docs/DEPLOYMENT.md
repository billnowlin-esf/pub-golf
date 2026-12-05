# Deploying Pub Golf on Railway

## Config as Code status: read this first

Railway has deprecated Config as Code (`railway.json` / `railway.toml`).

- Railway's 2026-08-20 changelog says services in **projects created after
  2026-08-28 are not deployed using Config as Code**. A new Railway project
  for Pub Golf will therefore **ignore `railway.json` entirely**.
- For older projects, the cutoff date is inconsistent in Railway's own sources:
  the changelog and a staff forum reply say 2026-12-01, and the current docs
  say 2027-01-01. Plan as if it has already passed.
- The replacement is Infrastructure as Code (`.railway/railway.ts`, managed with
  `railway config plan|apply`). Its documented fields cover start command,
  health check and volume mounts, but **not** builder, restart policy or
  overlap/draining. Those must be set in each service's settings either way.

So: **the service settings in Railway are the source of truth.** `railway.json`
stays in the repo as a record of the intended settings. A test keeps it in
step with the `Procfile`, and the checklist below compares the live services
against it. The `Procfile` is a working fallback: Railpack uses its `web` line
as the start command when the service doesn't set one.

## Environments and services

| Environment  | Deploys from              | Volume             | Notes                                 |
|--------------|---------------------------|--------------------|---------------------------------------|
| `testing`    | auto, on every push to its branch | own volume  | `ENABLE_TEST_RESET=1` here only       |
| `staging`    | as you decide             | own volume         |                                       |
| `production` | as you decide             | own volume         | API docs (`/api/docs`) are disabled   |

Never share secrets or volumes between environments.

## Service settings (set on every environment's service)

| Setting               | Value                                                                              |
|-----------------------|------------------------------------------------------------------------------------|
| Builder               | Railpack                                                                           |
| Start command         | `uvicorn app.main:app --no-proxy-headers --host 0.0.0.0 --port ${PORT:-8080}`      |
| Restart policy        | On failure, max 5 retries                                                          |
| Health check path     | `/health/live`                                                                     |
| Health check timeout  | 300 seconds                                                                        |
| Replicas              | 1 (Railway does not allow replicas on a service with a volume)                     |
| Volume                | One volume, mounted at e.g. `/data`. The app finds it through `RAILWAY_VOLUME_MOUNT_PATH`. |
| Python version        | From `.python-version`. Do **not** set `RAILPACK_PYTHON_VERSION`; it overrides the file. |
| Pre-deploy command    | None. Volumes are not mounted during pre-deploy, so migrations run at app startup. |

Do not set a replica memory limit to free memory. A limit kills the process and
causes an outage. Fix memory use in the app instead.

## Variables per environment

Generate fresh keys for each environment with `python3 scripts/generate_keys.py`
and paste them into that environment's service variables. Never commit them.

| Variable                              | testing | staging | production | Secret | Notes |
|---------------------------------------|:-------:|:-------:|:----------:|:------:|-------|
| `APP_ENV`                             | `testing` | `staging` | `production` | no | The app refuses to start on Railway without it |
| `SESSION_SIGNING_KEY`                 | ✓ | ✓ | ✓ | **yes** | 32 bytes, base64url; unique per environment |
| `FIELD_ENCRYPTION_KEY`                | ✓ | ✓ | ✓ | **yes** | Encrypts sensitive columns. Losing it loses that data |
| `BACKUP_ENCRYPTION_KEY`               | ✓ | ✓ | ✓ | **yes** | Encrypts the backup file. Keep a copy outside Railway |
| `TRUSTED_PROXIES`                     | ✓ | ✓ | ✓ | no | CIDRs of the proxy hop to trust. See below |
| `RAILWAY_DEPLOYMENT_OVERLAP_SECONDS`  | `0` | `0` | `0` | no | Read by Railway. No overlap between releases |
| `RAILWAY_DEPLOYMENT_DRAINING_SECONDS` | `15` | `15` | `15` | no | Read by Railway. Time to write the final backup after SIGTERM |
| `ENABLE_TEST_RESET`                   | `1` | — | — | no | The app refuses to start if set anywhere else |
| `BACKUP_INTERVAL_SECONDS`             | opt | opt | opt | no | Default 900 |
| `SESSION_TTL_SECONDS`                 | opt | opt | opt | no | Default 30 days |
| `LOG_LEVEL`                           | opt | opt | opt | no | Default `INFO` |

Railway sets `PORT`, `RAILWAY_VOLUME_MOUNT_PATH` and `RAILWAY_ENVIRONMENT_NAME`
itself. There are no third-party API keys yet. When one is added, give each
environment its own key.

### `TRUSTED_PROXIES`

Because uvicorn runs with `--no-proxy-headers`, the app sees the real socket
peer, which on Railway is Railway's edge proxy rather than the user.
`X-Forwarded-For` is honoured only when that peer is inside `TRUSTED_PROXIES`.
Until it is set, every request appears to come from the proxy, so the per-IP
rate limits act as one shared limit. To set it: deploy to `testing`, log the
peer address of a few requests, confirm the range Railway uses for its edge,
and set the narrowest CIDR that covers it.

## Rules that keep SQLite safe

- **One worker, one replica, one volume per service.** Two processes writing
  one SQLite file will corrupt it. Railway refuses to mount a volume into two
  deployments at once, and refuses replicas on a service with a volume. The
  app also takes an exclusive lock on `.writer.lock` before migrating, so a
  stray second worker (`--workers 2`) waits with `/api` answering 503 instead
  of writing.
- **The old release stops before the new one migrates.** Railway enforces
  this for services with a volume (expect a few seconds of downtime per
  deploy). The writer lock is the second guard.
- **No manual deploy after a push to the testing branch.** The push already
  deploys. A second, manual deploy restarts the service mid-test.

## Cutover checklist (Config as Code to stored service settings)

Do this for **each** of `testing`, `staging` and `production`:

1. Open the service's Settings and compare each value with the table above
   (and with `railway.json`): builder, start command, restart policy and
   retries, health check path, health check timeout.
2. Confirm replicas = 1 and that no memory limit has been added.
3. Confirm the volume is still attached and mounted at the same path. Check
   that `RAILWAY_VOLUME_MOUNT_PATH` resolves and that `pubgolf.db` is present.
4. Confirm the variables in the table above exist, with values unique to this
   environment, and that `RAILPACK_PYTHON_VERSION` is **not** set.
5. Confirm `ENABLE_TEST_RESET` exists on `testing` only.
6. Redeploy once (on `testing`, by pushing rather than a manual deploy) and
   verify:
   - `GET /health/live` returns 200 right away
   - `GET /health/ready` returns 200 with the expected `version`
   - the previous deployment's logs end with `final encrypted backup written`
     (this shows SIGTERM reached the app inside the draining window)
7. Record the date checked. If you move to `.railway/railway.ts`, re-run this
   checklist afterwards, because it does not cover every setting.

## Backup and restore

The app keeps one encrypted copy of the database at
`$RAILWAY_VOLUME_MOUNT_PATH/backup/pubgolf.db.enc`. It is refreshed every
`BACKUP_INTERVAL_SECONDS` and again on shutdown. The copy is on the same volume
as the database, so it protects against corruption and bad writes but not
against losing the volume. Download it from time to time if that matters.

To restore:

```sh
BACKUP_ENCRYPTION_KEY=... python3 scripts/restore_backup.py pubgolf.db.enc restored.db
```

Then stop the service, replace `pubgolf.db` with `restored.db`, delete any
`pubgolf.db-wal` and `pubgolf.db-shm` files, and start the service again.
