# Pub Golf

A progressive web app for keeping score at pub golf. The repository holds a
FastAPI backend (SQLite on a persistent volume) and a vanilla-JS front end
with no build step, deployed to Railway.

The backend scaffold is in place. Game features and the front end are not built yet.

## Layout

```
app/
  main.py          ASGI entry point (uvicorn app.main:app), startup sequence, lifespan
  version.py       VERSION and MIN_CLIENT_BUILD (single source of truth)
  config.py        settings from environment variables; refuses bad config
  schema.py        declarative tables; startup adds missing tables and columns
  db.py            SQLite (WAL) connections, migration, single-writer lock
  crypto.py        AES-GCM field encryption and backup-file encryption
  backup.py        one encrypted copy of the database, refreshed on a timer
  security.py      Argon2id passwords, HMAC-signed session tokens
  ratelimit.py     per-IP and per-user sliding-window limits
  clientip.py      client IP from X-Forwarded-For, trusted proxies only
  fence.py         per-device sequence fence for offline edits
  eventlog.py      event log behind Admin > Logs (IPs encrypted, retention pruning)
  middleware.py    startup gate (/api 503 until ready), Cache-Control policy
  deps.py          shared FastAPI dependencies (db, current user, guards)
  routes/          health, meta, auth, account, bootstrap, admin, testing (reset)
static/            app shell (placeholder), js/version.js (CLIENT_BUILD), changelog.json
scripts/           check_version.py, install-hooks.sh, generate_keys.py, restore_backup.py,
                   railway_settings.py (export/check Railway settings against railway.json)
deploy/            railway-settings/<env>.json: committed exports of live Railway settings
.githooks/         pre-commit hook enforcing the version bump
tests/             pytest suite
docs/DEPLOYMENT.md Railway settings, variables, drift check, verification checklist
```

## Local development

```sh
python3 -m venv .venv
.venv/bin/pip install -r requirements-dev.txt
scripts/install-hooks.sh                 # once per clone: git doesn't clone hooks
.venv/bin/uvicorn app.main:app --no-proxy-headers --port 8080 --reload
.venv/bin/python -m pytest
```

With no environment variables set, the app runs as `APP_ENV=development`:
throwaway keys, data in `./data/`, and non-Secure cookies. Sessions do not
survive a restart in this mode.

## Deploying to Railway

Railway doesn't read `railway.json` for projects created after 28 August
2026, so every setting below is entered on the Railway service itself.
`railway.json` is kept as the written record of those settings.
[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md) has the full reference.

### 1. Create the service

1. In Railway, create a project and deploy from this GitHub repository.
2. In the service's settings, set the source branch to **`main`** with
   automatic deploys on. Every push to `main` deploys. Don't also press
   Deploy or Redeploy after a push: it restarts the service a second time.

### 2. Service settings

| Setting              | Value |
|----------------------|-------|
| Builder              | Railpack |
| Start command        | `uvicorn app.main:app --no-proxy-headers --host 0.0.0.0 --port ${PORT:-8080}` |
| Health check path    | `/health/live` |
| Health check timeout | `300` |
| Restart policy       | On failure, max 5 retries |
| Replicas             | 1 |
| Pre-deploy command   | none (migrations run when the app starts) |

Don't add a memory limit, and don't set `RAILPACK_PYTHON_VERSION`: the
Python version comes from `.python-version`.

### 3. Volume

Attach a volume to the service and mount it at **`/data`**. The app finds it
through `RAILWAY_VOLUME_MOUNT_PATH`, which Railway sets, and keeps the
database, its encrypted backup and a lock file there.

- Don't mount it at `/app`: that's where Railpack puts the code.
- Don't set `DATA_DIR`. It would override the volume path.
- If the app logs `no persistent volume`, the volume isn't attached.

### 4. Variables

Generate the three keys. Either command prints fresh values:

```sh
python3 scripts/generate_keys.py          # prints all three
openssl rand -base64 32 | tr '+/' '-_'    # one key per run
```

Then add these service variables:

| Variable | Value | Notes |
|----------|-------|-------|
| `APP_ENV` | `testing` | `testing` while you build; a production environment uses `production` |
| `SESSION_SIGNING_KEY` | generated | Changing it signs everyone out |
| `FIELD_ENCRYPTION_KEY` | generated | Keep a copy in a password manager: data encrypted with it is lost without it |
| `BACKUP_ENCRYPTION_KEY` | generated | Keep a copy too: backups can't be restored without it |
| `ADMIN_BOOTSTRAP_PASSWORD` | 16+ characters | Lets you create the first admin. The app won't start without it while no admin exists |
| `RAILWAY_DEPLOYMENT_OVERLAP_SECONDS` | `0` | Read by Railway: the old release stops before the new one starts |
| `RAILWAY_DEPLOYMENT_DRAINING_SECONDS` | `15` | Read by Railway: time to write a final backup on shutdown |

Optional, on a `testing` environment only (the app refuses them anywhere else):

| Variable | Value | Notes |
|----------|-------|-------|
| `ENABLE_TEST_RESET` | `1` | Enables `POST /api/testing/reset`, which wipes the database |
| `LOG_PROXY_PEERS` | `1` | Temporary: helps find the value for `TRUSTED_PROXIES` |

Leave `TRUSTED_PROXIES` unset for now (see
[`docs/DEPLOYMENT.md`](docs/DEPLOYMENT.md#trusted_proxies-leave-it-empty-until-the-range-is-known)),
and don't set `PORT` or `DATA_DIR`. Never commit any of these values, and
give every environment its own.

### 5. Domain, deploy and check

1. In the service's networking settings, generate a public domain. If Railway
   asks for a port, use the one in the deploy log line `Uvicorn running on
   http://0.0.0.0:<port>`.
2. Deploy by pushing to `main`, or wait for the first automatic deploy.
3. Open `https://<your-domain>/health/live`: it should return
   `{"status":"live"}`. Then open `/health/ready`: it should return
   `{"status":"ready","version":"..."}`.

If the deployment keeps restarting, the deploy log names the problem: a
missing variable, a missing volume, or a missing `ADMIN_BOOTSTRAP_PASSWORD`.

### 6. Create the owner account

There's no front end yet, so use `curl`:

```sh
APP=https://<your-domain>
curl -c jar.txt -H 'Content-Type: application/json' \
  -d '{"username":"you","password":"a long password"}' $APP/api/auth/register
curl -b jar.txt -H 'Content-Type: application/json' \
  -d '{"bootstrap_password":"<ADMIN_BOOTSTRAP_PASSWORD>"}' $APP/api/admin/bootstrap
rm jar.txt
```

That account becomes admin and the protected owner. On a `testing`
environment, keep `ADMIN_BOOTSTRAP_PASSWORD`: the reset endpoint deletes
every account, including the owner. On staging or production, remove it once
the owner exists.

### 7. Afterwards

- **`TRUSTED_PROXIES`:** follow the procedure in `docs/DEPLOYMENT.md` to find
  Railway's proxy range.
- **Drift check:** after any change to the service's settings, run
  `scripts/railway_settings.py export --env <env>` and commit the snapshot.
- **More environments:** to add staging or production, repeat these steps
  with a new volume and new keys. Never share them between environments.

## Endpoints so far

| Method | Path                  | Notes |
|--------|-----------------------|-------|
| GET    | `/health/live`        | 200 as soon as the process is up (Railway health check) |
| GET    | `/health/ready`       | 200 only once migrations are done |
| GET    | `/api/meta/version`   | `{version, min_client_build}` |
| POST   | `/api/auth/register`  | `{username, password, display_name?}` → sets session cookie |
| POST   | `/api/auth/login`     | `{username, password}` → sets session cookie |
| POST   | `/api/auth/logout`    | revokes the session server-side |
| GET    | `/api/account/me`     | current user |
| GET    | `/api/admin/bootstrap` | `{available}`: whether the first-admin bootstrap is open |
| POST   | `/api/admin/bootstrap` | `{bootstrap_password}` → caller becomes admin and protected owner; only while no admin exists |
| GET    | `/api/admin/stats`    | admins only; includes last backup time/error |
| GET    | `/api/admin/logs`     | admins only; Admin > Logs (`limit`, `before_id`, `category`, `level`) |
| GET    | `/api/admin/users`    | admins only |
| PUT    | `/api/admin/users/{id}/admin` | admins only; `{is_admin}`; the owner can't be demoted |
| POST   | `/api/testing/reset`  | exists only when `ENABLE_TEST_RESET=1` and `APP_ENV=testing` |

Every `/api` response carries `X-App-Version` and `X-Min-Client-Build`.

## Rules for every change

- **Bump the version.** Any change under `app/`, `static/`, or to the deploy
  files bumps at least the patch number in `app/version.py`. It must match
  `CLIENT_BUILD` in `static/js/version.js` and have a newest-first entry in
  `static/changelog.json`. The pre-commit hook enforces this. Once a service
  worker exists (`static/sw.js`), its `CACHE` name must end with the version.
- **Schema changes go in `app/schema.py`.** They are additive only: new tables,
  new nullable columns, or NOT NULL columns with a constant DEFAULT. Never
  rename or drop columns there.
- **Sensitive columns** store `FieldCipher` ciphertext and use an `_enc` suffix.
- **Every feature shows up in Admin > Logs.** Record events with
  `state.events.record(conn, ...)` (inside the request's transaction) or
  `state.events.write(...)` (no transaction open). Never put secrets or
  typed credentials in `detail`.
- **The owner is protected by the database** (`schema.TRIGGERS`). Don't
  work around the triggers. Only the testing reset lifts them, and only
  inside its own transaction.
- **Offline writes** from the client's outbox should carry a client-generated
  ID (so retried creates are idempotent) and a per-device sequence number
  checked with `app.fence.check_and_advance` (so older edits never overwrite
  newer ones).
- **Never commit secrets.** See `.env.example` for variable names and
  `docs/DEPLOYMENT.md` for where values go.
- **One process only.** Never add `--workers`, and never scale replicas.
- **Railway settings live on the services.** `railway.json` is the written
  record. After changing a service setting, run
  `scripts/railway_settings.py export --env <env>` and commit the snapshot.
- **`main` deploys to testing on every push.** Don't also deploy manually.
