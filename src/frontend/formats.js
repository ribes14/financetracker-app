/**
 * Teaching the app the CSV of a bank: which column is each thing, with your own rows already read like that. And the list of them in Settings.
 * The server does the reading (ft/layouts.py): here is only what you answered. All that comes from the file is escaped.
 * Uses the globals of app.js, flow.js, workflow.js and manage.js.
 */
const myBanks = () => appData.formats.filter(f => f.layouts && !f.removed);
const canRead = () => appData.formats.filter(f => !f.removed);
const later = new Set();                            // files whose form you closed: it does not open again on its own

/** t: {file, layout, asked, seen, name, format, open, apart} */
async function askServer(t, change) {
  const turn = t.turn = (t.turn || 0) + 1;
  const seen = await postJson('/api/formats/look', { ...(t.file ? { file: t.file } : {}), ...(t.layout ? { layout: t.layout } : {}), ...(change ? { asked: change } : {}) });
  if (turn !== t.turn) return false;                // you changed something else meanwhile
  t.asked = seen.asked;
  t.seen = seen;
  const c = seen.now.columns;
  if (!t.sides) t.apart = c.amount === null && (c.out !== null || c.in !== null);
  return true;
}

/** `start`: {file, name of the file, like: format it may be of} or {layout} or both. `then` is what follows after saving. */
async function teachBank(start, then) {
  const said = ((appData.setup || {}).other || []).filter(n => !myBanks().some(f => f.name.toLowerCase() === n.toLowerCase()));      // in the first steps
  const t = { ...start, format: start.like || '', name: said.length === 1 ? said[0] : '', open: new Set(), asked: null };
  try {
    await askServer(t);
  } catch (err) { showToast(err.message); return; }
  if (t.seen.format) Object.assign(t, { format: t.seen.format.key, name: t.seen.format.name });
  openForm({
    title: t.layout ? 'How its files are read' : 'A new kind of file', teach: t, saveText: t.file ? 'Save and go on' : 'Save',
    draw: () => teachForm(t),
    cancel: () => { if (t.file) later.add(t.file); closeForm(); },
    save: () => {
      const known = !t.layout && myBanks().find(f => f.key === t.format);
      return { url: '/api/formats/save', body: { ...(t.file ? { file: t.file } : {}), ...(t.layout ? { layout: t.layout } : {}), asked: t.asked, name: known ? known.name : t.name, ...(known ? { format: known.key } : {}) } };
    },
    done: (r) => { appData.formats = r.formats; closeForm(); then(r); },
  });
}

const COLUMN_HELP = { date: 'Date', text: 'Description', amount: 'Amount', out: 'Money out', in: 'Money in', balance: 'Balance after it', text2: 'More description', direction: 'In or out, in words', fee: 'Fee', currency: 'Currency', ref: 'Reference' };
const MORE_COLUMNS = ['text2', 'direction', 'fee', 'currency', 'ref'];

function teachForm(t) {
  const s = t.seen, now = s.now, c = now.columns;
  const pick = (id, attr, label, list, chosen) => `<div><label class="field-label" for="teach-${id}">${label}</label><select id="teach-${id}" class="form-control" ${attr}>${options(list, String(chosen))}</select></div>`;
  const names = s.columns.map((x, i) => [String(i), x.sample ? `${x.name} · ${x.sample}` : x.name]);
  const column = (role) => pick(role, `data-role="${role}"`, COLUMN_HELP[role], [['', role === 'date' || role === 'amount' ? 'Choose…' : 'None'], ...names], c[role] === null ? '' : c[role]);
  const flip = (key, label) => `<label class="switch-row"><span>${label}</span><input type="checkbox" class="switch" data-flip="${key}" ${now[key] ? 'checked' : ''}></label>`;
  const more = (key, title, body, count = '') => `<details class="teach-more" data-more-of="${key}" ${t.open.has(key) ? 'open' : ''}><summary>${title}${count ? ` <span class="step-count">${count}</span>` : ''}</summary>${body}</details>`;
  const day = (iso) => formatDate(readDate(iso));

  const about = s.saved ? '' : `<p class="modal-desc">${escapeHtml(t.fileName || 'This file')}${s.count ? `: ${s.count} movement${s.count > 1 ? 's' : ''}, ${day(s.from)} to ${day(s.to)}` : ''}</p>`;
  const asks = (s.doubts || []).map(d => `<fieldset class="teach-ask"><legend>${escapeHtml(d.question)}</legend><div class="q-buttons">${d.options.map((o, i) =>
    `<button type="button" class="q-btn" data-doubt="${d.key}" data-option="${i}">${escapeHtml(o.label)}</button>`).join('')}</div></fieldset>`).join('');
  const checks = (s.checks || []).map(x => `<p class="notice ${x.ok ? 'ok' : x.ok === false ? 'warn' : 'plain'}">${escapeHtml(x.text)}</p>`).join('');
  const rows = (s.rows || []).map(r => `<div class="teach-row ${r.fits ? '' : 'is-off'}"><span><strong>${escapeHtml(r.text)}</strong><small>${day(r.date)}${r.fee ? ` · fee ${formatCurrency(r.fee)}` : ''}${r.fits ? '' : ' · does not fit'}</small></span>
    <span class="num"><b class="${r.amount > 0 ? 'is-in' : ''}">${signed(r.amount)}</b>${r.balance === null ? '' : `<small>${formatCurrency(r.balance)}</small>`}</span></div>`).join('');
  const preview = s.saved ? '<p class="form-hint">To see your own rows here, add a file of this bank in Import and press Change next to its name.</p>'
    : `${s.problem ? `<p class="notice warn">${escapeHtml(s.problem)}</p>` : ''}${rows ? `<h4 class="teach-title">This is how it is read</h4><div class="teach-rows">${rows}</div>${s.count > s.rows.length ? `<p class="form-hint">And ${s.count - s.rows.length} more.</p>` : ''}` : ''}${checks}`;
  const left = s.left_count ? more('left', 'Rows that are not movements', `<ul class="teach-left">${s.left.map(r => `<li><strong>Row ${r.line}: ${escapeHtml(r.reason)}</strong><small>${escapeHtml(r.text)}</small></li>`).join('')}</ul>${s.left_count > s.left.length ? `<p class="form-hint">And ${s.left_count - s.left.length} more.</p>` : ''}`, s.left_count) : '';

  const mine = t.layout ? [] : myBanks();
  const bank = `${mine.length ? pick('bank', 'data-bank', 'Which bank is it?', [['', 'A new one'], ...mine.map(f => [f.key, f.name])], t.format) : ''}
    ${mine.some(f => f.key === t.format) ? `<p class="form-hint">${t.format === t.like ? 'It looks like a file of this bank with other columns. ' : ''}The files you already use go on working.</p>`
    : `<label class="field-label" for="teach-name">Name of the bank</label><input type="text" id="teach-name" class="form-control" maxlength="60" autocomplete="off" data-teach-name value="${escapeHtml(t.name)}">`}`;

  const columns = `<h4 class="teach-title">What each column is</h4>
    <div class="field-pair">${column('date')}${column('text')}</div>
    <div class="kinds is-two" role="group" aria-label="The amount is in"><button type="button" data-apart="0" aria-pressed="${!t.apart}">One amount</button><button type="button" data-apart="1" aria-pressed="${t.apart}">Out and in apart</button></div>
    <div class="field-pair">${t.apart ? column('out') + column('in') : column('amount')}${column('balance')}</div>
    ${more('columns', 'More columns', `<div class="field-pair">${MORE_COLUMNS.filter(r => !(t.apart && r === 'direction')).map(column).join('')}</div>`, MORE_COLUMNS.filter(r => c[r] !== null).length || '')}`;
  const written = more('file', 'How the file is written', `<div class="field-pair">
      ${s.saved ? '' : pick('header', 'data-file-level="header_line"', 'Names of the columns', [['0', 'It has none'], ...s.lines.map(l => [String(l.line), `Row ${l.line}: ${l.text}`])], s.header_line)
    + pick('delimiter', 'data-file-level="delimiter"', 'Between columns', [[';', 'Semicolon ;'], [',', 'Comma ,'], ['\t', 'Tab'], ['|', 'Bar |']], now.delimiter)
    + pick('encoding', 'data-file-level="encoding"', 'Letters', [['utf-8', 'UTF-8'], ['cp1252', 'Western (Windows)'], ['cp1250', 'Central European'], ['cp850', 'MS-DOS'], ['mac_roman', 'Mac'], ['utf-16', 'UTF-16']], s.encoding)}
      ${pick('dates', 'data-how="dates"', 'Dates', [['dmy', 'Day first: 31/12/2026'], ['mdy', 'Month first: 12/31/2026'], ['ymd', 'Year first: 2026-12-31']], now.dates)}
      ${pick('decimal', 'data-how="decimal"', 'Cents', [[',', 'With a comma: 1.234,56'], ['.', 'With a point: 1,234.56']], now.decimal)}</div>
      ${flip('invert', 'Swap money in and money out')}${c.fee === null ? '' : flip('fee_extra', 'The fee is taken apart from the amount')}${s.saved || s.totals || !now.totals ? flip('totals', 'Leave out the rows of totals') : ''}`);
  return `${about}${asks}${preview}${left}${bank}${columns}${written}${t.layout ? '<p class="form-hint">What you already imported stays as it is. To correct it, undo that import and add its file again.</p>' : ''}`;
}

/** Say something else, and see the rows again. `drop`: what the server has to work out again. */
async function changeTeaching(t, change, drop = []) {
  const asked = { ...t.asked, ...change };
  drop.forEach(k => delete asked[k]);
  formError('');
  byId('form-save').disabled = true;
  try {
    if (!await askServer(t, asked)) return;
  } catch (err) { formError(err.message); }
  byId('form-save').disabled = false;
  if (form.now && form.now.teach === t) redrawTeaching();
}
function redrawTeaching() {
  const body = byId('form-body'), at = document.activeElement, top = body.scrollTop, id = at && body.contains(at) && at.id;
  const same = at && at.dataset.flip ? `[data-flip="${at.dataset.flip}"]` : at && at.dataset.apart ? `[data-apart="${at.dataset.apart}"]` : id ? `#${id}` : '[data-doubt], #teach-name, select';
  drawForm();
  body.scrollTop = top;
  const n = body.querySelector(same);
  if (n) n.focus({ preventScroll: true });
}

byId('form-body').addEventListener('change', (ev) => {
  const t = form.now && form.now.teach, n = ev.target, d = n.dataset;
  if (!t) return;
  const now = t.seen.now;
  if (d.role) {
    const columns = { ...now.columns, [d.role]: n.value === '' ? null : Number(n.value) };
    // the one that had this column is left without it: a column is only one thing
    for (const k of Object.keys(columns)) if (k !== d.role && columns[k] !== null && columns[k] === columns[d.role]) columns[k] = null;
    const money = ['amount', 'out', 'in', 'direction', 'fee', 'balance'].includes(d.role);
    changeTeaching(t, { columns }, d.role === 'date' ? ['dates'] : money ? ['invert', 'fee_extra'] : []);
  } else if (d.fileLevel) {
    const change = { [d.fileLevel]: d.fileLevel === 'header_line' ? Number(n.value) : n.value };
    t.sides = false;
    changeTeaching(t, change, ['columns', 'dates', 'decimal', 'invert', 'fee_extra', ...(d.fileLevel === 'header_line' ? [] : ['header_line'])]);
  } else if (d.how) changeTeaching(t, { [d.how]: n.value });
  else if (d.flip) changeTeaching(t, { [d.flip]: n.checked });
  else if ('bank' in d) { t.format = n.value; redrawTeaching(); }
});
byId('form-body').addEventListener('input', (ev) => { if (form.now && form.now.teach && 'teachName' in ev.target.dataset) form.now.teach.name = ev.target.value; });
byId('form-body').addEventListener('click', (ev) => {
  const t = form.now && form.now.teach, b = ev.target.closest('button');
  if (!t || !b || form.busy) return;
  if (b.dataset.doubt) changeTeaching(t, { [b.dataset.doubt]: t.seen.doubts.find(d => d.key === b.dataset.doubt).options[b.dataset.option].value });
  else if (b.dataset.apart) {
    const apart = b.dataset.apart === '1', c = t.seen.now.columns;
    if (apart === t.apart) return;
    Object.assign(t, { apart, sides: true });
    changeTeaching(t, { columns: { ...c, direction: null, ...(apart ? { amount: null, out: c.amount, in: null } : { amount: c.out === null ? c.in : c.out, out: null, in: null }) } }, ['invert', 'fee_extra']);
  }
});
// `toggle` does not bubble: it is caught on its way down
byId('form-body').addEventListener('toggle', (ev) => {
  const t = form.now && form.now.teach, key = ev.target.dataset.moreOf;
  if (t && key) t.open[ev.target.open ? 'add' : 'delete'](key);
}, true);

// ---------------------------------------------------------------- the list in Settings
function drawBanks() {
  const all = appData.formats.filter(f => f.layouts), mine = myBanks(), gone = all.filter(f => f.removed);
  byId('banks-panel').hidden = !all.length;
  byId('banks-count').textContent = mine.length || '';
  byId('banks-list').innerHTML = mine.map(f => {
    const used = appData.accounts.filter(a => a.bank === f.key).map(a => a.account).join(', ');
    return `<button type="button" class="mv" data-bank-edit="${escapeHtml(f.key)}"><span class="badge-icon letter" style="--c:#3b82d6">${escapeHtml([...f.name][0].toUpperCase())}</span><span class="mv-text"><strong>${escapeHtml(f.name)}</strong><small>${escapeHtml(used || 'No account uses it')}</small></span><small>Edit</small></button>`;
  }).join('') + (gone.length ? `<details class="archived"><summary>Removed (${gone.length})</summary>${gone.map(f => `<div class="mv is-away"><span class="mv-text"><strong>${escapeHtml(f.name)}</strong></span>
    <button type="button" class="undo-btn" data-bank-back="${escapeHtml(f.key)}" aria-label="Bring back ${escapeHtml(f.name)}">Bring back</button></div>`).join('')}</details>` : '');
}

function openBankForm(key) {
  const f = myBanks().find(x => x.key === key);
  if (!f) return;
  openForm({
    title: 'Edit bank', id: key, name: f.name, archive: '/api/formats/archive', archiveText: 'Remove', archived: `${f.name} removed`,
    draw: () => `<label class="field-label" for="bank-name">Name</label>
      <input type="text" id="bank-name" class="form-control" data-first maxlength="60" autocomplete="off" value="${escapeHtml(f.name)}">
      <p class="field-label">${f.layouts.length > 1 ? 'Its files have one of these forms' : 'Its files'}</p>
      ${f.layouts.map(l => `<button type="button" class="set-row" data-bank-layout="${escapeHtml(l.id)}"><span><strong>Change how they are read</strong><small>${escapeHtml(l.columns.length ? l.columns.join(', ') : `${l.count} columns without names`)}</small></span></button>`).join('')}
      <p class="form-hint">If you remove it, your accounts and movements stay as they are, and the app asks again when you add one of its files.</p>`,
    save: () => ({ url: '/api/formats/save', body: { format: key, name: byId('bank-name').value } }),
    done: (r) => saved('Bank saved', r),
  });
}

document.addEventListener('click', async (ev) => {
  const b = ev.target.closest('button');
  if (!b) return;
  if (b.dataset.bankEdit) openBankForm(b.dataset.bankEdit);
  else if (b.dataset.bankLayout && !form.busy) teachBank({ layout: b.dataset.bankLayout }, (r) => saved('Bank saved', r));
  else if (b.dataset.bankBack) {
    b.disabled = true;
    try {
      await postJson('/api/formats/archive', { id: b.dataset.bankBack, archived: false });
      showToast('It is back');
      await reloadAll();
    } catch (err) { showToast(err.message); b.disabled = false; }
  }
});
