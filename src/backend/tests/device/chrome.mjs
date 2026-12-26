// A Chrome without window, driven by its own protocol: nothing to install. CHROME says where it is, if it is not in the usual places.
import { spawn } from 'node:child_process';
import { mkdtempSync, rmSync, existsSync, readdirSync } from 'node:fs';
import { homedir, tmpdir } from 'node:os';
import { dirname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

export const HERE = dirname(fileURLToPath(import.meta.url));
export const sleep = (ms) => new Promise(ok => setTimeout(ok, ms));

function findChrome() {
  const tools = join(homedir(), '.t3/tools/chrome-headless-shell/linux64');
  const found = [process.env.CHROME, '/usr/bin/google-chrome', '/usr/bin/chromium', '/usr/bin/chromium-browser',
    ...(existsSync(tools) ? readdirSync(tools).map(v => join(tools, v, 'chrome-headless-shell')) : [])].find(p => p && existsSync(p));
  if (!found) throw new Error('There is no Chrome. Say where it is in CHROME');
  return found;
}

export async function until(what, check, seconds = 180) {
  const limit = Date.now() + seconds * 1000;
  for (;;) {
    const answer = await check();
    if (answer) return answer;
    if (Date.now() > limit) throw new Error(`Waited ${seconds} s for: ${what}`);
    await sleep(100);
  }
}

/** The app of the server, to compare with it. */
export async function serveApp() {
  const folder = mkdtempSync(join(tmpdir(), 'ft-server-'));
  const child = spawn(process.env.PYTHON || 'python', ['-B', join(HERE, 'server.py'), join(folder, 'data')], { stdio: ['ignore', 'pipe', 'inherit'] });
  const port = await new Promise((ok, no) => { child.stdout.once('data', d => ok(Number(String(d).trim()))); child.once('exit', c => no(new Error(`the server ended (${c})`))); });
  return {
    url: `http://localhost:${port}`,
    stop: async () => { const gone = new Promise(ok => child.once('exit', ok)); child.kill(); await gone; rmSync(folder, { recursive: true, force: true }); },
  };
}

/** `profile`: a folder, to close the browser and open it again with what it had. `slow`: how many times slower its CPU is. */
export async function open({ profile = null, args = [], slow = 1, env = {} } = {}) {
  const folder = profile || mkdtempSync(join(tmpdir(), 'ft-chrome-'));
  const child = spawn(findChrome(), ['--headless', '--no-sandbox', '--disable-gpu', '--disable-dev-shm-usage', '--remote-debugging-port=0', '--no-first-run',
    '--disable-background-networking', '--disable-component-update', '--disable-sync', `--user-data-dir=${folder}`, ...args, 'about:blank'], { stdio: ['ignore', 'ignore', 'pipe'], env: { ...process.env, ...env } });
  const address = await new Promise((ok, no) => {
    let said = '';
    child.stderr.on('data', d => { said += d; const m = /DevTools listening on (ws:\S+)/.exec(said); if (m) ok(m[1]); });
    child.once('exit', c => no(new Error(`Chrome ended (${c}): ${said.slice(-500)}`)));
  });
  process.once('exit', () => child.kill('SIGKILL'));       // never leave one behind: it would keep the data of its folder locked
  const ws = new WebSocket(address);
  await new Promise((ok, no) => { ws.onopen = ok; ws.onerror = no; });
  let n = 0;
  const waiting = new Map(), targets = new Map(), network = [], logs = [], listeners = [];
  const send = (method, params = {}, sessionId) => new Promise((ok, no) => { const id = ++n; waiting.set(id, { ok, no, method }); ws.send(JSON.stringify({ id, method, params, sessionId })); });
  ws.onmessage = ({ data }) => {
    const m = JSON.parse(data);
    if (m.id) { const w = waiting.get(m.id); waiting.delete(m.id); if (m.error) w.no(new Error(`${w.method}: ${m.error.message}`)); else w.ok(m.result); return; }
    const from = targets.get(m.sessionId)?.type || '';
    if (m.method === 'Target.attachedToTarget') {
      const { sessionId, targetInfo } = m.params;
      targets.set(sessionId, { ...targetInfo, sessionId });
      const quiet = (what, params) => send(what, params, sessionId).catch(() => {});
      quiet('Target.setAutoAttach', { autoAttach: true, waitForDebuggerOnStart: true, flatten: true });
      quiet('Network.enable', { maxPostDataSize: 1 << 20 });
      quiet('Runtime.enable'); quiet('Log.enable');
      if (targetInfo.type === 'page') quiet('Page.enable');
      if (slow > 1) quiet('Emulation.setCPUThrottlingRate', { rate: slow });       // also the worker, where Python is
      quiet('Runtime.runIfWaitingForDebugger');
    } else if (m.method === 'Target.detachedFromTarget') targets.delete(m.params.sessionId);
    else if (m.method === 'Network.requestWillBeSent') network.push({ from, id: m.params.requestId, ...m.params.request });
    else if (m.method === 'Network.webSocketCreated') network.push({ from, method: 'WS', url: m.params.url });
    else if (m.method === 'Runtime.consoleAPICalled') logs.push(`${from} ${m.params.type}: ${m.params.args.map(a => a.value ?? a.description).join(' ')}`);
    else if (m.method === 'Runtime.exceptionThrown') logs.push(`${from} exception: ${m.params.exceptionDetails.exception?.description || m.params.exceptionDetails.text}`);
    else if (m.method === 'Log.entryAdded') logs.push(`${from} ${m.params.entry.level}: ${m.params.entry.text}`);
    for (const l of listeners) l(m);
  };
  await send('Target.setAutoAttach', { autoAttach: true, waitForDebuggerOnStart: true, flatten: true });
  await send('Target.setDiscoverTargets', { discover: true });

  /** A page, with what a person does in it. */
  async function page(url) {
    const { targetId } = await send('Target.createTarget', { url: 'about:blank' });
    const { sessionId } = await until('the page', () => [...targets.values()].find(t => t.targetId === targetId));
    const on = (method, params) => send(method, params, sessionId);
    async function run(code) {
      const r = await on('Runtime.evaluate', { expression: code, awaitPromise: true, returnByValue: true, userGesture: true });
      if (r.exceptionDetails) throw new Error(r.exceptionDetails.exception?.description || r.exceptionDetails.text);
      return r.result.value;
    }
    const p = {
      sessionId, on, run,
      go: async (to) => { const loaded = new Promise(ok => { const l = (m) => { if (m.method === 'Page.loadEventFired' && m.sessionId === sessionId) { listeners.splice(listeners.indexOf(l), 1); ok(); } }; listeners.push(l); }); const r = await on('Page.navigate', { url: to }); if (r.errorText) throw new Error(r.errorText); await loaded; },
      until: (what, code, seconds) => until(what, () => run(code).catch(() => false), seconds),
      click: (css) => run(`document.querySelector(${JSON.stringify(css)}).click()`),
      /** What `press` does opens the window to choose a file, and these are chosen. */
      choose: async (press, paths) => {
        await on('Page.setInterceptFileChooserDialog', { enabled: true });
        const asked = new Promise(ok => { const l = (m) => { if (m.method === 'Page.fileChooserOpened' && m.sessionId === sessionId) { listeners.splice(listeners.indexOf(l), 1); ok(m.params.backendNodeId); } }; listeners.push(l); });
        await press();
        await on('DOM.setFileInputFiles', { files: paths, backendNodeId: await asked });
        await on('Page.setInterceptFileChooserDialog', { enabled: false });
      },
      attach: async (css, paths) => { const { result } = await on('Runtime.evaluate', { expression: `document.querySelector(${JSON.stringify(css)})` }); await on('DOM.setFileInputFiles', { files: paths, objectId: result.objectId }); },
      picture: async (options = {}) => Buffer.from((await on('Page.captureScreenshot', { format: 'png', ...options })).data, 'base64'),
      dark: (yes) => on('Emulation.setEmulatedMedia', { features: [{ name: 'prefers-color-scheme', value: yes ? 'dark' : 'light' }] }),
      size: (width, height, mobile = true) => on('Emulation.setDeviceMetricsOverride', { width, height, deviceScaleFactor: 2, mobile }),
    };
    if (url) await p.go(url);
    return p;
  }
  return {
    send, page, network, logs, targets, folder, kill: () => child.kill('SIGKILL'),
    close: async () => { const gone = new Promise(ok => child.once('exit', ok)); await send('Browser.close').catch(() => {}); await gone; ws.close(); if (!profile) rmSync(folder, { recursive: true, force: true, maxRetries: 5, retryDelay: 200 }); },
  };
}
