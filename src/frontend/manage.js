/**
 * What is typed by hand: movements, categories and accounts. Only with the app's own database.
 * One form at a time, in #form-modal. Uses the globals of app.js, flow.js and workflow.js.
 */
/** Each form has an id, so that a double tap or a retry after losing the answer is saved once. (crypto.randomUUID needs https) */
const newRequestId = () => [...crypto.getRandomValues(new Uint8Array(16))].map(b => b.toString(16).padStart(2, '0')).join('');
const SLOW = 20000;

/** Send a change. If it does more than it seems, the server asks first: null means that the answer was no. */
async function sendChange(url, body, id = newRequestId()) {
  const send = async (more) => {
    try {
      return await postJson(url, { ...body, ...more, request_id: id }, AbortSignal.timeout ? { signal: AbortSignal.timeout(SLOW) } : {});
    } catch (err) {
      if (err.status) throw err;
      throw new Error('No connection. What you typed is still here: try again, it will not be saved twice.');
    }
  };
  try {
    return await send({});
  } catch (err) {
    if (!err.confirm) throw err;
    return confirm(err.message) ? send({ sure: true }) : null;
  }
}

// ---------------------------------------------------------------- the form
const form = { now: null, back: null, id: '', busy: false };

/** f: {title, draw() -> html, save() -> {url, body}, done(answer), archive?} */
function openForm(f) {
  if (!form.now) {
    form.back = document.activeElement;
    openLayer(hideForm);                            // the phone's back button closes it, as it does with the sheet
    [...BEHIND, '.sheet'].forEach(s => { document.querySelector(s).inert = true; });
  }
  Object.assign(form, { now: f, id: newRequestId() });
  byId('form-title').textContent = f.title;
  byId('form-save').textContent = f.saveText || 'Save';
  byId('form-save').hidden = !f.save;
  byId('form-cancel').textContent = f.cancelText || 'Cancel';
  byId('form-save').disabled = false;                // the last form may have closed while it was waiting for something
  byId('form-archive').hidden = !f.archive;
  byId('form-archive').textContent = f.archiveText || 'Archive';
  formError('');
  byId('toast').hidden = true;                      // it would cover the form
  drawForm();
  byId('form-modal').style.display = 'flex';
  byId('form-body').scrollTop = 0;
  const first = byId('form-body').querySelector('[data-first]') || byId('form-body').querySelector('button, input, select');
  if (first) first.focus();
}
function drawForm() { byId('form-body').innerHTML = form.now.draw(); }
function formError(text) { byId('form-error').textContent = text; byId('form-error').hidden = !text; }

function hideForm() {
  if (!form.now) return;
  form.now = null;
  byId('form-modal').style.display = 'none';
  BEHIND.forEach(s => { document.querySelector(s).inert = Boolean(sheet.draw); });
  el('sheet').inert = !sheet.draw;
  if (form.back && form.back.isConnected) form.back.focus({ preventScroll: true });
}
function closeForm() {
  if (!form.now || form.busy) return;
  closeLayers(layers.length - 1);
}
/** Leaving a form that was opened from another one goes back to it, with what was typed there. */
function cancelForm() { if (form.now && form.now.cancel && !form.busy) form.now.cancel(); else closeForm(); }

/** Run something that saves, with the buttons off. The form stays open, with all that was typed, if it fails. */
async function whileSaving(btn, text, run) {
  if (form.busy) return;
  const was = btn.textContent, buttons = byId('form-modal').querySelectorAll('.modal-footer button');
  form.busy = true;
  buttons.forEach(b => { b.disabled = true; });
  btn.textContent = text;
  formError('');
  let after = null;
  try {
    after = await run();
  } catch (err) {
    formError(err.message);
    if (err.status === 409) {                       // what is stored has changed, or the first try did arrive
      form.id = newRequestId();
      reloadAll();
    }
  }
  form.busy = false;
  btn.textContent = was;
  buttons.forEach(b => { b.disabled = false; });
  if (after) after();
}

byId('form-modal').addEventListener('submit', (ev) => {
  ev.preventDefault();
  const f = form.now;
  if (!f || !f.save) return;
  if (f.step) { f.step(); return; }                 // it goes on in another form
  whileSaving(byId('form-save'), 'Saving…', async () => {
    const { url, body } = f.save();
    const r = await sendChange(url, body, form.id);
    return r && (() => f.done(r));
  });
});
byId('form-archive').addEventListener('click', (ev) => {
  const f = form.now;
  whileSaving(ev.currentTarget, f.archiveText ? 'Removing…' : 'Archiving…', async () => {
    const r = await sendChange(f.archive, { id: f.id, archived: true });
    return r && (() => saved(f.archived || `${f.name} archived`, r));
  });
});
byId('form-modal').addEventListener('click', (ev) => { if (ev.target.id === 'form-modal' || ev.target.closest('[data-close-form]')) cancelForm(); });
document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && form.now) cancelForm(); });

/** The form is done: say it, with its undo, and draw everything again. */
async function saved(text, r) {
  const inSheet = Boolean(sheet.draw);
  closeForm();
  if (inSheet) closeSheet();                        // it may be about an account that has another name now
  showToast(r.action_id || r.formats ? text : 'Nothing changed', r.action_id);
  await reloadAll();
}

// ---------------------------------------------------------------- a movement
const HAND = 'finance_by_hand';                     // the accounts and categories used last on this device
const lastUsed = () => { try { return JSON.parse(localStorage.getItem(HAND)) || {}; } catch (e) { return {}; } };
const today = () => { const d = new Date(); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, '0')}-${String(d.getDate()).padStart(2, '0')}`; };
const KINDS = [['expense', 'Spent'], ['income', 'Received'], ['transfer', 'Transfer'], ['refund', 'Money back']];
const FEW = 7;

const accountId = (id) => (appData.accounts.some(a => a.id === id) ? id : '');
const accountPicker = (field, label, chosen) => `<div><label class="field-label" for="add-${field}">${label}</label>
  <select id="add-${field}" class="form-control" data-draft="${field}">${chosen ? '' : '<option value="">Choose…</option>'}${appData.accounts.map(a =>
    `<option value="${escapeHtml(a.id)}"${a.id === chosen ? ' selected' : ''}>${escapeHtml(a.account)}</option>`).join('')}</select></div>`;

/** The one you used last goes first, and then the ones you use most. */
function draftCategories(draft) {
  const used = {}, last = (lastUsed().categories || {})[draft.kind];
  for (const e of appData.expenses) used[e.category] = (used[e.category] || 0) + 1;
  const list = appData.categories.filter(c => c.category).sort((a, b) => (b.id === last) - (a.id === last) || (used[b.category] || 0) - (used[a.category] || 0));
  const title = `<p class="field-label" id="add-category-label">${draft.kind === 'refund' ? 'Which spending does it take off?' : 'Category'}</p>`;
  if (manyToPick(list.length)) {
    const nameOf = (id) => (list.find(c => c.id === id) || {}).category || '', idOf = (n) => list.find(c => c.category === n).id;
    return title + pickerHtml(list.map(c => c.category), { chosen: nameOf(draft.category), first: nameOf(last), attr: n => `data-draft-category="${escapeHtml(idOf(n))}"`, after: '<button type="button" class="pick is-plain" data-draft-new>New…</button>' });
  }
  const shown = draft.all || list.length <= FEW + 1 ? list : list.filter((c, i) => i < FEW || c.id === draft.category);
  return `${title}
    <div class="picks" role="group" aria-labelledby="add-category-label">${shown.map(c => `<button type="button" class="pick" data-draft-category="${escapeHtml(c.id)}" aria-pressed="${c.id === draft.category}" style="--c:${lookOf(c.category)[0]}">${badge(lookOf(c.category))}<span>${escapeHtml(c.category)}</span></button>`).join('')}
    ${shown.length < list.length ? '<button type="button" class="pick is-plain" data-draft-all>More…</button>' : ''}<button type="button" class="pick is-plain" data-draft-new>New…</button></div>`;
}

function movementForm(draft) {
  if (!appData.accounts.length) {
    return `<p class="modal-desc">A movement needs an account, and you have none yet. The one of each bank appears with its first statement. For cash, create it here.</p>
      <button type="button" class="btn btn-primary btn-lg" data-first data-draft-account>Create an account</button>`;
  }
  const { kind } = draft;
  return `<div class="kinds" role="group" aria-label="What was it?">${KINDS.map(([k, label]) => `<button type="button" data-draft-kind="${k}" aria-pressed="${k === kind}">${label}</button>`).join('')}</div>
    <label class="amount-field"><span class="visually-hidden">Amount in euros</span><input type="text" inputmode="decimal" autocomplete="off" enterkeyhint="done" placeholder="0,00" maxlength="16" data-draft="amount" data-first value="${escapeHtml(draft.amount)}"><span aria-hidden="true">€</span></label>
    ${['expense', 'refund'].includes(kind) ? draftCategories(draft) : ''}
    <div class="field-pair">${kind === 'transfer' ? accountPicker('from', 'From', accountId(draft.from)) + accountPicker('to', 'To', accountId(draft.to)) : accountPicker('account', 'Account', accountId(draft.account))}
      <div><label class="field-label" for="add-date">Date</label><input type="date" id="add-date" class="form-control" data-draft="date" max="${today()}" value="${escapeHtml(draft.date)}" required></div></div>
    <label class="field-label" for="add-text">What was it? <small>Optional</small></label>
    <input type="text" id="add-text" class="form-control" data-draft="text" maxlength="120" autocomplete="off" value="${escapeHtml(draft.text)}" placeholder="${{ expense: 'Market, taxi…', income: 'Gift, sale…', transfer: 'Cash withdrawal…', refund: 'Returned shoes…' }[kind]}">
    <label class="field-label" for="add-note">Note <small>Optional</small></label>
    <input type="text" id="add-note" class="form-control" data-draft="note" maxlength="80" autocomplete="off" value="${escapeHtml(draft.note)}">`;
}

function newDraft() {
  const last = lastUsed(), cash = appData.accounts.find(a => a.type === 'cash'), first = appData.accounts[0] || {};
  return { kind: 'expense', amount: '', category: '', account: accountId(last.account) || (cash || first).id || '', from: accountId(last.from), to: accountId(last.to), date: today(), text: '', note: '' };
}

function openMovementForm(draft = newDraft()) {
  const hasAccount = appData.accounts.length > 0;
  openForm({
    title: 'Add a movement', draft, draw: () => movementForm(draft),
    save: hasAccount && (() => {
      const { kind, amount, date, text, note, account, from, to, category } = draft;
      return { url: '/api/transactions/add', body: { kind, amount, date, text, note, ...(kind === 'transfer' ? { from, to } : { account }), ...(['expense', 'refund'].includes(kind) && category ? { category } : {}) } };
    }),
    done: (r) => {
      const last = lastUsed();
      localStorage.setItem(HAND, JSON.stringify(draft.kind === 'transfer' ? { ...last, from: draft.from, to: draft.to }
        : { ...last, account: draft.account, categories: { ...last.categories, ...(draft.category ? { [draft.kind]: draft.category } : {}) } }));
      const amount = r.record ? formatCurrency(Math.abs(r.record.amount)) : '';
      saved(`Added ${amount}`, r);
    },
  });
}

byId('form-body').addEventListener('input', (ev) => { const f = ev.target.dataset.draft; if (f && form.now && form.now.draft) form.now.draft[f] = ev.target.value; });
byId('form-body').addEventListener('click', (ev) => {
  const b = ev.target.closest('button'), draft = form.now && form.now.draft;
  if (!b || !draft || form.busy) return;
  const redraw = (focus) => { drawForm(); const n = byId('form-body').querySelector(focus); if (n) n.focus({ preventScroll: true }); };
  const d = b.dataset;
  if (d.draftKind) { draft.kind = d.draftKind; redraw(`[data-draft-kind="${d.draftKind}"]`); }
  else if (d.draftCategory) { draft.category = draft.category === d.draftCategory ? '' : d.draftCategory; redraw(`[data-draft-category="${CSS.escape(d.draftCategory)}"]`); }
  else if ('draftAll' in d) { draft.all = true; redraw(`.pick:nth-child(${FEW + 1})`); }
  else if ('draftNew' in d) openCategoryForm(null, (r) => openMovementForm(r ? { ...draft, category: r.record.id } : draft));
  else if ('draftAccount' in d) openAccountForm(null, (r) => openMovementForm(r ? { ...draft, account: r.record.id } : draft));
});
document.addEventListener('click', (ev) => { if (ev.target.closest('[data-add-movement]')) openMovementForm(); });

// ---------------------------------------------------------------- a category
/** `then` is what follows inside another form: the new category or account goes back to it, or nothing if it was cancelled. */
const andThen = (then, text) => async (r) => {
  if (!then) { saved(text(), r); return; }
  await reloadAll();
  if (form.now) then(r);
};

function openCategoryForm(id, then) {
  const c = appData.categories.find(x => x.id === id), name = c ? c.category : '';
  const uses = c ? appData.expenses.filter(e => e.category === name).length : 0;
  const was = keysOf(name || '?', c), look = { ...was };
  openForm({
    title: c ? 'Edit category' : 'New category', id, look, cancel: then && (() => then()), name, archive: c && '/api/categories/archive',
    draw: () => `<label class="field-label" for="cat-name">Name</label>
      <input type="text" id="cat-name" class="form-control" data-first data-look-name maxlength="60" autocomplete="off" value="${escapeHtml(name)}">
      ${hasGroups() ? groupSelect('cat-group', c && c.group) : ''}${lookPicker(look, name || '?')}
      ${uses > 1 ? `<button type="button" class="text-btn" data-divide="${escapeHtml(id)}">Divide it: take some of its movements to another category</button>` : ''}
      <p class="form-hint">${c ? `${uses ? `${uses} movement${uses > 1 ? 's' : ''} in it. A new name changes it in all of them. ` : ''}If you archive it, you cannot choose it any more, but its movements and your past totals stay as they are.`
      : 'Its monthly budget is set in Settings.'}</p>`,
    save: () => ({ url: '/api/categories/save', body: { ...(c ? { id } : {}), name: byId('cat-name').value, ...(hasGroups() ? { group: byId('cat-group').value || null } : {}),
      ...(look.color === was.color && look.icon === was.icon ? {} : look) } }),
    done: andThen(then, () => (c ? 'Category saved' : 'Category added')),
  });
}

function drawCategories() {
  if (hasGroups()) { drawGroups(); return; }
  const uses = {};
  for (const e of appData.expenses) uses[e.category] = (uses[e.category] || 0) + 1;
  const list = [...appData.categories].sort((a, b) => a.category.localeCompare(b.category));
  byId('categories-count').textContent = list.length || '';
  byId('categories-list').innerHTML = `${list.map(c => `<button type="button" class="mv" data-category-edit="${escapeHtml(c.id)}">${badge(lookOf(c.category))}<span class="mv-text"><strong>${escapeHtml(c.category)}</strong><small>${uses[c.category] || 0} movement${uses[c.category] === 1 ? '' : 's'}${appData.budgets[c.category] > 0 ? ` · ${formatCurrency(appData.budgets[c.category])} a month` : ''}</small></span><small>Edit</small></button>`).join('')
    || '<p class="empty-state">No categories yet. They say what you spend on: use the first set below, or create your own.</p>'}
    <button type="button" class="btn btn-secondary btn-full" id="btn-new-category">New category</button>${startGroups()}${archivedList('categories')}`;
}

// ---------------------------------------------------------------- an account
const TYPES = [['checking', 'Bank account'], ['savings', 'Savings'], ['cash', 'Cash'], ['investment', 'Investments'], ['pocket', 'Pocket'], ['other', 'Other']];

const holdsNoStatements = (type) => ['cash', 'investment'].includes(type);
const options = (list, chosen) => list.map(([value, label]) => `<option value="${escapeHtml(value)}"${value === chosen ? ' selected' : ''}>${escapeHtml(label)}</option>`).join('');

/** `start`: {bank} for a new one that a statement asks for. */
function openAccountForm(id, then, start = {}) {
  const a = appData.accounts.find(x => x.id === id), opening = a ? a.initialAmount : 0;
  const bank = (a ? a.bank : start.bank) || '', format = appData.formats.find(f => f.key === start.bank);
  const type = a ? a.type : start.bank ? 'checking' : 'cash';
  const mine = (kind) => ((a && a.identifiers) || []).filter(i => i.kind === kind).map(i => i.value).join(', ');
  const payers = appData.accounts.filter(x => x.id !== id && x.type !== 'investment').map(x => [x.id, x.account]);
  openForm({
    title: a ? 'Edit account' : 'New account', id, cancel: then && (() => then()), name: a && a.account, archive: a && '/api/accounts/archive',
    draw: () => `<label class="field-label" for="acc-name">Name</label>
      <input type="text" id="acc-name" class="form-control" maxlength="60" autocomplete="off" data-first value="${escapeHtml(a ? a.account : '')}" ${format ? `placeholder="${escapeHtml(format.name)} savings, joint…"` : ''}>
      <label class="field-label" for="acc-type">Type</label>
      <select id="acc-type" class="form-control">${options(TYPES, type)}</select>
      <div data-for="bank" ${holdsNoStatements(type) ? 'hidden' : ''}>
        <label class="field-label" for="acc-bank">Bank of its statements</label>
        <select id="acc-bank" class="form-control">${options([['', 'None yet'], ...canRead().map(f => [f.key, f.name])], bank)}</select>
      </div>
      <div data-for="investment" ${type === 'investment' ? '' : 'hidden'}>
        <label class="field-label" for="acc-cash">Paid from</label>
        <select id="acc-cash" class="form-control">${options([['', 'Not set'], ...payers], (a && a.cashAccount) || '')}</select>
        <p class="form-hint">The account whose statements have what you buy and sell.</p>
      </div>
      <label class="field-label" for="acc-opening">Opening balance</label>
      <input type="text" inputmode="decimal" id="acc-opening" class="form-control" maxlength="16" autocomplete="off" placeholder="0,00" value="${opening ? Math.abs(opening).toFixed(2).replace('.', ',') : ''}">
      <label class="switch-row"><span>I owe this money</span><input type="checkbox" class="switch" id="acc-owed" ${opening < 0 ? 'checked' : ''}></label>
      <p class="form-hint">What it had before its first movement here. ${a ? `Changing it changes the balance, now ${formatCurrency(a.balance)}.` : ''}</p>
      <div data-for="bank" ${holdsNoStatements(type) ? 'hidden' : ''}>
        <label class="field-label" for="acc-ibans">IBAN <small>Optional</small></label>
        <input type="text" id="acc-ibans" class="form-control" autocomplete="off" autocapitalize="characters" spellcheck="false" value="${escapeHtml(mine('iban'))}">
        <label class="field-label" for="acc-cards">Cards, last 4 digits <small>Optional</small></label>
        <input type="text" id="acc-cards" class="form-control" autocomplete="off" value="${escapeHtml(mine('card_last4'))}">
        <p class="form-hint">So that a transfer to this account, or a top-up paid with one of its cards, is not taken for spending or income. If there are several, put commas between them.</p>
      </div>`,
    save: () => {
      const typed = byId('acc-opening').value.trim(), kind = byId('acc-type').value;
      return { url: '/api/accounts/save', body: { ...(a ? { id } : {}), name: byId('acc-name').value, type: kind, opening_balance: byId('acc-owed').checked && typed && !typed.startsWith('-') ? `-${typed}` : typed,
        bank: (!holdsNoStatements(kind) && byId('acc-bank').value) || null, cash: (kind === 'investment' && byId('acc-cash').value) || null,
        ...(holdsNoStatements(kind) ? {} : { ibans: byId('acc-ibans').value, cards: byId('acc-cards').value }) } };
    },
    done: then ? andThen(then) : async (r) => { await saved(a ? 'Account saved' : 'Account added', r); window.checkImportAgain(); },
  });
}
byId('form-body').addEventListener('change', (ev) => {
  if (ev.target.id !== 'acc-type') return;
  byId('form-body').querySelectorAll('[data-for]').forEach(n => { n.hidden = n.dataset.for === 'bank' ? holdsNoStatements(ev.target.value) : ev.target.value !== 'investment'; });
});

/** What was archived, to bring it back. section: 'categories' | 'accounts' */
function archivedList(section) {
  const list = appData.archived[section];
  if (!list.length) return '';
  const field = section === 'accounts' ? 'account' : 'category';
  return `<details class="archived"><summary>Archived (${list.length})</summary>${list.map(x => `<div class="mv is-away"><span class="mv-text"><strong>${escapeHtml(x[field])}</strong>${x.balance ? `<small>${formatCurrency(x.balance)}, not in your net worth</small>` : ''}</span>
    <button type="button" class="undo-btn" data-bring-back="${escapeHtml(x.id)}" data-section="${section}" aria-label="Bring back ${escapeHtml(x[field])}">Bring back</button></div>`).join('')}</details>`;
}

document.addEventListener('click', async (ev) => {
  const b = ev.target.closest('button');
  if (!b) return;
  if (b.dataset.categoryEdit) openCategoryForm(b.dataset.categoryEdit);
  else if (b.id === 'btn-new-category') openCategoryForm();
  else if (b.dataset.accountEdit) openAccountForm(b.dataset.accountEdit);
  else if (b.id === 'btn-new-account') openAccountForm();
  else if (b.dataset.bringBack) {
    b.disabled = true;
    try {
      const r = await sendChange(`/api/${b.dataset.section}/archive`, { id: b.dataset.bringBack, archived: false });
      showToast('It is back', r.action_id);
      await reloadAll();
    } catch (err) { showToast(err.message); b.disabled = false; }
  }
});

// The shortcut of the installed app: press its icon for a moment, "Add a movement"
if (new URLSearchParams(location.search).has('add')) {
  history.replaceState(null, '', location.pathname + location.hash);
  const wait = setInterval(() => {
    if (state.isLoading) return;
    clearInterval(wait);
    if (syncState.connected && !usesNotion()) openMovementForm();
  }, 100);
}
