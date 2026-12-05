# The PWA template

A starting point for small, offline-capable progressive web apps:

- **Server:** FastAPI on one uvicorn process, SQLite (WAL) on a Railway volume.
  It provides additive migrations, a startup gate, signed sessions, Argon2id
  passwords, rate limits (per account, per session, and per address when
  signed out), encrypted fields and backups, an event log, a protected owner
  account, and a per-device fence for offline edits.
- **Client:** vanilla JavaScript with no build step. It provides a service
  worker, an IndexedDB outbox for offline writes, an update-required screen,
  sign-in, account and admin screens, and a hash router your screens plug
  into.

Each app is its own repository that started as a copy of `pwa-template` and
keeps it as a git remote, so template fixes merge into every app.

## Who owns which files

The split keeps template merges conflict-free: the template changes its files,
and your app changes its own.

| Template-owned (change these in `pwa-template`) | App-owned (yours) |
|---|---|
| `core/` (server), `core/templates/` (shell, service worker) | `app.json` (name, slug, colours, your client files) |
| `static/core/` (client) | `app/` (version, schema, routes, features) |
| `scripts/`, `.githooks/`, `.github/` | `static/app/` (screens, styles, icons, changelog) |
| `tests/` except `tests/app/`, `tests/helpers.py` (shared helpers) | `tests/app/` |
| `docs/`, `requirements*.txt`, `Procfile`, `railway.json`, `.python-version` | `README.md`, `CLAUDE.md` (notes for AI agents, if any) |

If an app needs a core change, make it in `pwa-template`, release it, and merge
it into the app. A local edit to a core file works, but it conflicts with the
next template update.

## Start a new app

```sh
# 1. Make an empty private repository for the app on GitHub (no README), then:
git clone git@github.com:<you>/pwa-template.git my-app
cd my-app
git remote rename origin template
git remote add origin git@github.com:<you>/my-app.git

# 2. Give it its identity.
python3 scripts/new_app.py --name "My App" --slug myapp --theme "#14507a" \
    --description "What it does." [--drop-example]

# 3. Check and commit.
python3 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
scripts/install-hooks.sh
.venv/bin/python -m pytest
git add -A && git commit -m "Start My App from the PWA template"
git push -u origin main
git push origin main:staging       # if the app has a staging environment
```

`new_app.py` writes `app.json` and the app's version and changelog, draws
placeholder icons in the theme colour, and replaces the README.
`--drop-example` removes the example feature (the shared list). Keep it while
you learn the pattern, and drop it before you ship. Then follow
[DEPLOYMENT.md](DEPLOYMENT.md).

The slug names the database file (`<slug>.db`) and the browser's local
database. Don't change it once the app is deployed.

## Pull in template updates

Do it on a branch and open a pull request into `staging`, like any change:

```sh
git fetch template
git switch -c template-update origin/staging
git merge --no-commit template/main
# bump VERSION in app/version.py, add an entry to static/app/changelog.json
# (e.g. "Template 1.2.0: ...", taken from core/changelog.json)
git commit
```

A template update changes shipped files, so the app's version must go up. The
`pre-merge-commit` hook refuses a plain `git merge` that doesn't bump it,
which is why the merge above uses `--no-commit`. Conflicts should only appear
where the app changed a template-owned file, or where the template changed the
example feature after the app dropped it (keep the deletion).

## Change the template itself

Work in the `pwa-template` repository. A change to anything under `core/`,
`app/`, `static/`, `scripts/`, `.githooks/`, `.github/` or the deploy files
bumps `TEMPLATE_VERSION` in `core/template_version.py`, with an entry at the
top of `core/changelog.json`. The app `VERSION` stays at `0.1.0` in the
template, so it never conflicts with an app's own. The hook and CI enforce this.

## Build a feature

The example feature is a working reference for each step: `app/example/`,
`static/app/example/list.js` and `tests/app/test_example.py`.

### Server

1. **Tables** go in `app/schema.py`. Changes are additive only: new tables,
   new nullable columns, or NOT NULL columns with a constant DEFAULT. Never
   rename or drop anything. Startup migrates automatically. A foreign key to
   `users(id)` says `ON DELETE SET NULL` or `CASCADE`, because users can
   delete their accounts. Add the table to `RESETTABLE_TABLES` so the testing
   reset wipes it.
2. **Routes** go in `app/<feature>/routes.py` under `/api/<feature>`, listed
   in `app/routes.py`. They run behind the core guard: startup gate, rate
   limit (per session when signed in, per address when not), same-origin
   writes, and refusal of outdated clients. Use
   `core.deps.current_user` (or `require_admin`) and `get_db`.
3. **Every change goes in the event log:** `get_state(request).events.record(conn, "thing_done",
   category="<feature>", user_id=..., ip=client_ip(request), detail={...})`
   inside the request's transaction. Never put secrets, passwords or typed
   credentials in `detail`.
4. **Offline-safe writes** follow the example:
   - The client picks the id (a UUID), so a retried create is a no-op.
   - `fence: Fence = Depends(require_fence)` reads `X-Device-Id` and `X-Device-Seq`.
   - `check_and_advance(conn, "<entity>:<id>", fence.device_id, fence.seq)`
     inside `db.transaction(conn)`. `DUPLICATE` means the change was already
     applied, so return success. `STALE` means a newer change from that
     device already won, so raise a final refusal.
   - Raise `FinalRefusal(404 | 409 | 410 | 422, reason)` when the change can
     never succeed. The client drops it and records it, instead of retrying
     forever. Record a `*_refused` event after the rollback, as
     `app/example/routes.py` does.
5. **Sensitive columns** store `FieldCipher` ciphertext and use an `_enc`
   suffix (see how `core/eventlog.py` stores IPs).

### Client

Add a script under `static/app/` and list it in `app.json` → `client.scripts`
(styles go in `client.styles`). Scripts are classic scripts sharing one global
scope. Wrap each file in an IIFE and put anything shared on `App`
(`App.myFeature = ...`). A test fails if a file declares any other global.

```js
(() => {
  const { h, ui } = Core;
  Core.router.add("/scores", {
    title: "Scores",
    access: "user",                    // "guest", "user", "admin" or "any"
    nav: { label: "Scores", order: 20 },
    async render(view) {
      const { data, fromCache } = await Core.api.get("/api/scores");
      view.append(ui.section("Scores", h("p", {}, `${data.items.length} scores`)));
      return () => {};                 // optional cleanup when leaving the screen
    },
  });
})();
```

| API | What it does |
|---|---|
| `Core.h(tag, attrs, ...children)` | Builds an element. Children are text nodes, never HTML, so user data is safe. `on<event>` attrs add listeners |
| `Core.api.get/post/put/del(path, body)` | JSON requests. Resolves `{status, data, fromCache}`; throws `Core.api.ApiError` (`kind`, `status`, `detail`, `retryable`) |
| `Core.outbox.enqueue({method, path, body, entity, label})` | Queues a write and sends it when it can. `entity` is the server's fence key. Events: `outbox:changed`, `outbox:applied`, `outbox:refused` |
| `Core.outbox.pending()` | This user's queued writes, so screens can show them before they sync |
| `Core.session.user` | `null` or `{id, username, display_name, is_admin, is_owner}`. Event: `auth:changed` |
| `Core.router.add/go/setHome` | Screens and navigation (`#/path`, with one `:param` segment allowed) |
| `Core.ui.section/field/submitting/values/confirm/toast/errorMessage` | Cards, labelled inputs, form submit with error display, confirm dialog, toasts, human error text |
| `Core.on(name, fn)` / `Core.emit(name, detail)` | App-wide events. `on` returns an unsubscribe function |
| `Core.uuid()`, `Core.formatTime(seconds)`, `Core.compareVersions(a, b)` | Small helpers |
| `CLIENT_BUILD`, `APP_INFO` | Served by `/build.js`: the release and the app's identity |

Rules the core relies on:

- **No inline scripts, inline `style` attributes or `eval`.** The
  Content-Security-Policy blocks them. Use classes in `static/app/app.css`.
- **Element IDs** in app files never start with `core-`.
- **Writes that must survive offline** go through `Core.outbox`, not
  `Core.api`. Use `Core.api` directly for actions that need an answer now,
  such as admin actions, and tell the user when they're offline.
- **API GETs are cached by the service worker** (network first). Responses
  from `/api/auth`, `/api/account` and `/api/admin` are `no-store` and never
  cached. The cache is cleared on sign-out and when another user signs in.
- **Event streams skip the service worker.** A GET that asks for
  `text/event-stream` (an `EventSource`, or `fetch` with that `Accept`
  header) goes straight to the network. A stream answered by the worker would
  keep it busy, and a new version could not take over until the stream closed.

## Versions and updates

- **Apps stay in 0.x until their first finished release.** While an app is
  being built, bump the patch number for fixes and the minor number for new
  features (0.1.0, 0.1.1, 0.2.0, ...). 1.0.0 is the first finished version
  released to real users; after that, a major bump means a breaking change.
  The template's own number (`core/template_version.py`) is separate and says
  nothing about an app's.
- `app/version.py` holds `VERSION` (the app release) and `MIN_CLIENT_BUILD`.
  Every shipped change bumps `VERSION`, with an entry at the top of
  `static/app/changelog.json`. The pre-commit hook and CI enforce this.
- The client's build (`CLIENT_BUILD`) and the service worker's cache name are
  generated from the release and a hash of the client files. There is nothing
  to bump by hand, and every deploy that changes a client file gives browsers
  a new service worker. Open apps show **"A new version is ready"** with a
  Reload button.
- Raise `MIN_CLIENT_BUILD` when older clients can no longer talk to the
  server safely, for example after an API change. Those clients get the
  blocking **Update required** screen, which updates them. The server refuses
  their writes with 426, so their queued changes wait and are sent by the
  new version.

## Tests and CI

```sh
.venv/bin/python -m pytest                       # server, shell, version rules
npm install --prefix tests/e2e                   # once: Playwright for the browser check
(cd tests/e2e && npx playwright install chromium)
node tests/e2e/run.js                            # browser end-to-end check
```

The browser check starts its own server with throwaway keys. It covers
sign-up, admin setup, Admin > Logs and Users, account basics, both update
paths, and (while the example feature exists) offline queueing, a server
restart, and a refused change. GitHub Actions (`.github/workflows/ci.yml`)
runs the version check, pytest, a syntax check of every script, and the
browser check on every push to `staging` or `main` and every pull request.

Put app tests in `tests/app/`. The fixtures in `tests/conftest.py`
(`client`, `make_client`) and the helpers in `tests/helpers.py` (`register`,
`second_client`, `db_conn`, `BOOT`) are stable.

## Rules for every change

- Bump the version (see above). In the template, bump `TEMPLATE_VERSION`.
- Keep schema changes additive.
- Record every feature's actions in Admin > Logs.
- Don't work around the protected owner. Database triggers enforce it, and
  only the testing reset lifts them, inside its own transaction.
- One process only: never add `--workers`, and never scale replicas.
- Never commit secrets. `.env.example` lists the variable names, and
  [DEPLOYMENT.md](DEPLOYMENT.md) says where the values go.
- Every push to `staging` or `main` deploys that environment. Don't also
  deploy manually. Merge pull requests with a merge commit, never squash or
  rebase ([why](DEPLOYMENT.md#branches-and-environments)).
