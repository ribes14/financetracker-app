// Only for the site without server (build.py writes the lists above). It keeps the files of the app to open it without
// connection, and takes the statements that are shared from other apps, so that they do not go out of the device.
// The app of the server has its own sw.js, that keeps nothing.
const APP = `ft-device-app-${VERSION}`, PY = `ft-device-python-${ENGINE}`;
const here = (path) => new URL(path, registration.scope).href;
const hex = (b) => [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, '0')).join('');

async function keep(cache, files) {
  for (const [path, sum] of Object.entries(files)) {
    if (await cache.match(here(path))) continue;
    for (const mode of ['default', 'reload']) {
      const r = await fetch(here(path), { cache: mode });
      if (!r.ok) throw new Error(`${path}: ${r.status}`);
      if (hex(await crypto.subtle.digest('SHA-256', await r.clone().arrayBuffer())) === sum) { await cache.put(here(path), r); break; }
      if (mode === 'reload') throw new Error(`${path} is not the expected file`);
    }
  }
}

self.addEventListener('install', (e) => e.waitUntil((async () => {
  const app = await caches.open(APP);
  await keep(await caches.open(PY), PYTHON);
  await keep(app, FILES);
  await app.addAll(PAGES.map(f => new Request(here(f), { cache: 'no-cache' })));
})()));

// A new version waits until the person says so, or until the app is closed: the open one goes on with its own files
self.addEventListener('message', (e) => { if (e.data === 'go') self.skipWaiting(); });

self.addEventListener('activate', (e) => e.waitUntil((async () => {
  for (const name of await caches.keys()) if (name.startsWith('ft-device-') && name !== APP && name !== PY) await caches.delete(name);
  await self.clients.claim();
})()));

/** Shared from another app of the phone. It waits in the device until the page takes it (boot.js). */
async function shared(request) {
  const form = await request.formData(), files = form.getAll('files').filter(f => f && f.name);
  const db = await new Promise((ok, no) => {
    const r = indexedDB.open('ft-device-shared', 1);
    r.onupgradeneeded = () => r.result.createObjectStore('files', { autoIncrement: true });
    r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error);
  });
  await new Promise((ok, no) => {
    const t = db.transaction('files', 'readwrite', { durability: 'strict' });
    t.objectStore('files').add({ files, text: String(form.get('text') || '') });
    t.oncomplete = ok; t.onerror = t.onabort = () => no(t.error);
  });
  db.close();
}

self.addEventListener('fetch', (e) => {
  const { request } = e, url = new URL(request.url), at = url.origin + url.pathname;
  if (at === here('share-target')) {
    if (request.method !== 'POST') return e.respondWith(Response.redirect(here('./#upload'), 303));
    return e.respondWith(shared(request).then(() => Response.redirect(here('./?staged=1#upload'), 303), () => Response.redirect(here('./?share_error=The+file+could+not+be+read.+Attach+it+here+instead.#upload'), 303)));
  }
  if (request.method !== 'GET' || url.origin !== location.origin) return;
  e.respondWith((async () => {
    const page = request.mode === 'navigate' && at !== here('loader/') ? here('./') : at;
    return await (await caches.open(APP)).match(page) || await (await caches.open(PY)).match(page) || fetch(request);
  })());
});
