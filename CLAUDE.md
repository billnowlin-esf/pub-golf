# Pub Golf: notes for agents

Start here, then read [README.md](README.md),
[docs/TEMPLATE.md](docs/TEMPLATE.md) (layout, rules, how to build a feature,
client API) and [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md) (Railway).

## Where things stand

- Pub Golf is a PWA for planning a pub golf round and keeping score while you
  play. It is built on `billnowlin-esf/pwa-template`, which is the git remote
  `template`. The app version is in `app/version.py`; the template version is
  in `core/template_version.py`.
- **The first playable version (0.4.x) is on `staging` and in production:**
  - **Games:** plan a game (course, players, penalties), start it, score it,
    finish it. Past games stay as scorecards, and a new game can copy an old
    one's course and players.
  - **Scoring:** strokes are sips, lowest total against par wins, ties share a
    place. Tap + or − beside a name, or tap the name for a number pad, quick
    penalties and a note.
  - **The tab (0.4.0):** each hole can carry what its drinks cost, in dollars,
    and which player paid. It is added from a chip on the hole in Play or from
    "The tab" card on the Board, which also shows the total and what each
    player has put in. Each hole has one amount and one payer. Nothing is
    split or settled up.
  - **Bars:** a shared directory with a Chicago map. Search and map tiles come
    from OpenStreetMap through our own server.
  - **Crew:** an invite link and QR code, the list of accounts, and the
    activity log, which every signed-in user can read.
  - **Settings:** light, dark or follow the phone, per device. One festive
    theme shared by everyone, which changes on every open phone with a 300 ms
    fade.
  - Sign-up, sign-in, account, admin (Logs, Users), offline queueing and
    updates still come from the template.
- **What the owner decided for this version:**
  - Players are names anyone can type. A name can be linked to an account, but
    doesn't have to be.
  - Any signed-in user can score for anyone, edit any game or bar, change the
    festive theme, invite people and read the activity log.
  - Individuals only, no teams.
  - Penalties are a list per game. A new game starts with the four from the
    owner's old scorecards (Get ID taken +10, Home before 10pm +5, Skip a hole
    +4, Throw up +3). The Reddit guide's list is one tap away in Setup.
  - Map data comes from OpenStreetMap through our server, which identifies
    itself as `<app slug>/<version>` and sends nothing about the user.
- **Not built yet:** teams, the guide's 30-minute timer per hole, pairing
  drinking partners, maps outside Chicago, splitting the tab or working out
  who owes whom.

## Where the app code is

- **Server (`app/`):**
  - `games.py`: a game is one document. Every change is a small "op" posted to
    `POST /api/games/{id}/ops`.
    The tab is its own op (`hole.tab`), so editing a hole never touches it.
  - `scoring.py`: standings.
  - `bars.py`, `crew.py`, `settings.py`: the bar directory, people and
    activity, the shared theme.
  - `live.py`: the stream that tells open phones something changed.
  - `maps.py`: the OpenStreetMap tile and search proxy, with caches. A
    search that finds nothing is retried in up to three simpler forms
    (`_simpler`), and the answer says which form matched.
  - `schema.py`: the tables. Ids are client-chosen UUIDs and rows are
    soft-deleted.
- **Client (`static/app/`):**
  - `util.js` (`App.util`): buttons, bottom sheets, menus, steppers.
  - `store.js` (`App.store`): the data layer. What a screen shows is the
    server's copy plus the changes still waiting in the outbox.
  - `live.js`, `theme.js`: the live stream; appearance and festive themes.
  - Screens: `home.js`, `game.js` with `setup.js`, `bars.js`, `crew.js`,
    `settings.js`. `map.js` wraps Leaflet, which is vendored in `vendor/`.
  - `app.css` holds the design tokens (`--pg-*`) and shared pieces (`.pg-*`);
    `seasons.css` holds the festive palettes.
- **Tests:** `tests/app/`. The template's example feature (a shared list) is
  not in this app, so the browser check skips its four example steps.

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
    cleanly. GitHub now offers only merge commits on both repos.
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
| production          | `main`    | `production` | https://pubgolf.billnowlin.com (DNS at Squarespace; live) |

- **There is no testing environment.** `ENABLE_TEST_RESET` and
  `LOG_PROXY_PEERS` are refused unless `APP_ENV=testing`, so neither can be
  used yet.
- **Production runs the app.** The first pull request from `staging` into
  `main` was merged at 0.4.1, and production upgraded from the 0.1.1 scaffold
  on its own. `main` only moves by pull requests from `staging`.
- **The owner is claimed on staging.** The owner registered an account and
  used Admin setup.
- **Railway shared variables are per environment.** Staging can't reference
  production's values, and secrets must not be shared anyway. Each
  environment has its own.
- **The map needs no key or variable.** The server fetches from
  `tile.openstreetmap.org` and `nominatim.openstreetmap.org`, so it must be
  able to reach them.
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

1. **The signed-out rate limits are still shared by everyone.**
   - Signed-in phones are fixed (0.4.1, template 1.0.4). Each one is limited
     on its own: 600 requests a minute per session and 300 per account.
     Scores, map tiles and live reconnects no longer count against a limit
     the whole group shares.
   - `TRUSTED_PROXIES` is still empty, so the app sees every signed-out
     request as coming from Railway's proxy. These limits in
     `core/ratelimit.py` are therefore shared by all visitors:
     - sign-up: 60 per hour
     - sign-in: 30 per 5 minutes (and 10 per 15 minutes per username)
     - API calls made while signed out: 600 per minute
   - They are sized for one group. Heavy signed-out traffic from anywhere
     could still keep people from signing in or signing up for a few minutes.
   - Separating visitors needs the proxy range. The procedure
     (docs/DEPLOYMENT.md → `TRUSTED_PROXIES`) needs `LOG_PROXY_PEERS`, which
     is testing-only, and there is no testing environment. The owner was
     asked whether to allow it on staging and hasn't answered.
   - Any change is a template change: `core/clientip.py`, `core/config.py`.
2. **What to build next.** Teams, the hole timer, partner pairing and
   splitting the tab are not decided. Ask before building them.

## Things the owner still has to do

These are dashboard jobs; remind the owner rather than working around them.

- **On production:** register, claim the owner in Admin setup, then remove
  `ADMIN_BOOTSTRAP_PASSWORD`. Production started on 0.4.1, so the variable is
  set there. Whether the owner has been claimed is not confirmed.
- Remove `ADMIN_BOOTSTRAP_PASSWORD` from staging. The owner is claimed, and
  Admin > Logs warns until it's removed.
- No Railway settings snapshot is committed yet, so the snapshot test skips.
  `scripts/railway_settings.py export` needs a Railway token in the owner's
  shell.

## Gotchas

- **Client scripts:**
  - They are classic scripts in one global scope. Wrap each file in an IIFE.
    Only `Core` and `App` may be globals, and a test enforces it.
  - No inline scripts, inline `style` attributes or `eval`: the CSP blocks
    them.
  - Element IDs in app files never start with `core-`. A template test also
    reads every `id: "..."` in the client files and fails on a repeat, so
    don't write literal ids in app scripts.
  - `Core.h` flattens arrays of children. `element.append(array)` does not:
    spread it.
- **Offline writes:**
  - The client picks the id (a UUID) and sends the write through
    `Core.outbox`.
  - The server uses `require_fence` and `check_and_advance`.
  - A change that can never succeed raises `FinalRefusal`.
  - `app/games.py` and `static/app/store.js` show the whole pattern.
- **Game changes exist twice.** The server applies an op in `app/games.py`.
  The client applies the same op to its own copy in `applyOp`
  (`static/app/store.js`), so the screen changes at once and offline.
  `standings` in `store.js` mirrors `app/scoring.py` the same way. Change
  both sides together.
- **The bottom tab bar is the template's `#core-nav`,** restyled in
  `static/app/app.css`.
  - A new tab needs a route with `nav`, an icon at
    `static/app/icons/nav-<name>.svg`, and its rules beside the other tabs in
    `app.css`.
  - `sectionFor` in `util.js` decides which tab is lit.
  - Don't give `.core-header` a `backdrop-filter`. The fixed tab bar sits
    inside it and would be trapped.
- **Between phones, the change that arrives last wins.** The fence only
  orders changes from one phone.
  - Editing a hole, a player or a bar sends every field, so a late edit from
    a phone that was offline puts its old values back.
  - + and − send the new score, not "one more". Two people tapping + for the
    same player at the same moment count once.
  - A note is sent without the score, so it can't undo one.
  - Changing any of this changes the op format. Ask the owner first.
- **Score taps wait half a second before they are queued** (`scoreSoon` in
  `store.js`), so four taps send one change. Until then the tap is also in
  localStorage (`pubgolf.drafts`) and is queued at the next start if the app
  died first.
- **A redraw of the game screen must not move the page** (0.4.4). On the
  owner's iPhone a + or − tap sent the Play screen back to the top, and the
  next tap hit another player. It never reproduced in Chromium or in desktop
  WebKit (WebKitGTK), so the cause was not pinned down. What 0.4.4 does:
  - The Play screen (`playTab` in `game.js`) is built once and kept. A redraw
    only changes the pieces whose content changed. A player's row and its
    + and − buttons stay the same elements while scores change.
  - Never write `Core.clear(el)` followed by appends on this screen. Build the
    new children first and swap them in with `U.fill(el, ...)`.
  - `inPlace` in the screen's `draw` puts the section's top edge back where it
    was after every redraw, so a notice above it can't push the list down. It
    only works once the page is scrolled: at the very top there is nothing to
    scroll back, and the Offline notice still moves the list by its height.
  - A piece that is kept must be rebuilt when anything it shows, or anything
    its handlers use, changes. Put all of that in its key (0.4.5 added the
    hole id to the hole card's key).
  - If a redraw fails while the game is showing, the game stays and the error
    shows as a notice.
- **Limits** (`app/games.py`, `app/bars.py`): 300 games, 36 holes, 60 players,
  40 penalties in play, 200 penalties per player, 2000 bars. Removed rows are
  kept (soft delete) and count too, up to four times each per-game limit.
- **The map proxy must never tie up the server** (`app/maps.py`). Its routes
  share the thread pool with scoring. Only a few OpenStreetMap requests run
  at once, the rest answer 503 quickly, and there is an hourly tile budget.
  Map tiles also count toward each phone's API rate limit.
- **Place search matches a place's exact name in OpenStreetMap.** That is
  why `maps.py` retries with simpler forms. Searches go out one at a time,
  1.1 seconds apart, so a search that finds nothing can take about five
  seconds. Some holes aren't places at all ("Red Line Slammer"): the bar
  sheet lets people tap the map to place the pin.
- **The live stream (`/api/live`) is opened with POST. Keep it that way.**
  - Service workers from before 0.4.1 answer every GET under `/api/`
    themselves. A stream held open through one keeps it busy, so a new
    version can't take over until the stream ends. A POST skips the worker.
  - Since template 1.0.4 the worker leaves requests for `text/event-stream`
    alone, so GET and `EventSource` are safe with a new worker. A phone keeps
    its old worker until it updates, and POST works with both.
- **The browser check (`tests/e2e/run.js`) expects parts of the template's
  shell:** a link named "Account" in `#core-nav`, no nav links when signed
  out, the home screen at `#/`, and no console errors or warnings at all.
- **Browser tests (Playwright strict mode):**
  - Scope selectors, for example `#core-nav a` or `.core-list li`.
  - The router replaces the view on each screen change. Sign-in and register
    use the same field names, so wait for the screen's heading before filling
    a form.
- **Tests read the app name** from `core.identity.load()`. Never hard-code
  "pubgolf".
- **Map tests never call OpenStreetMap.** `tests/app/test_maps.py` replaces
  `maps._fetch` for every test. Keep it that way: OpenStreetMap's usage
  policy forbids bulk requests.
- **One process only:** never add `--workers`, and never scale above one
  replica. SQLite allows one writer.
