/**
 * Rules: "if the text has X, it is Y". The list in Settings, the form with its preview, your name, the people you know and what the app remembers.
 * What each rule does is decided by the server (ft/user_rules.py). Uses the globals of app.js, flow.js, workflow.js, manage.js and formats.js.
 */
let ruleBook = null, ordering = false;
const RESULT_NAMES = [['expense', 'Spent'], ['income', 'Received'], ['transfer', 'Transfer'], ['refund', 'Money back']];
const MATCH_NAMES = [['contains', 'Has this text'], ['prefix', 'Starts with it'], ['exact', 'Is exactly it']];
const ANSWERS = [['', 'Ask me each time'], ['income', 'Income'], ['refund', 'They pay me back']];
const BANK_OF_FILE = { revolut: 'Revolut', imaginbank: 'ImaginBank' };
const RULE_LOOK = { transfer: MOVE_LOOK, income: IN_LOOK, check: OTHER_LOOK };

async function drawRules() {
  try {
    ruleBook = await getJson('/api/rules');
  } catch (err) {
    byId('rules-list').innerHTML = `<p class="empty-state">${escapeHtml(err.message)}</p>`;
    return;
  }
  paintRules();
}

const ruleSays = (r) => (r.result === 'transfer' ? `Transfer ${r.direction === 'out' ? 'to' : r.direction === 'in' ? 'from' : 'with'} ${r.to || '?'}` : r.result === 'income' ? 'Income'
  : r.result === 'check' ? 'Look at it first' : `${r.result === 'refund' ? 'Money back in ' : ''}${r.category || 'Spending'}`);
const ruleWhen = (r) => [r.match === 'prefix' ? 'starts with' : r.match === 'exact' ? 'is exactly' : '', r.account || BANK_OF_FILE[r.bank] || ''].filter(Boolean).join(' · ');

function ruleRow(r, i, n) {
  const quoted = `“${r.text}”`, look = RULE_LOOK[r.result] || lookOf(r.category);
  const tools = ordering && !r.bank && r.origin === 'user'
    ? `<button type="button" class="undo-btn rule-step" data-rule-move="${i}" data-by="-1" ${i ? '' : 'disabled'} aria-label="Move ${escapeHtml(quoted)} up">↑</button><button type="button" class="undo-btn rule-step" data-rule-move="${i}" data-by="1" ${i < n - 1 ? '' : 'disabled'} aria-label="Move ${escapeHtml(quoted)} down">↓</button>`
    : r.origin === 'learned' ? '' : `<input type="checkbox" class="switch" data-rule-switch="${escapeHtml(r.id)}" ${r.enabled ? 'checked' : ''} aria-label="Use the rule ${escapeHtml(quoted)}">`;
  return `<div class="rule-row ${r.enabled ? '' : 'is-off'}"><button type="button" class="mv" data-rule-edit="${escapeHtml(r.id)}">${badge(look)}<span class="mv-text"><strong>${escapeHtml(quoted)}</strong>
    <small><b>${escapeHtml(ruleSays(r))}</b>${ruleWhen(r) ? ` · ${escapeHtml(ruleWhen(r))}` : ''}</small>${r.problem ? `<small class="is-problem">${escapeHtml(r.problem)}</small>` : ''}</span></button>${tools}</div>`;
}

function paintRules() {
  const b = ruleBook, n = b.rules.length;
  byId('rules-count').textContent = n + b.file.length || '';
  if (n < 2) ordering = false;
  byId('rules-notice').innerHTML = !b.notice ? '' : `<p class="notice warn">${escapeHtml(b.notice.text)}</p><div class="rule-actions">${
    b.notice.state === 'left' ? '' : `<button type="button" class="undo-btn" data-rules-file="read">${b.notice.state === 'damaged' ? 'I corrected it, try again' : 'Add what is new in it'}</button>`}
    <button type="button" class="undo-btn" data-rules-file="ignore">${b.notice.state === 'damaged' ? 'Go on without it' : 'Do not say it again'}</button></div>`;
  byId('rules-list').innerHTML = `${b.rules.map((r, i) => ruleRow(r, i, n)).join('') || '<p class="empty-state">No rules of yours yet.</p>'}
    ${n > 1 ? `<p class="form-hint">The first one that fits decides. <button type="button" class="text-btn" data-rules-order aria-pressed="${ordering}">${ordering ? 'Done' : 'Change the order'}</button></p>` : ''}
    <button type="button" class="btn btn-secondary btn-full rule-new" data-rule-new>New rule</button>
    ${b.file.length ? `<h3 class="sheet-sub">For one bank only</h3><p class="panel-note">From your old rules file, or part of the app. They count after yours, and after the account numbers and cards of your accounts.</p>${b.file.map(r => ruleRow(r)).join('')}` : ''}`;

  byId('people-count').textContent = b.people.length || '';
  byId('people-list').innerHTML = `<button type="button" class="set-row" data-you-edit><span><strong>Your name</strong><small>${escapeHtml(b.you.names.join(', ') || 'Not written yet. Without it, a transfer to yourself looks like money sent to somebody else.')}</small></span><b>Edit</b></button>
    ${b.people.map(p => `<button type="button" class="mv" data-person-edit="${escapeHtml(p.id)}"><span class="badge-icon letter" style="--c:#8b5cd6">${escapeHtml([...p.label][0].toUpperCase())}</span><span class="mv-text"><strong>${escapeHtml(p.label)}</strong>
      <small>${escapeHtml([p.answer && `What they send you is ${p.answer === 'income' ? 'income' : 'money back'}`, p.names.filter(x => x !== p.label).join(', ')].filter(Boolean).join(' · ') || 'The app asks each time')}</small></span><small>Edit</small></button>`).join('')}
    <button type="button" class="btn btn-secondary btn-full rule-new" data-person-edit="">New person</button>`;

  const numbers = b.identifiers.map(i => `<button type="button" class="mv" data-account-edit="${escapeHtml(i.accountId)}"><span class="mv-text"><strong>${i.kind === 'iban' ? 'Account number' : 'Card'} ${i.kind === 'iban' ? `ending in ${escapeHtml(i.value.slice(-4))}` : `*${escapeHtml(i.value)}`}</strong>
    <small>${escapeHtml(i.account)}</small></span><small>Edit account</small></button>`).join('');
  byId('learned-count').textContent = b.learned.length + b.identifiers.length + b.waiting.length || '';
  byId('learned-list').innerHTML = `${b.learned.map(r => ruleRow(r)).join('')}${numbers}${b.waiting.map(w => `<div class="mv"><span class="mv-text"><strong>${w.kind === 'iban' ? `Account number ending in ${escapeHtml(w.value.slice(-4))}` : `Card *${escapeHtml(w.value)}`}</strong>
      <small class="is-problem">You have no account called “${escapeHtml(w.account)}”. Create it, or write the number in another account.</small></span></div>`).join('')
    || (b.learned.length || numbers ? '' : '<p class="empty-state">Nothing yet. Tick “remember” in an import, and it is here.</p>')}
    ${b.shops ? `<p class="form-hint">It also knows what kind of shop ${b.shops} of them are, because a bank writes it in its file. It only helps to suggest categories.</p>` : ''}`;
}
/** Used when a rule changes: the answers of an import that is open can be other ones now. */
async function ruleSaved(text, r) {
  await saved(text, r);
  window.checkImportAgain();
}

// ---------------------------------------------------------------- the form
const findRule = (id) => ruleBook && [...ruleBook.rules, ...ruleBook.file, ...ruleBook.learned].find(r => r.id === id);
const accountNames = (but) => appData.accounts.filter(a => a.id !== but).map(a => [a.id, a.account]);

/** `start`: what is already known of the rule, from a row or a movement: {text, result, category, account, to, direction} with ids. */
function openRuleForm(rule, start = {}) {
  if (rule && (rule.bank || rule.origin === 'learned')) { openFixedRule(rule); return; }
  const draft = { text: '', match: 'contains', result: 'expense', category: '', account: '', to: '', direction: '', fill: false,
    ...(rule ? { text: rule.text, match: rule.match, result: rule.result, category: rule.categoryId || '', account: rule.accountId || '', to: rule.toId || '', direction: rule.direction || '' } : start) };
  const f = {
    title: rule ? 'Edit rule' : 'New rule', id: rule && rule.id, rule: draft, seen: null, turn: 0,
    ...(rule ? { archive: '/api/rules/remove', archiveText: 'Remove', archived: 'Rule removed' } : {}),
    draw: () => ruleForm(draft),
    save: () => ({ url: '/api/rules/save', body: { ...(rule ? { id: rule.id } : {}), ...ruleBody(draft), fill: Boolean(draft.fill && f.seen && f.seen.fills) } }),
    done: (r) => ruleSaved(rule ? 'Rule saved' : 'Rule added', r),
  };
  openForm(f);
  previewRule(f);
}
const ruleBody = (d) => ({ text: d.text, match: d.match, result: d.result, account: d.account || null, ...(d.result === 'transfer' ? { to: d.to, direction: d.direction || null } : d.result === 'income' ? {} : { category: d.category || null }) });

function ruleForm(d) {
  const categories = appData.categories.filter(c => c.category).map(c => [c.id, c.category]).sort((a, b) => a[1].localeCompare(b[1]));
  const gone = (list, chosen, word) => (chosen && !list.some(([id]) => id === chosen) ? [[chosen, `${word} (archived)`], ...list] : list);
  const pick = (key, label, list, chosen) => `<div><label class="field-label" for="rule-${key}">${label}</label><select id="rule-${key}" class="form-control" data-rule="${key}">${options(list, chosen)}</select></div>`;
  return `<label class="field-label" for="rule-text">If the bank writes</label>
    <input type="text" id="rule-text" class="form-control" data-rule="text" data-first maxlength="200" autocomplete="off" value="${escapeHtml(d.text)}" placeholder="Name of a shop, a person…">
    <p class="form-hint">Leave only the part that never changes. Capitals and accents do not matter.</p>
    <p class="field-label" id="rule-kind">Then it is</p>
    <div class="kinds" role="group" aria-labelledby="rule-kind">${RESULT_NAMES.map(([k, label]) => `<button type="button" data-rule-result="${k}" aria-pressed="${k === d.result}">${label}</button>`).join('')}</div>
    ${d.result === 'transfer' ? pick('to', 'The other account of yours', [['', 'Choose…'], ...gone(accountNames(), d.to, 'Account')], d.to)
    : d.result === 'income' ? '' : manyToPick(categories.length) ? ruleCategory(d) : pick('category', d.result === 'refund' ? 'Which spending does it take off?' : 'Category', [['', d.result === 'refund' ? 'Choose…' : 'The app suggests it'], ...gone(categories, d.category, 'Category')], d.category)}
    <details class="teach-more" ${d.match !== 'contains' || d.account || (d.result === 'transfer' && d.direction) ? 'open' : ''}><summary>More conditions</summary><div class="field-pair">
      ${pick('match', 'The text', MATCH_NAMES, d.match)}${pick('account', 'In the statements of', [['', 'Any account'], ...gone(accountNames(), d.account, 'Account')], d.account)}
      ${d.result === 'transfer' ? pick('direction', 'When the money', [['', 'Either way'], ['out', 'Goes out'], ['in', 'Comes in']], d.direction) : ''}</div></details>
    <div id="rule-preview" aria-live="polite"></div>`;
}

/** With many categories, the same way of choosing as everywhere. */
function ruleCategory(d) {
  const of = (id) => appData.categories.find(c => c.id === id), away = d.category && !of(d.category);
  return `<p class="field-label">${d.result === 'refund' ? 'Which spending does it take off?' : 'Category'}</p>${categoryField('rule-category', appData.categories.map(c => c.category), away || !d.category ? '' : of(d.category).category, {
    value: (n) => appData.categories.find(c => c.category === n).id, attrs: 'data-rule="category"', hint: away ? 'Its category is archived. Choose another one.' : d.result === 'refund' ? '' : 'With none chosen, the app suggests it.' })}`;
}

const RULE_STATE = { fills: 'stays without a category', differs: 'stays as it is', same: 'already like that', earlier: 'another rule goes first' };
function rulePreview(f) {
  const s = f.seen, d = f.rule, some = (n) => `${n} movement${n === 1 ? '' : 's'}`;
  if (!s) return '';
  if (!s.count) return '<p class="notice plain">None of the movements you have fits. If you expected some, look at how the bank writes it.</p>';
  const says = [s.fills && `${s.fills} without a category`, s.differs && `${s.differs} that you have in another way`, s.same && `${s.same} already like that`, s.earlier && `${s.earlier} where another rule goes first`].filter(Boolean).join(', ');
  return `<h4 class="teach-title">It fits ${some(s.count)} that you have</h4>
    ${s.count > 20 && s.count > s.total / 4 ? `<p class="notice warn">That is ${Math.round(s.count / s.total * 100)}% of everything. Is the text too short?</p>` : ''}
    <p class="form-hint">${says}. The rule is for the next imports: what you have does not change${s.fills ? ', unless you ask for it here' : ''}.</p>
    ${s.fills ? `<label class="switch-row"><span>Also give this category to the ${s.fills} without one</span><input type="checkbox" class="switch" data-rule-fill ${d.fill ? 'checked' : ''}></label>` : ''}
    <div class="teach-rows">${s.rows.slice(0, 12).map(r => `<div class="teach-row"><span><strong>${escapeHtml(readable(r.text).name)}</strong><small>${formatDate(readDate(r.date))} · ${escapeHtml(r.now)}</small><small>${
    r.state === 'fills' && d.fill ? `→ ${escapeHtml(r.then)}` : RULE_STATE[r.state]}</small></span><span class="num"><b>${formatCurrency(Math.abs(r.amount))}</b></span></div>`).join('')}</div>
    ${s.count > 12 ? `<p class="form-hint">And ${s.count - 12} more.</p>` : ''}`;
}

/** It is asked again after each change, and Save waits for the answer: nothing is saved without having seen what it does. */
let previewWait = null;
function previewRule(f, wait = 0) {
  const turn = f.turn += 1, box = () => byId('rule-preview');
  clearTimeout(previewWait);
  const d = f.rule, ready = d.text.trim().length > 1 && (d.result !== 'transfer' || d.to) && (d.result !== 'refund' || d.category);
  byId('form-save').disabled = Boolean(ready);
  if (!ready) { f.seen = null; box().innerHTML = '<p class="notice plain">Here you will see which movements it fits, before saving.</p>'; return; }
  previewWait = setTimeout(async () => {
    let seen = null, problem = '';
    try { seen = await postJson('/api/rules/preview', { ...(f.id ? { id: f.id } : {}), ...ruleBody(d) }); } catch (err) { problem = err.message; }
    if (turn !== f.turn || form.now !== f) return;
    f.seen = seen;
    box().innerHTML = problem ? `<p class="notice warn">${escapeHtml(problem)}</p>` : rulePreview(f);
    if (!form.busy) byId('form-save').disabled = Boolean(problem);
  }, wait);
}

/** One that came from the file, or an answer: what it looks for and its account. How its bank is read does not change. */
function openFixedRule(r) {
  const learned = r.origin === 'learned';
  openForm({
    title: learned ? 'What you told the app' : `Rule for ${BANK_OF_FILE[r.bank]}`, id: r.id, archive: '/api/rules/remove', archiveText: learned ? 'Forget' : 'Remove', archived: learned ? 'Forgotten' : 'Rule removed',
    draw: () => `<label class="field-label" for="rule-text">${r.match === 'exact' ? 'If the text is exactly' : r.match === 'prefix' ? 'If the text starts with' : r.match === 'regex' ? 'If the text fits this expression' : 'If the text has'}</label>
      <input type="text" id="rule-text" class="form-control" maxlength="200" autocomplete="off" value="${escapeHtml(r.text)}" ${learned ? 'readonly' : 'data-first'}>
      ${r.match === 'regex' ? '<p class="form-hint">If you change it, write only the words to look for.</p>' : ''}
      ${r.result === 'transfer' ? `<label class="field-label" for="rule-to">It is a transfer with</label><select id="rule-to" class="form-control">${options([...(r.toId ? [] : [['', r.to ? `${r.to} (does not exist)` : 'Choose…']]), ...accountNames()], r.toId || '')}</select>` : `<p class="form-hint">Then: ${escapeHtml(ruleSays(r))}.</p>`}
      <p class="form-hint">${learned ? `In the statements of ${escapeHtml(r.account)}, when the money ${r.direction === 'out' ? 'goes out' : 'comes in'}.` : `Only in the statements of ${BANK_OF_FILE[r.bank]}.`} If both statements of a transfer are there, they count more.</p>`,
    save: () => ({ url: '/api/rules/save', body: { id: r.id, fixed: true, text: byId('rule-text').value, ...(byId('rule-to') && byId('rule-to').value ? { to: byId('rule-to').value } : {}) } }),
    done: (x) => ruleSaved('Saved', x),
  });
}

byId('form-body').addEventListener('input', (ev) => {
  const f = form.now, n = ev.target;
  if (!f || !f.rule) return;
  if ('ruleFill' in n.dataset) { f.rule.fill = n.checked; const at = byId('form-body').scrollTop; byId('rule-preview').innerHTML = rulePreview(f); byId('form-body').scrollTop = at; byId('rule-preview').querySelector('[data-rule-fill]').focus({ preventScroll: true }); return; }
  if (!n.dataset.rule) return;
  f.rule[n.dataset.rule] = n.value;
  previewRule(f, n.dataset.rule === 'text' ? 350 : 0);
});
byId('form-body').addEventListener('click', (ev) => {
  const f = form.now, b = ev.target.closest('[data-rule-result]');
  if (!f || !f.rule || !b || form.busy) return;
  f.rule.result = b.dataset.ruleResult;
  f.rule.fill = false;
  drawForm();
  byId('form-body').querySelector(`[data-rule-result="${f.rule.result}"]`).focus({ preventScroll: true });
  previewRule(f);
});

/** A rule from something that is on the screen. m: {text, kind, category, account, from, to, out} with names. */
window.ruleFrom = (m) => {
  const id = (name) => (appData.accounts.find(a => a.account === name) || {}).id || '';
  const category = appData.categories.find(c => c.category === m.category);
  openRuleForm(null, { text: m.text.replace(/^(Paid back|Refund) - /, '').slice(0, 200), result: m.kind, category: category ? category.id : '', account: '',
    to: m.kind === 'transfer' ? id(m.out ? m.to : m.from) : '', direction: '' });
};

// ---------------------------------------------------------------- you and the people you know
function openYouForm() {
  const { names, days, fees } = ruleBook.you;
  openForm({
    title: 'Your name',
    draw: () => `<label class="field-label" for="you-names">As each bank writes it, one in each line</label>
      <textarea id="you-names" class="form-control" rows="3" data-first autocomplete="off" placeholder="Jane Doe">${escapeHtml(names.join('\n'))}</textarea>
      <p class="form-hint">So that a transfer to yourself is not taken for spending or income. Capitals and accents do not matter. It does not leave this app.</p>
      <details class="teach-more"><summary>How transfers and fees are read</summary>
        <label class="field-label" for="you-days">Days between the two halves of a transfer</label><input type="number" id="you-days" class="form-control" min="0" max="30" value="${days}">
        <label class="switch-row"><span>Save each Revolut fee as its own spending</span><input type="checkbox" class="switch" id="you-fees" ${fees ? 'checked' : ''}></label>
        <p class="form-hint">Revolut takes the fee on top of the amount. Without this, your balance ends up different from the bank’s by those fees.</p></details>`,
    save: () => ({ url: '/api/rules/you', body: { names: byId('you-names').value, days: byId('you-days').value, fees: byId('you-fees').checked } }),
    done: (r) => ruleSaved('Saved', r),
  });
}

function openPersonForm(id) {
  const p = ruleBook.people.find(x => x.id === id);
  openForm({
    title: p ? 'Edit person' : 'New person', id, ...(p ? { archive: '/api/rules/person/remove', archiveText: 'Remove', archived: `${p.label} removed` } : {}),
    draw: () => `<label class="field-label" for="person-label">Name to show</label>
      <input type="text" id="person-label" class="form-control" data-first maxlength="60" autocomplete="off" value="${escapeHtml(p ? p.label : '')}">
      <label class="field-label" for="person-names">As the bank writes it, one in each line <small>Optional</small></label>
      <textarea id="person-names" class="form-control" rows="2" autocomplete="off">${escapeHtml(p ? p.names.join('\n') : '')}</textarea>
      <label class="field-label" for="person-answer">What they send you is</label><select id="person-answer" class="form-control">${options(ANSWERS, (p && p.answer) || '')}</select>
      <p class="form-hint">It is for the next imports. A rule of yours for the same text goes first.</p>`,
    save: () => ({ url: '/api/rules/person', body: { ...(p ? { id } : {}), label: byId('person-label').value, names: byId('person-names').value, answer: byId('person-answer').value || null } }),
    done: (r) => ruleSaved(p ? 'Person saved' : 'Person added', r),
  });
}

// ---------------------------------------------------------------- the lists
/** One thing at a time, with its undo. If it fails the list goes back to what there is. */
async function changeRules(url, body, text) {
  const panel = byId('rules-panel');
  if (panel.dataset.busy) return;
  panel.dataset.busy = '1';
  try {
    const r = await sendChange(url, body);
    if (text) showToast(text, r.action_id);
  } catch (err) { showToast(err.message); }
  delete panel.dataset.busy;
  await drawRules();
  window.checkImportAgain();
}
document.addEventListener('change', (ev) => {
  const id = ev.target.dataset.ruleSwitch;
  if (id) changeRules('/api/rules/switch', { id, enabled: ev.target.checked }, ev.target.checked ? 'Rule on' : 'Rule off');
});
document.addEventListener('click', async (ev) => {
  const b = ev.target.closest('button');
  if (!b) return;
  const d = b.dataset;
  if (d.ruleEdit) openRuleForm(findRule(d.ruleEdit));
  else if ('ruleNew' in d) openRuleForm();
  else if ('youEdit' in d) openYouForm();
  else if ('personEdit' in d) openPersonForm(d.personEdit);
  else if ('rulesOrder' in d) { ordering = !ordering; paintRules(); byId('rules-list').querySelector('[data-rules-order]').focus({ preventScroll: true }); }
  else if (d.rulesFile) changeRules('/api/rules/file', { what: d.rulesFile }, d.rulesFile === 'read' ? 'Done' : '');
  else if (d.ruleMove) {
    const at = Number(d.ruleMove), to = at + Number(d.by), ids = ruleBook.rules.map(r => r.id), id = ids[at];
    ids.splice(to, 0, ...ids.splice(at, 1));
    await changeRules('/api/rules/order', { ids }, 'Order changed');
    const now = ruleBook.rules.findIndex(r => r.id === id), same = [...byId('rules-list').querySelectorAll(`[data-rule-move="${now}"]`)];
    const n = same.find(x => x.dataset.by === d.by && !x.disabled) || same.find(x => !x.disabled);
    if (n) n.focus({ preventScroll: true });
  }
});
