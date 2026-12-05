# PWA template

A starting point for offline-capable progressive web apps: a FastAPI backend
with SQLite on a Railway volume, and a vanilla-JS client with no build step.
Each app is its own repository that keeps this one as a git remote, so template
fixes merge into every app.

**What's built in:** sign-in, a protected owner account and first-admin
bootstrap, account management (password, sign out everywhere, delete), Admin >
Logs and Users, encrypted fields and backups, rate limits, a startup gate,
additive migrations, a service worker that opens the app offline, an outbox
that queues changes until the server takes them, and an update-required
screen. A small example feature (a shared list) shows the offline pattern end
to end.

## Try it

```sh
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
scripts/install-hooks.sh                 # once per clone: git doesn't clone hooks
ADMIN_BOOTSTRAP_PASSWORD=local-bootstrap-pw \
  .venv/bin/uvicorn app.main:app --no-proxy-headers --port 8080 --reload
```

Open http://127.0.0.1:8080, create an account, and open **Admin setup** to
become the owner. With no variables set, the app runs as `APP_ENV=development`
with throwaway keys (sessions end on restart) and data in `./data/`.

```sh
.venv/bin/python -m pytest               # server, shell and version rules
node tests/e2e/run.js                    # browser check (see docs/TEMPLATE.md for setup)
```

## Docs

- [docs/TEMPLATE.md](docs/TEMPLATE.md): starting a new app, pulling template
  updates, which files are yours, building a feature (server and client APIs),
  versions, tests, and the rules for every change.
- [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md): setting up Railway step by step,
  plus the reference for settings, variables and backups.
- [core/changelog.json](core/changelog.json): template releases.

## Layout

```
app.json            the app's identity: name, slug, colours, client scripts (app-owned)
app/                the app's server code: version, schema, routes, features (app-owned)
static/app/         the app's client code, styles, icons, changelog (app-owned)
core/               the server core: config, db, auth, security, event log, routes (template)
core/templates/     index.html and sw.js, rendered by core/client.py (template)
static/core/        the client core: api, outbox, session, router, update, screens (template)
scripts/            new_app.py, check_version.py, make_icons.py, generate_keys.py,
                    restore_backup.py, railway_settings.py, install-hooks.sh
tests/              pytest suite; tests/app/ is the app's; tests/e2e/ is the browser check
docs/               TEMPLATE.md, DEPLOYMENT.md
```

## Endpoints

| Method | Path | Notes |
|--------|------|-------|
| GET    | `/health/live`, `/health/ready` | Railway health check; ready only once migrations are done |
| GET    | `/`, `/build.js`, `/theme.css`, `/manifest.webmanifest`, `/sw.js` | the app shell, rendered from `app.json` and the version |
| GET    | `/api/meta/version` | `{version, min_client_build}` |
| POST   | `/api/auth/register`, `/api/auth/login`, `/api/auth/logout` | session cookie |
| GET    | `/api/account/me` | current user |
| POST   | `/api/account/password`, `/api/account/sign-out-everywhere`, `/api/account/delete` | account basics; the owner can't be deleted |
| GET/POST | `/api/admin/bootstrap` | first admin becomes the protected owner; only while no admin exists |
| GET    | `/api/admin/stats`, `/api/admin/logs`, `/api/admin/users` | admins only |
| PUT    | `/api/admin/users/{id}/admin` | admins only; the owner can't be demoted |
| GET/PUT/DELETE | `/api/example/items[/{id}]` | the example feature |
| POST   | `/api/testing/reset` | only when `ENABLE_TEST_RESET=1` and `APP_ENV=testing` |

Every `/api` response carries `X-App-Version` and `X-Min-Client-Build`.
