/**
 * Groups of categories: Month and Year by group, the detail of a group, choosing a category, Settings, and dividing a category.
 * A movement only has a category. Everything here is worked out from it, so no total depends on the groups.
 * Uses the globals of app.js, looks.js, flow.js, workflow.js and manage.js.
 */
const hasGroups = () => !usesNotion() && appData.groups.length > 0;
const BY = 'finance_by';                            // what this device shows: 'groups' (the default when there are) or 'categories'
const byGroups = () => hasGroups() && localStorage.getItem(BY) !== 'categories';
const groupById = (id) => appData.groups.find(g => g.id === id);
const groupOf = (category) => { const c = categoryNamed(category); return (c && c.group && groupById(c.group)) || null; };
const groupLook = (g) => drawLook(g.group, g.color, g.icon);
const inPlace = (a, b) => (a.position || 0) - (b.position || 0) || a.category.localeCompare(b.category);
const membersOf = (id) => appData.categories.filter(c => (groupById(c.group) ? c.group : null) === id).sort(inPlace);
const some = (n, word) => `${n} ${word}${n === 1 ? '' : 's'}`;
const manyOf = (n) => `${n} categor${n === 1 ? 'y' : 'ies'}`;

// ---------------------------------------------------------------- spending by group
/** The breakdown of a period, with the categories of each group together. What is in no group stays as it is, at the same level. */
function spendingNodes(cats) {
  const found = new Map(), out = [];
  for (const c of cats) {
    const g = groupOf(c.name);
    if (!g) { out.push(c); continue; }
    if (!found.has(g.id)) { found.set(g.id, { group: g, name: g.group, amount: 0, percentage: 0, parts: [] }); out.push(found.get(g.id)); }
    const node = found.get(g.id);
    node.amount += c.amount;
    node.percentage += c.percentage;
    node.parts.push(c);
  }
  return out.sort((a, b) => b.amount - a.amount);
}

/**
 * The budget of a group: its own, or the sum of the ones of its categories. `limit` is what it is compared with: if some category has no
 * budget, what was spent in it is on both sides, so it neither uses the budget of the others nor hides that they went over.
 */
function groupBudget(g, parts) {
  if (g.monthlyBudget) return { budget: g.monthlyBudget, limit: g.monthlyBudget, missing: 0 };
  const members = membersOf(g.id), budget = sum(members, c => appData.budgets[c.category] || 0);
  const without = parts.filter(c => !appData.budgets[c.name]);
  return { budget, limit: budget ? budget + sum(without, c => c.amount) : 0, missing: budget ? members.filter(c => !appData.budgets[c.category]).length : 0 };
}
const budgetSays = (left, budget, missing = 0) => (left < 0 ? `<b class="is-over">${formatCurrency(-left)} over</b> ${formatCurrency(budget)}` : `${formatCurrency(left)} left of ${formatCurrency(budget)}`)
  + (missing ? ` · ${missing} without budget` : '');
/** All the budgets together. A group with its own counts once, and its categories do not count again. */
const totalBudget = () => sum(appData.groups, g => groupBudget(g, []).budget) + sum(hasGroups() ? membersOf(null) : appData.categories, c => appData.budgets[c.category] || 0);

const SHADES = [100, 66, 42, 28];
const segments = (parts) => parts.filter(c => c.amount > 0).map((c, i) => `<i style="flex:${c.amount.toFixed(2)};--shade:${SHADES[Math.min(i, SHADES.length - 1)]}%"></i>`).join('');
const openGroups = new Set();
const CHEVRON = '<svg class="chevron" width="14" height="14" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M9 5l7 7-7 7"/></svg>';

function groupRow(node, period, top) {
  const { group: g, parts, amount } = node, open = openGroups.has(g.id), id = `group-${escapeHtml(g.id)}`;
  const pct = (v) => `${Math.max(0, v / top * 100).toFixed(1)}%`;
  const { budget, limit, missing } = groupBudget(g, parts), over = budget ? amount - limit : 0;
  return `<div class="group-row"><button type="button" class="cat-row" data-group-toggle="${escapeHtml(g.id)}" aria-expanded="${open}" aria-controls="${id}" style="--c:${groupLook(g)[0]}">
      ${badge(groupLook(g))}
      <span class="cat-text"><span><strong>${escapeHtml(g.group)}${CHEVRON}</strong><strong class="num">${formatCurrency(amount)}</strong></span>
        <span class="cat-bar"><i class="cat-budget" style="width:${pct(limit)}"></i><span class="cat-parts" style="width:${pct(over > 0 ? limit : amount)}">${segments(parts)}</span>${over > 0 ? `<i class="cat-over" style="left:${pct(limit)};width:${pct(over)}"></i>` : ''}</span>
        <small>${budget ? budgetSays(-over, budget, missing) : `${Math.max(0, node.percentage).toFixed(0)}% of spending`}</small></span></button>
    <div class="group-parts" id="${id}" ${open ? '' : 'hidden'}>${parts.map(c => categoryRow(c, period, top, node)).join('')}
      <button type="button" class="text-btn group-more" data-group-open="${escapeHtml(g.id)}" data-period="${period}">See ${escapeHtml(g.group)} in detail</button></div></div>`;
}

const bySwitch = () => (hasGroups() ? ['groups', 'categories'].map(k => `<button type="button" data-by="${k}" aria-pressed="${(k === 'groups') === byGroups()}">${k === 'groups' ? 'Groups' : 'Categories'}</button>`).join('') : '');
/** "Where it went", in Month. */
function drawSpending(period) {
  el('month-by').hidden = !hasGroups();
  el('month-by').innerHTML = bySwitch();
  el('btn-edit-budgets').hidden = hasGroups();      // the switch takes its place, and it goes to the end
  const cats = byGroups() ? getCategoryBreakdown(period) : [];
  if (!cats.length) el('month-categories').innerHTML = categoryRows(period);
  else {
    const nodes = spendingNodes(cats);
    const top = Math.max(...nodes.map(n => Math.max(n.amount, n.group ? groupBudget(n.group, n.parts).limit : n.budget)), 1);
    el('month-categories').innerHTML = nodes.map(n => (n.group ? groupRow(n, period, top) : categoryRow(n, period, top))).join('');
  }
  if (hasGroups()) el('month-categories').insertAdjacentHTML('beforeend', '<button type="button" class="text-btn" data-edit-budgets>Edit budgets</button>');
}
document.addEventListener('click', (ev) => {
  const b = ev.target.closest('button');
  if (!b) return;
  const d = b.dataset;
  if (d.by) {
    localStorage.setItem(BY, d.by);
    const box = b.parentElement.id;
    if (box === 'month-by') drawSpending(state.selectedMonth); else { riverGroup = null; renderYear(); }
    el(box).querySelector(`[data-by="${d.by}"]`).focus({ preventScroll: true });
  } else if (d.groupToggle) {
    const open = b.getAttribute('aria-expanded') !== 'true', parts = b.nextElementSibling;
    if (open) openGroups.add(d.groupToggle); else openGroups.delete(d.groupToggle);
    b.setAttribute('aria-expanded', String(open));
    parts.hidden = !open;
    if (open && !calm.matches) parts.animate([{ opacity: 0, transform: 'translateY(-8px)' }, { opacity: 1, transform: 'none' }], { duration: 240, easing: 'cubic-bezier(.2,.8,.2,1)' });
  } else if (d.groupOpen) openGroup(d.groupOpen, d.period);
  else if ('editBudgets' in d) openBudgetModal();
});

// ---------------------------------------------------------------- the detail of a group
function openGroup(id, period) {
  let at = period, shown = 40;
  const months = periodsAround(period);
  const name = (groupById(id) || {}).group;
  const draw = () => {
    const g = groupById(id);
    if (!g) return '<p class="empty-state">This group no longer exists.</p>';
    const all = appData.expenses.filter(e => matchesAccount(e) && (groupOf(e.category) || {}).id === id);
    const inPeriod = (key) => all.filter(e => getMonthKey(e.date).startsWith(key));
    const byCategory = (list) => { const t = {}; for (const e of list) t[e.category] = (t[e.category] || 0) + e.amount; return t; };
    const now = byCategory(inPeriod(at)), rows = inPeriod(at).map(expenseRow).sort(newest), total = sum(Object.values(now), v => v);
    const usual = months.filter(m => m !== at && m !== thisMonth()), before = byCategory(usual.flatMap(inPeriod));
    const average = (c) => (usual.length ? (before[c] || 0) / usual.length : 0), usually = usual.length ? sum(Object.values(before), v => v) / usual.length : 0;
    const whole = at.length === 4, running = at === thisMonth();
    const names = [...new Set([...Object.keys(now), ...(whole ? [] : Object.keys(before).filter(c => average(c) >= 1))])].sort((a, b) => (now[b] || 0) - (now[a] || 0));
    const parts = names.map(c => ({ name: c, amount: now[c] || 0 })), positive = sum(parts.filter(c => c.amount > 0), c => c.amount) || 1;
    const { budget, limit, missing } = whole ? { budget: 0 } : groupBudget(g, parts), color = groupLook(g)[0];
    /** Half a month against whole ones says little: while it runs, only what already is more than usual is told as a difference. */
    const change = (c) => {
      const avg = average(c.name), diff = c.amount - avg;
      if (whole) return `${formatCurrency(avg)} a month on average`;
      if (!usual.length) return `${Math.max(0, c.amount / positive * 100).toFixed(0)}% of ${escapeHtml(g.group)}`;
      if (Math.abs(avg) < 1) return 'Not in the other months';
      if (running && diff <= 0) return `Usually ${formatCurrency(avg)}`;
      if (Math.abs(diff) < Math.max(1, Math.abs(avg) * .05)) return 'About the same as usual';
      return `<b>${formatCurrency(Math.abs(diff))} ${diff > 0 ? 'more' : 'less'}</b> than usual`;
    };
    return `<div class="sheet-head">${badge(groupLook(g))}<div><h2 id="sheet-title">${escapeHtml(g.group)}</h2><p>${whole ? at : getMonthName(at)}</p></div></div>
      <p class="sheet-amount num">${formatCurrency(total)}</p>
      <p class="sheet-note">${[budget ? budgetSays(limit - total, budget, missing) : '', usually ? `Other months here: ${formatCurrency(usually)} on average` : ''].filter(Boolean).join('. ')}</p>
      <div class="bars-wrap" style="--c:${color}">${barRow(months.map(m => { const v = sum(inPeriod(m), e => e.amount); return { key: m, label: monthLabel(m), value: v, short: shortMoney(v), title: `${getMonthName(m)}: ${formatCurrency(v)}` }; }), at)}</div>
      <h3 class="sheet-sub">By category</h3>
      <div class="split" aria-hidden="true">${parts.filter(c => c.amount > 0).map(c => `<i style="flex:${(c.amount / positive).toFixed(4)};background:${lookOf(c.name)[0]}"></i>`).join('')}</div>
      ${parts.map(c => `<button type="button" class="cat-row" data-category="${escapeHtml(c.name)}" data-period="${at}">${badge(lookOf(c.name))}<span class="cat-text is-flat"><span><strong>${escapeHtml(c.name)}</strong><strong class="num">${formatCurrency(c.amount)}</strong></span><small>${change(c)}</small></span></button>`).join('') || '<p class="empty-state">Nothing spent.</p>'}
      <button type="button" class="undo-btn sheet-edit" data-group-edit="${escapeHtml(g.id)}">Edit group</button>
      <h3 class="sheet-sub">Movements</h3>${rows.slice(0, shown).map(r => movementRow(r, true)).join('') || '<p class="empty-state">Nothing spent.</p>'}
      ${rows.length > shown ? `<p class="panel-note">Showing ${shown} of ${rows.length}. Open a category to see all of its own.</p>` : ''}`;
  };
  openSheet(draw, (key) => { at = key === at && period.length === 4 ? period : key; drawSheet(); }, name);
}

// ---------------------------------------------------------------- Year: where the river ends
let riverGroup = null;                              // the only one that is open: with all of them it could not be read
/** Only what is positive goes to the right, category by category, so that opening a group moves nothing else. */
function riverEnds(cats) {
  el('year-by').hidden = !hasGroups();
  el('year-by').innerHTML = bySwitch();
  const end = (c, inside) => ({ name: c.name, value: c.amount, color: lookOf(c.name)[0], category: c.name, inside });
  const up = cats.filter(c => c.amount > 0), nodes = byGroups() ? spendingNodes(up) : up;
  const open = nodes.find(n => n.group && n.group.id === riverGroup);
  el('year-open').hidden = !open;
  el('year-open').innerHTML = !open ? '' : `<span><strong>${escapeHtml(open.name)}</strong> by category</span><button type="button" class="undo-btn" data-group-open="${escapeHtml(open.group.id)}" data-period="${state.year}">Details</button><button type="button" class="undo-btn" data-river-close>Close</button>`;
  return nodes.flatMap(n => (!n.group ? [end(n)] : n === open ? n.parts.map(c => end(c, true)) : [{ name: n.name, value: n.amount, color: groupLook(n.group)[0], group: n.group.id }]));
}
function openRiver(id) {
  riverGroup = id;
  renderYear();
  const next = id ? el('year-open').querySelector('[data-river-close]') : el('year-river').querySelector('[data-river-group]');
  if (next) next.focus({ preventScroll: true });
}
el('year-open').addEventListener('click', (ev) => { if (ev.target.closest('[data-river-close]')) openRiver(null); });

let ruler = null;
/** A name that does not fit ends in an ellipsis: SVG does not do it. */
function fitText(text, width) {
  if (!ruler) ruler = document.createElement('canvas').getContext('2d');
  ruler.font = `600 14px ${getComputedStyle(document.body).fontFamily}`;
  if (ruler.measureText(text).width <= width) return text;
  let cut = [...text];
  while (cut.length > 1 && ruler.measureText(`${cut.join('')}…`).width > width) cut = cut.slice(0, -1);
  return `${cut.join('').trim()}…`;
}

// ---------------------------------------------------------------- choosing a category
const PICK_SEARCH = 12;                             // with more than these, there is a search
const manyToPick = (n) => n > (hasGroups() ? FEW + 1 : PICK_SEARCH);
const timesUsed = () => { const used = {}; for (const e of appData.expenses) used[e.category] = (used[e.category] || 0) + 1; return used; };

/** The ones you use most, and the others by group behind "More". attr(name) gives each button its data attributes. */
function pickerHtml(names, { chosen = '', first = '', attr, note = () => '', after = '' }) {
  const used = timesUsed();
  const list = names.filter(n => n && n !== 'Uncategorized').sort((a, b) => (b === first) - (a === first) || (used[b] || 0) - (used[a] || 0) || a.localeCompare(b));
  const near = list.filter((n, i) => i < FEW || n === chosen), far = list.filter(n => !near.includes(n));
  const pick = (n) => `<button type="button" class="pick" ${attr(n)} aria-pressed="${n === chosen}" data-pick-name="${escapeHtml(n)}" style="--c:${lookOf(n)[0]}">${badge(lookOf(n))}<span>${escapeHtml(n)}</span>${note(n)}</button>`;
  const place = (n) => categoryNamed(n) || { category: n };
  const sections = [...appData.groups.map(g => [g.group, far.filter(n => (groupOf(n) || {}).id === g.id)]), [hasGroups() ? 'Without a group' : '', far.filter(n => !groupOf(n))]].filter(([, l]) => l.length);
  return `<div class="picker"><div class="picks">${near.map(pick).join('')}${after}</div>
    ${far.length ? `<details class="pick-more"><summary>All categories</summary>${list.length > PICK_SEARCH ? '<input type="search" class="search" data-pick-search placeholder="Search" aria-label="Search a category" autocomplete="off" enterkeyhint="done">' : ''}
      ${sections.map(([title, l]) => `<div class="pick-group">${title ? `<h4>${escapeHtml(title)}</h4>` : ''}<div class="picks">${l.sort((a, b) => inPlace(place(a), place(b))).map(pick).join('')}</div></div>`).join('')}<p class="empty-state" hidden>No category with that name.</p></details>` : ''}</div>`;
}
const plainText = (s) => s.normalize('NFD').replace(/[̀-ͯ]/g, '').toLowerCase().trim();
document.addEventListener('input', (ev) => {
  if (!('pickSearch' in ev.target.dataset)) return;
  const box = ev.target.closest('.picker'), want = plainText(ev.target.value);
  let seen = 0;
  box.querySelectorAll('.pick-group').forEach(g => {
    const title = g.querySelector('h4'), whole = title && plainText(title.textContent).includes(want);
    let here = 0;
    g.querySelectorAll('[data-pick-name]').forEach(b => { b.hidden = !whole && !plainText(b.dataset.pickName).includes(want); here += b.hidden ? 0 : 1; });
    g.hidden = !here;
    seen += here;
  });
  box.querySelectorAll(':scope > .picks [data-pick-name]').forEach(b => { b.hidden = !plainText(b.dataset.pickName).includes(want); seen += b.hidden ? 0 : 1; });
  box.querySelector('.pick-more > .empty-state').hidden = seen > 0;
});
document.addEventListener('keydown', (ev) => {
  if (ev.key !== 'Enter' || !ev.target.dataset || !('pickSearch' in ev.target.dataset)) return;
  ev.preventDefault();                              // the form is not finished: the first one that is left is chosen
  const first = ev.target.value.trim() && ev.target.closest('.picker').querySelector('[data-pick-name]:not([hidden])');
  if (first && !first.closest('[hidden]')) first.click();
});

/** The same inside a form, in the place of a <select>: what is chosen is in a hidden field with this id. `value(name)`: what is kept of each one. */
function categoryField(id, names, chosen, { value = (n) => n, attrs = '', hint = '' } = {}) {
  return `<div class="pick-field"><input type="hidden" id="${id}" ${attrs} value="${escapeHtml(chosen ? value(chosen) : '')}">
    ${pickerHtml(names, { chosen, attr: n => `data-pick-value="${escapeHtml(value(n))}"` })}${hint ? `<p class="form-hint">${hint}</p>` : ''}</div>`;
}
document.addEventListener('click', (ev) => {
  const b = ev.target.closest('[data-pick-value]');
  if (!b) return;
  const box = b.closest('.pick-field'), field = box.querySelector('input[type="hidden"]'), on = b.getAttribute('aria-pressed') !== 'true';
  box.querySelectorAll('[data-pick-value]').forEach(x => x.setAttribute('aria-pressed', String(on && x === b)));
  field.value = on ? b.dataset.pickValue : '';
  field.dispatchEvent(new Event('input', { bubbles: true }));
});

// ---------------------------------------------------------------- colour and icon
/** `look` is {color, icon}, and it changes with each tap. The form reads it when it is saved. */
const lookPicker = (look, name) => `<details class="teach-more look-picker"><summary><span data-look-now>${badge(drawLook(name, look.color, look.icon))}</span>Colour and icon</summary>
  <div class="swatches" role="group" aria-label="Colour">${Object.entries(COLORS).map(([k, c]) => `<button type="button" data-look-color="${k}" aria-label="${k}" aria-pressed="${k === look.color}" style="--c:${c}"></button>`).join('')}</div>
  <div class="icon-grid" role="group" aria-label="Icon" style="--c:${COLORS[look.color]}">${['letter', ...Object.keys(ICONS)].map(k => `<button type="button" data-look-icon="${k}" aria-label="${k === 'letter' ? 'Its first letter' : k}" aria-pressed="${k === look.icon}">${svgIcon(ICONS[k] || letterIcon(name))}</button>`).join('')}</div></details>`;
byId('form-body').addEventListener('click', (ev) => {
  const b = ev.target.closest('[data-look-color], [data-look-icon]'), look = form.now && form.now.look;
  if (!b || !look) return;
  const kind = b.dataset.lookColor ? 'color' : 'icon', box = b.closest('.look-picker');
  look[kind] = b.dataset.lookColor || b.dataset.lookIcon;
  b.parentElement.querySelectorAll('button').forEach(x => x.setAttribute('aria-pressed', String(x === b)));
  box.querySelector('.icon-grid').style.setProperty('--c', COLORS[look.color]);
  const name = byId('form-body').querySelector('[data-look-name]');
  box.querySelector('[data-look-now]').innerHTML = badge(drawLook((name && name.value) || '?', look.color, look.icon));
});
byId('form-body').addEventListener('input', (ev) => {
  const look = form.now && form.now.look, now = byId('form-body').querySelector('[data-look-now]');
  if (look && now && 'lookName' in ev.target.dataset) now.innerHTML = badge(drawLook(ev.target.value || '?', look.color, look.icon));
});
const groupSelect = (id, chosen) => `<label class="field-label" for="${id}">Group</label><select id="${id}" class="form-control">${options([['', 'No group'], ...appData.groups.map(g => [g.id, g.group])], chosen || '')}</select>`;

// ---------------------------------------------------------------- Settings: the list
function drawGroups() {
  const uses = timesUsed();
  const row = (c) => `<button type="button" class="mv" data-category-edit="${escapeHtml(c.id)}">${badge(lookOf(c.category))}<span class="mv-text"><strong>${escapeHtml(c.category)}</strong><small>${some(uses[c.category] || 0, 'movement')}${appData.budgets[c.category] > 0 ? ` · ${formatCurrency(appData.budgets[c.category])}/mo` : ''}</small></span><small>Edit</small></button>`;
  const loose = membersOf(null);
  byId('categories-count').textContent = appData.categories.length || '';
  byId('categories-list').innerHTML = `${appData.groups.map(g => {
    const mine = membersOf(g.id), { budget } = groupBudget(g, []);
    return `<section class="group-box"><button type="button" class="mv" data-group-edit="${escapeHtml(g.id)}">${badge(groupLook(g))}<span class="mv-text"><strong>${escapeHtml(g.group)}</strong><small>${manyOf(mine.length)}${budget ? ` · ${formatCurrency(budget)} a month` : ''}</small></span><small>Edit</small></button>
      <div class="group-inside">${mine.map(row).join('') || '<p class="empty-state">Nothing in it yet.</p>'}</div></section>`;
  }).join('')}
    ${loose.length ? `<h3 class="sheet-sub">Without a group</h3>${loose.map(row).join('')}` : ''}
    <div class="group-actions"><button type="button" class="btn btn-secondary" data-groups-arrange>Move and sort</button><button type="button" class="btn btn-secondary" data-group-new>New group</button><button type="button" class="btn btn-secondary" id="btn-new-category">New category</button></div>${archivedList('categories')}`;
}
/** At the end of the list of categories while there are no groups. */
const startGroups = () => (appData.categories.length
  ? `<div class="group-actions"><button type="button" class="btn btn-secondary" data-group-new>New group</button>${appData.categories.length > 2 ? '<button type="button" class="btn btn-secondary" data-groups-suggest>Suggest groups</button>' : ''}</div><p class="form-hint">A group puts together categories, like Food or Transport. No movement changes.</p>`
  : '<div class="group-actions"><button type="button" class="btn btn-secondary" data-groups-suggest>Start with a first set</button></div><p class="form-hint">A few groups and categories to choose from. You see them before anything is saved.</p>');

document.addEventListener('click', (ev) => {
  const b = ev.target.closest('button');
  if (!b) return;
  const d = b.dataset;
  if (d.groupEdit) openGroupForm(d.groupEdit);
  else if ('groupNew' in d) openGroupForm();
  else if ('groupsArrange' in d) openLayout();
  else if ('groupsSuggest' in d) suggestGroups(b);
  else if (d.divide) openDivide(d.divide, b);
});

// ---------------------------------------------------------------- the form of a group
function openGroupForm(id) {
  const g = groupById(id), name = g ? g.group : '';
  const look = g ? keysOf(name, g) : { color: Object.keys(COLORS)[(appData.groups.length * 5 + 2) % 12], icon: 'letter' };
  const mine = g ? membersOf(id).map(c => c.id) : [];
  openForm({
    title: g ? 'Edit group' : 'New group', id, name, look, members: mine, ...(g ? { archive: '/api/groups/remove', archiveText: 'Remove', archived: 'Group removed' } : {}),
    draw: () => `<label class="field-label" for="group-name">Name</label>
      <input type="text" id="group-name" class="form-control" data-first data-look-name maxlength="60" autocomplete="off" value="${escapeHtml(name)}" placeholder="Transport, Food…">
      ${lookPicker(look, name || '?')}
      <p class="field-label" id="group-members">What is in it</p>
      <div class="picks" role="group" aria-labelledby="group-members">${[...appData.categories].sort((a, b) => mine.includes(b.id) - mine.includes(a.id) || a.category.localeCompare(b.category)).map(c => {
      const other = c.group && c.group !== id && groupById(c.group);
      return `<button type="button" class="pick" data-member="${escapeHtml(c.id)}" aria-pressed="${mine.includes(c.id)}" style="--c:${lookOf(c.category)[0]}">${badge(lookOf(c.category))}<span>${escapeHtml(c.category)}</span>${other ? `<small>${escapeHtml(other.group)}</small>` : ''}</button>`;
    }).join('') || '<p class="form-hint">You have no categories yet.</p>'}</div>
      <label class="field-label" for="group-budget">Monthly budget <small>Optional</small></label>
      <input type="text" inputmode="decimal" id="group-budget" class="form-control" maxlength="16" autocomplete="off" placeholder="The sum of its categories" value="${g && g.monthlyBudget ? g.monthlyBudget.toFixed(2).replace('.', ',') : ''}">
      <p class="form-hint">With its own budget, the ones of its categories are not added to it.${g ? ' If you remove the group, its categories stay as they are.' : ''}</p>`,
    save: () => ({ url: '/api/groups/save', body: { ...(g ? { id } : {}), name: byId('group-name').value, ...look, budget: byId('group-budget').value.trim() || null, categories: form.now.members } }),
    done: (r) => saved(g ? 'Group saved' : 'Group added', r),
  });
}
byId('form-body').addEventListener('click', (ev) => {
  const b = ev.target.closest('[data-member]'), f = form.now;
  if (!b || !f || !f.members) return;
  const id = b.dataset.member, on = !f.members.includes(id);
  f.members = on ? [...f.members, id] : f.members.filter(x => x !== id);
  b.setAttribute('aria-pressed', String(on));
});

// ---------------------------------------------------------------- everything in its place: to move and sort, and to go over a proposal
/** lay: {groups: [{key, id, name, color, icon, categories: [{key, id, name, color, icon}]}], loose, removed}. Nothing is saved until the end. */
let layKeys = 0;
const layItem = (x) => ({ ...x, key: `k${layKeys += 1}` });
const layCategory = (c) => { const own = appData.categories.find(x => x.id === c.id); return layItem(own ? { id: own.id, name: own.category, ...keysOf(own.category, own) } : c); };

function openLayout(start) {
  const p = start || { groups: appData.groups.map(g => ({ id: g.id, name: g.group, ...keysOf(g.group, g), categories: membersOf(g.id) })), loose: membersOf(null) };
  const lay = { groups: p.groups.map(g => layItem({ ...g, categories: g.categories.map(layCategory) })), loose: p.loose.map(layCategory), removed: [], open: null };
  const bare = ({ name, color, icon }) => ({ name, color, icon });
  const cats = (list) => list.map(c => (c.id ? { id: c.id } : bare(c)));
  openForm({
    title: !start ? 'Move and sort' : start.new ? 'A first set' : 'Suggested groups', lay, saveText: start ? 'Use this' : 'Save',
    draw: () => layoutForm(lay, start),
    save: () => ({ url: '/api/groups/arrange', body: { groups: lay.groups.map(g => ({ ...(g.id ? { id: g.id } : {}), ...bare(g), categories: cats(g.categories) })), loose: cats(lay.loose), removed: lay.removed } }),
    done: (r) => saved(start ? 'Your groups are ready' : 'Saved', r),
  });
}
async function suggestGroups(btn) {
  btn.disabled = true;
  try {
    const p = await getJson('/api/groups/suggest');
    openLayout(p);
  } catch (err) { showToast(err.message); }
  btn.disabled = false;
}

function layoutForm(lay, start) {
  const step = (key, by, off, name) => `<button type="button" class="undo-btn rule-step" data-lay-move="${key}" data-by-step="${by}" ${off ? 'disabled' : ''} aria-label="Move ${escapeHtml(name)} ${by < 0 ? 'up' : 'down'}">${by < 0 ? '↑' : '↓'}</button>`;
  const line = (x, i, n, tools, sub) => `<div class="lay-line ${lay.open === x.key ? 'is-open' : ''}"><button type="button" class="mv" data-lay-open="${x.key}" aria-expanded="${lay.open === x.key}">${badge(drawLook(x.name, x.color, x.icon))}<span class="mv-text"><strong>${escapeHtml(x.name || 'No name')}</strong>${sub ? `<small>${sub}</small>` : ''}</span>${CHEVRON}</button>
      ${lay.open === x.key ? `<div class="lay-tools">${tools}${step(x.key, -1, i === 0, x.name)}${step(x.key, 1, i === n - 1, x.name)}</div>` : ''}</div>`;
  const category = (home) => (c, i, list) => line(c, i, list.length, `<select class="form-control" data-lay-to="${c.key}" aria-label="Group of ${escapeHtml(c.name)}">${options([...lay.groups.map(g => [g.key, g.name || 'No name']), ['', 'No group']], home)}</select>${c.id ? '' : `<button type="button" class="undo-btn" data-lay-drop="${c.key}">Leave out</button>`}`);
  return `<p class="modal-desc">${!start ? 'Tap one to move it.' : start.new ? 'Tap one to move it, change its name or leave it out. You can change everything later.'
    : lay.groups.length ? 'These go together by their names. Tap one to move it or to change its name. No movement changes.' : 'No category seems to go with another one by its name. Add a group and move them to it.'}</p>
    ${lay.groups.map((g, i) => `<section class="lay-group">${line(g, i, lay.groups.length, `<input type="text" class="form-control" maxlength="60" autocomplete="off" data-lay-name="${g.key}" aria-label="Name of the group" value="${escapeHtml(g.name)}"><button type="button" class="undo-btn" data-lay-drop="${g.key}">Remove</button>`, manyOf(g.categories.length))}
      <div class="group-inside">${g.categories.map(category(g.key)).join('')}</div></section>`).join('')}
    ${lay.loose.length ? `<section class="lay-group"><h4 class="teach-title">Without a group</h4>${lay.loose.map(category('')).join('')}</section>` : ''}
    <button type="button" class="btn btn-secondary btn-full rule-new" data-lay-add>Add a group</button>`;
}
const layHome = (lay, key) => [...lay.groups.map(g => g.categories), lay.loose, lay.groups].find(l => l.some(x => x.key === key));
function redrawLayout(focus) {
  const at = byId('form-body').scrollTop;
  drawForm();
  byId('form-body').scrollTop = at;
  const n = [...byId('form-body').querySelectorAll(focus)].find(x => !x.disabled);
  if (n) { n.focus({ preventScroll: true }); n.closest('.lay-line, .rule-new').scrollIntoView({ block: 'nearest' }); }
}
byId('form-body').addEventListener('click', (ev) => {
  const lay = form.now && form.now.lay, b = ev.target.closest('button');
  if (!lay || !b || form.busy) return;
  const d = b.dataset;
  if (d.layOpen) { lay.open = lay.open === d.layOpen ? null : d.layOpen; redrawLayout(`[data-lay-open="${d.layOpen}"]`); }
  else if (d.layMove) {
    const list = layHome(lay, d.layMove), i = list.findIndex(x => x.key === d.layMove), to = i + Number(d.byStep);
    list.splice(to, 0, ...list.splice(i, 1));
    redrawLayout(to <= 0 || to >= list.length - 1 ? `[data-lay-move="${d.layMove}"]` : `[data-lay-move="${d.layMove}"][data-by-step="${d.byStep}"]`);
  } else if (d.layDrop) {
    const list = layHome(lay, d.layDrop), [x] = list.splice(list.findIndex(y => y.key === d.layDrop), 1);
    if (x.categories) { lay.loose.push(...x.categories.filter(c => c.id)); if (x.id) lay.removed.push(x.id); }
    lay.open = null;
    redrawLayout('[data-lay-open]');
  } else if ('layAdd' in d) {
    const g = layItem({ name: '', color: Object.keys(COLORS)[(lay.groups.length * 5 + 2) % 12], icon: 'letter', categories: [] });
    lay.groups.push(g);
    lay.open = g.key;
    redrawLayout(`[data-lay-name="${g.key}"]`);
  }
});
byId('form-body').addEventListener('change', (ev) => {
  const lay = form.now && form.now.lay, key = ev.target.dataset.layTo;
  if (!lay || !key) return;
  const list = layHome(lay, key), [c] = list.splice(list.findIndex(x => x.key === key), 1), home = lay.groups.find(g => g.key === ev.target.value);
  (home ? home.categories : lay.loose).push(c);
  redrawLayout(`[data-lay-to="${key}"]`);
});
byId('form-body').addEventListener('input', (ev) => {
  const lay = form.now && form.now.lay, key = ev.target.dataset.layName;
  if (!lay || !key) return;
  lay.groups.find(g => g.key === key).name = ev.target.value;
  ev.target.closest('.lay-line').querySelector('.mv-text strong').textContent = ev.target.value || 'No name';
});

// ---------------------------------------------------------------- budgets, by group
function groupBudgetInputs(input) {
  const group = (g) => `<div class="budget-input-item is-group"><label class="form-label" for="group-budget-${escapeHtml(g.id)}">${escapeHtml(g.group)}<small>The whole group</small></label>
    <div><input type="number" step="10" min="0" id="group-budget-${escapeHtml(g.id)}" class="form-control group-budget-input" data-group="${escapeHtml(g.id)}" value="${g.monthlyBudget || ''}" placeholder="${Math.round(sum(membersOf(g.id), c => appData.budgets[c.category] || 0)) || 'Sum'}"><span>€</span></div></div>`;
  const loose = membersOf(null);
  return appData.groups.map(g => `<section class="budget-group">${group(g)}${membersOf(g.id).map(c => input(c.category)).join('')}</section>`).join('')
    + (loose.length ? `<section class="budget-group"><h4 class="teach-title">Without a group</h4>${loose.map(c => input(c.category)).join('')}</section>` : '');
}
/** Only the ones that changed, in one action that can be undone. */
async function saveGroupBudgets() {
  const budgets = {};
  document.querySelectorAll('.group-budget-input').forEach(n => {
    const g = groupById(n.dataset.group), value = parseFloat(n.value) || null;
    if (g && value !== (g.monthlyBudget || null)) budgets[g.id] = value;
  });
  if (!Object.keys(budgets).length) return;
  try {
    const r = await sendChange('/api/groups/budgets', { budgets });
    if (r) showToast('Budgets saved', r.action_id);
  } catch (err) { showToast(`Not saved: ${err.message}`); }
  await reloadAll();
}

// ---------------------------------------------------------------- dividing a category
function divideButton(category) {
  const c = usesNotion() ? null : categoryNamed(category);
  return c && appData.expenses.filter(e => e.category === category).length > 1 ? `<button type="button" class="text-btn" data-divide="${escapeHtml(c.id)}">Divide</button>` : '';
}

async function openDivide(id, btn) {
  const from = [...appData.categories, ...appData.archived.categories].find(c => c.id === id);
  btn.disabled = true;
  try {
    const { shops } = await getJson(`/api/categories/shops?id=${encodeURIComponent(id)}`);
    const rows = new Map(appData.expenses.map(e => [e.id, e]));
    const list = shops.map((s, n) => ({ ...s, n, ids: s.ids.filter(i => rows.has(i)) })).filter(s => s.ids.length).map(s => ({ ...s, name: readable(rows.get(s.ids[0]).expense.split(NOTE_SEP)[0]).name }));
    divideShops({ from, rows, shops: list, chosen: new Set(), open: new Set(), query: '', shown: 30, to: '', rules: false, texts: {}, fresh: null });
  } catch (err) { showToast(err.message); }
  btn.disabled = false;
}
const chosenIn = (t, s) => s.ids.filter(i => t.chosen.has(i)).length;
const divideSum = (t) => sum([...t.chosen], i => t.rows.get(i).amount);

/** First: which ones. */
function divideShops(t) {
  openForm({
    title: `Divide ${t.from.category}`, divide: t, saveText: 'Next',
    draw: () => `<p class="modal-desc">Choose the shops that go to another category. Open one to choose only some of its movements.</p>
      ${t.shops.length > 8 ? `<input type="search" class="search" data-divide-search placeholder="Search a shop" aria-label="Search a shop" autocomplete="off" value="${escapeHtml(t.query)}">` : ''}
      <div id="divide-list">${divideList(t)}</div><p class="divide-sum" id="divide-sum" aria-live="polite">${divideSays(t)}</p>`,
    save: () => null,
    step: () => { if (t.chosen.size) divideTarget(t); else formError('Choose at least one movement.'); },
  });
}
const divideSays = (t) => (t.chosen.size ? `<strong>${some(t.chosen.size, 'movement')}</strong>, ${formatCurrency(divideSum(t))}` : 'Nothing chosen yet');
function divideList(t) {
  const want = plainText(t.query), fits = t.shops.filter(s => plainText(`${s.name} ${s.key}`).includes(want)), list = fits.slice(0, t.shown);
  const movement = (i) => { const e = t.rows.get(i); return `<label class="divide-one"><input type="checkbox" class="tick" data-divide-one="${escapeHtml(i)}" ${t.chosen.has(i) ? 'checked' : ''}><span class="mv-text"><strong>${formatDate(e.date)}</strong><small>${escapeHtml(e.expense.split(NOTE_SEP).slice(1).join(NOTE_SEP) || e.account || '')}</small></span><span class="num">${formatCurrency(e.amount)}</span></label>`; };
  return `${want && fits.length > 1 ? `<button type="button" class="text-btn" data-divide-all>Choose these ${fits.length}</button>` : ''}${list.map(s => {
    const on = chosenIn(t, s), one = s.ids.length === 1, e = t.rows.get(s.ids[0]);
    return `<div class="divide-shop"><div class="imp-line"><input type="checkbox" class="tick ${on && on < s.ids.length ? 'is-some' : ''}" data-divide-shop="${s.n}" ${on === s.ids.length ? 'checked' : ''} aria-label="${escapeHtml(s.name)}, ${some(s.ids.length, 'movement')}">
      <button type="button" class="mv" ${one ? `data-divide-tap="${s.n}"` : `data-divide-open="${s.n}" aria-expanded="${t.open.has(s.n)}"`}><span class="mv-text"><strong>${escapeHtml(s.name)}${one ? '' : CHEVRON}</strong><small>${one ? [formatDate(e.date), escapeHtml(e.expense.split(NOTE_SEP).slice(1).join(NOTE_SEP))].filter(Boolean).join(' · ') : `${some(s.ids.length, 'movement')}${on && on < s.ids.length ? `, ${on} chosen` : ''}`}</small></span><span class="num mv-amount">${formatCurrency(s.total)}</span></button></div>
      ${!one && t.open.has(s.n) ? `<div class="divide-inside">${s.ids.map(movement).join('')}</div>` : ''}</div>`;
  }).join('') || '<p class="empty-state">No shop with that name.</p>'}
    ${fits.length > t.shown ? `<button type="button" class="btn btn-secondary btn-full rule-new" data-divide-more>Show more of ${fits.length}</button>` : ''}`;
}
function redrawDivide(t, focus) {
  const at = byId('form-body').scrollTop;
  byId('divide-list').innerHTML = divideList(t);
  byId('divide-sum').innerHTML = divideSays(t);
  byId('form-body').scrollTop = at;
  formError('');
  const n = focus && byId('divide-list').querySelector(focus);
  if (n) n.focus({ preventScroll: true });
}
const chooseShop = (t, s, on) => s.ids.forEach(i => { if (on) t.chosen.add(i); else t.chosen.delete(i); });

/** Then: where they go, with what it would do, and the rules for the next ones. */
function divideTarget(t) {
  const names = appData.categories.map(c => c.category).filter(n => n !== t.from.category), whole = t.shops.filter(s => s.rule && chosenIn(t, s) === s.ids.length);
  const texts = [...new Set(whole.map(s => s.rule))], idOf = (n) => (appData.categories.find(c => c.category === n) || {}).id;
  if (!t.fresh) t.fresh = { name: '', group: t.from.group || '', look: { color: 'blue', icon: 'letter' } };
  if (!names.length) t.to = 'new';
  const f = {
    title: `Move ${some(t.chosen.size, 'movement')}`, divide: t, look: t.fresh.look, turn: 0, saveText: 'Move', cancel: () => divideShops(t),
    texts,
    draw: () => `<div class="kinds is-two" role="group" aria-label="Where do they go?"><button type="button" data-divide-to="" aria-pressed="${t.to !== 'new'}" ${names.length ? '' : 'disabled'}>One that you have</button><button type="button" data-divide-to="new" aria-pressed="${t.to === 'new'}">A new category</button></div>
      ${t.to === 'new' ? `<label class="field-label" for="divide-name">Name</label><input type="text" id="divide-name" class="form-control" data-first data-look-name maxlength="60" autocomplete="off" value="${escapeHtml(t.fresh.name)}" placeholder="Fuel, Transit…">
        ${hasGroups() ? groupSelect('divide-group', t.fresh.group) : ''}${lookPicker(t.fresh.look, t.fresh.name || '?')}`
      : `<p class="field-label">Category</p>${categoryField('divide-category', names, (appData.categories.find(c => c.id === t.to) || {}).category || '', { value: idOf })}`}
      ${texts.length ? `<label class="switch-row"><span>Do the same with the next ones</span><input type="checkbox" class="switch" id="divide-rules" ${t.rules ? 'checked' : ''}></label>
        <div id="divide-texts" ${t.rules ? '' : 'hidden'}><p class="form-hint">A rule for each one: spending whose text has these words goes there when you import it. Leave one empty to do without it.</p>${texts.map((x, i) => `<input type="text" class="form-control divide-text" data-divide-text="${i}" maxlength="200" autocomplete="off" aria-label="Words to look for" value="${escapeHtml(t.texts[x] === undefined ? x : t.texts[x])}">`).join('')}</div>` : ''}
      <div id="divide-preview" aria-live="polite"></div>`,
    body: () => ({ from: t.from.id, ids: [...t.chosen], ...(t.to === 'new' ? { new: { name: t.fresh.name, ...t.fresh.look, ...(hasGroups() && t.fresh.group ? { group: t.fresh.group } : {}) } } : { to: t.to }),
      rules: t.rules ? [...new Set(texts.map(x => (t.texts[x] === undefined ? x : t.texts[x]).trim()).filter(Boolean))] : [] }),
    save: () => ({ url: '/api/categories/move', body: f.body() }),
    done: async (r) => { await saved(`Moved ${some(t.chosen.size, 'movement')}`, r); window.checkImportAgain(); },
  };
  openForm(f);
  previewDivide(f);
}
/** The server does it without saving it, and Move waits for its answer: what is seen here is what will happen. */
let divideWait = null;
function previewDivide(f, wait = 0) {
  const t = f.divide, turn = f.turn += 1, ready = t.to === 'new' ? t.fresh.name.trim() : t.to;
  clearTimeout(divideWait);
  byId('form-save').disabled = true;
  if (!ready) { byId('divide-preview').innerHTML = '<p class="notice plain">Here you will see what changes, before saving.</p>'; return; }
  divideWait = setTimeout(async () => {
    let seen = null, problem = '';
    try { seen = await postJson('/api/categories/move', { ...f.body(), dry_run: true }); } catch (err) { problem = err.message; }
    if (turn !== f.turn || form.now !== f) return;
    if (!form.busy) byId('form-save').disabled = Boolean(problem);
    byId('divide-preview').innerHTML = problem ? `<p class="notice warn">${escapeHtml(problem)}</p>` : dividePreview(t, seen.changes);
  }, wait);
}
function dividePreview(t, changes) {
  const moved = changes.filter(c => c.section === 'expenses'), rules = changes.filter(c => c.section === 'rules').length;
  const all = appData.expenses.filter(e => e.category === t.from.category), to = moved.length ? moved[0].after.category : '';
  const line = (name, n, amount) => `<div class="teach-row"><span><strong>${escapeHtml(name)}</strong><small>${some(n, 'movement')}</small></span><span class="num"><b>${formatCurrency(amount)}</b></span></div>`;
  return `<h4 class="teach-title">How it stays</h4><div class="teach-rows">${line(t.from.category, all.length - moved.length, sum(all, e => e.amount) - divideSum(t))}${line(`${to}${appData.categories.some(c => c.category === to) ? '' : ' (new)'}`, moved.length + appData.expenses.filter(e => e.category === to).length, divideSum(t) + sum(appData.expenses.filter(e => e.category === to), e => e.amount))}</div>
    <h4 class="teach-title">What goes to ${escapeHtml(to)}</h4><div class="teach-rows">${moved.slice(0, 8).map(c => { const e = t.rows.get(c.id); return `<div class="teach-row"><span><strong>${escapeHtml(readable(e.expense).name)}</strong><small>${formatDate(e.date)}</small></span><span class="num"><b>${formatCurrency(e.amount)}</b></span></div>`; }).join('')}</div>
    <p class="form-hint">${moved.length > 8 ? `And ${moved.length - 8} more. ` : ''}${rules ? `${some(rules, 'rule')} for the next ones. ` : ''}It is one change, and you can undo it.</p>`;
}

byId('form-body').addEventListener('click', (ev) => {
  const f = form.now, t = f && f.divide, b = ev.target.closest('button');
  if (!t || !b || form.busy) return;
  const d = b.dataset, flip = (n) => { const s = t.shops.find(x => x.n === n); chooseShop(t, s, chosenIn(t, s) < s.ids.length); };
  if (d.divideOpen) { const n = Number(d.divideOpen); if (t.open.has(n)) t.open.delete(n); else t.open.add(n); redrawDivide(t, `[data-divide-open="${n}"]`); }
  else if (d.divideTap) { flip(Number(d.divideTap)); redrawDivide(t, `[data-divide-tap="${d.divideTap}"]`); }
  else if ('divideMore' in d) { t.shown += 30; redrawDivide(t, '[data-divide-more]'); }
  else if ('divideAll' in d) { const want = plainText(t.query); t.shops.filter(s => plainText(`${s.name} ${s.key}`).includes(want)).forEach(s => chooseShop(t, s, true)); redrawDivide(t, '[data-divide-all]'); }
  else if ('divideTo' in d) { t.to = d.divideTo; drawForm(); byId('form-body').querySelector(`[data-divide-to="${d.divideTo}"]`).focus({ preventScroll: true }); previewDivide(f); }
});
byId('form-body').addEventListener('change', (ev) => {
  const f = form.now, t = f && f.divide, d = ev.target.dataset;
  if (!t) return;
  if (d.divideShop) { chooseShop(t, t.shops.find(s => s.n === Number(d.divideShop)), ev.target.checked); redrawDivide(t, `[data-divide-shop="${d.divideShop}"]`); }
  else if (d.divideOne) { if (ev.target.checked) t.chosen.add(d.divideOne); else t.chosen.delete(d.divideOne); redrawDivide(t, `[data-divide-one="${CSS.escape(d.divideOne)}"]`); }
});
byId('form-body').addEventListener('input', (ev) => {
  const f = form.now, t = f && f.divide, n = ev.target;
  if (!t) return;
  if ('divideSearch' in n.dataset) { t.query = n.value; t.shown = 30; redrawDivide(t); }
  else if (n.id === 'divide-name') { t.fresh.name = n.value; previewDivide(f, 350); }
  else if (n.id === 'divide-group') { t.fresh.group = n.value; previewDivide(f); }
  else if (n.id === 'divide-category') { t.to = n.value; previewDivide(f); }
  else if (n.id === 'divide-rules') { t.rules = n.checked; byId('divide-texts').hidden = !n.checked; previewDivide(f); }
  else if (n.dataset.divideText) { t.texts[f.texts[Number(n.dataset.divideText)]] = n.value; previewDivide(f, 350); }
});
