// The technical details: how long everything takes on this device. With invented data, in a database of its own (?measure).
(() => {
  const { ask, start, about, measuring } = window.device;
  if (!measuring) return;
  const MB = (n) => `${(n / 1048576).toFixed(1)} MB`, s = (ms) => `${(ms / 1000).toFixed(ms < 9950 ? 2 : 1)} s`;
  const table = (rows) => `<table>${rows.map(r => `<tr>${r.map((c, i) => i ? `<td>${c}</td>` : `<th scope="row">${c}</th>`).join('')}</tr>`).join('')}</table>`;

  /** A Revolut statement with that many rows, 140 a month, always the same one. */
  function statement(rows) {
    const shops = ['Mercado Azul', 'Bar Esquina', 'Farmacia Sol', 'Tren Rapido', 'Libreria Norte', 'Gasolinera Km 7', 'Cine Lunar', 'Ferreteria Oeste'];
    const two = (n) => String(n).padStart(2, '0'), out = ['Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance'];
    let seed = 7, balance = 0;
    const next = (n) => { seed = (seed * 48271) % 2147483647; return seed % n; };
    for (let i = 0; i < rows; i++) {
      const month = Math.floor(i / 140), place = i % 140, day = 1 + Math.floor(place / 5);
      const when = `${2023 + Math.floor(month / 12)}-${two(1 + month % 12)}-${two(day)} ${two(8 + place % 5)}:${two(next(60))}:${two(next(60))}`;
      const pay = place === 0, cents = pay ? 260000 : -(150 + next(3200));
      balance += cents;
      out.push(`${pay ? 'Topup' : 'Card Payment'},Current,${when},${when},${pay ? 'Payment from ACME SL' : `${shops[next(8)]} ${next(40)}`},${(cents / 100).toFixed(2)},0.00,EUR,COMPLETED,${(balance / 100).toFixed(2)}`);
    }
    return out.join('\n') + '\n';
  }

  async function timed(work) {
    const from = performance.now(), answer = await work();
    return [Math.round(performance.now() - from), answer];
  }
  async function send(url, options) {
    const r = await fetch(url, options), body = await r.json();
    if (!r.ok) throw new Error(body.message || `${url}: ${r.status}`);
    return body;
  }
  async function importing(rows) {
    await ask('erase');
    const form = new FormData();
    form.append('files', new File([statement(rows)], 'invented.csv', { type: 'text/csv' }));
    const [analysed, plan] = await timed(() => send('/api/import/preview', { method: 'POST', body: form }));
    const overrides = {};
    plan.entries.forEach(e => { if (e.ask && e.needs_input) overrides[e.id] = { kind: 'income' }; });
    const [saved, done] = await timed(() => send('/api/import/commit', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ batch_id: plan.batch_id, overrides }) }));
    if (done.pushed !== rows) throw new Error(`${done.pushed} of ${rows} rows were saved`);
    return { rows, analysed, saved };
  }

  async function measure(say) {
    const out = { agent: navigator.userAgent, cores: navigator.hardwareConcurrency, ram: navigator.deviceMemory, first: await ask('about'), imports: [] };
    say('Speed of this device…');
    out.loop = await ask('loop');
    for (const rows of [100, 1000, 5000]) {
      say(`Importing ${rows} rows…`);
      out.imports.push(await importing(rows));
    }
    out.memory = (await ask('about')).memory;
    say('Opening again with 5000 movements…');
    out.again = await start();
    [out.read] = await timed(() => send('/api/data'));
    Object.assign(out, { saved: (await ask('about')).saved, memoryAgain: (await ask('about')).memory });
    await ask('erase');
    return out;
  }

  function result(m) {
    return [
      ['This start', s(m.first.total)],
      ...m.imports.map(i => [`Import ${i.rows} rows`, `${s(i.analysed)} to analyse + ${s(i.saved)} to save`]),
      ['Start again, with 5000 movements', s(m.again.total)], ['Read the 5000 movements', s(m.read)],
      ['Memory of Python', `${MB(m.memory)} importing, ${MB(m.memoryAgain)} after starting`], ['Saved in the device', MB(m.saved)],
      ['A million turns of a loop in Python', s(m.loop)],
    ];
  }

  const box = document.createElement('dialog');
  box.id = 'device-measure';
  box.className = 'device-dialog';
  box.setAttribute('aria-labelledby', 'measure-title');
  box.innerHTML = `<h2 id="measure-title">Technical details</h2><p>Version ${about.version}, with Pyodide ${about.python}. Measuring imports 100, 1000 and 5000 invented rows, apart from your data. It takes up to a few minutes: keep the screen on.</p>
    <div id="measure-start"></div><div class="device-actions"><button type="button" class="device-btn" id="measure-go">Measure this device</button><a class="device-btn is-quiet" id="measure-back" href="./">Back to the app</a></div>
    <p id="measure-said" role="status"></p><div id="measure-out"></div>`;
  document.body.append(box);
  const said = document.getElementById('measure-said'), go = document.getElementById('measure-go');
  window.device.measure = () => measure(t => { said.textContent = t; });
  window.addEventListener('device-open', async () => {
    box.showModal();
    const a = await ask('about');
    document.getElementById('measure-start').innerHTML = table([[a.quick ? 'Start' : 'Start, without the prepared one', s(a.total)], ['· Python', s(a.python)], ['· the app', s(a.app)], ['· the data', s(a.open)], ['Memory of Python', MB(a.memory)]]);
  });
  go.onclick = async () => {
    go.disabled = true;
    try {
      const m = await window.device.measure();
      said.textContent = 'Done. The invented data is deleted.';
      document.getElementById('measure-out').innerHTML = `${table(result(m))}<p>${m.agent.replace(/[<&]/g, '')}</p>`;
    } catch (e) { said.textContent = e.message; }
    go.disabled = false;
  };
})();
