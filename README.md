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
