// The part with the data: the same Python app that can run on a server, running here. The page asks it by message what it
// would ask to /api/*. It is made from a blob, so it has the security policy of the page: it cannot connect to anything.
// Every file it needs comes in the first message.
// The data is in memory while it works. After each request, what changed is saved in IndexedDB in one transaction, and
// only then the page gets its answer: what the page says is saved, is saved.
let py, python, db, data, generation = 0;
const times = {};
const now = () => performance.now();
const tell = (doing) => postMessage({ doing });

// ---------------------------------------------------------------- IndexedDB. It also works by http, unlike the private file system
const asked = (r) => new Promise((ok, no) => { r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error); });
function openDatabase(name, stores) {
  const r = indexedDB.open(name, 1);
  r.onupgradeneeded = () => stores.forEach(s => r.result.createObjectStore(s));
  return asked(r).then(opened => { opened.onversionchange = () => opened.close(); return opened; });
}
function finished(t) {
  return new Promise((ok, no) => { t.oncomplete = () => ok(); t.onabort = t.onerror = () => no(t.error || new Error('not saved')); });
}

class Changed extends Error {}              // another tab saved something since this one read

async function save() {
  const [files, gone] = python.changes().toJs({ create_proxies: false });
  if (!files.length && !gone.length) return;
  const t = db.transaction(['files', 'about'], 'readwrite', { durability: 'strict' });
  const done = finished(t);
  done.catch(() => {});
  if ((await asked(t.objectStore('about').get('generation')) || 0) !== generation) { t.abort(); throw new Changed(); }
  for (const [path, at, contents] of files) t.objectStore('files').put({ at, contents }, path);
  for (const path of gone) t.objectStore('files').delete(path);
  t.objectStore('about').put(generation + 1, 'generation');
  await done;
  generation += 1;
  python.saved();
}

/** What is saved in the device goes to the folder of the app. */
async function load() {
  const t = db.transaction(['files', 'about']);
  const [paths, files, g] = await Promise.all([asked(t.objectStore('files').getAllKeys()), asked(t.objectStore('files').getAll()), asked(t.objectStore('about').get('generation'))]);
  python.wipe();
  paths.forEach((path, i) => {
    py.FS.mkdirTree(path.slice(0, path.lastIndexOf('/')));
    py.FS.writeFile(path, files[i].contents);
    py.FS.utime(path, files[i].at, files[i].at);
  });
  generation = g || 0;
  python.opened();
  await save();                             // the database may have been created or updated
}
const isCurrent = async () => (await asked(db.transaction('about').objectStore('about').get('generation')) || 0) === generation;

// ---------------------------------------------------------------- starting
/** The snapshot is bigger than the memory Python starts with, and this version of Pyodide does not make room for it. */
function makeRoom(bytes) {
  for (const how of ['instantiate', 'instantiateStreaming']) {
    const original = WebAssembly[how];
    WebAssembly[how] = async (...a) => {
      const made = await original.apply(WebAssembly, a), memory = (made.instance || made).exports.memory;
      const missing = bytes - (memory ? memory.buffer.byteLength : bytes);
      if (missing > 0) memory.grow(Math.ceil(missing / 65536));
      return made;
    };
  }
}

async function unzipped(buffer) {
  const raw = new Uint8Array(buffer);
  if (raw[0] !== 0x1f || raw[1] !== 0x8b) return raw;             // some servers say that it is compressed, and the browser already did it
  return new Uint8Array(await new Response(new Blob([raw]).stream().pipeThrough(new DecompressionStream('gzip'))).arrayBuffer());
}

/** Python, from the files of the first message. `start`: its memory once the app is started, that comes with the site. */
async function startPython({ files, fresh }) {
  let from = now();
  const lap = (what) => { times[what] = Math.round(now() - from); from = now(); };
  const text = (name) => new TextDecoder().decode(files[name]);
  const script = async (name) => {
    const url = URL.createObjectURL(new Blob([files[name]], { type: 'text/javascript' }));
    try { return await import(url); } finally { URL.revokeObjectURL(url); }
  };
  times.quick = Boolean(files.start) && !fresh;
  tell(times.quick ? 'opening' : 'slow');
  const memory = times.quick ? await unzipped(files.start) : null;
  const at = 'https://files.invalid/';                            // these addresses are never asked to anybody
  globalThis.fetch = async (url) => {
    const said = { [`${at}pyodide.asm.wasm`]: ['wasm', 'application/wasm'], [`${at}python_stdlib.zip`]: ['stdlib', 'application/zip'] }[String(url)];
    if (!said) throw new TypeError('There is no connection here');
    return new Response(files[said[0]], { headers: { 'Content-Type': said[1] } });
  };
  const [{ loadPyodide }, { default: createPyodideModule }] = [await script('pyodide'), await script('module')];
  if (memory) makeRoom(memory.length);
  py = await loadPyodide({ indexURL: at, lockFileContents: JSON.parse(text('lock')), packageBaseUrl: at, createPyodideModule, ...(memory ? { _loadSnapshot: memory } : {}) });
  lap('python');
  // Not in the snapshot: files are kept apart from the memory of Python
  py.FS.writeFile('/packages.zip', await unzipped(files.packages));
  py.FS.mkdirTree('/app');
  py.unpackArchive(await unzipped(files.app), 'zip', { extractDir: '/app' });
  if (memory) py.FS.mkdirTree('/data');
  else {
    py.runPython(`import sys
sys.dont_write_bytecode = True
sys.path[:0] = ["/app", "/packages.zip"]
from device import browser
browser.start()`);
  }
  python = py.pyimport('device.browser');
  lap('app');
}

async function start(how) {
  const from = now();
  try { await startPython(how); }
  catch (e) {
    if (!times.quick) throw e;
    console.warn('The prepared start does not work here, starting from nothing:', e);
    postMessage({ again: true });           // a new worker: this one has half a Python
    return new Promise(() => {});
  }
  data = how.data;
  tell('data');
  const opening = now();
  db = await openDatabase(data, ['files', 'about']);
  await load();
  times.open = Math.round(now() - opening);
  times.total = Math.round(now() - from);
}

// ---------------------------------------------------------------- answering
async function writing(work) {
  for (let turn = 0; ; turn++) {
    if (!await isCurrent()) await load();
    const answer = work();
    try { await save(); return answer; }
    catch (e) {
      await load();                         // back to what is really saved
      if (!(e instanceof Changed) || turn === 2) throw e;
    }
  }
}

const jobs = {
  start: async (m) => { await start(m); return { ...times }; },
  call: ({ method, url, headers, body }) => writing(() => {
    const answer = python.call(method, url, headers, new Uint8Array(body));
    try { const [status, headers, contents] = answer.toJs({ create_proxies: false }); return { status, headers, contents }; }
    finally { answer.destroy(); }
  }),
  copy: () => writing(() => { const t = python.make_copy(), [name, body] = t.toJs({ create_proxies: false }); t.destroy(); return { name, body }; }),
  copies: () => writing(() => { const l = python.copies(), out = l.toJs(); l.destroy(); return out; }),
  restore: ({ body, name, look }) => writing(() => JSON.parse(python.restore(name || new Uint8Array(body), Boolean(look)))),
  erase: () => writing(() => { python.wipe(); }).then(load),
  about: async () => ({
    ...times, ...JSON.parse(await writing(() => python.about())), memory: py._module.HEAPU8.length,
    saved: (await asked(db.transaction('files').objectStore('files').getAll())).reduce((n, f) => n + f.contents.length, 0),
  }),
  loop: () => { const from = now(); py.runPython('for _i in range(1000000): pass'); return Math.round(now() - from); },
};

let last = Promise.resolve();               // one at a time, in order
onmessage = ({ data: m }) => {
  last = last.then(() => jobs[m.job](m)).then(
    (answer) => postMessage({ id: m.id, answer }),
    (e) => { console.error(e); postMessage({ id: m.id, error: e.name === 'QuotaExceededError' ? 'There is no room left on this device. Nothing was saved: free some space and try again.' : `Nothing was saved: ${e.message}` }); });
};
