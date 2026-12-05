// Browser end-to-end check of the core client (and the example feature, when
// the app still has it) against a real uvicorn. Template-owned.
//
//   npm install --prefix tests/e2e        # once: Playwright, pinned in tests/e2e/package.json
//   (cd tests/e2e && npx playwright install chromium)
//   node tests/e2e/run.js
//
// Env: PYTHON (default .venv/bin/python or python3), E2E_PORT (8090),
// E2E_OUT (where screenshots and the server log go; default a temp folder).
// It starts its own server with throwaway keys and data, and makes two copies
// of the repository with higher versions to test the update paths.
const { chromium } = require('playwright');
const { spawn } = require('child_process');
const http = require('http');
const fs = require('fs');
const os = require('os');
const crypto = require('crypto');
const path = require('path');

const REPO = path.resolve(__dirname, '..', '..');
const PY = process.env.PYTHON || (fs.existsSync(path.join(REPO, '.venv/bin/python')) ? path.join(REPO, '.venv/bin/python') : 'python3');
const PORT = process.env.E2E_PORT || '8090';
const BASE = `http://127.0.0.1:${PORT}`;
const WORK = fs.mkdtempSync(path.join(os.tmpdir(), 'pwa-e2e-'));
const OUT = process.env.E2E_OUT || WORK;
fs.mkdirSync(OUT, { recursive: true });
const DATA = path.join(WORK, 'data');
const BOOT = 'bootstrap-secret-123456';
const key = () => crypto.randomBytes(32).toString('base64url');
const KEYS = { SESSION_SIGNING_KEY: key(), FIELD_ENCRYPTION_KEY: key(), BACKUP_ENCRYPTION_KEY: key() };
const serverLog = fs.createWriteStream(path.join(OUT, 'server.log'));

const APP = JSON.parse(fs.readFileSync(path.join(REPO, 'app.json'), 'utf8'));
const HAS_EXAMPLE = APP.client.scripts.includes('/app/example/list.js');
const versionSrc = fs.readFileSync(path.join(REPO, 'app/version.py'), 'utf8');
const VERSION = /^VERSION\s*=\s*"([^"]+)"/m.exec(versionSrc)[1];
const bump = (v, n) => { const p = v.split('.').map(Number); p[2] += n; return p.join('.'); };
const V1 = bump(VERSION, 1);  // a new deploy, same minimum: banner
const V2 = bump(VERSION, 2);  // a new deploy that raises the minimum: blocking screen

// A copy of the repository serving another version.
function copyWithVersion(name, version, minBuild) {
  const dir = path.join(WORK, name);
  const skip = new Set(['.git', '.venv', 'data', 'node_modules', '__pycache__', '.pytest_cache']);
  fs.cpSync(REPO, dir, { recursive: true, filter: (src) => !skip.has(path.basename(src)) });
  let text = fs.readFileSync(path.join(dir, 'app/version.py'), 'utf8').replace(/^VERSION\s*=\s*"[^"]+"/m, `VERSION = "${version}"`);
  if (minBuild) text = text.replace(/^MIN_CLIENT_BUILD\s*=\s*"[^"]+"/m, `MIN_CLIENT_BUILD = "${minBuild}"`);
  fs.writeFileSync(path.join(dir, 'app/version.py'), text);
  return dir;
}
const COPY_A = copyWithVersion('copyA', V1);
const COPY_B = copyWithVersion('copyB', V2, V2);

let server = null;
const results = [];
function ok(name) { results.push(['PASS', name]); console.log('PASS', name); }
function fail(name, err) { results.push(['FAIL', name, String(err)]); console.log('FAIL', name, err); }
async function step(name, fn) { try { await fn(); ok(name); } catch (e) { fail(name, e && e.stack || e); throw e; } }
// Steps that use the example feature; skipped once an app has dropped it.
async function exampleStep(name, fn) {
  if (!HAS_EXAMPLE) { results.push(['SKIP', name]); console.log('SKIP', name, '(no example feature)'); return; }
  await step(name, fn);
}
function assert(cond, msg) { if (!cond) throw new Error('assertion failed: ' + msg); }
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));

function get(url) {
  return new Promise((resolve) => {
    http.get(url, (res) => { let b = ''; res.on('data', (c) => b += c); res.on('end', () => resolve({ status: res.statusCode, body: b })); })
      .on('error', () => resolve({ status: 0, body: '' }));
  });
}

async function startServer(dir) {
  const env = { ...process.env, APP_ENV: 'development', DATA_DIR: DATA, ADMIN_BOOTSTRAP_PASSWORD: BOOT, ...KEYS };
  server = spawn(PY, ['-m', 'uvicorn', 'app.main:app', '--no-proxy-headers', '--host', '127.0.0.1', '--port', PORT],
    { cwd: dir, env, stdio: ['ignore', 'pipe', 'pipe'] });
  server.stdout.pipe(serverLog, { end: false }); server.stderr.pipe(serverLog, { end: false });
  for (let i = 0; i < 200; i++) {
    if ((await get(BASE + '/health/ready')).status === 200) return;
    await sleep(100);
  }
  throw new Error('server never became ready');
}
async function stopServer() {
  if (!server) return;
  const proc = server; server = null;
  const exited = new Promise((r) => proc.once('exit', r));
  proc.kill('SIGTERM');
  await exited;
}

const consoleProblems = [];
function watch(page, who) {
  page.on('pageerror', (e) => consoleProblems.push(`${who} pageerror: ${e.message}`));
  page.on('console', (m) => {
    if (m.type() !== 'error' && m.type() !== 'warning') return;
    const t = m.text();
    // Expected while offline, while the server is down, and for refused requests.
    if (/Failed to load resource|ERR_INTERNET_DISCONNECTED|ERR_CONNECTION_REFUSED|outbox: the server refused|blocked by Playwright/.test(t)) return;
    consoleProblems.push(`${who} console.${m.type()}: ${t}`);
  });
}

async function listTexts(page) {
  return page.locator('.example-item').evaluateAll((els) => els.map((e) => ({
    text: e.querySelector('.example-text').textContent, queued: !!e.querySelector('.core-badge'), done: e.querySelector('input').checked })));
}
async function waitFor(fn, what, timeout = 20000) {
  const end = Date.now() + timeout;
  let last;
  while (Date.now() < end) { last = await fn(); if (last) return last; await sleep(150); }
  throw new Error('timed out waiting for ' + what);
}
async function serverItems(page) {
  return page.evaluate(async () => (await (await fetch('/api/example/items', { cache: 'no-store' })).json()).items.map((i) => i.text));
}

(async () => {
  const browser = await chromium.launch();
  const ctxA = await browser.newContext({ viewport: { width: 390, height: 844 } });
  const alice = await ctxA.newPage(); watch(alice, 'alice');
  let ctxB, bob;
  try {
    await startServer(REPO);

    await step('first visit lands on sign-in', async () => {
      await alice.goto(BASE + '/');
      await alice.waitForURL(/#\/sign-in$/);
      await alice.getByRole('heading', { name: `Sign in to ${APP.name}` }).waitFor();
      assert(await alice.locator('#core-nav a').count() === 0, 'no nav while signed out');
    });

    await step('register, service worker takes control', async () => {
      await alice.getByRole('link', { name: 'Create one' }).click();
      // Wait for the register screen: the sign-in screen has a Username field too.
      await alice.getByRole('heading', { name: 'Create an account' }).waitFor();
      await alice.getByLabel('Username').fill('alice');
      await alice.getByLabel('Display name (optional)').fill('Alice');
      await alice.getByLabel('Password', { exact: true }).fill('alice password 1');
      await alice.getByRole('button', { name: 'Create account' }).click();
      await alice.waitForURL(/#\/$/);
      await alice.locator('#core-nav').getByRole('link', { name: 'Account' }).waitFor();
      await waitFor(() => alice.evaluate(() => !!navigator.serviceWorker.controller), 'sw controller');
      const build = await alice.evaluate(() => CLIENT_BUILD);
      assert(build === VERSION, 'CLIENT_BUILD ' + build);
    });
    await alice.screenshot({ path: path.join(OUT, '01-home.png') });

    await step('admin setup makes alice admin and owner', async () => {
      await alice.getByRole('link', { name: 'Admin setup' }).click();
      await alice.getByLabel('Bootstrap password').fill(BOOT);
      await alice.getByRole('button', { name: 'Become admin' }).click();
      await alice.waitForURL(/#\/admin$/);
      await alice.getByRole('heading', { name: 'Overview' }).waitFor();
      assert(await alice.locator('#core-nav a', { hasText: 'Admin setup' }).count() === 0, 'setup link gone');
      assert(await alice.locator('.core-screen').count() === 1, 'one screen rendered');
    });

    await step('admin logs and users', async () => {
      await alice.getByRole('link', { name: 'Logs' }).click();
      await alice.locator('.core-log li', { hasText: 'bootstrapped_owner' }).first().waitFor();
      await alice.locator('.core-log li', { hasText: 'registered' }).first().waitFor();
      await alice.screenshot({ path: path.join(OUT, '02-logs.png'), fullPage: true });
      await alice.getByRole('link', { name: 'Users' }).click();
      await alice.locator('.core-badge', { hasText: 'owner' }).waitFor();
      assert(await alice.getByLabel('Admin: alice').isDisabled(), 'owner toggle disabled');
    });

    await step('the service worker leaves event streams to the network', async () => {
      await ctxA.setOffline(true);
      const seen = await alice.evaluate(async () => {
        const ask = async (headers) => {
          try {
            const r = await fetch('/api/meta/version', { headers, cache: 'no-store' });
            return r.headers.get('X-Served-By') || 'network';
          } catch (e) { return 'failed'; }
        };
        return { plain: await ask({}), stream: await ask({ Accept: 'text/event-stream' }) };
      });
      await ctxA.setOffline(false);
      // Offline, the worker answers an ordinary GET itself. A request it left
      // alone has nobody to answer it, so it fails.
      assert(/^sw-/.test(seen.plain), 'an ordinary GET is answered by the worker: ' + seen.plain);
      assert(seen.stream === 'failed', 'a stream request is left to the network: ' + seen.stream);
    });

    await exampleStep('add an item online', async () => {
      await alice.locator('#core-nav').getByRole('link', { name: 'List' }).click();
      await alice.getByLabel('New item').fill('Buy limes');
      await alice.getByLabel('New item').press('Enter');
      await waitFor(async () => (await listTexts(alice)).some((i) => i.text === 'Buy limes' && !i.queued), 'synced item');
    });

    await exampleStep('offline: change is queued, app reopens offline, syncs when back', async () => {
      await ctxA.setOffline(true);
      await alice.getByLabel('New item').fill('Offline item');
      await alice.getByLabel('New item').press('Enter');
      await waitFor(async () => (await listTexts(alice)).some((i) => i.text === 'Offline item' && i.queued), 'queued item');
      await waitFor(async () => /Offline · 1 unsynced/.test(await alice.locator('#core-status').textContent()), 'status');
      await alice.reload();
      await alice.getByRole('heading', { name: 'Shared list' }).waitFor();
      await alice.getByText('Offline: showing the last copy').waitFor();
      const items = await listTexts(alice);
      assert(items.some((i) => i.text === 'Buy limes' && !i.queued), 'cached item shown offline');
      assert(items.some((i) => i.text === 'Offline item' && i.queued), 'queued item shown offline');
      await alice.screenshot({ path: path.join(OUT, '03-offline.png') });
      await ctxA.setOffline(false);
      await waitFor(async () => (await listTexts(alice)).every((i) => !i.queued) && (await listTexts(alice)).length === 2, 'synced after online');
      assert((await serverItems(alice)).includes('Offline item'), 'server has the offline item');
    });

    await exampleStep('server down: change is kept and sent after restart', async () => {
      await stopServer();
      await alice.getByLabel('New item').fill('While down');
      await alice.getByLabel('New item').press('Enter');
      await waitFor(async () => (await listTexts(alice)).some((i) => i.text === 'While down' && i.queued), 'queued while down');
      await sleep(1500);
      await startServer(REPO);
      await waitFor(async () => (await listTexts(alice)).some((i) => i.text === 'While down' && !i.queued), 'sent after restart', 40000);
      assert((await serverItems(alice)).includes('While down'), 'server has it');
    });

    ctxB = await browser.newContext({ viewport: { width: 390, height: 844 } });
    bob = await ctxB.newPage(); watch(bob, 'bob');

    await step('a second user registers without admin rights', async () => {
      await bob.goto(BASE + '/#/register');
      await bob.getByRole('heading', { name: 'Create an account' }).waitFor();
      await bob.getByLabel('Username').fill('bob');
      await bob.getByLabel('Password', { exact: true }).fill('bob password 12');
      await bob.getByRole('button', { name: 'Create account' }).click();
      await bob.locator('#core-nav').getByRole('link', { name: 'Account' }).waitFor();
      assert(await bob.locator('#core-nav a', { hasText: 'Admin' }).count() === 0, 'bob has no admin links');
      await bob.goto(BASE + '/#/admin/logs');
      await bob.waitForURL(/#\/$/);  // admins only: sent home
    });

    await exampleStep('final refusal: edit of an item deleted elsewhere is dropped and logged', async () => {
      await ctxA.setOffline(true);
      await alice.getByLabel('Done: Buy limes').check();
      await waitFor(async () => (await listTexts(alice)).some((i) => i.text === 'Buy limes' && i.queued), 'queued tick');

      await bob.locator('#core-nav').getByRole('link', { name: 'List' }).click();
      await bob.getByRole('button', { name: 'Delete Buy limes' }).click();
      await bob.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
      await waitFor(async () => !(await listTexts(bob)).some((i) => i.text === 'Buy limes'), 'bob deleted');
      await waitFor(async () => (await serverItems(bob)).indexOf('Buy limes') === -1, 'deleted on server');

      await ctxA.setOffline(false);
      await alice.getByText('A change was refused by the server').waitFor({ timeout: 20000 });
      await waitFor(async () => !(await listTexts(alice)).some((i) => i.text === 'Buy limes'), 'gone for alice');
      await alice.locator('#core-nav').getByRole('link', { name: 'Account' }).click();
      await alice.getByRole('heading', { name: 'Refused by the server' }).waitFor();
      await alice.locator('.core-list li', { hasText: 'Tick "Buy limes"' }).waitFor();
      await alice.getByText('Everything is synced.').waitFor();
      await alice.screenshot({ path: path.join(OUT, '04-account.png'), fullPage: true });
      await alice.goto(BASE + '/#/admin/logs');
      await alice.getByLabel('Category').fill('example');
      await alice.getByRole('button', { name: 'Filter' }).click();
      await alice.locator('.core-log li', { hasText: 'item_change_refused' }).first().waitFor();
      await alice.locator('.core-log li', { hasText: 'gone: the item was deleted' }).first().waitFor();
    });

    await step('account basics: password, sign out everywhere, delete; owner protected', async () => {
      await bob.locator('#core-nav').getByRole('link', { name: 'Account' }).click();
      await bob.getByLabel('Current password').fill('bob password 12');
      await bob.getByLabel('New password').fill('bob password 34');
      await bob.getByRole('button', { name: 'Change password' }).click();
      await bob.getByText('Password changed.').waitFor();
      await bob.getByRole('button', { name: 'Sign out everywhere' }).click();
      await bob.getByRole('dialog').getByRole('button', { name: 'Sign out everywhere' }).click();
      await bob.waitForURL(/#\/sign-in$/);
      await bob.getByRole('heading', { name: `Sign in to ${APP.name}` }).waitFor();
      await bob.getByLabel('Username').fill('bob');
      await bob.getByLabel('Password').fill('bob password 34');
      await bob.getByRole('button', { name: 'Sign in' }).click();
      await bob.locator('#core-nav').getByRole('link', { name: 'Account' }).click();
      await bob.locator('section', { hasText: 'Delete account' }).getByLabel('Password').fill('bob password 34');
      await bob.getByRole('button', { name: 'Delete my account' }).click();
      await bob.getByRole('dialog').getByRole('button', { name: 'Delete' }).click();
      await bob.waitForURL(/#\/sign-in$/);
      await bob.getByText('Your account was deleted.').waitFor();
      await alice.goto(BASE + '/#/account');
      await alice.getByText("This is the protected owner account, so it can't be deleted.").waitFor();
    });

    await step('new deploy: banner offers reload, reload runs the new build', async () => {
      await stopServer();
      await startServer(COPY_A);
      await alice.goto(BASE + (HAS_EXAMPLE ? '/#/example' : '/#/'));
      await alice.evaluate(() => Core.update.check());
      await alice.getByText('A new version is ready.').waitFor({ timeout: 20000 });
      await alice.screenshot({ path: path.join(OUT, '05-banner.png') });
      await alice.locator('#core-banner').getByRole('button', { name: 'Reload' }).click();
      await waitFor(async () => { try { return await alice.evaluate((v) => typeof CLIENT_BUILD !== 'undefined' && CLIENT_BUILD === v, V1); } catch (e) { return false; } }, 'build ' + V1);
      const names = await alice.evaluate(async () => (await caches.keys()));
      assert(names.every((c) => !c.includes(`-${VERSION}-`)), 'old caches removed: ' + names);
    });

    await step('raised minimum: blocking update' + (HAS_EXAMPLE ? ', queued change survives and is sent' : ''), async () => {
      await ctxA.setOffline(true);
      if (HAS_EXAMPLE) {
        await alice.getByRole('heading', { name: 'Shared list' }).waitFor();
        await alice.getByLabel('New item').fill('Queued before update');
        await alice.getByLabel('New item').press('Enter');
        await waitFor(async () => (await listTexts(alice)).some((i) => i.text === 'Queued before update' && i.queued), 'queued');
      }
      await alice.evaluate(() => Core.on('update:required', () => sessionStorage.setItem('sawBlocker',
        document.getElementById('core-blocker').hidden ? 'hidden' : 'shown')));
      await stopServer();
      await startServer(COPY_B);
      await ctxA.setOffline(false);
      if (!HAS_EXAMPLE) await alice.evaluate(() => Core.session.refresh());  // any API response carries the minimum
      await waitFor(async () => { try { return await alice.evaluate((v) => typeof CLIENT_BUILD !== 'undefined' && CLIENT_BUILD === v, V2); } catch (e) { return false; } }, 'build ' + V2, 30000);
      assert(await alice.evaluate(() => sessionStorage.getItem('sawBlocker')) === 'shown', 'blocker was shown');
      if (HAS_EXAMPLE) {
        await waitFor(async () => (await listTexts(alice)).some((i) => i.text === 'Queued before update' && !i.queued), 'sent by new build', 30000);
        assert(await alice.evaluate(async () => (await Core.outbox.log()).every((e) => e.item.body?.text !== 'Queued before update')), 'not refused');
        await alice.goto(BASE + '/#/admin/logs');
        await alice.locator('.core-log li', { hasText: 'outdated_client_refused' }).first().waitFor();
      }
    });

    await step('blocking screen renders for an outdated client', async () => {
      // A context that never saw a service worker: load the page, then fake an older build.
      const ctxC = await browser.newContext({ viewport: { width: 390, height: 844 }, serviceWorkers: 'block' });
      const c = await ctxC.newPage(); watch(c, 'carol');
      await c.goto(BASE + '/');
      await c.waitForURL(/#\/sign-in$/);
      await c.evaluate(() => Core.update.checkMin('9.9.9'));
      await c.getByRole('heading', { name: 'Update required' }).waitFor();
      await c.screenshot({ path: path.join(OUT, '06-blocker.png') });
      assert(await c.locator('#core-view').isHidden(), 'app hidden behind blocker');
      await ctxC.close();
    });
  } catch (e) {
    // already reported by step()
  } finally {
    await browser.close();
    await stopServer();
    console.log('\nconsole problems:', consoleProblems.length ? '\n  ' + consoleProblems.join('\n  ') : 'none');
    const failed = results.filter((r) => r[0] === 'FAIL').length;
    const skipped = results.filter((r) => r[0] === 'SKIP').length;
    console.log(`\n${results.length - failed - skipped} passed, ${failed} failed, ${skipped} skipped. Screenshots and server log: ${OUT}`);
    for (const scratch of ['copyA', 'copyB', 'data']) fs.rmSync(path.join(WORK, scratch), { recursive: true, force: true });
    process.exit(failed || consoleProblems.length ? 1 : 0);
  }
})();
