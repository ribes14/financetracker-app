// The memory of Python once the app is started, without any data, made when the site is built (build.py runs this).
// With it, a phone does not have to compile the app the first time.
//
//     node snapshot.mjs <folder of Pyodide> <app.zip> <folder for the results>
//
// It also compresses here what is served compressed. Each computer has its own zlib, and the result would not be the same.
//
// The result is always the same for the same code: the clock and the random numbers are fixed here, and only here.
// What needs to be random in the app asks the device when it runs (browser.py, `opened`).
import nodeCrypto from 'node:crypto';
import { readFileSync, writeFileSync } from 'node:fs';
import { join, resolve } from 'node:path';
import { pathToFileURL } from 'node:url';

const [folder, app, results] = process.argv.slice(2).map(p => resolve(p));
const MOMENT = 1767225600000;           // 1 January 2026
let steps = 0, seed = 1;
const next = () => (seed = (seed * 48271) % 2147483647);
const RealDate = Date;
globalThis.Date = class extends RealDate { constructor(...a) { super(...(a.length ? a : [MOMENT])); } static now() { return MOMENT; } };
performance.now = () => ++steps / 1000;
Math.random = () => next() / 2147483647;
const fixed = (view) => { const b = new Uint8Array(view.buffer, view.byteOffset, view.byteLength); for (let i = 0; i < b.length; i++) b[i] = next() & 255; return view; };
crypto.getRandomValues = fixed;
nodeCrypto.randomFillSync = fixed;

process.on("uncaughtException", (e) => { console.error(String(e.stack || e).split("\n").filter(l => l.length < 400).join("\n"), e.message?.slice(0, 1500)); process.exit(1); });
const { loadPyodide } = await import(pathToFileURL(`${folder}/pyodide.mjs`).href);
const py = await loadPyodide({ indexURL: folder, _makeSnapshot: true, env: { HOME: '/home/pyodide', PYTHONHASHSEED: '0', TZ: 'UTC' }, stdout: (t) => console.log(t) });
py.FS.writeFile('/packages.zip', readFileSync(`${folder}/packages.zip`));
py.FS.mkdirTree('/app');
py.unpackArchive(new Uint8Array(readFileSync(app)), 'zip', { extractDir: '/app' });
py.runPython(`import sys
sys.dont_write_bytecode = True
sys.path[:0] = ["/app", "/packages.zip"]
from device import browser
browser.start()`);
// What was freed is still written in the memory, and would be downloaded for nothing: zeros in its place
py.runPython(`def _clean():
    import gc
    gc.collect()
    small = [bytes(size - 33) for size in range(48, 513, 16) for _ in range(100)]
    large = [bytes(size) for size in (200000, 60000, 20000, 6000, 2000, 900) for _ in range(8)]
_clean()
del _clean`);
const memory = py.makeMemorySnapshot();
const { compress } = py.runPython(`import gzip, types
types.SimpleNamespace(compress=lambda raw: gzip.compress(raw.to_bytes(), 6, mtime=0))`);
for (const [name, raw] of [['start.bin', memory], ['app.bin', readFileSync(app)], ['packages.bin', readFileSync(`${folder}/packages.zip`)]]) {
  writeFileSync(join(results, name), compress(new Uint8Array(raw)).toJs());
}
