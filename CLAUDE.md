# Pub Golf: notes for agents

Start here, then read [README.md](README.md),
[docs/TEMPLATE.md](docs/TEMPLATE.md) (layout, rules, how to build a feature,
client API) and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) (Railway).

## Where things stand

- Pub Golf is a PWA for keeping score at pub golf. It is built on
  `billnowlin-esf/pwa-template`, which is the git remote `template`. The app
  version is in `app/version.py`; the template version is in
  `core/template_version.py`.
- **There are no game features yet.**
  - `static/app/home.js` is a placeholder home screen.
  - `app/schema.py` and `app/routes.py` are empty.
  - Sign-up, sign-in, account, admin (Logs, Users), offline queueing and
    updates all come from the template.
- The template's example feature (a shared list) was dropped from this app.
  Its code in `pwa-template` (`app/example/`, `static/app/example/`,
  `tests/app/test_example.py`) is the reference pattern for an offline-safe
  feature.

## The owner's rules

From the original brief, in the owner's words:

- "Ask me before making choices that aren't covered here"
- "Never commit keys"
- "Store secrets only as Railway service variables, never in the repo"
- "Each environment needs its own values for every encryption key, the signing
  key, and any third-party API keys"
- "Never share secrets or volumes between environments"
- "Don't also trigger a manual deploy after a push"
- "Don't set a replica memory limit"

The owner has also said:

- The Railway dashboard is the source of truth for Railway settings.
- Versions stay in 0.x until the first finished release, which will be 1.0.0.
  Bump the patch number for fixes and the minor number for features.

## How changes land

- **Branch flow:** feature branch → pull request into `staging` → check it on
  the staging deployment → pull request from `staging` into `main`.
  - Merge with a merge commit, never squash or rebase. Squashing loses the
    merge that records the template, and template updates stop merging
    cleanly.
  - Every push to `staging` or `main` deploys that environment.
- **Version bumps:**
  - Every change to shipped files bumps `VERSION` in `app/version.py`, with an
    entry at the top of `static/app/changelog.json`. Shipped files are
    `core/`, `app/`, `static/`, `app.json`, `requirements.txt`, `Procfile`,
    `railway.json` and `.python-version`.
  - Docs and tests need no bump.
  - Run `scripts/install-hooks.sh` once per clone. The hooks and CI enforce
    the bump.
- **Template-owned files:** `core/`, `static/core/`, `scripts/`, `.githooks/`,
  `.github/`, `docs/`, and `tests/` outside `tests/app/`.
  - Change them in `pwa-template`: bump `TEMPLATE_VERSION` there and push to
    its `main`.
  - Then merge the template here with `git merge --no-commit template/main`
    and bump `VERSION` ([how](docs/TEMPLATE.md#pull-in-template-updates)).
  - A local edit to a core file conflicts with the next template update. If
    you can't reach `pwa-template`, ask the owner.
- **Tests:**
  - `.venv/bin/python -m pytest` runs the unit tests.
  - `node tests/e2e/run.js` runs the browser check; setup is in
    docs/TEMPLATE.md.
  - CI runs both on every push to `staging` or `main` and on every pull
    request.

## Environments

| Railway environment | Branch    | `APP_ENV`    | Address |
|---------------------|-----------|--------------|---------|
| staging             | `staging` | `staging`    | https://web-staging-65459c14.up.railway.app |
| production          | `main`    | `production` | https://pubgolf.billnowlin.com (DNS at Squarespace, being set up) |

- **There is no testing environment.** `ENABLE_TEST_RESET` and
  `LOG_PROXY_PEERS` are refused unless `APP_ENV=testing`, so neither can be
  used yet.
- **`main` lags behind.** It still holds the first backend scaffold, so
  production serves the app only after the first pull request from `staging`
  into `main`.
- **The owner is claimed on staging.** The owner registered an account and
  used Admin setup.
- **Railway shared variables are per environment.** Staging can't reference
  production's values, and secrets must not be shared anyway. Each
  environment has its own.
- **Railway's edge:**
  - It redirects HTTP to HTTPS with a 301, which turns a POST into a GET.
  - It always sends `X-Forwarded-Proto: https`.
  - Railway's docs list `X-Real-IP` among the headers it sets, but not
    `X-Forwarded-For`. `core/clientip.py` reads only `X-Forwarded-For`, so
    check what the edge really sends before relying on `TRUSTED_PROXIES`.
- **Chrome's "deceptive site" warning.** Chrome showed "Check your passwords:
  you just entered your password on a deceptive site" on the staging address.
  - This is Chrome's password-reuse check reacting to a new
    `up.railway.app` address. It is not a bug in the app.
  - A custom domain avoids it.

## Waiting on the owner (ask before building)

1. **Game rules.** These questions went to the owner and are not answered yet:
   1. Do players make their own accounts, or does an organiser add names?
   2. Who enters scores: each player, or one scorekeeper?
   3. Do people play as individuals or in teams?
   4. Penalties and bonuses: a fixed list, or set per game?
2. **A proposed first version (not approved yet):**
   - A course: an ordered list of holes (pubs and drinks), each with a par.
   - A game started from a course, which players join with a short code.
   - A scorecard per player: strokes per hole, plus penalties and bonuses.
   - A live leaderboard.
   - Score entry goes through the outbox so it works offline. Every action
     goes in the event log.
3. **Rate limits will block groups. Fix this before real games.**
   - `TRUSTED_PROXIES` is empty, so the app sees every request as coming from
     Railway's proxy. The per-IP limits in `core/ratelimit.py` then act as
     one limit shared by all players:
     - sign-up: 10 per hour
     - sign-in: 30 per 5 minutes
     - API: 600 per minute
   - Even with the proxy range known, players on the same pub Wi-Fi share one
     IP.
   - The procedure for finding the proxy range (docs/DEPLOYMENT.md →
     `TRUSTED_PROXIES`) needs `LOG_PROXY_PEERS`, which is testing-only. The
     owner was asked whether to allow it on staging and hasn't answered.
   - Any fix is a template change: `core/ratelimit.py`, `core/clientip.py`,
     `core/config.py`.

## Things the owner still has to do

These are dashboard jobs; remind the owner rather than working around them.

- In GitHub, turn off squash and rebase merging for `pub-golf` and
  `pwa-template`.
- Set `APP_ENV=production` on the production service before the first
  `staging` → `main` pull request.
- Remove `ADMIN_BOOTSTRAP_PASSWORD` from staging. The owner is claimed, and
  Admin > Logs warns until it's removed.
- Add the custom domain `pubgolf.billnowlin.com` to production. The steps are
  in README.md → Addresses.
- No Railway settings snapshot is committed yet, so the snapshot test skips.
  `scripts/railway_settings.py export` needs a Railway token in the owner's
  shell.

## Gotchas

- **Client scripts:**
  - They are classic scripts in one global scope. Wrap each file in an IIFE.
    Only `Core` and `App` may be globals, and a test enforces it.
  - No inline scripts, inline `style` attributes or `eval`: the CSP blocks
    them.
  - Element IDs in app files never start with `core-`.
- **Offline writes:**
  - The client picks the id (a UUID) and sends the write through
    `Core.outbox`.
  - The server uses `require_fence` and `check_and_advance`.
  - A change that can never succeed raises `FinalRefusal`.
  - The example feature shows the whole pattern.
- **Browser tests (Playwright strict mode):**
  - Scope selectors, for example `#core-nav a` or `.core-list li`.
  - The router replaces the view on each screen change. Sign-in and register
    use the same field names, so wait for the screen's heading before filling
    a form.
- **Tests read the app name** from `core.identity.load()`. Never hard-code
  "pubgolf".
- **One process only:** never add `--workers`, and never scale above one
  replica. SQLite allows one writer.
