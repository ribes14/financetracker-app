// A person uses the public site from beginning to end, in a real browser, and everything that goes out is looked at.
//
//     node --test src/backend/tests/device/flow.test.mjs       (PYTHON and CHROME say where they are)
import assert from 'node:assert/strict';
import { readFileSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { after, before, test } from 'node:test';
import { serveApp } from './chrome.mjs';
import { count, FIRST, LATER, LIMIT, onlyFiles, person, READS, SALE } from './person.mjs';

let me, page, data;
before(async () => { me = await person({ serving: { headers: true } }); page = me.page; });
after(() => me?.end());

test('it opens empty, and says nothing of servers, passwords or Notion in any screen', LIMIT, async () => {
  await me.enter();
  assert.equal((await me.reads()).data.storage.kind, 'database');
  assert.equal(await page.run("device.ask('about').then(a => a.quick)"), true, 'it uses the start that was prepared with the site');
  for (const view of ['current-month', 'year-overview', 'accounts', 'predictions', 'upload', 'review', 'settings']) {
    await page.run(`location.hash = '#${view}'`);
    await page.until(view, `document.querySelector('#${view}-view').classList.contains('active')`, 20);
    await page.run("document.querySelectorAll('details').forEach(d => { d.open = true; })");
    const text = (await page.run('document.body.innerText')).replace(/never asks for the password of your bank/, '');
    assert.doesNotMatch(text, /\bserver|password|notion|\btest\b|log ?in\b|log ?out|undefined/i, view);
    assert.doesNotMatch(text, /\bNaN\b/, view);
    assert.ok(await page.run('document.documentElement.scrollWidth <= innerWidth'), `${view} does not fit in 360 px`);
  }
});

test('three statements are added, reviewed and saved on the screen, and the month appears', LIMIT, async () => {
  await me.importAll();
  data = await me.reads();
  assert.ok(count(data) > 10);
  await page.run("location.hash = '#current-month'");
  const seen = await page.until('the movements on the screen', "(() => { const t = document.querySelector('#current-month-view').innerText; return /€/.test(t) && t; })()", 20);
  assert.ok(seen.length > 100, seen);
});

test('after the first import it suggests a copy, and Later leaves it for another day', LIMIT, async () => {
  await page.until('the notice', "/Keep a copy of your data/.test(document.querySelector('#device-notice').innerText)", 30);
  await me.press('Later');
  assert.equal(await page.run("document.querySelector('#device-notice').innerText"), '');
  // Two weeks after a copy, with changes, it is said again. Without changes it is not
  const says = (safe) => page.run(`localStorage.setItem('safe', '${JSON.stringify(safe)}'); fetch('/api/settings', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: '{"savings_target": 20}' }).then(() => new Promise(ok => setTimeout(ok, 1500))).then(() => document.querySelector('#device-notice').innerText)`);
  const ago = (days) => new Date(Date.now() - days * 86400e3).toISOString();
  assert.match(await says({ last: ago(40), since: ago(15), changes: 3 }), /Time for a new copy[^]*4 changes since then/);
  assert.equal(await says({ last: ago(40), since: ago(3), changes: 3 }), '');
  data = await me.reads();
});

test('the data is still there after closing the browser', LIMIT, async () => {
  await me.close();
  await me.open();
  page = me.page;
  await me.enter();
  assert.deepEqual(await me.reads(), data);
});

const settle = async () => { await page.run("location.hash = '#settings'"); await page.until('Settings', "document.querySelector('#device-copy')?.offsetParent", 20); };
let plain, locked;
test('a copy is saved in two taps, with and without password', LIMIT, async () => {
  await settle();
  const ready = () => page.until('the copy is ready', "document.querySelector('dialog[open] [data-save]')?.disabled === false", 60);
  await page.click('#device-copy');
  await ready();
  await me.press('Save file');
  plain = await me.saved(/^financetracker-copy-[\d-]+\.tar\.gz$/);
  await page.until('Settings says so', "/Last copy on .*Nothing has changed since/.test(document.querySelector('#device-copy').innerText)", 20);
  await page.click('#device-copy');
  await ready();
  await page.run(`(() => { const i = document.querySelector('dialog[open] input[type="password"]'); i.value = 'open sesame'; i.dispatchEvent(new Event('input')); })()`);
  await page.until('it is encrypted', "document.querySelector('dialog[open] [data-save]').disabled", 5);
  await ready();
  await me.press('Save file');
  locked = await me.saved(/^FinanceTracker copy [\d-]+\.txt$/);
  const text = readFileSync(locked, 'utf8');
  assert.match(text, /protected with a password/);
  assert.match(text, /"iterations":600000/);
  assert.doesNotMatch(text, /Decathlon|open sesame/);
});

test('the copy brings everything back. A wrong file or password changes nothing', LIMIT, async () => {
  await settle();
  await page.run("window.confirm = () => true");
  await page.click('#device-erase');
  await me.dialog('it asks', /Delete everything\?/);
  await page.run('window.before = true');
  await me.press('Delete everything');
  await page.until('it starts again', "!window.before && Boolean(window.device) && document.querySelector('#device-start').hidden");
  assert.equal(count(await me.reads()), 0);

  await settle();
  const put = async (path) => { await page.click('#device-restore'); await me.dialog('the window', /Restore a copy/); await me.choose(path); };
  await put(me.paths[0]);
  await me.dialog('it is refused', /not a copy of FinanceTracker/);
  await me.press('Cancel');
  const broken = join(me.folder, 'broken.tar.gz');
  writeFileSync(broken, readFileSync(plain).subarray(0, 3000));
  await put(broken);
  await me.dialog('it is refused too', /cannot be used[^]*Nothing was changed/);
  await me.press('Cancel');
  assert.equal(count(await me.reads()), 0);

  const word = async (w) => { await page.run(`document.querySelector('dialog[open] input').value = '${w}'`); await me.press('Open'); };
  await put(locked);
  await me.dialog('it asks for the password', /has a password/);
  await word('open sesam');
  await me.dialog('it is not', /not the password/);
  await word('open sesame');
  await me.dialog('it says what it has', /The copy has \d+ movements[^]*This device has no movements/);
  await page.run('window.before = true');
  await me.press('Use this copy');
  await page.until('it starts again', "!window.before && Boolean(window.device) && document.querySelector('#device-start').hidden");
  assert.deepEqual((await me.reads()).data, data.data);
});

test('what a copy replaces can be recovered, and the copies of the app do not grow without end', LIMIT, async () => {
  await me.settings({ savings_target: 77 });
  await settle();
  await page.click('#device-restore');
  await me.choose(plain);
  await me.dialog('it says what there is', /The copy has \d+ movements[^]*What you have now stays/);
  await page.run('window.before = true');
  await me.press('Use this copy');
  await page.until('it starts again', "!window.before && Boolean(window.device) && document.querySelector('#device-start').hidden");
  assert.notEqual((await me.reads()).settings.savings_target, 77);
  await settle();
  await page.click('#device-restore');
  await page.until('the list', "[...document.querySelectorAll('.device-list button')].some(b => /Before opening a copy/.test(b.innerText))", 30);
  await page.run("window.before = true; [...document.querySelectorAll('.device-list button')].find(b => /Before opening a copy/.test(b.innerText)).click()");
  await me.dialog('it says what it has', /The copy has/);
  await page.until('it can be used', "!document.querySelector('dialog[open] [data-go]').disabled", 20);
  await me.press('Use this copy');
  await page.until('it starts again', "!window.before && Boolean(window.device) && document.querySelector('#device-start').hidden");
  assert.equal((await me.reads()).settings.savings_target, 77);
  for (let i = 1; i <= 8; i++) assert.equal(await me.settings({ savings_target: i }), 200);
  const names = await page.run("device.ask('copies')");
  assert.ok(names.filter(n => n.endsWith('_settings.tar.gz')).length <= 4, names.join());         // three, and the first one of the day
});

test('two tabs do not lose what the other one saves', LIMIT, async () => {
  const other = await me.newPage();
  await me.enter(other);
  assert.equal(await me.settings({ savings_target: 11 }), 200);
  assert.equal(await me.settings({ budgets: { Shopping: 22 } }, other), 200);
  const both = await Promise.all([me.reads(page), me.reads(other)]);
  assert.deepEqual(both[0].settings, both[1].settings);
  assert.equal(both[0].settings.savings_target, 11);
  await me.chrome.send('Target.closeTarget', { targetId: me.chrome.targets.get(other.sessionId).targetId });
});

/** A visit with every kind of request. It runs as it is in the page and against the server. */
async function visit(ask, FIRST, LATER, SALE, READS) {
  const out = [];
  const say = async (name, url, options) => { const r = await ask(url, options), body = await r.json(); out.push([name, r.status, body]); return body; };
  const post = (name, url, body) => say(name, url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body) });
  const look = async (when) => { for (const u of READS) await say(`${u}, ${when}`, `/api/${u}`); };
  // One by one: the order of several at once depends on the clock of each computer, also between two servers
  const files = async (name, texts) => {
    let p;
    for (const [i, t] of texts.entries()) {
      const f = new FormData();
      f.append('files', new File([t], `${i}.csv`, { type: 'text/csv' }));
      p = await say(`${name}, file ${i + 1}`, '/api/import/preview', { method: 'POST', body: f });
    }
    return p;
  };
  await look('empty');
  await post('category', '/api/categories/save', { name: 'Shopping' });
  const [shopping] = (await say('its category', '/api/data')).categories;
  await post('group', '/api/groups/save', { name: 'Home', color: 'blue', budget: '20', categories: [shopping.id] });
  for (const [name, texts] of [['first', FIRST], ['later', LATER], ['sale', SALE]]) {
    const p = await files(name, texts), overrides = {};
    for (const e of p.entries) {
      if (e.trade?.role === 'sale' && e.trade.cost == null) overrides[e.id] = { cost: 100 };
      else if (e.ask && e.needs_input) overrides[e.id] = { kind: 'income' };
      else if (e.kind === 'refund') overrides[e.id] = { category: 'Shopping' };
      else if (e.kind === 'transfer' && e.needs_input) overrides[e.id] = { from: e.from || 'ImaginBank', to: e.to || 'ImaginBank' };
    }
    for (const dry_run of [true, false]) await post(`${name}, saved (simulation: ${dry_run})`, '/api/import/commit', { batch_id: p.batch_id, overrides, dry_run });
    await files(`${name}, again`, texts);
    await post(`${name}, cleared`, '/api/import/clear', {});
  }
  await files('a file that is not of a bank', ['a,b,c\n1,2,3\n']);
  await post('cleared', '/api/import/clear', {});
  await post('goal', '/api/settings', { savings_target: 30, budgets: { Shopping: 12.5 } });
  await look('full');
  const { actions } = await (await ask('/api/history')).json();
  for (const a of actions.filter(x => !x.undone)) await post('undo', '/api/history/undo', { id: a.id });
  await look('after undoing');
  return out;
}

/** The identifiers and moments of each one are different: what counts is where each one is repeated. */
function comparable(answers) {
  const seen = new Map();
  const name = (x) => { if (!seen.has(x)) seen.set(x, `#${seen.size}`); return seen.get(x); };
  const clean = (v, k) => {
    if (Array.isArray(v)) return v.map(x => clean(x, k));
    if (v && typeof v === 'object') return Object.fromEntries(Object.entries(v).map(([a, b]) => [/^[0-9a-f-]{32,36}$/.test(a) ? name(a) : a, clean(b, a)]));
    if (typeof v === 'number') return Math.round(v * 1e6) / 1e6;
    if (typeof v === 'string') return ['at', 'batch_id'].includes(k) ? '?' : v.replace(/\b([0-9a-f]{8}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{4}-?[0-9a-f]{12}|[0-9a-f]{12})\b/g, name);
    return v;
  };
  return clean(answers);
}

test('the answers are the ones of the server, for the same statements', LIMIT, async () => {
  const reference = await serveApp();
  try {
    await page.run("device.ask('erase')");
    const args = [FIRST, LATER, SALE, READS], key = 'Basic ' + Buffer.from('x:only-for-tests').toString('base64');
    const there = await visit((u, o = {}) => fetch(reference.url + u, { ...o, headers: { ...o.headers, Authorization: key } }), ...args);
    const here = await page.run(`(${visit})((u, o) => fetch(u, o), ...${JSON.stringify(args)})`);
    assert.ok(there.length > 40);
    assert.deepEqual(there.filter(([, code]) => code >= 500), []);
    const [a, b] = [comparable(here), comparable(there)];
    for (let i = 0; i < b.length; i++) assert.deepEqual(a[i], b[i], b[i][0]);
    assert.equal(a.length, b.length);
    console.log(`${b.length} answers are the same`);
  } finally { await reference.stop(); }
});

test('nothing of the person went out in the whole visit', LIMIT, () => { console.log(onlyFiles(me)); });
