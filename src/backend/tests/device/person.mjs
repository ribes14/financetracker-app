// What a person does in the site, for the tests: a browser that keeps its data, and the site served as any other files.
// Invented data only: the statements of test_engine.py and test_sqlite.py.
import assert from 'node:assert/strict';
import { execFileSync } from 'node:child_process';
import { existsSync, mkdtempSync, readdirSync, rmSync, writeFileSync } from 'node:fs';
import { tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { HERE, open, until } from './chrome.mjs';
import { serveFolder } from './static.mjs';

const BACKEND = dirname(dirname(HERE)), PYTHON = process.env.PYTHON || 'python';
export const LIMIT = { timeout: 300000 };
export const [FIRST, LATER, SALE] = JSON.parse(execFileSync(PYTHON, ['-B', '-c', `
import json
from tests.test_engine import REVOLUT, IMAGIN, TR
from tests.upgrade.session import LATER, SALE
print(json.dumps([[REVOLUT, IMAGIN, TR], LATER, SALE]))`], { cwd: BACKEND }).toString());
// None of this may be in a request: texts, amounts, account numbers, names of the files
export const PRIVATE = ['Decathlon', 'PARTNER', 'Jane', 'World', 'ES0000000000', 'ES1100000000', '5220', '1166', '30.32', 'secretname', 'Shopland', 'BIZUM', 'open sesame'];
export const READS = ['data', 'status', 'settings', 'history', 'portfolio', 'cleanup', 'suggest-categories', 'predictions', 'audit', 'rules', 'groups/suggest'];
export const started = "Boolean(window.device) && document.querySelector('#device-start').hidden";
export const kept = "navigator.serviceWorker.ready.then(r => r.active.state === 'activated' && !r.installing)";

/** SITES: the folder of sites.py. It is made if it is not there. */
export const SITES = process.env.SITES || join(BACKEND, '../../build/tests');
if (!existsSync(join(SITES, 'newer/SHA256SUMS.txt'))) execFileSync(PYTHON, ['-B', join(HERE, 'sites.py'), SITES], { stdio: 'inherit' });

export async function person({ serving = {}, args = [], env = {}, host = 'localhost', device = null } = {}) {
  const folder = mkdtempSync(join(tmpdir(), 'ft-person-')), server = await serveFolder(join(SITES, 'site'), serving), seen = [];
  const url = `http://${host}:${server.port}${server.base.replace(/\/$/, '')}`;
  const me = {
    server, folder, url, seen, chrome: null, page: null,
    paths: FIRST.map((text, i) => { const p = join(folder, `secretname${i}.csv`); writeFileSync(p, text); return p; }),
    open: async () => {
      me.chrome = await open({ profile: join(folder, 'profile'), args, env });
      seen.push(me.chrome.network);
      await me.chrome.send('Browser.setDownloadBehavior', { behavior: 'allow', downloadPath: join(folder, 'downloads') });
      me.page = await me.newPage();
      return me;
    },
    newPage: async () => {
      const p = await me.chrome.page();
      await p.size(360, 760);
      if (device) await p.on('Page.addScriptToEvaluateOnNewDocument', { source: device });
      return p;
    },
    close: async () => { const c = me.chrome; me.chrome = null; await c?.close(); },
    enter: async (p = me.page, at = '') => { await p.go(`${url}/app/${at}`); await p.until('the app starts', started); },
    end: async () => { await me.close(); await server.stop().catch(() => {}); rmSync(folder, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); },
    reads: (p = me.page) => p.run(`(async () => { const out = {}; for (const u of ${JSON.stringify(READS)}) out[u] = await (await fetch('/api/' + u)).json(); return out; })()`),
    settings: (body, p = me.page) => p.run(`fetch('/api/settings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '${JSON.stringify(body)}' }).then(r => r.status)`),
    press: (text, p = me.page) => p.run(`(() => { const b = [...document.querySelectorAll('dialog[open] button, .device-note button, #device-more button, #device-start button')].find(x => x.textContent === ${JSON.stringify(text)}); if (!b) throw new Error('there is no button'); b.click(); })()`),
    dialog: (what, regex, p = me.page) => p.until(what, `${regex}.test(document.querySelector('dialog[open]')?.innerText || '')`, 90),
    /** The files that the browser saved, once they are whole. */
    saved: (regex) => until('the file', () => { try { return readdirSync(join(folder, 'downloads')).find(n => regex.test(n)); } catch { return null; } }, 60).then(n => join(folder, 'downloads', n)),
    /** Choose a file in the window that the app opens. */
    choose: (path, p = me.page) => p.choose(() => me.press('Choose a file', p), [path]),
    /** Three statements, on the screen, with every doubt answered. */
    importAll: async () => {
      const p = me.page;
      await p.run("location.hash = '#upload'");
      await p.attach('#bank-csv-file', me.paths);
      await me.confirmImport();
    },
    confirmImport: async () => {
      const p = me.page;
      // The first statement goes in on its own if the app has nothing to ask
      const saved = "/Imported \\d+ movements/.test(document.querySelector('#toast').textContent)";
      await p.until('the review, or the end', `${saved} || (document.querySelector('#upload-bank-btn')?.offsetParent && document.querySelectorAll('.imp-row').length > 0)`);
      if (await p.run(saved)) return;
      await p.until('the transfers are said to be of the person', `(() => { const b = [...document.querySelectorAll('[data-own][data-mine="1"]')].find(x => x.offsetParent && !x.disabled); if (b) b.click(); return !document.querySelector('[data-own][data-mine="1"]'); })()`, 60);
      await p.until('every doubt is answered', `(() => { const b = [...document.querySelectorAll('[data-act="answer"][data-kind="income"]')].find(x => !x.classList.contains('on')); if (b) b.click(); return !b; })()`);
      await p.until('every transfer has two sides', `(() => { const c = [...document.querySelectorAll('.q-card')].find(x => x.querySelector('[data-act="side"]') && !x.querySelector('[data-act="side"].on')); if (c) (c.querySelector('[data-account="ImaginBank"]') || c.querySelector('[data-act="side"]')).click(); return !c; })()`, 60);
      await p.until('it can be saved', "!document.querySelector('#upload-bank-btn').disabled", 20);
      await p.click('#upload-bank-btn');
      await p.until('it is saved', "/Imported \\d+ movements/.test(document.querySelector('#toast').textContent)", 90);
    },
  };
  return me.open();
}
export const count = (d) => d.data.incomes.length + d.data.expenses.length + d.data.transfers.length;

/** Everything that went out was a file of the site: seen from the server and from the browser. */
export function onlyFiles(me) {
  const inside = new RegExp(`^${me.server.base}(app/|icons/|fonts/|pictures/|en/|$|[\\w./-]+$)`);
  const received = me.server.requests().filter(r => !/leak/.test(r.path + r.query));
  assert.ok(received.length > 20, `only ${received.length} requests`);
  for (const r of received) {
    const about = `${r.method} ${r.path}?${r.query}`;
    assert.equal(r.method, 'GET', about);
    assert.match(r.path, inside, about);
    assert.match(r.query, /^(staged=1|measure|es)?$/, about);
    assert.equal(r.body, '', about);
    assert.equal(r.headers.cookie, undefined, about);
    for (const text of PRIVATE) assert.ok(!JSON.stringify(r).includes(text), `${about} has ${text}`);
  }
  const seen = me.seen.flat().filter(r => /^(http|ws)s?:/.test(r.url) && !/leak/.test(r.url));
  for (const r of seen) {
    const url = new URL(r.url), mine = [me.server.url, me.url].map(u => new URL(u).origin).includes(url.origin);
    // files.invalid: the addresses that worker.js gives to Python. It answers them itself, and nothing goes out
    assert.ok(mine, r.url);
    const shared = r.method === 'POST' && url.pathname.endsWith('/share-target');         // the service worker takes it: the server did not get it
    assert.ok(shared || (r.method === 'GET' && !r.hasPostData), `${r.method} ${r.url}`);
    assert.match(url.pathname, inside, r.url);
  }
  return `${received.length} requests received and ${seen.length} seen in the browser: only files of the site`;
}
