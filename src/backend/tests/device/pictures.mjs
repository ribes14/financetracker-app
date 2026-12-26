// The pictures of the site and of the README: the app itself with its example, that is an invented person.
//
//     node src/backend/tests/device/pictures.mjs [folder, src/web/pictures by default]
//
// They are kept in git: they are not made again when the site is built, because each computer draws the letters its own way.
import { execFileSync } from 'node:child_process';
import { mkdirSync, writeFileSync } from 'node:fs';
import { join } from 'node:path';
import { HERE, sleep } from './chrome.mjs';
import { person } from './person.mjs';

const EXAMPLE = JSON.parse(execFileSync(process.env.PYTHON || 'python', ['-B', '-c', `
import json, os, tempfile
from datetime import date
from ft.example import statements
folder, out = tempfile.mkdtemp(), []
for name, text in statements(date.today()):
    out.append(os.path.join(folder, name))
    open(out[-1], "w").write(text)
print(json.dumps(out))`], { cwd: join(HERE, '../..') }).toString());

const out = process.argv[2] || join(HERE, '../../../web/pictures');
mkdirSync(out, { recursive: true });
const me = await person({ serving: { headers: true } }), p = me.page;
const save = async (name, options = { format: 'webp', quality: 82 }) => { writeFileSync(join(out, `${name}.${options.format}`), await p.picture(options)); console.log(name); };
const quiet = () => p.run("document.head.insertAdjacentHTML('beforeend', '<style>#example-bar, #device-notice, #toast, .attention { display: none !important } ::-webkit-scrollbar { display: none } *, *::before { animation: none !important; transition: none !important }</style>')");
const view = async (name) => { await p.run(`location.hash = '#${name}'; scrollTo(0, 0)`); await sleep(1200); };
try {
  await p.size(390, 844);
  await me.enter();
  await p.run("document.documentElement.dataset.theme === 'light' || toggleTheme()");
  // What the first import says, before the example, that is only for who has nothing
  await quiet();
  await p.run("location.hash = '#upload'");
  await p.attach('#bank-csv-file', EXAMPLE);
  await p.until('the summary', "document.querySelector('.summary-have')?.offsetParent", 90);
  await sleep(500);
  await save('import');
  await me.page.run("device.ask('erase')");
  await me.enter();
  await quiet();
  await p.run("document.querySelector('[data-example-start]').click()");
  await p.until('the example', "document.body.classList.contains('is-example')", 60);
  await sleep(1500);
  await view('current-month');
  // A whole month in which it spent less than in the one before
  for (let i = 0; i < 6; i++) { await p.click('#month-prev'); await sleep(700); if (await p.run("document.querySelector('#month-hero').dataset.tone === 'under'")) break; }
  await save('month');
  await view('year-overview');
  await save('year');
  await view('accounts');
  await save('accounts');

  // What is seen when somebody shares the link
  await p.size(1200, 630, false);
  await p.on('Emulation.setDeviceMetricsOverride', { width: 1200, height: 630, deviceScaleFactor: 1, mobile: false });
  for (const [lang, title, sub] of [['es', 'Tus extractos,<br>sin dárselos<br>a nadie', 'Gratis, sin cuenta y con los datos en tu dispositivo'], ['en', 'Your statements,<br>handed to<br>nobody', 'Free, without an account, and with the data on your device']]) {
    await p.on('Page.setBypassCSP', { enabled: true });
    await p.go(`${me.server.url}/privacidad/`);
    await p.run(`document.body.innerHTML = \`<div style="position:fixed;inset:0;background:#0a5c4a;color:#fff;overflow:hidden">
      <svg viewBox="0 0 1200 630" style="position:absolute;inset:0"><path d="M-40 690C560 690 480 170 900 170" fill="none" stroke="#0f7a63" stroke-width="60" stroke-linecap="round"/></svg>
      <div style="position:absolute;left:72px;top:64px;display:flex;align-items:center;gap:16px;font-weight:700;font-size:30px"><img src="../icons/icon.svg" width="56" height="56" style="border-radius:13px;box-shadow:0 0 0 1px rgba(255,255,255,.25)">FinanceTracker</div>
      <h1 style="position:absolute;left:72px;top:176px;font-size:82px;font-weight:800;letter-spacing:-.04em;line-height:1.02">${title}</h1>
      <p style="position:absolute;left:72px;bottom:62px;font-size:28px;color:#d3eae2">${sub}</p>
      <div class="phone" style="position:absolute;right:84px;top:56px;width:330px"><img src="../pictures/month.webp" id="shot"></div></div>\`; document.querySelector('#shot').src = 'data:image/webp;base64,${(await import('node:fs')).readFileSync(join(out, 'month.webp')).toString('base64')}'; document.querySelector('#shot').decode()`);
    await sleep(400);
    await save(`link-${lang}`, { format: 'png' });
  }
} finally { await me.end(); }
