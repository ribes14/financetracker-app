// Somebody new, from the first screen to their months: the example, its end, the steps and the first statements.
import assert from 'node:assert/strict';
import { gunzipSync } from 'node:zlib';
import { after, before, test } from 'node:test';
import { count, LIMIT, onlyFiles, person } from './person.mjs';

let me, page;
before(async () => { me = await person({ serving: { headers: true } }); page = me.page; });
after(() => me?.end());

const saved = () => page.run(`new Promise((ok, no) => { const r = indexedDB.open('ft-device'); r.onerror = no; r.onsuccess = () => { const q = r.result.transaction('files').objectStore('files').getAllKeys(); q.onsuccess = () => { r.result.close(); ok(q.result); }; }; })`);
const tap = (css) => page.run(`(() => { const b = [...document.querySelectorAll(${JSON.stringify(css)})].find(x => x.offsetParent); if (!b) throw new Error('nothing to press'); b.click(); })()`);
const sees = (what, regex, seconds = 30) => page.until(what, `${regex}.test(document.body.innerText)`, seconds);

test('the welcome says where the data is, and the example stays apart', LIMIT, async () => {
  await me.enter();
  await sees('the welcome', /Only on this device\. It is not sent anywhere/);
  assert.equal(await page.run("document.querySelector('#device-notice').innerText"), '');
  await tap('[data-example-start]');
  await sees('the example', /invented person/);
  const shown = count(await me.reads());
  assert.ok(shown > 100);
  assert.ok((await saved()).includes('/data/example/finance.db'));
  await me.close();
  await me.open();
  page = me.page;
  await me.enter();
  assert.equal(count(await me.reads()), shown, 'it is still there after closing the browser');
  assert.equal(await page.run("device.ask('about').then(a => a.movements)"), 0);
  assert.equal(await page.run("document.querySelector('#device-notice').innerText"), '', 'nobody is asked to copy an example');
  const copy = gunzipSync(Buffer.from(await page.run("device.ask('copy').then(c => [...c.body])"))).toString('latin1');
  assert.ok(copy.includes('finance.db') && !copy.includes('example/'));
  await tap('[data-example-end]');
  await sees('the welcome again', /Four short steps/);
  assert.equal(count(await me.reads()), 0);
  assert.deepEqual((await saved()).filter(p => p.includes('example')), []);
});

test('a step that opens while the one before is still closing stays open, and the back button closes it', LIMIT, async () => {
  assert.deepEqual(await page.run(`(async () => {
    const wait = (ms) => new Promise(ok => setTimeout(ok, ms)), out = [];
    openNameStep(true); await wait(300);
    closeForm(); await Promise.resolve(); await Promise.resolve(); openNameStep(true); await wait(700);
    out.push(Boolean(form.now));
    history.back(); await wait(700);
    out.push(Boolean(form.now));
    return out;
  })()`), [true, false]);
});

test('the four steps, and the months appear', LIMIT, async () => {
  await tap('[data-start-next]');
  await page.until('the name', "document.querySelector('#start-name')?.offsetParent", 20);
  assert.match(await page.run("document.querySelector('#form-body').innerText"), /it stays on this device/);
  await page.run("document.querySelector('#start-name').value = 'Jane Doe'");
  await tap('#form-save');
  await page.until('the banks', "document.querySelector('[data-start-bank]')?.offsetParent", 30);
  for (const b of ['revolut', 'imaginbank', 'trade_republic']) await tap(`[data-start-bank="${b}"]`);
  await tap('#form-save');
  await sees('the categories', /Sort your spending/);
  await page.until('they can be used', "/Use these/.test(document.querySelector('#form-save').textContent)", 20);
  await tap('#form-save');
  await page.until('how to get the file', "document.querySelector('[data-choose-file]')?.offsetParent", 30);
  await sees('where it is read', /read on this device and is not sent anywhere/);
  await page.choose(() => tap('[data-choose-file]'), me.paths);
  await me.confirmImport();
  await sees('its summary', /Here is your money/);
  const got = await me.reads();
  assert.ok(count(got) > 10 && got.data.categories.length > 5 && got.data.accounts.length >= 3);
  await tap('[data-see-months]');
  await page.until('the notice', "/Keep a copy of your data/.test(document.querySelector('#device-notice').innerText)", 30);
  assert.ok(await page.run('document.documentElement.scrollWidth <= innerWidth'));
});

test('nothing of the person went out', LIMIT, () => { console.log(onlyFiles(me)); });
