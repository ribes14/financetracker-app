// The tests of the app, run by the Python of the browser (in a worker, as in /device/).
//
//     node src/backend/tests/device/pytest.mjs test_engine.py test_sqlite.py ...       (nothing: all of them, which takes long)
//
// It needs what `pip install -r requirements.txt -r requirements-dev.txt` puts in PYTHON, and src/backend/device/runtime.py.
import { execFileSync } from 'node:child_process';
import { readFileSync, readdirSync } from 'node:fs';
import { createServer } from 'node:http';
import { dirname, join } from 'node:path';
import { HERE, open } from './chrome.mjs';

const TESTS = dirname(HERE), RUNTIME = join(TESTS, '../../frontend/device/runtime');
const [version] = readdirSync(RUNTIME), files = process.argv.slice(2);
if (!files.length) files.push(...readdirSync(TESTS).filter(n => /^test_.*\.py$/.test(n)));
// The code with its tests, and the packages that are installed, without what is compiled for this computer
const zip = execFileSync(process.env.PYTHON || 'python', ['-B', '-c', `
import io, os, sys, sysconfig, zipfile
out, site, backend = io.BytesIO(), sysconfig.get_paths()["purelib"], sys.argv[1]
with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
    for base, to in ((site, "site"), (backend, "repo/src/backend"), (os.path.join(backend, "../frontend"), "repo/src/frontend"), (os.path.join(backend, "../../docs"), "repo/docs")):
        for root, folders, names in os.walk(base):
            folders[:] = [f for f in folders if f not in ("__pycache__", "pip", "runtime", ".venv", "data")]
            for n in names:
                if not n.endswith((".so", ".pyc", ".png")):
                    z.write(os.path.join(root, n), os.path.join(to, os.path.relpath(os.path.join(root, n), base)))
    z.write(os.path.join(backend, "../../README.md"), "repo/README.md")
sys.stdout.buffer.write(out.getvalue())`, dirname(TESTS)], { maxBuffer: 1 << 28 });

const WORKER = `
import { loadPyodide } from '/runtime/pyodide.mjs';
onmessage = async ({ data }) => {
  const py = await loadPyodide({ indexURL: '/runtime/', stdout: t => postMessage({ line: t }), stderr: t => postMessage({ line: t }) });
  py.unpackArchive(await (await fetch('/all.zip')).arrayBuffer(), 'zip', { extractDir: '/' });
  py.globals.set('FILES', py.toPy(data));
  postMessage({ code: py.runPython(\`
import os, sys
sys.path[:0] = ["/repo/src/backend", "/site"]
os.chdir("/repo/src/backend")
os.environ["DATA_DIR"] = "/data"
from device import browser
browser._modern_sqlite()
import pytest
int(pytest.main(["-q", "-p", "no:cacheprovider", "-p", "no:faulthandler", "--tb=line", "-rfE", *["tests/" + f for f in FILES]]))\`) });
};`;
const answers = { '/': ['text/html', '<!doctype html><title>tests</title>'], '/worker.js': ['text/javascript', WORKER], '/all.zip': ['application/zip', zip] };
const server = createServer((q, r) => {
  const known = answers[q.url] || (/^\/runtime\/[\w.-]+$/.test(q.url) && [q.url.endsWith('.wasm') ? 'application/wasm' : q.url.endsWith('js') ? 'text/javascript' : 'application/octet-stream', readFileSync(join(RUNTIME, version, q.url.slice(9)))]);
  r.writeHead(known ? 200 : 404, { 'Content-Type': known ? known[0] : 'text/plain' }).end(known ? known[1] : '');
});
await new Promise(ok => server.listen(0, '127.0.0.1', ok));
const chrome = await open();
try {
  const page = await chrome.page(`http://127.0.0.1:${server.address().port}/`);
  await page.run(`window.lines = []; const w = new Worker('/worker.js', { type: 'module' });
    w.onerror = e => { lines.push('ERROR ' + e.message); window.code = 99; };
    w.onmessage = ({ data }) => { if ('code' in data) window.code = data.code; else lines.push(data.line); }; w.postMessage(${JSON.stringify(files)}); 0`);
  for (let said = 0, code; code === undefined;) {
    await new Promise(ok => setTimeout(ok, 1000));
    const now = await page.run('({ lines, code: window.code })');
    for (; said < now.lines.length; said++) console.log(now.lines[said]);
    if (now.code !== undefined && now.code !== null) { code = now.code; process.exitCode = code; }
    for (const l of chrome.logs.splice(0)) console.log(l.slice(0, 600));
  }
} finally { await chrome.close(); server.close(); }
