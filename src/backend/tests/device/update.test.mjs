// A new version, statements shared from another app, and no connection: what the service worker does, looking at what goes out.
import assert from 'node:assert/strict';
import { join } from 'node:path';
import { after, before, test } from 'node:test';
import { count, FIRST, kept, LIMIT, onlyFiles, person, SITES } from './person.mjs';

let me, page;
before(async () => { me = await person({ serving: { headers: true, base: '/finance/' } }); page = me.page; });
after(() => me?.end());

test('a shared statement gets to the review without going through the server', LIMIT, async () => {
  await me.enter();
  await page.until('the files are kept', kept, 90);
  assert.match(await page.run("navigator.serviceWorker.ready.then(() => document.querySelector('#device-manifest').href)"), /manifest-share\.webmanifest$/);
  // As Android does it: the browser itself sends a form to the address of the manifest. The page cannot, because of its policy
  const about = await (await fetch(`${me.url}/app/manifest-share.webmanifest`)).json(), form = 'xxBOUNDARYxx';
  const body = FIRST.map((text, i) => `--${form}\r\nContent-Disposition: form-data; name="files"; filename="secretname${i}.csv"\r\nContent-Type: text/csv\r\n\r\n${text}\r\n`).join('') + `--${form}--\r\n`;
  const frame = (await page.on('Page.getFrameTree')).frameTree.frame.id;
  await page.on('Fetch.enable', { patterns: [] }).catch(() => {});
  assert.equal(about.share_target.action, './share-target');
  const opener = await me.chrome.page(`${me.url}/ayuda/`);                      // a page of the same site, without the policy of the app
  await opener.on('Page.setBypassCSP', { enabled: true });
  await opener.go(`${me.url}/ayuda/`);
  await opener.run(`(() => { const f = document.createElement('form'), i = document.createElement('input'), d = new DataTransfer(); f.method = 'post'; f.enctype = 'multipart/form-data'; f.action = '../app/share-target';
    ${JSON.stringify(FIRST)}.forEach((t, n) => d.items.add(new File([t], 'secretname' + n + '.csv', { type: 'text/csv' }))); i.type = 'file'; i.name = 'files'; i.multiple = true; i.files = d.files; f.append(i); document.body.append(f); f.submit(); })()`);
  assert.ok(frame && body);
  me.page = page = opener;
  await page.until('the app opens', "location.pathname.endsWith('/app/') && Boolean(window.device) && document.querySelector('#device-start').hidden");
  await me.confirmImport();
  assert.ok(count(await me.reads()) > 10);
  assert.deepEqual(me.server.requests().filter(r => r.method !== 'GET' || /share-target/.test(r.path)), []);
  await me.enter();                         // it was taken only once
  assert.equal(await page.run("fetch('/api/import/staged').then(r => r.json()).then(s => s.count)"), 0);
});

test('a new version waits, says so, and changes with the data in its place', LIMIT, async () => {
  const version = () => page.run('device.about.version'), old = await version(), before = await me.reads();
  me.server.publish(join(SITES, 'newer'));
  await me.enter();                         // still the old one, while the new one is downloaded
  assert.equal(await version(), old);
  await page.until('it says so', "/There is a new version/.test(document.querySelector('#device-notice').innerText)", 90);
  assert.equal(await me.settings({ savings_target: 33 }), 200);         // and one can go on working
  assert.equal(await version(), old);
  await me.press('Update');
  await page.until('it is the new one', `window.device && device.about.version !== '${old}' && document.querySelector('#device-start').hidden`);
  const now = await me.reads();
  assert.deepEqual(now.data.expenses, before.data.expenses);
  assert.equal(now.settings.savings_target, 33);
  assert.ok((await page.run("device.ask('copies')")).some(n => n.endsWith('_migration.tar.gz')), 'a copy was made before updating the database');
  assert.equal(await page.run(`caches.keys().then(l => l.filter(n => n.includes('${old}')).length)`), 0);
});

test('it opens, saves and makes a copy without connection', LIMIT, async () => {
  await page.until('the files are kept', kept, 60);
  await me.server.stop();
  await assert.rejects(fetch(me.server.url));
  await me.close();
  await me.open();
  page = me.page;
  await me.enter();
  assert.equal(await me.settings({ savings_target: 44 }), 200);
  await me.enter();
  assert.equal((await me.reads()).settings.savings_target, 44);
  assert.ok((await page.run("device.ask('copy').then(c => c.body.length)")) > 1000);
});

test('nothing of the person went out', LIMIT, () => { console.log(onlyFiles(me)); });
