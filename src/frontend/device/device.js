// What only the site without server has: copies, notices, installing and new versions. After the scripts of the app.
(() => {
  const { ask, about, isApple, isInstalled, STEPS, measuring } = window.device, platform = window.devicePlatform;
  const DAY = 86400e3, REMIND_DAYS = 14, LATER_DAYS = 7;
  const day = (iso) => new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'long', ...(new Date(iso).getFullYear() === new Date().getFullYear() ? {} : { year: 'numeric' }) });
  const some = (n, what) => `${n.toLocaleString('de-DE')} ${what}${n === 1 ? '' : 's'}`;

  // ---------------------------------------------------------------- what is known about the copies: { last, changes, since, later }
  const safe = () => { try { return JSON.parse(localStorage.getItem('safe')) || {}; } catch (e) { return {}; } };
  const setSafe = (change) => { localStorage.setItem('safe', JSON.stringify({ ...safe(), ...change })); drawSafe(); drawNotice(); };
  window.addEventListener('device-change', async ({ detail }) => {
    const s = safe();
    setSafe({ changes: (s.changes || 0) + 1, since: s.since || new Date().toISOString() });
    // Browsers say yes more easily to a page that is being used, so it is asked after the first import
    if (detail === '/api/import/commit') { await platform.keep(true); drawSafe(); }
  });
  const isOld = (s) => Boolean(s.changes) && Date.now() - new Date(s.later || 0) > LATER_DAYS * DAY && (!s.last || Date.now() - new Date(s.since) > REMIND_DAYS * DAY);
  function lastCopy(s) {
    if (!s.last) return s.changes ? 'You have no copy yet' : 'No copy yet';
    return `Last copy on ${day(s.last)}${s.changes ? `, ${some(s.changes, 'change')} since then` : '. Nothing has changed since'}`;
  }

  // ---------------------------------------------------------------- one notice at a time, at the top of the screens
  const notice = document.createElement('div');
  notice.id = 'device-notice';
  document.getElementById('main-content').prepend(notice);
  let update = null;                        // { text, detail, button, act }
  let movements = 0;
  function drawNotice() {
    const s = safe(), show = (title, detail, buttons) => {
      notice.innerHTML = `<div class="device-note" role="status"><span><strong>${title}</strong><small>${detail}</small></span><div></div></div>`;
      buttons.forEach(([text, act, quiet]) => { const b = document.createElement('button'); b.type = 'button'; b.className = `device-btn${quiet ? ' is-quiet' : ''}`; b.textContent = text; b.onclick = act; notice.querySelector('div div').append(b); });
    };
    if (update) show(update.title, update.detail, [[update.button, update.act], ['Later', () => { update = null; drawNotice(); }, true]]);
    else if (!measuring && movements && isOld(s)) {
      show(s.last ? 'Time for a new copy' : 'Keep a copy of your data', s.last ? `${lastCopy(s)}. If you lose this device, you lose them.` : `It is only on this device. If you lose it, or ${platform.web ? 'delete the data of the browser' : 'uninstall the app'}, there is no other place to get it from.`,
        [['Save a copy', openCopy], ['Later', () => setSafe({ later: new Date().toISOString() }), true]]);
    } else notice.innerHTML = '';
  }

  // ---------------------------------------------------------------- windows
  function dialog(html) {
    const d = document.createElement('dialog');
    d.className = 'device-dialog';
    d.innerHTML = html;
    d.setAttribute('aria-label', d.querySelector('h2')?.textContent || 'FinanceTracker');
    d.addEventListener('close', () => d.remove());
    d.addEventListener('click', (e) => { if (e.target === d || e.target.closest('[data-close]')) d.close(); });
    document.body.append(d);
    const h = d.querySelector('h2');        // it is read first, and the keyboard of the phone does not cover the window
    h.tabIndex = -1;
    if (!d.querySelector('form')) h.autofocus = true;
    d.showModal();
    return d;
  }
  const wrong = (d, text) => { const p = d.querySelector('[role="status"]'); p.textContent = text; p.classList.toggle('is-wrong', Boolean(text)); };
  const secret = (label, complete) => `<label>${label}<input type="password" autocomplete="${complete}" autocapitalize="off" spellcheck="false"></label>
    <label class="device-check"><input type="checkbox" data-show> Show it</label>`;
  const showing = (d) => { const c = d.querySelector('[data-show]'); if (c) c.onchange = () => { d.querySelector('input[type="password"], input[type="text"]').type = c.checked ? 'text' : 'password'; }; };

  // ---------------------------------------------------------------- saving a copy
  function openCopy() {
    const canHide = Boolean(crypto.subtle), changes = safe().changes || 0;
    const d = dialog(`<h2>Save a copy</h2>
      <p>One file with everything: movements, accounts, categories and rules. Keep it outside this device, for example in your cloud storage or on your computer.</p>
      ${canHide ? `${secret('Password (optional)', 'new-password')}<p>With a password, nobody can read the file without it. If you forget it, <strong>nobody can recover the copy</strong>.</p>` : '<p>Without https this browser cannot protect the copy with a password.</p>'}
      <p role="status">Preparing the copy…</p>
      <div class="device-actions"><button type="button" class="device-btn" data-share hidden disabled>Share…</button><button type="button" class="device-btn" data-save disabled>Save file</button><button type="button" class="device-btn is-quiet" data-close>Cancel</button></div>`);
    showing(d);
    const [share, save] = [d.querySelector('[data-share]'), d.querySelector('[data-save]')], field = d.querySelector('input');
    const today = () => new Date().toLocaleDateString('sv-SE');
    const asText = async (raw, password) => new File([await deviceCopy.write(raw, password, new Date().toISOString())], `FinanceTracker copy ${today()}.txt`, { type: 'text/plain' });
    let made, plain, locked, turn = 0;      // the menu of the phone only opens right after a tap, so the file is ready before it
    const ready = (yes) => { share.disabled = save.disabled = !yes; };
    const prepared = async () => {
      const mine = ++turn, password = field?.value || '';
      if (!made) return;
      if (!password) { locked = null; wrong(d, ''); return ready(true); }
      ready(false);
      await new Promise(ok => setTimeout(ok, 350));               // until the person stops typing
      if (mine !== turn) return;
      const file = await asText(made.body, password);
      if (mine === turn) { locked = { password, file }; wrong(d, ''); ready(true); }
    };
    if (field) field.addEventListener('input', prepared);
    (async () => {
      try {
        const got = await ask('copy');
        if (!got.body.length) return wrong(d, 'There is nothing to copy yet.');
        plain = await asText(got.body, '');
        made = got;
        share.hidden = !platform.canShare(plain);
        d.querySelector('[role="status"]').textContent = '';
        await prepared();
      } catch (e) { wrong(d, e.message); }
    })();
    const finish = (how) => async () => {
      const password = field?.value || '';
      if (password && locked?.password !== password) return prepared();
      const file = password ? locked.file : how === 'share' ? plain : new File([made.body], `financetracker-copy-${today()}.tar.gz`, { type: 'application/gzip' });
      try { if (!await platform[how](file)) return; } catch (e) { return wrong(d, how === 'share' ? 'This phone did not let the app share the file. Save it instead.' : e.message); }
      d.close();
      const now = safe().changes || 0;                            // what changed while the window was open is not in it
      setSafe({ last: new Date().toISOString(), changes: Math.max(0, now - changes), since: now > changes ? new Date().toISOString() : null, later: null });
      showToast(`Copy ${how === 'share' ? 'shared' : 'saved'}: ${file.name}`);
    };
    share.onclick = finish('share');
    save.onclick = finish('save');
  }

  // ---------------------------------------------------------------- opening a copy
  const NAMES = { manual: 'Before a change', replaced: 'Before opening a copy', migration: 'Before an update of the app', import: 'Before an import', undo: 'Before undoing' };
  const when = (name) => { const m = /^(\d{4})(\d\d)(\d\d)T(\d\d)(\d\d)(\d\d)/.exec(name); return new Date(Date.UTC(m[1], m[2] - 1, m[3], m[4], m[5], m[6])).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' }); };
  async function openRestore() {
    const d = dialog(`<h2>Restore a copy</h2><p>Choose the file of a copy. You will see what it has before anything changes.</p>
      <div class="device-actions"><button type="button" class="device-btn" data-pick>Choose a file</button><button type="button" class="device-btn is-quiet" data-close>Cancel</button></div>
      <p role="status"></p><div class="device-list"></div>`);
    d.querySelector('[data-pick]').onclick = async () => {
      const file = await platform.pick('.gz,.tgz,.txt,application/gzip,text/plain');
      if (!file) return;
      wrong(d, '');
      try {
        const found = deviceCopy.read(new Uint8Array(await file.arrayBuffer()));
        d.close();
        if (found.locked) askPassword(found); else confirmCopy({ body: found.raw });
      } catch (e) { wrong(d, e.message); }
    };
    const names = await ask('copies').catch(() => []);
    if (names.length) {
      const list = d.querySelector('.device-list');
      list.innerHTML = '<p>Or go back to one that the app made on this device:</p>';
      names.forEach(name => {
        const b = document.createElement('button'), kind = /_([a-z]+)\.tar\.gz$/.exec(name)[1];
        b.type = 'button';
        b.innerHTML = `<span>${NAMES[kind] || 'Before a change'}</span><small>${when(name)}</small>`;
        b.onclick = () => { d.close(); confirmCopy({ name }); };
        list.append(b);
      });
    }
  }
  function askPassword(found) {
    const d = dialog(`<h2>This copy has a password</h2><form>${secret('Password', 'off')}<p role="status"></p>
      <div class="device-actions"><button class="device-btn">Open</button><button type="button" class="device-btn is-quiet" data-close>Cancel</button></div></form>`);
    showing(d);
    d.querySelector('form').onsubmit = async (e) => {
      e.preventDefault();
      if (!crypto.subtle) return wrong(d, 'Without https this browser cannot open a copy with a password.');
      const b = d.querySelector('.device-btn');
      b.disabled = true;
      try { const body = await found.locked(d.querySelector('input').value); d.close(); confirmCopy({ body }); }
      catch (ex) { wrong(d, ex.message); b.disabled = false; }
    };
  }
  async function confirmCopy(which) {
    const d = dialog('<h2>Use this copy?</h2><p data-what>Reading it…</p><p role="status"></p><div class="device-actions"><button type="button" class="device-btn" data-go disabled>Use this copy</button><button type="button" class="device-btn is-quiet" data-close>Cancel</button></div>');
    const send = (look) => ask('restore', { ...which, look });
    const text = (x) => x.movements ? `${some(x.movements, 'movement')}, the last one on ${day(x.last)}` : 'no movements';
    try {
      const [here, there] = [await ask('about'), await send(true)];
      if (there.wrong) { d.querySelector('[data-what]').textContent = ''; return wrong(d, `${there.wrong} Nothing was changed.`); }
      d.querySelector('[data-what]').innerHTML = `The copy has <strong>${text(there)}</strong>.<br>This device has ${text(here)}.${here.movements ? ' The copy takes its place. What you have now stays in the list of copies of this device for some days.' : ''}`;
      const go = d.querySelector('[data-go]');
      go.disabled = false;
      go.onclick = async () => {
        go.disabled = true;
        const done = await send(false).catch(e => ({ wrong: e.message }));
        if (done.wrong) return wrong(d, done.wrong);
        localStorage.setItem('used', '1');
        setSafe(which.body ? { last: new Date().toISOString(), changes: 0, since: null, later: null } : { changes: (safe().changes || 0) + 1, since: safe().since || new Date().toISOString() });
        location.replace('./');
      };
      go.focus();
    } catch (e) { wrong(d, e.message); }
  }

  // ---------------------------------------------------------------- deleting
  function openErase() {
    const d = dialog(`<h2>Delete everything?</h2><p>All the movements, accounts, categories, settings and copies of the app on this device. It cannot be undone, and nobody else has them.</p>
      <p>${lastCopy(safe())}.</p><p role="status"></p>
      <div class="device-actions"><button type="button" class="device-btn is-danger" data-go>Delete everything</button><button type="button" class="device-btn is-quiet" data-close>Cancel</button></div>`);
    d.querySelector('[data-close]').focus();
    d.querySelector('[data-go]').onclick = async () => {
      try { await ask('erase'); for (const k of ['safe', 'used']) localStorage.removeItem(k); location.replace('./'); }
      catch (e) { wrong(d, e.message); }
    };
  }

  // ---------------------------------------------------------------- Settings
  const row = (id, title, detail, button) => `<button type="button" class="set-row" id="${id}"><span><strong>${title}</strong><small>${detail}</small></span><b>${button}</b></button>`;
  const old = document.getElementById('btn-backup'), panel = old.closest('section');
  old.hidden = true;
  old.style.display = 'none';
  panel.querySelector('.panel-note').id = 'device-kept';
  panel.querySelector('.panel-note').insertAdjacentHTML('afterend', row('device-copy', 'Save a copy', '', 'Save') + row('device-restore', 'Restore a copy', 'From a file, or one that the app made here before a change', 'Choose'));
  panel.querySelector('#data-status').insertAdjacentHTML('beforebegin', row('device-erase', 'Delete everything', 'All that the app has on this device', 'Delete'));
  document.getElementById('device-copy').onclick = openCopy;
  document.getElementById('device-restore').onclick = openRestore;
  document.getElementById('device-erase').onclick = openErase;
  async function drawSafe() {
    document.querySelector('#device-copy small').textContent = lastCopy(safe());
    const kept = platform.web ? await platform.keep(false) : true;
    document.getElementById('device-kept').textContent = `Your data is only on this device. ${!platform.web ? 'It stays until you delete it or uninstall the app.' : kept ? 'It stays until you delete it.' : 'The browser may delete it if it needs room or you do not open the app for a while. Installing the app helps.'} Files that you save have names, account numbers and texts from your bank.`;
  }

  const looks = document.getElementById('set-theme').closest('section');
  let offer = null;                         // what Chrome gives to install the app
  if (platform.web) {
    looks.insertAdjacentHTML('beforeend', row('device-install', 'Install the app', 'With its own icon, and it also opens without connection', 'Install'));
    const install = document.getElementById('device-install');
    const draw = () => { install.style.display = isInstalled() || !(offer || isApple) ? 'none' : ''; };
    draw();
    window.addEventListener('beforeinstallprompt', (e) => { e.preventDefault(); offer = e; draw(); });
    window.addEventListener('appinstalled', () => { offer = null; draw(); });
    install.onclick = async () => {
      if (offer) { offer.prompt(); await offer.userChoice; offer = null; draw(); }
      else dialog(`<h2>Install the app</h2>${STEPS}<p>What you have saved in the browser does not go to the installed app. If you already have data, save a copy first and restore it there.</p><div class="device-actions"><button type="button" class="device-btn" data-close>Close</button></div>`);
    };
  }
  looks.closest('.view-container').insertAdjacentHTML('beforeend', `<section class="panel"><header class="panel-head"><h2>About</h2></header>
    <p class="panel-note">Free and open source. What you import is read and kept by this device, and is not sent anywhere. The figures are a guide, not financial or tax advice.</p>
    <nav class="device-links" aria-label="About">${[['../en/help/', 'Help'], ['../en/privacy/', 'Privacy'], ...(about.source ? [[about.source, 'Source code'], [`${about.source}/issues`, 'Report a problem'], ...(platform.version ? [[`${about.source}/releases/latest`, 'New versions']] : [])] : []), ['../en/licences/', 'Licences']]
    .map(([to, text]) => `<a href="${to}" target="_blank" rel="noopener">${text}</a>`).join('')}<a href="./?measure">Technical details</a></nav>
    ${platform.version ? `<p class="panel-note">Android app ${platform.version}. It has no internet permission, so it cannot tell you when there is a new one.</p>` : ''}
    <p class="panel-note">Version ${about.version}</p></section>`);

  // ---------------------------------------------------------------- once it is open
  window.addEventListener('device-open', async () => {
    drawSafe();
    if (measuring) return;
    const count = async () => { movements = (await ask('about')).movements; drawNotice(); };
    count().catch(() => {});
    window.addEventListener('device-change', () => count().catch(() => {}));
    const { shareError } = window.device.opened();
    if (shareError) { switchView('upload'); const s = document.getElementById('bank-csv-status'); s.textContent = `✗ ${shareError}`; s.className = 'upload-status error'; }
    const say = (title, detail, button, act) => { update = { title, detail, button, act }; drawNotice(); };
    platform.updates((use) => say('There is a new version', 'It is ready. Your data stays as it is.', 'Update', use),
      () => say('The app was updated in another window', 'Reload to use the same version here.', 'Reload', () => location.reload())).catch(e => console.warn('It will not open offline:', e));
  });
})();
