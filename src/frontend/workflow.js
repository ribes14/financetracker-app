/**
 * Import hero and history, editing a movement, undo, bank freshness, settings and investments. Uses the globals of app.js (state, appData, formatCurrency, escapeHtml, loadDataFromBackend...).
 */
const STALE_DAYS = 10;
const FRESH_WINDOW = 30;

async function postJson(url, body, options = {}) {
  const res = await fetch(url, { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(body), ...options });
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw Object.assign(new Error(data.message || 'The server did not answer'), { status: res.status, confirm: data.confirm });
  return data;
}

async function getJson(url) {
  const res = await fetch(url);
  if (!res.ok) throw new Error('The server did not answer');
  return res.json();
}

const shortDate = (iso) => new Date(iso).toLocaleDateString('en-GB', { day: 'numeric', month: 'short' });
const byId = (id) => document.getElementById(id);

// ---------------------------------------------------------------- toast with undo
let toastTimer = null;
function showToast(text, actionId) {
  const t = byId('toast');
  t.innerHTML = `<span>${escapeHtml(text)}</span>${actionId ? `<button type="button" data-undo="${escapeHtml(actionId)}">Undo</button>` : ''}`;
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => { t.hidden = true; }, 8000);
}

async function undo(id, btn) {
  if (btn) { btn.disabled = true; btn.textContent = 'Undoing…'; }
  try {
    await postJson('/api/history/undo', { id });
    showToast('Undone');
  } catch (err) {
    showToast(err.message);
  }
  Object.assign(deck, { done: Math.max(0, deck.done - 1), undone: true, choosing: false });   // it comes back on top of the pile
  await reloadAll();
}

const reloadAll = () => loadDataFromBackend().catch(() => {});

document.addEventListener('click', (ev) => {
  const b = ev.target.closest('[data-undo]');
  if (!b) return;
  if (b.dataset.confirm && !confirm(b.dataset.confirm)) return;
  undo(b.dataset.undo, b);
});

// ---------------------------------------------------------------- settings shared by all devices
function saveSettings(change) {
  return postJson('/api/settings', change).catch(err => showToast(`Not saved: ${err.message}`));
}

/** Settings from the server. The first device that still has its own copy in the browser hands it over once. */
async function loadSettings() {
  let saved = {};
  try { saved = await getJson('/api/settings'); } catch (e) { return saved; }
  const move = {};
  try {
    const budgets = JSON.parse(localStorage.getItem('finance_custom_budgets') || 'null');
    if (!saved.budgets && budgets) move.budgets = budgets;
  } catch (e) { /* unreadable local copy */ }
  const target = parseFloat(localStorage.getItem('finance_savings_rate_target'));
  if (!saved.savings_target && target > 0) move.savings_target = target;
  if (Object.keys(move).length) {
    try { saved = await postJson('/api/settings', move); } catch (e) { return { ...saved, ...move }; }
  }
  localStorage.removeItem('finance_custom_budgets');
  localStorage.removeItem('finance_savings_rate_target');
  return saved;
}

// ---------------------------------------------------------------- called by app.js after every view change / data load
async function refreshWorkflow() {
  const view = state.currentView;
  const jobs = [renderStatus()];
  if (view === 'upload' || view === 'review') jobs.push(renderHistory());
  if (view === 'review') jobs.push(renderReview());
  else closeReview();
  if (view === 'settings') renderSettings();
  if (view === 'accounts') jobs.push(renderPortfolio());
  try { await Promise.all(jobs); } catch (err) { console.warn('refresh failed:', err); }
}

async function renderStatus() {
  const s = await getJson('/api/status');
  const waiting = s.to_review + s.uncategorized;
  const badge = byId('nav-review-badge');
  badge.textContent = waiting;
  badge.style.display = waiting ? 'inline-block' : 'none';
  byId('mobile-review-dot').hidden = !waiting;

  banks = s.banks;
  noBalance = (s.no_balance || []).map(a => a.account);
  drawImportHero();

  const items = [];
  if (s.staged) items.push(['upload', `${s.staged} statement${s.staged > 1 ? 's' : ''} waiting`, 'Finish the import']);
  const old = s.banks.filter(b => b.days !== null && b.days > STALE_DAYS);
  if (old.length) items.push(['upload', `${old.map(b => b.bank).join(', ')} out of date`, `Latest movement: ${old.map(b => shortDate(b.last)).join(', ')}`]);
  if (s.to_review) items.push(['review', `${s.to_review} payment${s.to_review > 1 ? 's' : ''} to review`, `${formatCurrency(s.to_review_amount)} that may not be income`]);
  if (s.uncategorized) items.push(['review', `${s.uncategorized} without category`, 'Choose one for each']);
  const away = sentAway(), others = s.open_transfers - away.length;
  if (away.length) items.push(['', `Where did ${formatCurrency(sum(away, t => t.amount))} go?`, `${some(away.length, 'transfer')} to an account of yours that is not here`, '', true]);
  if (others > 0 && !away.length) items.push(['upload', `${some(others, 'transfer')} waiting`, 'Add the statement of your other bank']);
  for (const a of s.no_balance || []) items.push(['', `How much is in ${a.account}?`, 'Its statement does not say it', a.id]);
  byId('attention-strip').innerHTML = items.map(([view, title, sub, account, away]) =>
    `<button type="button" class="attention-item" ${away ? 'data-place' : account ? `data-balance-of="${escapeHtml(account)}"` : `data-go="${view}"`}><strong>${escapeHtml(title)}</strong><span>${escapeHtml(sub)}</span></button>`).join('');
}

byId('attention-strip').addEventListener('click', (ev) => {
  const b = ev.target.closest('[data-go]');
  if (b) { switchView(b.dataset.go); window.scrollTo(0, 0); }
});

/** Enter / space work like a tap on anything that is not a real button. */
function onActivate(root, selector, fn) {
  root.addEventListener('click', (ev) => { const el = ev.target.closest(selector); if (el) fn(el); });
  root.addEventListener('keydown', (ev) => {
    if ((ev.key === 'Enter' || ev.key === ' ') && ev.target.matches(selector)) { ev.preventDefault(); fn(ev.target); }
  });
}

// ---------------------------------------------------------------- the top of Import
let banks = [], importNow = null, noBalance = [];

/** plan: {fresh, dups, asked, left} while statements are being checked, null when there are none, nothing to keep it. */
function drawImportHero(plan) {
  if (plan !== undefined) importNow = plan;
  const p = importNow, old = banks.filter(b => b.days !== null && b.days > STALE_DAYS);
  const names = old.map(b => b.bank);
  byId('bank-drop-zone').dataset.tone = p ? (p.left ? 'flat' : 'under') : !banks.length || isNew() ? 'flat' : old.length ? 'over' : 'under';
  byId('import-title').textContent = p
    ? (p.who ? 'Just one question' : p.left ? `${p.left} question${p.left > 1 ? 's' : ''} left` : p.fresh ? 'Ready to import' : p.same ? 'Are these the same?' : 'Nothing new here')
    : !banks.length ? 'Your statements' : isNew() ? 'Add your first statement' : old.length ? `${names.length > 1 ? `${names.slice(0, -1).join(', ')} and ${names[names.length - 1]} need` : `${names[0]} needs`} a statement` : 'Your banks are up to date';
  byId('import-note').textContent = p ? (p.who ? `Your ${p.fresh} movements are ready` : `${p.fresh} new, ${p.dups} you already have`) : '';
  byId('import-progress').hidden = !(p && p.asked);
  if (p && p.asked) byId('import-progress').firstElementChild.style.width = `${(1 - p.left / p.asked) * 100}%`;
  byId('import-hint').hidden = Boolean(p);
  if (appData.formats.length) byId('import-hint').textContent = usesNotion() ? 'CSV files from ImaginBank, Revolut and Trade Republic, all at once. Nothing is saved until you confirm.'
    : `CSV files from your banks, all at once. The first time the app sees a new one, it asks what each column is. ${isNew() ? 'If nothing is in doubt, you see your money at once. You can undo it.' : 'Nothing is saved until you confirm.'}`;
  byId('btn-add-by-hand').hidden = Boolean(p) || isExample();
  byId('btn-browse-bank-csv').hidden = isExample();
  byId('btn-file-help').hidden = Boolean(p) || !appData.setup || isExample();
  if (isExample()) byId('import-hint').textContent = 'These are the banks of the example. To add your own statements, close the example first.';
  byId('btn-browse-bank-csv').textContent = p ? 'Add another file' : 'Attach statements';
  byId('bank-freshness').hidden = Boolean(p);
  byId('bank-freshness').innerHTML = banks.map(b => {
    const when = b.days === null ? 'nothing yet' : b.days <= 0 ? 'today' : b.days === 1 ? 'yesterday' : `${b.days} days ago`;
    const full = b.days === null ? 0 : Math.max(0, 1 - Math.max(0, b.days) / FRESH_WINDOW) * 100;
    return `<div><span><strong>${escapeHtml(b.bank)}</strong><span>${b.last ? `${shortDate(b.last)}, ${when}` : 'Nothing imported yet'}</span></span><i><b style="width:${full.toFixed(0)}%"></b></i></div>`;
  }).join('') + (banks.length ? `<p>The last ${FRESH_WINDOW} days you have from each bank</p>` : '');
}

// ---------------------------------------------------------------- settings screen
function renderSettings() {
  const budgets = Object.values(appData.budgets).filter(v => v > 0), own = appData.groups.filter(g => g.monthlyBudget).length;
  byId('set-goal-value').textContent = `${state.savingsRateTarget || 20}%`;
  byId('set-budgets-value').textContent = formatCurrency(hasGroups() ? totalBudget() : budgets.reduce((a, b) => a + b, 0));
  byId('set-budgets-note').textContent = own ? `${some(own, 'group')}, ${manyOf(budgets.length)}` : budgets.length ? `Across ${budgets.length} categories` : 'None set yet';
  if (!usesNotion()) { drawCategories(); drawBanks(); drawRules(); }
  byId('set-privacy').checked = state.privacy;
  byId('set-theme').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.themeSet === state.theme)));
}
byId('set-goal').addEventListener('click', openSavingsRateModal);
byId('set-budgets').addEventListener('click', openBudgetModal);
byId('set-privacy').addEventListener('change', () => byId('privacy-btn').click());
byId('set-theme').addEventListener('click', (ev) => {
  const b = ev.target.closest('[data-theme-set]');
  if (b && b.dataset.themeSet !== state.theme) toggleTheme();
  renderSettings();
});

// ---------------------------------------------------------------- taking the data away
/** The answer is a file. Asking for it here, and not with a link, lets the errors be seen. */
async function downloadFile(btn, url, options, busy) {
  const status = byId('data-status'), rows = [byId('btn-export-all'), byId('btn-backup')];
  rows.forEach(b => { b.disabled = true; });
  status.textContent = busy;
  status.className = 'upload-status loading';
  try {
    const res = await fetch(url, options);
    if (!res.ok) throw new Error((await res.json().catch(() => ({}))).message || 'The server did not answer');
    const name = (/filename="?([^";]+)/.exec(res.headers.get('Content-Disposition') || '') || [])[1] || 'financetracker';
    const link = document.createElement('a');
    link.href = URL.createObjectURL(await res.blob());
    link.download = name;
    document.body.appendChild(link);
    link.click();
    link.remove();
    setTimeout(() => URL.revokeObjectURL(link.href), 60000);      // phones may still be asking where to put it
    status.textContent = `✓ ${name}`;
    status.className = 'upload-status success';
  } catch (err) {
    status.textContent = `✗ ${err.message}`;
    status.className = 'upload-status error';
  } finally {
    rows.forEach(b => { b.disabled = false; });
    btn.focus({ preventScroll: true });
  }
}
byId('btn-export-all').addEventListener('click', (ev) => downloadFile(ev.currentTarget, '/api/export', {}, 'Preparing the export…'));
byId('btn-backup').addEventListener('click', (ev) => downloadFile(ev.currentTarget, '/api/backup', { method: 'POST' }, 'Making the backup…'));

// ---------------------------------------------------------------- history
const HISTORY_LOOK = { import: ['#5b6ee0', '<path d="M12 16V4M7 9l5-5 5 5M4 20h16"/>'], refund: IN_LOOK, keep: IN_LOOK, edit: ['#c98a12', '<path d="M4 20h4L19 9l-4-4L4 16v4z"/>'],
  add: ['#2f9e64', '<path d="M12 5v14M5 12h14"/>'], remove: ['#d2622a', '<path d="M5 7h14M10 7V4h4v3M7 7l1 13h8l1-13"/>'], category: ['#8b5cd6', '<path d="M4 4h8l8 8-8 8-8-8V4zM8 8h.01"/>'], account: ['#3b82d6', '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M3 10h18"/>'],
  group: ['#8b5cd6', '<rect x="3" y="4" width="8" height="7" rx="1.5"/><rect x="13" y="4" width="8" height="7" rx="1.5"/><rect x="3" y="13" width="8" height="7" rx="1.5"/><rect x="13" y="13" width="8" height="7" rx="1.5"/>'],
  move: ['#c98a12', '<path d="M4 12h6M10 12c4 0 3-6 10-6M10 12c4 0 3 6 10 6M17 3l3 3-3 3M17 15l3 3-3 3"/>'],
  rules: ['#12a0a8', '<path d="M4 6h16M4 12h10M4 18h6M17 14v6M14 17h6"/>'] };
const HISTORY_LABEL = { refund: 'Money back', keep: 'Income', edit: 'Edited', add: 'Added by hand', remove: 'Removed' };

let changesShown = 6;
byId('change-history').addEventListener('click', (ev) => { if (ev.target.closest('[data-more]')) { changesShown += 20; renderHistory(); } });

async function renderHistory() {
  const { actions } = await getJson('/api/history');
  const row = (a) => {
    const when = new Date(a.at).toLocaleString('en-GB', { day: 'numeric', month: 'short', hour: '2-digit', minute: '2-digit' });
    const isImport = a.type === 'import';
    const title = isImport ? `${a.total} movement${a.total === 1 ? '' : 's'}` : a.what ? a.title : readable(a.title).name;
    const detail = isImport ? (a.files || []).join(', ') : `${a.what || HISTORY_LABEL[a.type] || a.type}${a.total ? ' · ' + formatCurrency(a.total) : ''}`;
    const ask = isImport ? ` data-confirm="Remove the ${a.total} movements of this import${usesNotion() ? ' from Notion' : ''}?"` : '';
    return `<div class="mv ${a.undone ? 'is-empty' : ''}">${badge(HISTORY_LOOK[a.type] || OTHER_LOOK)}<span class="mv-text"><strong>${escapeHtml(title)}</strong><small>${a.what ? `${escapeHtml(detail)} · ${when}` : `${when} · ${escapeHtml(detail)}`}</small></span>
      ${a.undone ? '<small>Undone</small>' : `<button type="button" class="undo-btn" data-undo="${escapeHtml(a.id)}"${ask} aria-label="Undo ${escapeHtml(title)}">Undo</button>`}</div>`;
  };
  const imports = actions.filter(a => a.type === 'import').slice(0, 12);
  const changes = actions.filter(a => a.type !== 'import');
  byId('import-history').innerHTML = imports.map(row).join('') || '<div class="empty-state">Nothing yet. Each import appears here, and you can undo it if something is not right.</div>';
  byId('change-history').innerHTML = changes.slice(0, changesShown).map(row).join('') + (changes.length > changesShown ? '<button type="button" class="btn btn-secondary btn-full" data-more>Show more</button>' : '') || '<div class="empty-state">No changes yet.</div>';
}

// ---------------------------------------------------------------- edit one movement
const categoryOptions = (list, selected, placeholder) => `<option value="">${placeholder}</option>` + list.map(c =>
  `<option value="${escapeHtml(c)}"${c === selected ? ' selected' : ''}>${escapeHtml(c)}</option>`).join('');

const NOTE_SEP = ' — ';
let editing = null;

function openTxn(section, id) {
  const rec = (appData[section] || []).find(r => r.id === id);
  if (!rec) return;
  const isExpense = section === 'expenses', isTransfer = section === 'transfers';
  const [text, ...note] = (rec[isTransfer ? 'transaction' : isExpense ? 'expense' : 'income'] || '').split(NOTE_SEP);
  const categories = appData.categories.map(c => c.category).filter(Boolean).sort();
  const away = isExpense && !usesNotion() && rec.category !== 'Uncategorized' && !categories.includes(rec.category);
  editing = { section, id };
  const amount = isExpense ? -rec.amount : rec.amount;
  byId('txn-modal-title').textContent = `${amount > 0 && !isTransfer ? '+' : ''}${formatCurrency(amount)}`;
  const open = isTransfer && !usesNotion() && Boolean(rec.from) !== Boolean(rec.to), mine = rec.from || rec.to;
  byId('txn-modal-save').hidden = isTransfer && !open;
  byId('txn-modal-remove').hidden = usesNotion();
  byId('txn-modal-body').innerHTML = `
    <strong>${escapeHtml(text)}</strong><span class="q-meta">${formatDate(rec.date)} · ${escapeHtml(isTransfer ? `${rec.from || ELSEWHERE} → ${rec.to || ELSEWHERE}` : rec.account || '')}${rec.typed ? ' · added by hand' : ''}</span>
    ${open ? `<p class="sheet-note">${rec.from ? 'It went to' : 'It came from'} another account of yours. When you add the statement of that bank, it is completed on its own. You can also say which one it was.</p>
      <label class="field-label" for="txn-other">${rec.from ? 'To' : 'From'}</label><select id="txn-other" class="form-control" style="width: 100%;"><option value="">Wait for its statement</option>${appData.accounts.filter(a => a.account !== mine).map(a => `<option value="${escapeHtml(a.id)}">${escapeHtml(a.account)}</option>`).join('')}</select>` : ''}
    ${isTransfer && note.length ? `<p class="sheet-note">${escapeHtml(note.join(NOTE_SEP))}</p>` : ''}${isTransfer ? '' : `
    ${isExpense && manyToPick(categories.length) ? `<p class="field-label">Category</p>${categoryField('txn-category', categories, categories.includes(rec.category) ? rec.category : '', { hint: away ? `Now in ${escapeHtml(rec.category)}, which is archived.` : '' })}` : isExpense ? `<label class="field-label" for="txn-category">Category</label>
      <select id="txn-category" class="form-control" style="width: 100%;">${categoryOptions(categories, rec.category, away ? `${escapeHtml(rec.category)} (archived)` : 'Choose…')}</select>` : ''}
    <label class="field-label" for="txn-note">Your note</label>
    <input id="txn-note" type="text" class="form-control" style="width: 100%;" maxlength="80" value="${escapeHtml(note.join(NOTE_SEP))}" placeholder="dinner, gift, bus…">
    ${isExpense ? '' : manyToPick(categories.length) ? `<p class="field-label">Not income? Move it back to a category</p>${categoryField('txn-back', categories, '', { hint: 'With none chosen, it is income.' })}` : `<label class="field-label" for="txn-back">Not income? Move it back to a category</label>
      <select id="txn-back" class="form-control" style="width: 100%;">${categoryOptions(categories, '', 'It is income')}</select>`}`}`;
  if (!usesNotion() && !rec.typed) {
    byId('txn-modal-body').insertAdjacentHTML('beforeend', '<button type="button" class="text-btn txn-rule">Make a rule for others like it</button>');
    byId('txn-modal-body').querySelector('.txn-rule').addEventListener('click', () => {
      const chosen = byId('txn-category'), back = byId('txn-back');
      const kind = isTransfer ? 'transfer' : isExpense ? (rec.amount < 0 ? 'refund' : 'expense') : back.value ? 'refund' : 'income';
      const category = isExpense ? chosen.value : back && back.value;
      closeTxn();
      ruleFrom({ text, kind, category, from: rec.from, to: rec.to, out: true });
    });
  }
  byId('txn-modal').style.display = 'flex';
}

function closeTxn() { byId('txn-modal').style.display = 'none'; editing = null; }

byId('txn-modal').addEventListener('click', (ev) => {
  if (ev.target.id === 'txn-modal' || ev.target.closest('[data-close-txn]')) closeTxn();
});
document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && editing) closeTxn(); });

byId('txn-modal-save').addEventListener('click', async (ev) => {
  if (!editing) return;
  const other = byId('txn-other');
  if (other) {
    if (!other.value) { closeTxn(); return; }
    ev.currentTarget.disabled = true;
    try {
      const r = await postJson('/api/transactions/complete', { id: editing.id, account: other.value });
      closeTxn();
      showToast('Saved', r.action_id);
      await reloadAll();
    } catch (err) { showToast(err.message); }
    byId('txn-modal-save').disabled = false;
    return;
  }
  const btn = ev.currentTarget, category = byId('txn-category'), back = byId('txn-back');
  const change = { ...editing, note: byId('txn-note').value };
  if (category && category.value) change.category = category.value;
  btn.disabled = true;
  btn.textContent = 'Saving…';
  try {
    let r = await postJson('/api/transactions/edit', change);
    if (back && back.value) {
      r = await postJson('/api/cleanup/decide', { id: editing.id, decision: 'refund', category: back.value });
    }
    closeTxn();
    if (r.action_id) showToast('Saved', r.action_id);
    await reloadAll();
  } catch (err) {
    showToast(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = 'Save';
  }
});

byId('txn-modal-remove').addEventListener('click', async (ev) => {
  if (!editing) return;
  const btn = ev.currentTarget, { section, id } = editing;
  btn.disabled = true;
  try {
    const r = await sendChange('/api/transactions/remove', { section, id });
    if (!r) return;
    closeTxn();
    showToast('Removed', r.action_id);
    await reloadAll();
  } catch (err) {
    showToast(err.message);
  } finally {
    btn.disabled = false;
  }
});

onActivate(document, '[data-edit]', (row) => openTxn(row.dataset.section, row.dataset.edit));

// ---------------------------------------------------------------- investments
async function renderPortfolio() {
  const p = await getJson('/api/portfolio');
  byId('portfolio-card').style.display = p.since ? '' : 'none';
  if (!p.since) return;
  const signed = (v) => `<span class="${v >= 0 ? 'positive' : 'negative'}">${v > 0 ? '+' : ''}${formatCurrency(v)}</span>`;
  byId('portfolio-subtitle').textContent = `From your statements, ${formatDate(new Date(p.since))} to ${formatDate(new Date(p.until))}. Shows what you paid, not today's price.`;
  byId('portfolio-body').innerHTML = `
    <div class="folio-totals">
      <div><strong>${formatCurrency(p.cost)}</strong>Cost of what you own</div>
      <div><strong>${signed(p.realized)}</strong>Profit from sales</div>
      <div><strong>${formatCurrency(p.received.dividends)}</strong>Dividends</div>
      <div><strong>${formatCurrency(p.received.interest)}</strong>Interest</div>
      <div><strong>${formatCurrency(p.received.saveback)}</strong>Saveback</div>
    </div>
    <div class="table-responsive"><table class="data-table folio">
      <thead><tr><th>You own</th><th class="text-right">Shares</th><th class="text-right">Average cost</th><th class="text-right">Total cost</th></tr></thead>
      <tbody>${p.positions.map(x => `<tr><td>${escapeHtml(x.name)}${x.complete ? '' : '<div class="row-note">some purchases are missing</div>'}</td>
        <td class="text-right">${Number(x.shares.toFixed(4))}</td><td class="text-right">${x.average === null ? '–' : formatCurrency(x.average)}</td><td class="text-right">${formatCurrency(x.cost)}</td></tr>`).join('')}</tbody>
    </table></div>
    ${p.sales.length ? `<div class="table-responsive" style="margin-top: 16px;"><table class="data-table folio">
      <thead><tr><th>Sold</th><th>Date</th><th class="text-right">Received</th><th class="text-right">Profit</th></tr></thead>
      <tbody>${p.sales.map(x => `<tr><td>${escapeHtml(x.name)}</td><td>${formatDate(new Date(x.date))}</td><td class="text-right">${formatCurrency(x.proceeds)}</td>
        <td class="text-right">${x.gain === null ? 'unknown cost' : signed(x.gain)}</td></tr>`).join('')}</tbody></table></div>` : ''}`;
}
