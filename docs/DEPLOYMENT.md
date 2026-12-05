# Deploying to Railway

Every app built on this template deploys the same way: one Railway service per
environment, each with its own volume and its own secrets. `<slug>` below is
the `slug` in `app.json`; it names the database file on the volume.

- [Set up a service, step by step](#set-up-a-service-step-by-step)
- [Branches and environments](#branches-and-environments): `staging` → `main`, merge commits only
- [Where the settings live](#where-the-settings-live)
- [Service settings](#service-settings-set-on-every-environments-service) and [variables](#variables-per-environment)
- [First admin](#first-admin-bootstrap), [`TRUSTED_PROXIES`](#trusted_proxies-leave-it-empty-until-the-range-is-known), [drift check](#drift-check), [Admin > Logs](#admin--logs)
- [Verification checklist](#settings-verification-checklist), [backup and restore](#backup-and-restore)

## Set up a service, step by step

### 1. Create the service

1. In Railway, create a project and deploy from the app's GitHub repository.
2. In the service's settings, set the source branch to the environment's
   branch (**`staging`** for staging, **`main`** for production; see
   [Branches and environments](#branches-and-environments)) with automatic
   deploys on. Every push to that branch deploys. Don't also press Deploy or
   Redeploy after a push: that restarts the service a second time.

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
database (`<slug>.db`), its encrypted backup and a lock file there.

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
| `APP_ENV` | `staging` or `production` | `staging` on the environment that deploys from `staging`, `production` on the one that deploys from `main`. Required: on Railway the app won't start without it |
| `SESSION_SIGNING_KEY` | generated | Changing it signs everyone out |
| `FIELD_ENCRYPTION_KEY` | generated | Keep a copy in a password manager: data encrypted with it is lost without it |
| `BACKUP_ENCRYPTION_KEY` | generated | Keep a copy too: backups can't be restored without it |
| `ADMIN_BOOTSTRAP_PASSWORD` | 16+ characters | Lets you claim the first admin. The app won't start without it while no admin exists |
| `RAILWAY_DEPLOYMENT_OVERLAP_SECONDS` | `0` | Read by Railway: the old release stops before the new one starts |
| `RAILWAY_DEPLOYMENT_DRAINING_SECONDS` | `15` | Read by Railway: time to write a final backup on shutdown |

Optional, on a `testing` environment only (the app refuses them anywhere else):

| Variable | Value | Notes |
|----------|-------|-------|
| `ENABLE_TEST_RESET` | `1` | Enables `POST /api/testing/reset`, which wipes the database |
| `LOG_PROXY_PEERS` | `1` | Temporary: helps find the value for `TRUSTED_PROXIES` |

Leave `TRUSTED_PROXIES` unset for now (see
[below](#trusted_proxies-leave-it-empty-until-the-range-is-known)), and don't
set `PORT` or `DATA_DIR`. Never commit any of these values, and give every
environment its own. The [full variable reference](#variables-per-environment)
lists the optional ones.

### 5. Domain, deploy and check

1. In the service's networking settings, generate a public domain. If Railway
   asks for a port, use the one in the deploy log line `Uvicorn running on
   http://0.0.0.0:<port>`.
2. Deploy by pushing to the environment's branch, or wait for the first automatic deploy.
3. Open `https://<your-domain>/health/live`: it should return
   `{"status":"live"}`. Then `/health/ready`: `{"status":"ready","version":"..."}`.

If the deployment keeps restarting, the deploy log names the problem: a
missing variable, a missing volume, or a missing `ADMIN_BOOTSTRAP_PASSWORD`.

**HTTPS:** Railway gives the domain (and any custom domain) a certificate and
redirects plain HTTP to HTTPS at its edge. The app adds
`Strict-Transport-Security`, so browsers use HTTPS directly after the first
visit, and its session cookie is `Secure` and `__Host-` prefixed, so it is
never sent over plain HTTP. Always share the `https://` address.

**Custom domain (recommended before real users arrive):**

1. In the service's **Settings → Public Networking**, click **+ Custom Domain**
   and enter the address, such as `app.example.com`. Choose the same port as
   above.
2. Railway shows two DNS records, a CNAME and a TXT. Add both at your DNS
   provider exactly as shown; the domain won't verify with only the CNAME.
   Most providers want the name without your domain on the end: for
   `app.example.com`, the CNAME's name is `app`.
3. Wait for the green check next to the domain in Railway. DNS changes can take
   up to 48 hours to spread, and the certificate usually follows within an
   hour of that.

A custom domain is a new origin: sign-ins, the installed app and offline
queues on the `up.railway.app` address don't carry over. Choose it before
people start using the app, then share only that address. Shared
`up.railway.app` addresses have no reputation of their own, so Chrome may warn
that a sign-in page there looks deceptive. A domain you own avoids that. Each
environment's service needs its own domain (for example
`staging.app.example.com`), and Railway's plans limit how many each service
can have.

### 6. Claim the owner account

There is no built-in admin account, and the bootstrap password is not a
sign-in password. Open `https://<your-domain>/`, **create an account** with
your own username and password, then open **Admin setup** in the menu and
enter the `ADMIN_BOOTSTRAP_PASSWORD`. That account becomes
admin and the protected owner. On staging or production, remove the variable
afterwards. On testing, keep it: the reset endpoint deletes every account,
including the owner. [First admin](#first-admin-bootstrap) has the details.

### 7. Afterwards

- **`TRUSTED_PROXIES`:** follow [the procedure below](#trusted_proxies-leave-it-empty-until-the-range-is-known).
- **Drift check:** after any change to the service's settings, run
  `scripts/railway_settings.py export --env <env>` and commit the snapshot.
- **More environments:** to add staging or production, repeat these steps
  with a new service, a new volume and new keys. Never share them between
  environments.

## Where the settings live

**Each Railway service's stored settings are the source of truth.** Railway's
2026-08-20 changelog says services in projects created after 2026-08-28 are
not deployed using Config as Code, so for a new project Railway never reads
`railway.json`. Check the settings against Railway's current docs, not against
a date.

`railway.json` stays in the repo as the **written record** of what the settings
should be. Two things keep the record and the services from drifting apart:

1. `tests/test_version.py` checks that `railway.json` and the `Procfile` agree.
2. `scripts/railway_settings.py` exports each service's live settings into
   `deploy/railway-settings/<env>.json`, and `tests/test_railway_drift.py`
   compares every committed export with `railway.json`. See
   [Drift check](#drift-check).

`.railway/railway.ts` (Infrastructure as Code) isn't used: its documented
fields don't cover the builder or the restart policy, so it would hold only
part of the configuration.

The `Procfile` is a fallback: Railpack uses its `web` line as the start command
if the service doesn't set one. The drift check still requires the start
command to be set explicitly on the service.

## Branches and environments

Each Railway environment follows its own branch, and changes move one way:

```
feature branch --PR--> staging --PR--> main
                          |              |
                 staging environment   production environment
```

| Branch    | Railway environment | `APP_ENV`    | Notes |
|-----------|---------------------|--------------|-------|
| `staging` | `staging`           | `staging`    | Pull requests land here first. Check them on the staging deployment |
| `main`    | `production`        | `production` | What users get. API docs (`/api/docs`) are disabled |
| (optional) | `testing`          | `testing`    | The only place `ENABLE_TEST_RESET` and `LOG_PROXY_PEERS` are allowed |

`APP_ENV` names the environment, and the drift check expects it to match the
Railway environment's name. It must be one of `testing`, `staging` or
`production`: on Railway the app refuses to start if it's unset or anything
else. The environment that deploys from `main` is always `production`, even
before the app has real users. An app with a single deployment can run it as
`testing` from `main` until it has real users.

- **Open pull requests into `staging`.** Once the change works on the staging
  deployment, open a pull request from `staging` into `main`.
- **Merge with "Create a merge commit", never squash or rebase.** Squashing a
  `staging` → `main` pull request gives `main` a commit that `staging` doesn't
  have, so the next one shows old changes again and can conflict. Squashing
  or rebasing also drops the merge commit that records the template as
  merged, so template updates stop merging cleanly. The repository's settings
  (General → Pull Requests) can turn squash and rebase merging off.
- **An urgent fix for production** goes in a pull request into `main`; then
  merge `main` back into `staging` so the branches don't drift.
- CI runs on every push to `staging` and `main` and on every pull request.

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
| Volume                | One volume, mounted at `/data`. The app finds it through `RAILWAY_VOLUME_MOUNT_PATH`. |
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
| `ADMIN_BOOTSTRAP_PASSWORD`            | ✓ (keep) | until bootstrapped | until bootstrapped | **yes** | ≥ 16 chars. Required while no admin exists. See [First admin](#first-admin-bootstrap) |
| `TRUSTED_PROXIES`                     | empty for now | empty for now | empty for now | no | See below |
| `RAILWAY_DEPLOYMENT_OVERLAP_SECONDS`  | `0` | `0` | `0` | no | Read by Railway. No overlap between releases |
| `RAILWAY_DEPLOYMENT_DRAINING_SECONDS` | `15` | `15` | `15` | no | Read by Railway. Time to write the final backup after SIGTERM |
| `ENABLE_TEST_RESET`                   | `1` | — | — | no | The app refuses to start if set anywhere else |
| `LOG_PROXY_PEERS`                     | `1`, temporarily | — | — | no | The app refuses to start if set anywhere else. See below |
| `BACKUP_INTERVAL_SECONDS`             | opt | opt | opt | no | Default 900 |
| `SESSION_TTL_SECONDS`                 | opt | opt | opt | no | Default 30 days |
| `LOG_LEVEL`                           | opt | opt | opt | no | Default `INFO` |
| `LOG_RETENTION_DAYS`                  | opt | opt | opt | no | Admin > Logs keeps events this long. Default 90 |

Railway sets `PORT`, `RAILWAY_VOLUME_MOUNT_PATH` and `RAILWAY_ENVIRONMENT_NAME`
itself. When an app adds a third-party API key, give each environment its own.

### First admin (bootstrap)

The first admin is the **protected owner**. The database will not let anyone
remove the owner's admin rights or delete the owner. Database triggers enforce
this, so no endpoint can get around it. There can only ever be one owner.

1. Set `ADMIN_BOOTSTRAP_PASSWORD` on the environment (16+ characters, unique
   per environment). On testing, staging and production the app **won't
   start** while no admin exists and this variable is unset.
2. Create an account in the app, then open **Admin setup** (shown to
   signed-in users while no admin exists) and enter the password. That account
   becomes admin and owner. Without the client: `POST /api/admin/bootstrap`
   with `{"bootstrap_password": "..."}` while signed in.
3. Once any admin exists, the endpoint refuses (409) whatever password is
   given. On **staging and production**, remove the variable after
   bootstrapping. Admin > Logs shows `bootstrap_password_still_set` on every
   start until you do, and the drift check reminds you too.
4. On **testing**, keep the variable. The reset endpoint wipes every user
   including the owner, so testing needs to bootstrap again after each reset.

Every bootstrap attempt, successful or not, appears in Admin > Logs.

### `TRUSTED_PROXIES`: leave it empty until the range is known

Because uvicorn runs with `--no-proxy-headers`, the app sees the real socket
peer. On Railway that peer is Railway's edge proxy, not the user.
`X-Forwarded-For` is honoured only when the peer is inside `TRUSTED_PROXIES`.

**Empty is the safe state.** The app ignores forwarding headers, so every
request appears to come from the proxy and the per-address rate limits act as
one shared limit. Signed-in requests are limited per session, not per address,
so they are not affected. The shared limits are the ones for signing in,
signing up, and API calls made while signed out. That is degraded, because
heavy signed-out traffic could keep people from signing in for a few minutes.
But it is safe: a spoofed header cannot get around the limit.

To find the range:

1. On **testing only**, set `LOG_PROXY_PEERS=1`. Every request then logs one
   `proxy-peer` line with the socket peer, `X-Forwarded-For`, `X-Real-IP`, and
   the client IP the app would use. These lines contain user IP addresses,
   which is why the flag is refused outside testing.
2. Browse the testing deployment from a couple of networks (for example Wi-Fi
   and mobile data) and read the `peer=` values in the logs. Confirm against
   Railway's docs that this is the edge proxy's range.
3. Set `TRUSTED_PROXIES` to the narrowest CIDR covering those peers. Check that
   the `resolved=` value becomes your real public IP.
4. Remove `LOG_PROXY_PEERS` from testing. Then delete `ProxyPeerLogMiddleware`
   and the flag from the code, bumping the version. It can't run in staging or
   production, but it shouldn't stay in the code once its job is done.
5. Set the same `TRUSTED_PROXIES` on staging and production, then re-export
   their settings (below).

## Drift check

Railway has no dashboard export, so `scripts/railway_settings.py` reads the
settings through Railway's public GraphQL API. It needs an account or
workspace token. Keep the token in your shell and never commit it.

```sh
export RAILWAY_API_TOKEN=...      # Railway account/workspace token
export RAILWAY_PROJECT_ID=...     # from the project's settings

python3 scripts/railway_settings.py check  --env testing   # compare live, write nothing
python3 scripts/railway_settings.py export --env testing   # write deploy/railway-settings/testing.json
python3 scripts/railway_settings.py verify                 # compare every committed snapshot
```

After changing any service setting or variable, run `export` for that
environment and commit the snapshot. The test suite then fails if it differs
from `railway.json`. Before relying on the record, run `check` against each
environment. A change made in the dashboard is only caught once it has been
exported or checked.

The comparison covers:
- builder, start command, health check path and timeout, restart policy and
  retries, replicas = 1
- the required variables are present
- `APP_ENV` matches the environment
- overlap and draining match `railway.json`
- `RAILPACK_PYTHON_VERSION` is absent
- `ENABLE_TEST_RESET` and `LOG_PROXY_PEERS` are set on testing only

Snapshots record variable **names** only, plus the values of a short allowlist
of non-secret variables. The test fails if a snapshot records any other value.

Limits:
- The builder and health check timeout aren't documented as readable through
  Railway's API. The script tries to read them; if Railway refuses, the field
  is reported as `UNVERIFIED` (a test warning, not a failure), and you must check
  it in the dashboard.
- The volume mount isn't covered. Check it by hand.
- The script has not been run against a live Railway project yet. Expect to
  adjust the queries on first use.

You can also write a snapshot by hand from the dashboard, in the same format
with `"source": "manual"`.

## Admin > Logs

Every feature records what it does in the `event_log` table, and admins read
it in the app under **Admin > Logs** (or `GET /api/admin/logs` (newest first; filter with `category` and
`level`, page with `before_id`)). Events are also written to the process logs.

| Category   | Events |
|------------|--------|
| `system`   | `started` (version, migrations applied, admin status), `startup_failed`, `backup_failed`, `outdated_client_refused` |
| `auth`     | `registered`, `login`, `login_failed`, `logout` |
| `account`  | `password_changed`, `password_change_failed`, `signed_out_everywhere`, `account_deleted`, `account_delete_failed`, `account_delete_refused` |
| `admin`    | `bootstrapped_owner`, `bootstrap_failed`, `bootstrap_password_still_set`, `admin_granted`, `admin_revoked`, `owner_change_refused` |
| `security` | `rate_limited` (at most once per key every 5 minutes), `cross_origin_refused` |
| `testing`  | `database_reset` |
| `example`  | `item_created`, `item_updated`, `item_deleted`, `item_change_refused` (the example feature; gone once an app drops it) |

IP addresses are stored encrypted with `FIELD_ENCRYPTION_KEY`. A failed login
records the account id if the account exists, never the attempted username.
Events older than `LOG_RETENTION_DAYS` are deleted at startup and on every
backup interval. `GET /api/admin/stats` shows the time of the last successful
backup and the last backup error.

New features must record their events here too.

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
- **No manual deploy after a push.** A push to `staging` or `main` already
  deploys that environment, and a manual deploy restarts it a second time.
  Saving variable changes also redeploys, so make those changes between test
  runs.

## Settings verification checklist

Run this for each of `testing`, `staging` and `production` when a service is
created, after any settings change, and whenever Railway's docs change how
settings are stored:

1. Run `scripts/railway_settings.py check --env <env>`. Fix any `DRIFT`, then
   check each `UNVERIFIED` item by hand in the service's Settings.
2. Confirm the volume is attached at the expected mount path and that
   `<slug>.db` is present there.
3. Confirm no memory limit has been added.
4. Run `export --env <env>` and commit the snapshot.
5. Redeploy (by pushing to the environment's branch rather than deploying
   manually) and verify:
   - `GET /health/live` returns 200 right away
   - `GET /health/ready` returns 200 with the expected `version`
   - the previous deployment's logs end with `final encrypted backup written`
     (this shows SIGTERM reached the app inside the draining window)

## Backup and restore

The app keeps one encrypted copy of the database at
`$RAILWAY_VOLUME_MOUNT_PATH/backup/<slug>.db.enc`. It is refreshed every
`BACKUP_INTERVAL_SECONDS` and again on shutdown. The copy is on the same volume
as the database, so it protects against corruption and bad writes but not
against losing the volume. Download it from time to time if that matters.

To restore:

```sh
BACKUP_ENCRYPTION_KEY=... python3 scripts/restore_backup.py <slug>.db.enc restored.db
```

Then stop the service, replace `<slug>.db` with `restored.db`, delete any
`<slug>.db-wal` and `<slug>.db-shm` files, and start the service again.
