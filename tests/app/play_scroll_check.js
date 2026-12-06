// Browser check for the Play screen: tapping + twice on a player far down the list must
// change that player's score, leave the page where it was scrolled, and never leave the
// player list empty or missing in the middle of a redraw (which is what sent iPhones back
// to the top). App-owned; not part of the template's tests/e2e/run.js.
//
//   node tests/app/play_scroll_check.js          (needs .venv and Playwright, as run.js does)
const { chromium } = require('playwright');
const { spawn } = require('child_process');
const http = require('http'), fs = require('fs'), os = require('os'), crypto = require('crypto'), path = require('path');
const REPO = path.resolve(__dirname, '..', '..'), PORT = process.env.E2E_PORT || '8097', BASE = `http://127.0.0.1:${PORT}`;
const WORK = fs.mkdtempSync(path.join(os.tmpdir(), 'pg-repro-'));
const key = () => crypto.randomBytes(32).toString('base64url');
const sleep = (ms) => new Promise((r) => setTimeout(r, ms));
const get = (u) => new Promise((res) => http.get(u, (r) => { r.resume(); res(r.statusCode); }).on('error', () => res(0)));
(async () => {
  const server = spawn(path.join(REPO, '.venv/bin/python'), ['-m', 'uvicorn', 'app.main:app', '--no-proxy-headers', '--host', '127.0.0.1', '--port', PORT],
    { cwd: REPO, env: { ...process.env, APP_ENV: 'development', DATA_DIR: path.join(WORK, 'data'), ADMIN_BOOTSTRAP_PASSWORD: 'bootstrap-secret-123456',
      SESSION_SIGNING_KEY: key(), FIELD_ENCRYPTION_KEY: key(), BACKUP_ENCRYPTION_KEY: key() }, stdio: 'ignore' });
  let code = 0;
  try {
    for (let i = 0; i < 200 && (await get(BASE + '/health/ready')) !== 200; i++) await sleep(100);
    const browser = await chromium.launch();
    const ctx = await browser.newContext({ viewport: { width: 390, height: 700 }, hasTouch: true, isMobile: true });
    const page = await ctx.newPage();
    page.on('pageerror', (e) => console.log('pageerror', e.message));
    await page.goto(BASE + '/');
    await page.getByRole('link', { name: 'Create one' }).click();
    await page.getByRole('heading', { name: 'Create an account' }).waitFor();
    await page.getByLabel('Username').fill('alice');
    await page.getByLabel('Password', { exact: true }).fill('alice password 1');
    await page.getByRole('button', { name: 'Create account' }).click();
    await page.waitForURL(/#\/$/);
    const id = await page.evaluate(async () => {
      const id = Core.uuid();
      const holes = [1, 2, 3].map((n) => ({ id: Core.uuid(), bar_id: null, bar_name: 'Bar ' + n, drink: 'Pint', par: 3, water: false, bunker: false, note: '' }));
      const players = Array.from({ length: 16 }, (_, i) => ({ id: Core.uuid(), name: 'Player ' + (i + 1), user_id: null }));
      await App.store.op(id, { type: 'game.create', title: 'Repro', play_date: '', holes, players, rules: [] }, 'create');
      await App.store.op(id, { type: 'game.status', status: 'live' }, 'start');
      return id;
    });
    await page.goto(BASE + '/#/games/' + id);
    await page.locator('.pg-players li').nth(15).waitFor();
    await sleep(1500);
    const rows = page.locator('.pg-players li');
    const plus = rows.nth(13).getByRole('button', { name: /One more/ });
    await plus.scrollIntoViewIfNeeded();
    await page.evaluate(() => window.scrollTo(0, document.documentElement.scrollHeight));
    await sleep(300);
    const y0 = await page.evaluate(() => window.scrollY);
    await page.evaluate(() => { window.__gaps = 0;
      const box = document.querySelector('.pg-players').parentElement;
      new MutationObserver((records) => { for (const r of records) if (r.removedNodes.length && !r.addedNodes.length) window.__gaps += 1; })
        .observe(box, { childList: true });
      window.__ys = []; window.__min = 1e9;
      const t = setInterval(() => { const y = window.scrollY; window.__ys.push(Math.round(y)); window.__min = Math.min(window.__min, y); }, 16);
      window.addEventListener('scroll', () => { window.__min = Math.min(window.__min, window.scrollY); });
      setTimeout(() => clearInterval(t), 4000); });
    await plus.tap(); await sleep(250); await rows.nth(13).getByRole('button', { name: /One more/ }).tap();
    await sleep(3500);
    const r = await page.evaluate(() => ({ min: window.__min, end: window.scrollY, h: document.documentElement.scrollHeight, gaps: window.__gaps,
      val: document.querySelectorAll('.pg-players li')[13].querySelector('output').textContent,
      others: [...document.querySelectorAll('.pg-players li output')].map((o) => o.textContent).join('') }));
    console.log(JSON.stringify({ y0, ...r }));
    const moved = Math.abs(r.min - y0) > 2 || Math.abs(r.end - y0) > 2;
    console.log(moved ? 'FAIL: the page scrolled' : 'PASS: the page stayed put', r.val === '2' ? 'PASS: score 2' : 'FAIL: score ' + r.val);
    console.log(r.gaps ? 'FAIL: the screen was emptied during a redraw (' + r.gaps + ' removals)' : 'PASS: every redraw swapped the screen in one step');
    if (moved || r.val !== '2' || r.gaps) code = 1;
    await browser.close();
  } catch (e) { console.log('ERROR', e); code = 2; } finally { server.kill('SIGTERM'); }
  process.exit(code);
})();
