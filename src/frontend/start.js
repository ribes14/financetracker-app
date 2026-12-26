/**
 * The first start: the welcome with its steps, how to get the file of each bank, what is asked in the first import, its summary,
 * what to do next, and the example. Who already has data sees none of this: the server says it in appData.setup.
 * Uses the globals of app.js, flow.js, workflow.js and manage.js.
 */
const setupNow = () => appData.setup || {};
const isExample = () => Boolean(setupNow().example);
const isNew = () => Boolean(setupNow().empty);              // nothing here yet
const onDevice = () => Boolean(window.device);              // the app that keeps the data in the browser
const formatOf = (key) => appData.formats.find(f => f.key === key) || { name: key };
const listOf = (names) => (names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]}` : names[0] || '');
const icon = (d) => `<svg width="20" height="20" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
const TICK = '<path d="M4 12.5l5.5 5.5L20 7"/>', ARROW = '<path d="M9 5l7 7-7 7"/>';

// ---------------------------------------------------------------- getting the file
/** Banks change their menus: this says what to look for, never where it is for sure. */
const GET_FILE = {
  revolut: ['Open your account in euros and look for its <strong>statement</strong>.', 'Choose <strong>CSV</strong>. If you only see PDF and Excel, try Excel: what matters is that the name of the file ends in <strong>.csv</strong>.'],
  imaginbank: ['Open your account and look for an option to <strong>download or export its movements</strong>. If you cannot find it on the phone, try the website from a computer.',
    'Choose <strong>CSV</strong>. The right file has the columns Concepto, Fecha, Importe and Saldo.'],
  trade_republic: ['In your profile or settings, look for the <strong>export of your transactions</strong>. It has your payments and also what you bought and sold.',
    'It has to be a <strong>CSV</strong> file. The account statement in PDF does not work.', 'This file does not say how much money you have. Look at your balance too, because the app will ask you.'],
  myinvestor: ['On the website of MyInvestor, open your <strong>cash account</strong> and its movements, choose the dates and download them.', 'It gives you an <strong>Excel</strong> file. Add it as it is.',
    'It says what you paid for each fund, not what it is worth today.'],
  other: ['In the app or the website of your bank, look for “export”, “download” or “movements”.', 'Choose <strong>CSV</strong> or <strong>Excel</strong>. Any file with a date, a text and an amount works, from any bank.',
    'An old Excel file (.xls) has to be opened in a spreadsheet and saved as CSV.', 'The first time, the app shows you some rows and asks what each column is. It remembers it for the next ones.'],
};
const FILE_DATES = ['<strong>Which dates?</strong> The last three months are a good start. With a whole year you see much better how you are doing.',
  'Take the same dates in all your banks. That way, money that you moved from one to another is found in both.', 'If your bank only lets you download short periods, download several files. What is repeated is not counted twice.'];

function openFileHelp(chosen) {
  const mine = setupNow().banks || [];
  let at = chosen || mine[0] || 'revolut';
  const tabs = [...appData.formats.filter(f => !f.layouts).map(f => [f.key, f.name]), ['other', 'Another bank']];
  openSheet(() => `<div class="sheet-head"><div><h2 id="sheet-title">Get the file from your bank</h2><p>Banks call it statement, export or movements</p></div></div>
    <div class="picks start-tabs" role="group" aria-label="Which bank?">${tabs.map(([k, name]) => `<button type="button" class="pick is-plain" data-file-bank="${escapeHtml(k)}" aria-pressed="${k === at}">${escapeHtml(name)}</button>`).join('')}</div>
    <ol class="start-list">${(GET_FILE[at] || GET_FILE.other).map(x => `<li>${x}</li>`).join('')}</ol>
    <ul class="start-list is-plain">${FILE_DATES.map(x => `<li>${x}</li>`).join('')}</ul>
    <p class="form-hint">Banks change their menus now and then, so yours may use other words. ${onDevice() ? 'The file is read on this device and is not sent anywhere.' : 'The file only goes to this app, never to anybody else.'}</p>
    <button type="button" class="btn btn-primary btn-lg btn-full is-sticky" data-choose-file>I have it: choose the file</button>`,
  (key) => { at = key; drawSheet(); }, 'Get the file');
}
el('sheet-body').addEventListener('click', (ev) => {
  const tab = ev.target.closest('[data-file-bank]');
  if (tab) {
    sheet.top.pick(tab.dataset.fileBank);
    const again = el('sheet-body').querySelector(`[data-file-bank="${CSS.escape(tab.dataset.fileBank)}"]`);
    if (again) again.focus({ preventScroll: true });
  }
  if (ev.target.closest('[data-choose-file]')) afterSheet(() => { goTo('upload'); byId('bank-csv-file').click(); });
});

/** Closing the sheet goes back in the history of the browser, and that takes a moment: only then another screen can be opened. */
function afterSheet(run) {
  if (!sheet.top) { run(); return; }
  window.addEventListener('popstate', run, { once: true });
  closeSheet();
}
function goTo(view) { switchView(view); window.scrollTo(0, 0); }

// ---------------------------------------------------------------- the welcome
const STEPS = [
  { key: 'name', title: 'Your name', sub: 'To recognise the money that you send to yourself', open: openNameStep },
  { key: 'banks', title: 'Your banks', sub: 'To know which files to expect', open: openBanksStep },
  { key: 'categories', title: 'Categories', sub: 'A first set to sort your spending, ready to use', open: openCategoriesStep },
];
const stepDone = (key) => (setupNow().steps || {})[key] === 'done' || (key === 'name' && (setupNow().names || []).length > 0) || (key === 'categories' && appData.categories.length > 0);
const stepSays = (s) => (!stepDone(s.key) ? s.sub : s.key === 'name' ? (setupNow().names || []).join(', ') : s.key === 'categories' ? `${appData.categories.length} categories`
  : listOf([...(setupNow().banks || []).map(k => formatOf(k).name), ...(setupNow().other || [])]) || s.sub);

function drawWelcome() {
  const box = byId('welcome'), show = isNew() && !isExample() && syncState.connected;
  box.hidden = !show;
  document.body.classList.toggle('is-new', show);
  if (!show) { box.innerHTML = ''; return; }
  const seen = setupNow().steps || {}, started = Object.keys(seen).length > 0, next = STEPS.find(s => !seen[s.key] && !stepDone(s.key));
  const row = (n, title, sub, attr, done, extra = '') => `<li><button type="button" class="start-step ${done ? 'is-done' : ''}" ${attr}><b aria-hidden="true">${done ? icon(TICK) : n}</b>
    <span><strong>${title}${extra}</strong><small>${escapeHtml(sub)}</small></span>${done ? '<em>Change</em>' : icon(ARROW)}</button></li>`;
  box.innerHTML = `<section class="hero" data-tone="under">
      <div class="hero-head"><h1>Welcome</h1></div>
      <p class="hero-title">See where your money goes, month by month</p>
      <p class="start-lead">Give the app the files that your bank lets you download. It puts every payment in its month and shows how you are doing. Money that you move between your own accounts does not count as spending.</p>
      <div class="hero-actions"><button type="button" class="hero-btn" data-start-next>${!next ? 'Add your first statement' : started ? 'Go on' : 'Start'}</button>
        ${setupNow().can_example ? '<button type="button" class="hero-btn is-quiet" data-example-start>Look at an example first</button>' : ''}</div>
    </section>
    <div class="flow-grid">
      <section class="panel"><header class="panel-head"><h2>Four short steps</h2></header>
        <p class="panel-note">Only the last one is needed. You can skip the others, and come back to them when you want.</p>
        <ol class="start-steps">${STEPS.map((s, i) => row(i + 1, s.title, stepSays(s), `data-start-step="${s.key}"`, stepDone(s.key), seen[s.key] === 'skipped' && !stepDone(s.key) ? ' <i>Skipped</i>' : '')).join('')}
          ${row(4, 'Your first statement', 'The file with your movements, from any bank', 'data-start-file', false)}</ol></section>
      <section class="panel"><header class="panel-head"><h2>Good to know</h2></header>
        <dl class="start-facts"><dt>Where is my data?</dt><dd>${onDevice() ? 'Only on this device. It is not sent anywhere, so keep a backup of your own from time to time.'
    : 'Only in this app, where it is installed. It is not shared with your bank or with any company.'} The app never asks for the password of your bank.</dd>
          <dt>What do I need?</dt><dd>A CSV file from one of your banks: a list of movements that you can download. <button type="button" class="text-btn" data-file-help>How do I get it?</button></dd>
          <dt>Can I make a mistake?</dt><dd>Yes. You can undo each import, and correct any movement later.</dd></dl></section>
    </div>`;
}

/** The next step that was neither done nor skipped, or the file. */
function nextStep() {
  const seen = setupNow().steps || {}, next = STEPS.find(s => !seen[s.key] && !stepDone(s.key));
  if (next) next.open(); else openFileHelp();
}

/** A step is a form with one more way out: skipping it. After either, the next one comes. `alone`: opened from somewhere else, only that one. */
function openStep(key, f, alone) {
  const n = STEPS.findIndex(s => s.key === key) + 1;
  const after = async () => { closeForm(); await reloadAll(); if (!alone && isNew()) nextStep(); };
  openForm({
    title: f.title, setup: key, saveText: f.saveText || 'Save and go on', cancelText: 'Close',
    draw: () => `${alone ? '' : `<p class="start-count">Step ${n} of 4</p>`}${f.draw()}${alone ? '' : '<button type="button" class="text-btn start-skip" data-skip-step>Skip this step</button>'}`,
    save: () => ({ url: '/api/setup', body: { step: key, ...f.body() } }),
    done: after,
    skip: () => whileSaving(byId('form-save'), 'Skipping…', async () => { await postJson('/api/setup', { step: key, skip: true }); return after; }),
  });
}
byId('form-body').addEventListener('click', (ev) => { if (ev.target.closest('[data-skip-step]') && form.now && form.now.skip) form.now.skip(); });

function openNameStep(alone = false) {
  openStep('name', {
    title: 'What is your name?',
    draw: () => `<p class="modal-desc">When you send money from one of your banks to another, all that the bank writes is a name. If the app knows that it is yours, it does not count that money as spending or income.</p>
      <label class="field-label" for="start-name">Your name, as your banks write it</label>
      <input type="text" id="start-name" class="form-control" data-first maxlength="60" autocomplete="name" value="${escapeHtml((setupNow().names || [])[0] || '')}">
      <p class="form-hint">Usually your name and surnames. Capitals and accents do not matter. It is only used for this, and it stays ${onDevice() ? 'on this device' : 'in this app'}.</p>`,
    body: () => ({ names: [byId('start-name').value, ...(setupNow().names || []).slice(1)] }),
  }, alone === true);
}

function openBanksStep(alone = false) {
  const chosen = new Set(setupNow().banks || []), other = (setupNow().other || []).join(', '), known = appData.formats.filter(f => !f.layouts);
  const ibanOf = (key) => { const a = appData.accounts.find(x => x.bank === key); return ((a && a.identifiers) || []).filter(i => i.kind === 'iban').map(i => i.value).join(', '); };
  const numbers = () => known.filter(f => chosen.has(f.key)).map(f => `<label class="field-label" for="start-iban-${f.key}">IBAN of ${escapeHtml(f.name)}</label>
    <input type="text" id="start-iban-${f.key}" class="form-control" data-start-iban="${f.key}" autocomplete="off" autocapitalize="characters" spellcheck="false" value="${escapeHtml(ibanOf(f.key))}">`).join('') || '<p class="form-hint">Choose a bank first.</p>';
  openStep('banks', {
    title: 'Which banks do you use?',
    draw: () => `<p class="modal-desc">Choose all of them. The app reads the files of these three on its own, and it learns the ones of any other bank the first time.</p>
      <div class="picks" role="group" aria-label="Your banks">${known.map(f => `<button type="button" class="pick is-plain" data-start-bank="${f.key}" aria-pressed="${chosen.has(f.key)}">${escapeHtml(f.name)}</button>`).join('')}</div>
      <label class="field-label" for="start-other">Another one <small>Optional</small></label>
      <input type="text" id="start-other" class="form-control" maxlength="120" autocomplete="off" placeholder="Its name. Put commas between several" value="${escapeHtml(other)}">
      <details class="teach-more"><summary>Add your account numbers (optional)</summary><p class="form-hint">Some banks write the IBAN of the other account in a transfer. With yours, the app recognises them at once. It also learns them on its own from your files.</p>
        <div id="start-ibans">${numbers()}</div></details>`,
    body: () => ({ banks: [...chosen], other: byId('start-other').value, ibans: Object.fromEntries([...byId('form-body').querySelectorAll('[data-start-iban]')].map(n => [n.dataset.startIban, n.value])) }),
  }, alone === true);
  form.now.bank = (b) => {
    const key = b.dataset.startBank, typed = Object.fromEntries([...byId('form-body').querySelectorAll('[data-start-iban]')].map(n => [n.id, n.value]));
    if (!chosen.delete(key)) chosen.add(key);
    b.setAttribute('aria-pressed', String(chosen.has(key)));
    byId('start-ibans').innerHTML = numbers();
    for (const [id, v] of Object.entries(typed)) if (byId(id)) byId(id).value = v;
  };
}
byId('form-body').addEventListener('click', (ev) => { const b = ev.target.closest('[data-start-bank]'); if (b && form.now && form.now.bank) form.now.bank(b); });

async function openCategoriesStep(alone = false) {
  let first;
  try { first = await getJson('/api/groups/suggest'); } catch (err) { showToast(err.message); return; }
  const mine = !first.new;
  openStep('categories', {
    title: 'Sort your spending', saveText: mine ? 'Go on' : 'Use these',
    draw: () => (mine ? `<p class="modal-desc" data-first tabindex="-1">You already have ${appData.categories.length} categories. You can change them in Settings.</p>`
      : `<p class="modal-desc" data-first tabindex="-1">Start with these categories, in groups. You can change their names, remove them or add yours at any time, in Settings.</p>
      ${first.groups.map(g => `<h3 class="start-group">${escapeHtml(g.name)}</h3><div class="start-chips">${g.categories.map(c => `<span>${badge(drawLook(c.name, c.color, c.icon))}${escapeHtml(c.name)}</span>`).join('')}</div>`).join('')}`),
    body: () => ({}),
  }, alone === true);
}

// ---------------------------------------------------------------- the example
async function example(what, btn) {
  if (btn) btn.disabled = true;
  try {
    await postJson(`/api/example/${what}`, {});
    Object.assign(state, { selectedMonth: null, year: undefined, globalAccount: 'ALL' });
    await reloadAll();
    goTo('current-month');
    showToast(what === 'start' ? 'This is an invented person. Touch whatever you want.' : 'The example is gone. Nothing of it is left.');
  } catch (err) {
    showToast(err.message);
    if (btn && btn.isConnected) btn.disabled = false;
  }
}
function drawExample() {
  document.body.classList.toggle('is-example', isExample());
  byId('example-bar').hidden = !isExample();
}

// ---------------------------------------------------------------- in the review of an import
const moveSays = (p) => `${formatCurrency(p.amount)} from ${escapeHtml(p.from)} to ${escapeHtml(p.to)}, ${shortDate(p.date)}`;
/** What the app cannot know without asking: is this money yours? One question for each person, or for each pair if there is no name. */
function ownCards(plan) {
  return (plan.own || []).map((q, n) => `<article class="q-card"><div class="q-head"><div><strong>${q.names.length ? `Is ${escapeHtml(titleCase(q.names[0]))} you?` : 'Did you move this money yourself?'}</strong></div></div>
    <p class="q-hint">${q.pairs.length > 1 ? 'The same amounts leave one of your banks and reach another:' : 'The same amount leaves one of your banks and reaches another:'}</p>
    <ul class="own-moves">${q.pairs.slice(0, 3).map(p => `<li>${moveSays(p)}</li>`).join('')}${q.pairs.length > 3 ? `<li>and ${q.pairs.length - 3} more</li>` : ''}</ul>
    <div class="q-buttons"><button type="button" class="q-btn" data-own="${n}" data-mine="1">${q.names.length ? 'Yes, it is me' : 'Yes, between my accounts'}</button><button type="button" class="q-btn" data-own="${n}" data-mine="">${q.names.length ? 'No, somebody else' : 'No, they are different'}</button></div>
    <p class="row-note">If it is yours, it counts as neither spending nor income${q.names.length ? ', and the app remembers your name' : ''}.</p></article>`).join('');
}
/** What the app took for yours without asking, because the same money left one bank and reached the other. */
function joinedCards(plan) {
  return (plan.joined || []).map((q, n) => `<article class="q-card is-done"><div class="q-head"><div><strong>${some(q.pairs.length, 'transfer')} between your own accounts</strong>${q.names.length ? `<span class="q-meta">${escapeHtml(titleCase(q.names[0]))}</span>` : ''}</div></div>
    <ul class="own-moves">${q.pairs.slice(0, 3).map(p => `<li>${moveSays(p)}</li>`).join('')}${q.pairs.length > 3 ? `<li>and ${q.pairs.length - 3} more</li>` : ''}</ul>
    <p class="row-note">The same money left one of your banks and reached another, so it counts as neither spending nor income.</p>
    <button type="button" class="text-btn q-skip" data-own="${n}" data-joined="1" data-mine="">${q.names.length ? 'That is not me' : 'They are different'}</button></article>`).join('');
}
const whoCard = (plan) => (!(plan.who || []).length ? '' : `<article class="q-card"><p class="q-hint">Money sent to yourself is not spending. Choose your name if you see it here.</p>
  <div class="picks">${plan.who.map((name, n) => `<button type="button" class="pick is-plain" data-who="${n}">${escapeHtml(titleCase(name))}</button>`).join('')}<button type="button" class="pick is-plain" data-who="">None of them</button></div></article>`);

/** The balance at the end of the first statement of an account. `typed`: {account: text, or false if you do not want the one of the bank}. */
function openingRows(plan, typed) {
  return (plan.openings || []).map((o, n) => (o.balance !== null
    ? `<label class="switch-row"><span><strong>${escapeHtml(o.account)}: ${formatCurrency(o.balance)}</strong><small>What your bank says on ${shortDate(o.date)}. The app starts from there.</small></span>
        <input type="checkbox" class="switch" data-opening="${n}" ${typed[o.account] === false ? '' : 'checked'}></label>`
    : `<div class="opening-ask"><label for="opening-${n}"><strong>How much did you have in ${escapeHtml(o.account)} on ${shortDate(o.date)}?</strong><small>This file does not say it. Your bank’s app does, and an approximate amount is fine. If you do not know it now, leave it empty and add it later.</small></label>
        <span class="money-field"><input type="text" inputmode="decimal" id="opening-${n}" class="q-note" data-opening="${n}" maxlength="16" autocomplete="off" placeholder="0,00" value="${escapeHtml(typed[o.account] || '')}"><span aria-hidden="true">€</span></span></div>`)).join('');
}
/** What is sent with the import: {account: balance, or null if it is not known}. */
const openingAnswers = (plan, typed) => Object.fromEntries((plan.openings || []).filter(o => typed[o.account] !== false)
  .map(o => [o.account, o.balance !== null ? o.balance : (typed[o.account] || '').trim() || null]));

// ---------------------------------------------------------------- after the first import
const without = () => appData.expenses.filter(e => !e.category || e.category === 'Uncategorized');
const openMoves = () => (appData.transfers || []).filter(t => Boolean(t.from) !== Boolean(t.to));

/** Money that you sent to yourself, to an account that the app has never seen. */
const sentAway = () => openMoves().filter(t => t.from && t.id && !isExample());
const placeCard = () => {
  const away = sentAway();
  return away.length ? `<button type="button" class="start-step place-card" data-place><span><strong>Where did ${formatCurrency(sum(away, t => t.amount))} go?</strong>
    <small>${some(away.length, 'transfer')} to an account of yours that is not here. It is not spending, but your total does not have it yet.</small></span>${icon(ARROW)}</button>` : '';
};

/** The transfers by their text, and one account for the ones that are ticked. */
function openPlaceForm() {
  const groups = new Map();
  for (const t of sentAway()) {
    const key = (t.transaction || '').trim().toLowerCase();
    if (!groups.has(key)) groups.set(key, { text: t.transaction || 'Transfer', list: [], on: true });
    groups.get(key).list.push(t);
  }
  const all = [...groups.values()].sort((a, b) => sum(b.list, t => t.amount) - sum(a.list, t => t.amount));
  if (!all.length) return;
  const senders = new Set(sentAway().map(t => t.from)), choices = appData.accounts.filter(a => a.id && !(senders.size === 1 && senders.has(a.account)));
  const isNewOne = () => !byId('place-account').value;
  openForm({
    title: 'Where did this money go?',
    draw: () => `<p class="modal-desc">You sent it to yourself, and no statement says where it arrived. Say which account it is and it will count in your total. If you are going to add the statement of that bank, leave this for later.</p>
      ${all.map((g, n) => `<label class="switch-row"><span><strong>${escapeHtml(g.text)}</strong><small>${some(g.list.length, 'transfer')}, ${formatCurrency(sum(g.list, t => t.amount))}</small></span><input type="checkbox" class="switch" data-place-group="${n}" checked></label>`).join('')}
      <label class="field-label" for="place-account">Account</label>
      <select id="place-account" class="form-control"><option value="">A new one</option>${choices.map(a => `<option value="${escapeHtml(a.id)}">${escapeHtml(a.account)}</option>`).join('')}</select>
      <div id="place-new"><label class="field-label" for="place-name">Its name</label><input type="text" id="place-name" class="form-control" maxlength="60" autocomplete="off" placeholder="MyInvestor, a broker, a pension plan…"></div>
      <label class="field-label" for="place-value">What does its app say that you have there today? (optional)</label>
      <input type="text" inputmode="decimal" id="place-value" class="form-control" maxlength="16" autocomplete="off" placeholder="0,00">
      <p class="form-hint">With what you earned or lost included. If you leave it empty, the app counts what you sent. You can change it whenever you want: Accounts → the account → Update its value.</p>`,
    save: () => ({ url: '/api/transactions/place', body: {
      ids: all.filter((g, n) => document.querySelector(`[data-place-group="${n}"]`).checked).flatMap(g => g.list.map(t => t.id)),
      ...(isNewOne() ? { name: byId('place-name').value } : { account: byId('place-account').value }), value: byId('place-value').value } }),
    done: (r) => saved('Your money is in its place', r),
  });
  byId('place-account').addEventListener('change', () => { byId('place-new').hidden = !isNewOne(); });
}

/** What helps most now, the most useful first. `all`: also what the strip at the top of Month already says. */
function nextThings(all = false) {
  const s = setupNow(), out = [];
  if (!appData.setup || isExample()) return out;
  const waiting = banks.filter(b => b.days === null).map(b => b.bank), known = appData.formats.map(f => f.name.toLowerCase());
  const others = (s.other || []).filter(n => !known.includes(n.toLowerCase())), missing = [...waiting, ...others], open = openMoves().length;
  if (missing.length) out.push({ id: 'file', title: `Add ${missing.length > 1 ? 'the statements' : 'the statement'} of ${listOf(missing)}`, sub: open ? `${open} of your transfers wait for the other bank` : 'To see all your money together' });
  else if (all && open) out.push({ id: 'file', title: 'Add the statement of your other bank', sub: `${open} of your transfers wait for it` });
  else if (banks.length === 1) out.push({ id: 'file', title: 'Do you use another bank?', sub: 'Add its statement to see all your money together' });
  if (!(s.names || []).length) out.push({ id: 'name', title: 'Write your name', sub: 'To recognise the money that you send to yourself' });
  if (!appData.categories.length) out.push({ id: 'categories', title: 'Choose your categories', sub: 'To see what you spend on' });
  else if (all && without().length) out.push({ id: 'review', title: `Sort ${some(without().length, 'payment')}`, sub: 'Say what each one was. The app learns from it for the next time' });
  if (appData.categories.length && !Object.values(appData.budgets).some(v => v > 0) && !appData.groups.some(g => g.monthlyBudget)) out.push({ id: 'budget', title: 'Set a monthly budget', sub: 'To know when you are close to it' });
  return out;
}
const nextRow = (x) => `<button type="button" class="start-step" data-next="${x.id}"><span><strong>${escapeHtml(x.title)}</strong><small>${escapeHtml(x.sub)}</small></span>${icon(ARROW)}</button>`;

function drawNextSteps() {
  const box = byId('next-steps'), list = !isNew() && appData.setup && !isExample() ? nextThings() : [];
  box.hidden = !list.length;
  box.innerHTML = list.length ? `<header class="panel-head"><h2>What to do next</h2><button type="button" class="text-btn" data-setup-close>Hide</button></header>${list.slice(0, 3).map(nextRow).join('')}` : '';
}
const doNext = (id) => afterSheet(() => {
  if (id === 'name') openNameStep(true);
  else if (id === 'categories') openCategoriesStep(true);
  else if (id === 'review') goTo('review');
  else if (id === 'budget') openBudgetModal();
  else {
    const bank = banks.find(b => b.days === null), account = bank && appData.accounts.find(a => a.account === bank.bank);
    openFileHelp(account ? account.bank : 'other');
  }
});

/** The first import is in: what it says of your months, and what is left. */
function openSummary() {
  const months = Object.keys(getMonthlyData()).sort(), all = getMonthlyData();
  if (!months.length) return;
  const spent = sum(months, m => all[m].expenses), came = sum(months, m => all[m].income), whole = appData.transfers.filter(t => t.from && t.to), mine = whole.filter(t => !/^(Buy|Sell) /.test(t.transaction || ''));
  const have = appData.accounts.filter(a => a.balance || banks.some(b => b.bank === a.account));
  const left = without().length, open = openMoves().length - sentAway().length, name = (m) => monthLabel(m, { month: 'long' });
  const fact = (value, label, sub = '') => `<li><strong class="num">${value}</strong><span>${label}${sub ? `<small>${sub}</small>` : ''}</span></li>`;
  openSheet(() => `<div class="sheet-head"><div><h2 id="sheet-title">Here is your money</h2><p>${months.length > 1 ? `${name(months[0])} to ${getMonthName(months[months.length - 1])}` : getMonthName(months[0])}</p></div></div>
    <div class="summary-have"><span>You have</span><strong class="num">${formatCurrency(sum(have, a => a.balance))}</strong></div>
    <ul class="own-moves summary-accounts">${have.map(a => `<li><span>${escapeHtml(a.account)}</span><strong class="num">${formatCurrency(a.balance)}</strong></li>`).join('')}</ul>
    ${noBalance.length ? `<p class="form-hint">The file of ${escapeHtml(listOf(noBalance))} does not say how much there is. Write it in Accounts, and this will be exact.</p>` : ''}
    ${placeCard()}
    <ul class="start-facts-list">
      ${fact(formatCurrency(spent / months.length), months.length > 1 ? `spent a month, in ${months.length} months` : 'spent this month')}
      ${fact(formatCurrency(came / months.length), months.length > 1 ? 'came in each month' : 'came in')}
      ${mine.length ? fact(mine.length, `transfer${mine.length > 1 ? 's' : ''} between your own accounts`, `${formatCurrency(sum(mine, t => t.amount))} that is neither spending nor income`) : ''}
      ${open ? fact(open, `transfer${open > 1 ? 's' : ''} waiting for the other bank`, 'They are completed when you add its statement') : ''}
      ${left && appData.categories.length ? fact(left, `payment${left > 1 ? 's' : ''} without a category`, 'They count in your months. You can sort all the ones of a shop at once') : ''}</ul>
    <button type="button" class="btn btn-primary btn-lg btn-full" data-see-months>See my months</button>
    ${nextThings(true).length ? `<h3 class="sheet-sub">What would help now</h3>${nextThings(true).slice(0, 3).map(nextRow).join('')}` : ''}`);
}

// ---------------------------------------------------------------- the balance that the bank says
function openBalanceForm(id) {
  const a = appData.accounts.find(x => x.id === id);
  if (!a) return;
  const worth = a.type === 'investment';
  openForm({
    title: worth ? `What is ${a.account} worth?` : `Balance of ${a.account}`,
    draw: () => `<p class="modal-desc">${worth ? 'Write the total that its app shows today. The money that you put in goes on being counted on its own, so do this whenever you want it up to date.'
      : 'Write what your bank says. The app works out what you had at the start, so that its balance is the same.'}</p>
      <label class="amount-field"><span class="visually-hidden">Balance in euros</span><input type="text" inputmode="decimal" autocomplete="off" enterkeyhint="done" placeholder="0,00" maxlength="16" id="bal-amount" data-first><span aria-hidden="true">€</span></label>
      <label class="field-label" for="bal-date">On this day, at the end of it</label><input type="date" id="bal-date" class="form-control" max="${today()}" value="${today()}">
      <p class="form-hint" id="bal-now">The app says ${formatCurrency(a.balance)} now.${worth ? '' : ' If your last statement is older than today, write the balance and the date of its last day.'}</p>`,
    save: () => ({ url: '/api/accounts/balance', body: { id, amount: byId('bal-amount').value, date: byId('bal-date').value } }),
    done: (r) => saved(worth ? 'Value saved' : 'Balance saved', r),
  });
}

// ---------------------------------------------------------------- everything that can be pressed
document.addEventListener('click', (ev) => {
  const b = ev.target.closest('button');
  if (!b) return;
  const d = b.dataset;
  if ('startNext' in d) nextStep();
  else if (d.startStep) STEPS.find(s => s.key === d.startStep).open(stepDone(d.startStep));
  else if ('startFile' in d || 'fileHelp' in d) openFileHelp();
  else if ('exampleStart' in d) example('start', b);
  else if ('exampleEnd' in d) example('end', b);
  else if (d.next) doNext(d.next);
  else if ('seeMonths' in d) afterSheet(() => goTo('current-month'));
  else if (d.balanceOf) openBalanceForm(d.balanceOf);
  else if ('place' in d) { afterSheet(openPlaceForm); }
  else if (d.startGo) goTo(d.startGo);
  else if ('setupClose' in d) postJson('/api/setup', { closed: true }).then(reloadAll).then(() => showToast('Hidden. All of this is also in Settings.'), err => showToast(err.message));
});

/** Called by app.js each time that something is drawn. */
function drawStart() { drawExample(); drawWelcome(); drawNextSteps(); }
/** What an empty screen says: what will be here, and how to get there. */
const emptyScreen = (text) => `<div class="empty-start"><p>${text}</p>${isNew() ? '<button type="button" class="btn btn-secondary" data-start-go="current-month">See how to start</button>' : '<button type="button" class="btn btn-secondary" data-start-go="upload">Add a statement</button>'}</div>`;
