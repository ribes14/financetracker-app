// The site without server: before the app starts, what it would ask to a server goes to worker.js, in this same device.
// The rest of the scripts are the ones of the normal app, and do not know it. device.js has what is only of this one.
(() => {
  const about = window.FT, measuring = new URLSearchParams(location.search).has('measure');
  const DATA = measuring ? 'ft-device-measure' : 'ft-device';     // measuring never touches the real data
  const NEEDED = 60e6;                                            // what the app takes, with some room for the data

  const { getItem, setItem, removeItem } = Storage.prototype;
  Storage.prototype.getItem = function (k) { return getItem.call(this, `${DATA}:${k}`); };
  Storage.prototype.setItem = function (k, v) { return setItem.call(this, `${DATA}:${k}`, v); };
  Storage.prototype.removeItem = function (k) { return removeItem.call(this, `${DATA}:${k}`); };

  const isApple = /iPhone|iPad|iPod/.test(navigator.userAgent) || (/Macintosh/.test(navigator.userAgent) && navigator.maxTouchPoints > 1);
  const isInstalled = () => navigator.standalone === true || matchMedia('(display-mode: standalone)').matches;

  // ---------------------------------------------------------------- what is seen while it starts
  const cover = document.getElementById('device-start'), step = document.getElementById('device-step');
  const bar = document.getElementById('device-bar'), more = document.getElementById('device-more');
  const MB = (n) => `${(n / 1e6).toFixed(n < 10e6 ? 1 : 0)} MB`;
  function say(text, part = null) {
    step.textContent = text;
    bar.hidden = false;
    bar.classList.toggle('is-open', part === null);
    bar.firstElementChild.style.width = part === null ? '' : `${Math.round(part * 100)}%`;
  }
  function tell(title, content, buttons) {
    cover.classList.add('is-telling');
    step.textContent = title;
    bar.hidden = true;
    more.innerHTML = content;
    for (const [text, act, quiet] of buttons) {
      const b = document.createElement('button');
      b.type = 'button';
      b.textContent = text;
      if (quiet) b.className = 'is-quiet';
      b.onclick = act;
      more.append(b);
    }
  }
  function untell() { cover.classList.remove('is-telling'); more.innerHTML = ''; }

  class Problem extends Error { constructor(title, text) { super(title); this.text = text; } }
  const OLD = '<p>It works in Chrome, Edge and Firefox since 2023, and in Safari from iPhone or iPad with iOS 16.4. Update your browser, or open this page in another one.</p>';
  function showProblem(e) {
    console.error(e);
    const text = e.text || `<p>What you had saved is still on this device.</p><p class="device-small"></p>`;
    tell(e instanceof Problem ? e.message : 'The app could not start', text, [['Try again', () => location.reload()], ['Help', () => { location.href = '../en/help/'; }, true]]);
    const small = more.querySelector('.device-small');
    if (small) small.textContent = e.message;
  }

  // ---------------------------------------------------------------- the files of the app, brought by the hidden page
  function bring() {
    return new Promise((ok, no) => {
      const frame = document.createElement('iframe');
      const end = (what, value) => { window.removeEventListener('message', hear); frame.remove(); what(value); };
      const hear = ({ source, data: m }) => {
        if (source !== frame.contentWindow) return;
        if (m.ready) source.postMessage({ files: Object.entries(about.files) }, location.origin);
        else if (m.files) end(ok, m.files);
        else if (m.wrong) {
          end(no, m.wrong === 'gone' ? new Problem('There is a new version', '<p>Reload the page to get it. What you had saved is still on this device.</p>')
            : m.wrong === 'offline' ? new Problem('There is no connection', '<p>The first time, the app has to be downloaded. After that it also opens without connection.</p>')
              : new Problem('The download did not finish', `<p>Check your connection and try again.</p>`));
        } else if (navigator.serviceWorker?.controller || !window.devicePlatform.web) say('Opening…');
        else say(`Downloading the app, only this time. ${MB(m.done)} of ${MB(m.all)}`, m.done / m.all);
      };
      window.addEventListener('message', hear);
      frame.hidden = true;
      frame.title = 'The files of the app';
      frame.src = 'loader/';
      document.body.append(frame);
    });
  }

  // ---------------------------------------------------------------- the worker
  let worker, count = 0, ready, opened;
  const waiting = new Map();
  function send(job, what = {}, move = []) {
    return new Promise((ok, no) => { const id = ++count; waiting.set(id, { ok, no }); worker.postMessage({ id, job, ...what }, move); });
  }
  const DOING = { opening: 'Opening…', data: 'Opening your data…', slow: 'Preparing the app. It can take a minute…' };
  function begin(files, fresh = false) {
    if (worker) worker.terminate();
    const url = URL.createObjectURL(new Blob([files.worker], { type: 'text/javascript' }));
    return new Promise((ok, no) => {
      worker = new Worker(url, { type: 'module' });
      worker.onmessage = ({ data: m }) => {
        if (m.doing) return say(DOING[m.doing]);
        if (m.again) return bring().then(f => begin(f, true)).then(ok, no);
        const w = waiting.get(m.id);
        waiting.delete(m.id);
        if ('error' in m) w.no(new Error(m.error)); else w.ok(m.answer);
      };
      worker.onerror = (e) => no(new Problem('This browser cannot run the app', OLD + (e.message ? '<p class="device-small"></p>' : '')));
      const { worker: _, ...rest } = files;
      send('start', { files: rest, fresh, data: DATA }, Object.values(rest)).then(ok, no);
    }).finally(() => URL.revokeObjectURL(url));
  }

  async function check() {
    if (typeof WebAssembly !== 'object' || typeof DecompressionStream !== 'function' || typeof HTMLDialogElement !== 'function' || !window.indexedDB) throw new Problem('This browser cannot run the app', OLD);
    await new Promise((ok, no) => {
      const r = indexedDB.open(`${DATA}-try`);
      r.onsuccess = () => { r.result.close(); indexedDB.deleteDatabase(`${DATA}-try`); ok(); };
      r.onerror = () => no(new Problem('This browser does not let the app save anything', '<p>It happens in some private windows, and when the browser is set to keep no data. Open the page in a normal window.</p>'));
    });
    let room = null;
    try { room = await navigator.storage.estimate(); } catch (e) { /* not said without https */ }
    if (room && !navigator.serviceWorker?.controller && room.quota - room.usage < NEEDED) {
      throw new Problem('There is not enough room on this device', `<p>The app needs about ${MB(NEEDED)} and the browser only offers ${MB(Math.max(0, room.quota - room.usage))}. Free some space and try again. In a private window there is less room: use a normal one.</p>`);
    }
  }

  const SHARE = '<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M12 15V3M8 7l4-4 4 4M7 11H5v10h14V11h-2"/></svg>';
  const STEPS = `<ol class="device-steps"><li>Tap <strong>Share</strong> ${SHARE} in the bar of the browser.</li><li>Choose <strong>Add to Home Screen</strong>.</li><li>Open FinanceTracker from its new icon.</li></ol>`;
  /** On an iPhone, what is saved in the browser does not go to the installed app, and Safari deletes it after some days without use. */
  function installFirst() {
    if (!window.devicePlatform.web || !isApple || isInstalled() || measuring || localStorage.getItem('used') || localStorage.getItem('in_browser')) return null;
    return new Promise(ok => tell('First, add it to your home screen', `<p>On iPhone and iPad, Safari can delete what a page has saved after 7 days without opening it. Installed, your data is safer, and the app opens like any other.</p>${STEPS}
      <p class="device-small">Do it before adding your statements: what you save here does not go to the installed app.</p>`,
    [['Continue in the browser', () => { localStorage.setItem('in_browser', '1'); untell(); ok(); }, true]]));
  }

  /** Statements shared from another app go where a server would put them. */
  async function takeShared() {
    const got = measuring ? null : await window.devicePlatform.received();
    if (!got) return;
    const form = new FormData();
    got.files.forEach(f => form.append('files', f));
    form.set('text', got.text);
    const q = new Request('./share-target', { method: 'POST', body: form }), body = await q.arrayBuffer();
    const a = await send('call', { method: 'POST', url: '/share-target', headers: [...q.headers], body }, [body]);
    const to = new URLSearchParams(((a.headers.find(([k]) => k.toLowerCase() === 'location') || [])[1] || '').split('?')[1]?.split('#')[0]);
    if (to.has('share_error')) opened.shareError = to.get('share_error');
    await got.done();                       // only now: they are saved with the rest of the data
  }

  function start() {
    untell();
    say('Opening…');
    opened = {};
    ready = (async () => {
      await check();
      await installFirst();
      const files = await bring();
      const times = await begin(files);
      await takeShared().catch(e => { opened.shareError = 'What you shared could not be read. Attach the file here instead.'; console.error(e); });
      return times;
    })();
    ready.catch(showProblem);
    return ready;
  }

  // ---------------------------------------------------------------- what the screens ask
  const ask = async (...what) => { await ready; return send(...what); };
  const json = (status, body) => new Response(JSON.stringify(body), { status, headers: { 'Content-Type': 'application/json' } });
  const spent = [];                         // [{what, ms}] of the last requests, for the technical details
  const LOOKS = /\/(preview|look|clear|unstage|assign|own|suggest|backup|setup)$|\/example\//;           // they save nothing that would have to be copied
  let uncover;
  const drawn = new Promise(ok => { uncover = ok; });
  window.fetch = async (input, options) => {
    const url = new URL(input instanceof Request ? input.url : input, location.href);
    if (url.origin !== location.origin || !url.pathname.startsWith('/api/')) throw new TypeError('This page does not connect to anything');
    const r = new Request(url, options), body = await r.arrayBuffer();
    try {
      await ready;                          // what it takes to start is not of this request
      const from = performance.now(), dry = r.method !== 'GET' && body.byteLength < 1e6 && /"dry_run":\s*true/.test(new TextDecoder().decode(body));
      const a = await ask('call', { method: r.method, url: url.pathname + url.search, headers: [...r.headers], body }, [body]);
      spent.push({ what: `${r.method} ${url.pathname}`, ms: Math.round(performance.now() - from) });
      if (spent.length > 200) spent.shift();
      if (url.pathname === '/api/data') uncover();
      if (r.method !== 'GET' && a.status === 200 && !dry && !LOOKS.test(url.pathname)) {
        localStorage.setItem('used', '1');
        window.dispatchEvent(new CustomEvent('device-change', { detail: url.pathname }));
      }
      return new Response(a.contents, { status: a.status, headers: a.headers });
    } catch (e) { return json(500, { success: false, message: e.message, error: e.message }); }
  };

  window.device = { ask, start, spent, measuring, about, isApple, isInstalled, STEPS, opened: () => opened, ready: () => ready };
  start().then(async () => {
    await Promise.race([drawn, new Promise(ok => setTimeout(ok, 5000))]);
    requestAnimationFrame(() => cover.classList.add('is-gone'));
    setTimeout(() => { cover.hidden = true; }, 400);
    window.dispatchEvent(new Event('device-open'));
  }, () => {});
})();
