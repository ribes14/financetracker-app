// The times: what the technical details of the app say, in a new browser each time.
//
//     node src/backend/tests/device/measure.mjs [CPU slowdown, 1 by default]
//
// `loop` tells if the slowdown works: it is a fixed work in Python. One line of JSON. Repeat it with the computer quiet: `load` is its load before and after.
import { readFileSync, readdirSync } from 'node:fs';
import { loadavg } from 'node:os';
import { join } from 'node:path';
import { open } from './chrome.mjs';
import { SITES } from './person.mjs';
import { serveFolder } from './static.mjs';

const slow = Number(process.argv[2] || 1);
const server = await serveFolder(join(SITES, 'site'), { headers: true }), chrome = await open({ slow });
/** Memory of all the processes of this browser, without counting twice what they share. Linux only. */
const memory = () => {
  let kb = 0;
  for (const pid of readdirSync('/proc').filter(n => /^\d+$/.test(n))) {
    try { if (readFileSync(`/proc/${pid}/cmdline`, 'utf8').includes(chrome.folder) || readFileSync(`/proc/${pid}/cmdline`, 'utf8').includes('--type=renderer')) kb += Number(/^Pss:\s+(\d+)/m.exec(readFileSync(`/proc/${pid}/smaps_rollup`, 'utf8'))[1]); } catch { /* it ended, or it is of another user */ }
  }
  return Math.round(kb / 1024);
};
try {
  const before = loadavg()[0], page = await chrome.page();
  await page.go(`${server.url}/app/?measure`);
  await page.until('the app starts', "document.querySelector('#device-start').hidden && Boolean(window.device?.measure)", 600);
  let most = 0;
  const watch = setInterval(() => { most = Math.max(most, memory()); }, 2000);
  const m = await page.run('device.measure()');
  clearInterval(watch);
  const { first, again } = m, received = server.requests();
  console.log(JSON.stringify({
    slow, quota: process.env.QUOTA, load: [before, loadavg()[0]], loop: m.loop, first: first.total, firstParts: [first.python, first.app, first.open], again: again.total,
    againParts: [again.python, again.app, again.open], imports: m.imports, read: m.read, python: [m.memory, m.memoryAgain], browserMB: most, saved: m.saved, requests: received.length,
  }));
} catch (e) { console.error(e, chrome.logs.slice(-5)); process.exitCode = 1; }
finally { await chrome.close(); await server.stop(); }
