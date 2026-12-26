// The site works the same in a folder of a server that sends no headers (as GitHub Pages), and the browser itself stops
// what would go out, from the page and from the worker, with and without headers.
import assert from 'node:assert/strict';
import { test } from 'node:test';
import { LIMIT, onlyFiles, person } from './person.mjs';

/** One person in each test, and their browser is closed at its end: several at once are too much for a small computer. */
const someone = async (t, how) => { const p = await person(how); t.after(() => p.end()); return p; };

/** What somebody who could change the scripts of the page would try. It runs in the page. `far`: another site. */
async function tryAll(far) {
  const seen = [];
  document.addEventListener('securitypolicyviolation', e => seen.push(e.effectiveDirective));
  const loads = (el, url) => new Promise(ok => { el.onload = () => ok('SENT'); el.onerror = () => ok('no'); el.src = url; document.head.append(el); });
  const asks = (url, method) => new Promise(ok => { const x = new XMLHttpRequest(); x.onload = () => ok('SENT'); x.onerror = () => ok('no'); x.open(method, url); x.send(method === 'POST' ? 'leak' : null); });
  const tries = {
    here: () => asks('./?leak=here', 'POST'), far: () => asks(`${far}/?leak=far`, 'GET'), image: () => loads(new Image(), `${far}/icons/icon-192.png?leak=image`),
    socket: () => new Promise(ok => { try { const s = new WebSocket(`${far.replace('http', 'ws')}/leak`); s.onopen = () => ok('SENT'); s.onerror = () => ok('no'); } catch (e) { ok('no'); } }),
    beacon: async () => { navigator.sendBeacon('./?leak=beacon', 'leak'); return 'no'; },
    form: async () => { const f = document.createElement('form'); f.method = 'post'; f.action = './?leak=form'; document.body.append(f); f.submit(); return 'no'; },
    script: () => loads(document.createElement('script'), `${far}/web.js?leak=script`),
    frame: async () => { const f = document.createElement('iframe'); f.src = `${far}/?leak=frame`; document.body.append(f); return 'no'; },
  };
  const out = {};
  for (const [k, f] of Object.entries(tries)) out[k] = await f();
  // And from a worker made as the one of the app, that is where the data is
  const code = `onmessage = async ({ data: [here, far] }) => {
    const out = {}, seen = []; self.addEventListener('securitypolicyviolation', e => seen.push(e.effectiveDirective));
    for (const [k, u] of [['here', here], ['far', far]]) out[k] = await fetch(u + '?leak=worker').then(() => 'SENT', () => 'no');
    out.script = await import(far + 'web.js?leak=worker').then(() => 'SENT', () => 'no');
    try { importScripts(far + 'web.js?leak=worker'); out.classic = 'SENT'; } catch (e) { out.classic = 'no'; }
    out.nested = await new Promise(ok => { try { const w = new Worker(far + 'web.js?leak=nested'); w.onerror = () => ok('no'); setTimeout(() => ok('no'), 1000); } catch (e) { ok('no'); } });
    await new Promise(ok => setTimeout(ok, 200)); postMessage({ out, seen }); };`;
  const worker = new Worker(URL.createObjectURL(new Blob([code], { type: 'text/javascript' })), { type: 'module' });
  const inside = await new Promise(ok => { worker.onmessage = (e) => ok(e.data); worker.postMessage([new URL('./', location.href).href, `${far}/`]); });
  await new Promise(ok => setTimeout(ok, 500));
  return { out, seen, inside };
}

async function nothingGoesOut(me) {
  const far = `http://127.0.0.1:${me.server.port}${me.server.base.replace(/\/$/, '')}`;
  const { out, seen, inside } = await me.page.run(`(${tryAll})(${JSON.stringify(far)})`);
  assert.deepEqual([...new Set([...Object.values(out), ...Object.values(inside.out)])], ['no'], JSON.stringify([out, inside.out]));
  for (const directive of ['connect-src', 'img-src', 'form-action', 'script-src-elem', 'frame-src']) assert.ok(seen.includes(directive), `${directive}: ${seen}`);
  assert.ok(inside.seen.filter(d => d === 'connect-src').length >= 2, `the worker: ${inside.seen}`);
  assert.deepEqual(me.server.requests().filter(r => /leak/.test(r.path + r.query)), []);
}

test('in a folder and without headers it works, keeps the data, and the browser stops everything', LIMIT, async (t) => {
  const me = await someone(t, { serving: { base: '/some/folder/' }, env: { TZ: 'Pacific/Auckland' } });
  await me.enter();
  assert.deepEqual(me.server.requests().filter(r => r.status !== 200), []);
  assert.equal(await me.settings({ savings_target: 55 }), 200);
  // The start was prepared in another time zone, and with a clock that was stopped
  const [there, here] = await me.page.run("device.ask('call', { method: 'POST', url: '/api/categories/save', headers: [['content-type', 'application/json']], body: new TextEncoder().encode('{\"name\": \"Clock\"}').buffer }).then(() => fetch('/api/history')).then(r => r.json()).then(h => [h.actions[0].at, new Date().toString()])");
  assert.ok(Math.abs(new Date(there) - new Date(here.replace(/GMT.*/, ''))) < 120000, `${there} and ${here}`);
  await nothingGoesOut(me);
  await me.enter();
  assert.equal((await me.reads()).settings.savings_target, 55);
  console.log(onlyFiles(me));
});

test('with the headers of Cloudflare, the browser also stops everything', LIMIT, async (t) => {
  const me = await someone(t, { serving: { headers: true } });
  await me.enter();
  const policy = me.server.requests().length && await (await fetch(`${me.server.url}/app/`)).headers.get('content-security-policy');
  assert.ok(policy.includes("connect-src 'none'") && !policy.includes(','), policy);
  await nothingGoesOut(me);
});

test('by http from another computer it also works and keeps the data, and says what is missing', LIMIT, async (t) => {
  const me = await someone(t, { host: 'finance.test', args: ['--host-resolver-rules=MAP finance.test 127.0.0.1'] });
  await me.enter();
  assert.deepEqual(await me.page.run("[isSecureContext, 'serviceWorker' in navigator]"), [false, false]);
  assert.equal(await me.settings({ savings_target: 55 }), 200);
  await me.enter();
  assert.equal((await me.reads()).settings.savings_target, 55);
  await me.page.run("location.hash = '#settings'");
  await me.page.click('#device-copy');
  await me.dialog('it says so', /Without https/);
});

const iPhone = "Object.defineProperty(navigator, 'userAgent', { get: () => 'Mozilla/5.0 (iPhone; CPU iPhone OS 18_0 like Mac OS X) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/18.0 Mobile/15E148 Safari/604.1' });";
test('on an iPhone it first says to install it, before downloading or saving anything', LIMIT, async (t) => {
  const me = await someone(t, { device: iPhone });
  await me.page.go(`${me.url}/app/`);
  await me.page.until('it says how', "/Add to Home Screen/.test(document.querySelector('#device-start').innerText)", 30);
  assert.ok(!me.server.requests().some(r => /start\.bin/.test(r.path)));
  await me.press('Continue in the browser');
  await me.page.until('it opens', "document.querySelector('#device-start').hidden");
});

test('a browser that cannot run it, and a device without room, get an explanation', LIMIT, async (t) => {
  for (const [device, said] of [['delete window.DecompressionStream;', /cannot run the app[^]*iOS 16\.4/], ["navigator.storage.estimate = async () => ({ quota: 9e6, usage: 1e6 });", /not enough room[^]*60 MB[^]*8\.0 MB/]]) {
    const me = await someone(t, { device });
    await me.page.go(`${me.url}/app/`);
    const text = await me.page.until('it says so', "document.querySelector('.is-telling')?.innerText", 30);
    assert.match(text, said);
    await me.close();
  }
});

test('if the prepared start does not work in a browser, the app prepares itself', LIMIT, async (t) => {
  // The first worker cannot open what is compressed as the start is
  const me = await someone(t, { device: `(() => { const W = window.Worker; let first = true; window.Worker = class extends W { postMessage(m, move) { if (m.job === 'start' && first) { first = false; m.files.start = new Uint8Array(m.files.start.slice(0, 5000)).fill(7).buffer; move = move.filter(b => b.byteLength); } super.postMessage(m, move); } }; })();` });
  await me.enter();
  assert.equal(await me.page.run("device.ask('about').then(a => a.quick)"), false);
  assert.equal(await me.settings({ savings_target: 12 }), 200);
});

test('inside another app, with its own way of saving files and without service worker, everything goes through it', LIMIT, async (t) => {
  const me = await someone(t, { device: `if (top === window) { window.got = []; window.devicePlatform = { web: false, keep: async () => true, updates: async () => {}, canShare: () => true,
    save: async (f) => { got.push(['save', f.name, f.size]); return true; }, share: async (f) => { got.push(['share', f.name, f.size]); return true; },
    received: async () => (window.gave ? null : { files: [new File(['Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance\\nCard Payment,Current,2026-01-02 10:00:00,2026-01-02 10:00:00,Invented Shop,-5.00,0.00,EUR,COMPLETED,95.00\\n'], 'shared.csv')], text: '', done: async () => { window.gave = true; } }) }; }` });
  await me.enter();
  assert.equal(await me.page.run("fetch('/api/import/staged').then(r => r.json()).then(s => s.count)"), 1, 'what was shared is waiting');
  assert.equal(await me.settings({ savings_target: 9 }), 200);
  await me.page.run("location.hash = '#settings'");
  assert.equal(await me.page.run("document.querySelector('#device-install')"), null);
  await me.page.click('#btn-export-all');
  await me.page.until('the export', "got.some(g => /export.*zip$/.test(g[1]) && g[2] > 500)", 60);
  await me.page.click('#device-copy');
  await me.page.until('the copy', "document.querySelector('dialog[open] [data-share]')?.disabled === false", 60);
  await me.press('Share…');
  await me.page.until('it is shared', "got.some(g => g[0] === 'share' && /^FinanceTracker copy .*txt$/.test(g[1]))", 20);
  assert.equal(await me.page.run("navigator.serviceWorker.getRegistrations().then(l => l.length)"), 0);
});
