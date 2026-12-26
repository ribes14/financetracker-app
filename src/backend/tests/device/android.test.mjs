// The Android app: what its script (android/app/src/main/res/raw/platform.js) does in the page. Here a few lines take the place of
// Bridge.java. The app itself is tried in a phone, by android/tests/phone.py.
import assert from 'node:assert/strict';
import { readFileSync } from 'node:fs';
import { join } from 'node:path';
import { test } from 'node:test';
import { HERE } from './chrome.mjs';
import { LIMIT, onlyFiles, person } from './person.mjs';

const SCRIPT = readFileSync(join(HERE, '../../../../android/app/src/main/res/raw/platform.js'), 'utf8');
const ROWS = ['Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance', 'Card Payment,Current,2026-01-02 10:00:00,2026-01-02 10:00:00,Invented Shop,-5.00,0.00,EUR,COMPLETED,95.00\n'].join('\n');
/** What Bridge.java answers. `inbox`: what other apps shared. */
const PHONE = `if (top === window) { window.said = []; window.inbox = window.name === 'given' ? [] : ['one.csv', 'two.csv']; let next = null;
  window.androidVersion = '9.8.7';
  window.androidApp = { postMessage: (m) => setTimeout(() => {
    const answer = (x) => androidApp.onmessage({ data: x }), text = (x) => answer(JSON.stringify(x));
    if (typeof m !== 'string') { const q = next; next = null; said.push([q.what, q.name, q.type, m.byteLength]); return q.name.startsWith('FinanceTracker') ? text({ id: q.id, answer: false }) : text({ id: q.id, answer: true }); }
    const q = JSON.parse(m);
    if (q.what === 'save' || q.what === 'share') { next = q; return; }
    said.push([q.what, q.colour]);
    if (q.what === 'received') { text({ id: q.id, text: '', files: inbox.map(name => ({ name })) }); inbox.forEach((n, i) => answer(new TextEncoder().encode(${JSON.stringify(ROWS)}.replace('Shop', 'Shop ' + i).replace('-5.00', '-' + (i + 1) + '.00')).buffer)); return; }
    if (q.what === 'done') window.name = 'given';
    text({ id: q.id, answer: true });
  }) }; }\n`;

test('the page and the phone understand each other', LIMIT, async (t) => {
  const me = await person({ device: PHONE + SCRIPT }), p = me.page;
  t.after(() => me.end());
  await me.enter(p, '?staged=1#upload');
  await p.until('the review of both files', "/Import 2 movements/.test(document.querySelector('#upload-bank-btn')?.textContent) && !document.querySelector('#upload-bank-btn').disabled", 60);
  assert.deepEqual(await p.run('said.map(s => s[0]).slice(0, 2)'), ['received', 'done']);
  await p.until('the phone knows that it is open, and its colour', "said.some(s => s[0] === 'open') && said.some(s => s[0] === 'colour' && /^#[0-9a-f]{6}$/.test(s[1]))", 20);
  const colour = () => p.run("said.filter(s => s[0] === 'colour').pop()[1]"), before = await colour();
  await p.run('toggleTheme()');
  await p.until('and the other colour', `said.filter(s => s[0] === 'colour').pop()[1] !== '${before}'`, 5);
  await p.click('#upload-bank-btn');
  await p.until('it is saved', "/Imported 2 movements/.test(document.querySelector('#toast').textContent)", 60);
  await p.until('the notice', "/uninstall the app/.test(document.querySelector('#device-notice').innerText)", 30);

  await p.run("location.hash = '#settings'");
  assert.match(await p.run("document.querySelector('#settings-view').innerText"), /Android app 9\.8\.7[^]*no internet permission/);
  assert.deepEqual(await p.run("[...document.querySelectorAll('#settings-view *')].filter(e => !e.children.length && e.textContent === 'New versions').map(e => [e.tagName, e.href, e.target])"), [['A', 'https://example.com/code/releases/latest', '_blank']]);
  const copy = async (button, field = '') => {
    await p.click('#device-copy');
    const ready = () => p.until('it is ready', "document.querySelector('dialog[open] [data-save]')?.disabled === false && !document.querySelector('dialog[open] [data-share]').hidden", 60);
    await ready();
    await me.press(button);
  };
  await copy('Save file');
  await p.until('it is saved', "/Last copy on/.test(document.querySelector('#device-copy').innerText)", 20);
  await copy('Share…');                       // the person closes the menu: there is no new copy, and the window stays
  await p.until('it was asked', "said.some(s => s[0] === 'share')", 10);
  assert.ok(await p.run("Boolean(document.querySelector('dialog[open]'))"));
  const [saved, shared] = await p.run("said.filter(s => s[0] === 'save' || s[0] === 'share')");
  assert.match(saved[1], /^financetracker-copy-.*\.tar\.gz$/);
  assert.equal(saved[2], 'application/gzip');
  assert.match(shared[1], /^FinanceTracker copy .*\.txt$/);
  assert.ok(saved[3] > 500 && shared[3] > saved[3]);
  await me.enter();
  assert.equal(await p.run("fetch('/api/data').then(r => r.json()).then(d => d.expenses.length)"), 2, 'it is not added again');
  onlyFiles(me);
});
