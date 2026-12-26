/**
 * Month, Year and Accounts screens, the detail sheet and the "hide amounts" switch.
 * Draws with plain SVG. Uses the globals of app.js (state, appData, formatCurrency, escapeHtml, getMonthlyData...).
 */
const el = (id) => document.getElementById(id);
const calm = window.matchMedia('(prefers-reduced-motion: reduce)');
const sum = (list, pick) => list.reduce((s, x) => s + pick(x), 0);
const ELSEWHERE = 'another bank';                     // the side of a transfer whose statement is not here yet
const signed = (v) => (v > 0 && !state.privacy ? '+' : '') + formatCurrency(v);
const monthLabel = (key, opts = { month: 'short' }) => new Date(+key.slice(0, 4), +key.slice(5, 7) - 1, 1).toLocaleDateString('en-GB', opts);
const thisMonth = () => getMonthKey(new Date());

// ---------------------------------------------------------------- icons (the ones of the categories are in looks.js)
const svgIcon = (d) => `<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.9" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${d}</svg>`;
const IN_LOOK = ['#1f9d6b', '<path d="M12 4v15M6 13l6 6 6-6"/>'];
const MOVE_LOOK = ['#7d8697', '<path d="M4 8h15l-4-4M20 16H5l4 4"/>'];
const badge = ([color, path]) => `<span class="badge-icon" style="--c:${color}">${svgIcon(path)}</span>`;

// ---------------------------------------------------------------- readable names for what the bank wrote
const PLAIN_NAMES = [
  [/^bizum enviado$/i, 'Bizum sent'], [/^bizum recibido$/i, 'Bizum received'], [/^nomina\b.*$/i, 'Salary'],
  [/^interest payment for payout.*$/i, 'Interest'], [/^transfer\. en div\.?$|^transf\. a su favor$/i, 'Transfer received'],
  [/^(?:transferencia de|incoming transfer from|transfer from) (.+?)(?: \([A-Z]{2}\d+\))?$/i, 'From $1'],
  [/^outgoing transfer for (.+?)(?: \([A-Z]{2}\d+\))?$/i, 'To $1'],
];
const titleCase = (s) => s.toLowerCase().replace(/(^|[\s\-/&(])([a-zà-ÿ])/g, (m, a, b) => a + b.toUpperCase());

function readable(text) {
  const [bank, ...rest] = String(text || '').split(' — ');
  const back = /^(Paid back|Refund) - (.+)$/.exec(bank);
  let name = (back ? back[2] : bank).trim().replace(/^www\./i, '').replace(/^[A-Z]{2,3}\* ?(?=\S)/, '').replace(/ (gmbh|ltd|inc|s\.?l\.?u?|s\.a\.u?)\.?$/i, '');
  const rule = PLAIN_NAMES.find(([re]) => re.test(name));
  if (rule) name = name.replace(rule[0], rule[1]);
  name = name.replace(/[A-ZÀ-Ý]{2}[A-ZÀ-Ý\s\-./&'*]*(?![a-zà-ÿ])/g, (m) => (name === name.toUpperCase() || m.trim().includes(' ') ? titleCase(m) : m));
  return { name, note: rest.join(' — '), back: back ? back[1] : '' };
}

// ---------------------------------------------------------------- small motion helpers
const running = new Map();
/** Calls draw(0..1) for ms, replacing whatever ran under the same key. */
function tween(key, ms, draw) {
  cancelAnimationFrame(running.get(key));
  if (calm.matches || document.hidden) { draw(1); return; }
  const start = performance.now();
  const tick = (now) => {
    const t = Math.min(1, (now - start) / ms);
    draw(1 - Math.pow(1 - t, 3));
    if (t < 1) running.set(key, requestAnimationFrame(tick));
  };
  running.set(key, requestAnimationFrame(tick));
}

function countTo(node, value) {
  const from = node.countValue || 0;
  node.countValue = value;
  tween(node.id, 650, (t) => { node.textContent = formatCurrency(t === 1 ? value : from + (value - from) * t); });
}

// ---------------------------------------------------------------- flowing line you can slide a finger along
/**
 * One line, optionally over a dashed reference line. set({main, ref, zero, onPick}) morphs from what was drawn before.
 * With `from`, everything after that point is still to come: dashed, inside the band between lo[] and hi[].
 */
function flowLine(box) {
  let data = null, drawn = null, picked = null;
  const PAD = 10;
  const clean = (a) => (a || []).map(Number);
  const size = () => ({ w: box.clientWidth, h: box.clientHeight });

  const curve = (pts) => pts.reduce((d, [x, y], i) => {
    if (!i) return `M${x.toFixed(1)},${y.toFixed(1)}`;
    const [px, py] = pts[i - 1], mid = (px + x) / 2;
    return `${d}C${mid.toFixed(1)},${py.toFixed(1)} ${mid.toFixed(1)},${y.toFixed(1)} ${x.toFixed(1)},${y.toFixed(1)}`;
  }, '');

  function range(d) {
    const all = [...d.main, ...d.ref, ...d.low, ...d.high];
    const lo = Math.min(...all, d.zero ? 0 : Infinity), hi = Math.max(...all);
    return { lo, hi: hi > lo ? hi : lo + 1 };
  }

  function draw(d) {
    const { w, h } = size();
    if (!w || !d.main.length) { box.innerHTML = ''; return; }
    const x = (i) => PAD + (i / Math.max(1, d.slots - 1)) * (w - PAD * 2);
    const y = (v) => h - 6 - ((v - d.lo) / (d.hi - d.lo)) * (h - 22);
    const main = d.main.map((v, i) => [x(i), y(v)]), ref = d.ref.map((v, i) => [x(i), y(v)]);
    const ahead = data.from !== undefined, now = ahead ? data.from : main.length - 1;
    const last = main[picked === null ? now : Math.min(picked, main.length - 1)];
    const past = main.slice(0, now + 1), line = curve(past);
    const edge = (a) => a.slice(now).map((v, i) => [x(i + now), y(v)]);
    const straight = (pts) => pts.map(([a, b]) => `${a.toFixed(1)},${b.toFixed(1)}`).join('L');
    const band = ahead ? `<path d="M${straight([...edge(d.high), ...edge(d.low).reverse()])}Z" class="fl-band"/><path d="M${straight(main.slice(now))}" class="fl-next"/>` : '';
    box.innerHTML = `<svg width="${w}" height="${h}" role="img" aria-label="${escapeHtml(data.label || '')}">
      <path d="${line}L${past[now][0].toFixed(1)},${h}L${past[0][0].toFixed(1)},${h}Z" class="fl-area"/>
      ${band}
      ${ref.length ? `<path d="${curve(ref)}" class="fl-ref"/>` : ''}
      <path d="${line}" class="fl-main"/>
      ${picked === null ? '' : `<path d="M${x(picked).toFixed(1)},0V${h}" class="fl-cursor"/>`}
      ${picked !== null && ref[picked] ? `<circle cx="${ref[picked][0]}" cy="${ref[picked][1]}" r="4" class="fl-refdot"/>` : ''}
      ${picked !== null && picked >= main.length ? '' : `<circle cx="${last[0]}" cy="${last[1]}" r="6" class="fl-dot"/>`}</svg>`;
  }

  const blend = (a, b, t) => b.map((v, i) => { const from = a.length ? a[Math.min(i, a.length - 1)] : 0; return from + (v - from) * t; });

  function pick(ev) {
    if (!data) return;
    const r = box.getBoundingClientRect();
    const i = Math.round(((ev.clientX - r.left - PAD) / (r.width - PAD * 2)) * (data.slots - 1));
    const next = Math.max(0, Math.min(data.slots - 1, i));
    if (next === picked) return;
    picked = next;
    draw(drawn);
    data.onPick(picked);
  }
  function release() {
    if (picked === null) return;
    picked = null;
    draw(drawn);
    data.onPick(null);
  }
  box.addEventListener('pointerdown', (ev) => { box.setPointerCapture(ev.pointerId); pick(ev); });
  box.addEventListener('pointermove', (ev) => { if (ev.pointerType === 'mouse' || ev.pressure > 0) pick(ev); });
  ['pointerup', 'pointercancel', 'pointerleave'].forEach(t => box.addEventListener(t, (ev) => { if (t !== 'pointerup' || ev.pointerType !== 'mouse') release(); }));
  new ResizeObserver(() => { if (drawn) draw(drawn); }).observe(box);

  return {
    set(next) {
      const main = clean(next.main), ref = clean(next.ref), low = clean(next.lo), high = clean(next.hi);
      const slots = Math.max(main.length, ref.length, next.slots || 0);
      data = { ...next, main, ref, low, high, slots };
      picked = null;
      if (!main.length) { drawn = null; box.innerHTML = ''; return; }
      const to = range(data), was = drawn || { main: [], ref: [], low: [], high: [], lo: to.lo, hi: to.hi };
      tween(box.id, 650, (t) => {
        drawn = { slots, main: blend(was.main, main, t), ref: blend(was.ref, ref, t), low: blend(was.low, low, t), high: blend(was.high, high, t), lo: was.lo + (to.lo - was.lo) * t, hi: was.hi + (to.hi - was.hi) * t };
        draw(drawn);
      });
    },
  };
}
const monthLine = flowLine(el('month-chart'));
const worthLine = flowLine(el('networth-chart'));

// ---------------------------------------------------------------- MONTH
const monthKeys = () => Object.keys(getMonthlyData()).sort();
const daysIn = (key) => new Date(+key.slice(0, 4), +key.slice(5, 7), 0).getDate();

/** Money spent up to each day of the month. A month still running stops at its last recorded day. */
function pace(key) {
  const perDay = Array(daysIn(key)).fill(0);
  let last = 0;
  for (const e of appData.expenses) {
    if (getMonthKey(e.date) !== key || !matchesAccount(e)) continue;
    perDay[e.date.getDate() - 1] += e.amount;
    last = Math.max(last, e.date.getDate());
  }
  for (const i of appData.incomes) if (getMonthKey(i.date) === key && matchesAccount(i)) last = Math.max(last, i.date.getDate());
  let total = 0;
  const line = perDay.map(v => (total += v));
  return key === thisMonth() ? line.slice(0, Math.max(1, last)) : line;
}

function renderMonth() {
  if (state.isLoading) return;
  const months = monthKeys();
  const key = state.selectedMonth || getLatestMonth();
  if (!key || !months.length) {
    el('month-title').textContent = 'No movements yet';
    el('month-note').textContent = usesNotion() ? 'Import a bank statement to start.' : 'Import a bank statement or add a movement to start.';
    ['month-spent', 'month-stats', 'month-strip', 'month-categories', 'ledger'].forEach(id => { el(id).innerHTML = ''; });      // of the example, or of an import that was undone
    monthLine.set({ main: [], ref: [] });
    return;
  }
  state.selectedMonth = key;
  const all = getMonthlyData(), at = months.indexOf(key);
  const cur = all[key] || { income: 0, expenses: 0, profit: 0, savingsRate: 0 };
  const before = at > 0 ? months[at - 1] : null;
  const now = pace(key), prev = before ? pace(before) : [];
  const running = key === thisMonth(), day = now.length;
  const name = monthLabel(key, { month: 'long' }), prevName = before ? monthLabel(before, { month: 'long' }) : '';

  el('month-title').textContent = getMonthName(key);
  el('month-prev').disabled = at <= 0;
  el('month-next').disabled = at < 0 || at >= months.length - 1;
  countTo(el('month-spent'), cur.expenses);

  let note = '', tone = 'flat';
  if (before && running && day < 3) note = `Too early to compare with ${prevName}`;
  else if (before) {
    const diff = cur.expenses - (running ? prev[Math.min(day, prev.length) - 1] : prev[prev.length - 1]);
    const than = running ? `${prevName} by day ${day}` : prevName;
    tone = diff > 0 ? 'over' : 'under';
    note = Math.abs(diff) < 1 ? `The same as ${than}` : `${formatCurrency(Math.abs(diff))} ${diff > 0 ? 'more' : 'less'} than ${than}`;
  }
  const hero = el('month-hero');
  hero.dataset.tone = tone;
  el('month-note').textContent = note;
  monthLine.set({
    main: now, ref: prev, zero: true, slots: 31, label: `Spending day by day in ${name}. ${note}`,
    onPick: (i) => {
      if (i === null) { el('month-note').textContent = note; return; }
      const mine = i < now.length ? `Day ${i + 1}: ${formatCurrency(now[i])}` : `Day ${i + 1}`;
      el('month-note').textContent = prev.length ? `${mine}, ${prevName} ${formatCurrency(prev[Math.min(i, prev.length - 1)])}` : mine;
    },
  });

  const goal = state.savingsRateTarget || 20;
  el('month-stats').innerHTML = `
    <button type="button" data-stat="income"><span>Came in</span><strong>${formatCurrency(cur.income)}</strong></button>
    <div><span>Left over</span><strong>${formatCurrency(cur.profit)}</strong></div>
    <button type="button" data-stat="goal"><span>Saved (goal ${goal}%)</span><strong>${cur.income <= 0 ? '–' : cur.savingsRate <= 0 ? 'Nothing' : cur.savingsRate.toFixed(0) + '%'}</strong></button>
    ${cur.realized ? `<p>Left over includes ${signed(cur.realized)} from selling investments. Saved does not.</p>` : ''}`;

  const top = Math.max(...months.map(m => all[m].expenses), 1);
  el('month-strip').innerHTML = months.map(m => `<button type="button" data-month="${m}" ${m === key ? 'aria-current="true"' : ''} aria-label="${getMonthName(m)}, ${formatCurrency(all[m].expenses)} spent">
    <i><b style="height:${Math.max(4, (all[m].expenses / top) * 100).toFixed(0)}%"></b></i><span>${monthLabel(m)}</span>${m.endsWith('-01') ? `<em>${m.slice(0, 4)}</em>` : ''}</button>`).join('');
  const chosen = el('month-strip').querySelector('[aria-current]');
  if (chosen) el('month-strip').scrollLeft = chosen.offsetLeft - (el('month-strip').clientWidth - chosen.clientWidth) / 2;

  drawSpending(key);
  renderLedger();
}

function goToMonth(key, from = 0) {
  if (!key || key === state.selectedMonth) return;
  const way = from || (key > state.selectedMonth ? 1 : -1);
  state.selectedMonth = key;
  state.table.shown = 40;
  refreshAllViews();
  if (!calm.matches) el('month-body').animate([{ opacity: 0, transform: `translateX(${way * 28}px)` }, { opacity: 1, transform: 'none' }], { duration: 320, easing: 'cubic-bezier(.2,.8,.2,1)' });
}
function stepMonth(by) {
  const months = monthKeys();
  goToMonth(months[months.indexOf(state.selectedMonth) + by]);
}
el('month-prev').addEventListener('click', () => stepMonth(-1));
el('month-next').addEventListener('click', () => stepMonth(1));
el('month-strip').addEventListener('click', (ev) => { const b = ev.target.closest('[data-month]'); if (b) goToMonth(b.dataset.month); });
el('month-stats').addEventListener('click', (ev) => {
  const b = ev.target.closest('[data-stat]');
  if (!b) return;
  if (b.dataset.stat === 'goal') openSavingsRateModal(); else openIncome(state.selectedMonth);
});

// swipe anywhere on the month except where sideways movement already means something
let touch = null;
el('current-month-view').addEventListener('touchstart', (ev) => {
  const free = ev.touches.length === 1 && !ev.target.closest('.flow-chart, .month-strip, .chips, .attention, input');
  touch = free ? { x: ev.touches[0].clientX, y: ev.touches[0].clientY } : null;
}, { passive: true });
el('current-month-view').addEventListener('touchend', (ev) => {
  if (!touch) return;
  const dx = ev.changedTouches[0].clientX - touch.x, dy = ev.changedTouches[0].clientY - touch.y;
  touch = null;
  if (Math.abs(dx) > 70 && Math.abs(dx) > Math.abs(dy) * 2) stepMonth(dx < 0 ? 1 : -1);
}, { passive: true });

// ---------------------------------------------------------------- category rows: every bar on the same scale, budget behind
function categoryRows(period) {
  const list = getCategoryBreakdown(period);
  if (!list.length) return '<p class="empty-state">Nothing spent.</p>';
  const isMonth = period.length === 7;
  const top = Math.max(...list.map(c => Math.max(c.amount, isMonth ? c.budget : 0)), 1);
  return list.map(c => categoryRow(c, period, top)).join('');
}
/** `of`: the group that it is shown inside of. */
function categoryRow(c, period, top, of = null) {
  const pct = (v) => `${Math.max(0, (v / top) * 100).toFixed(1)}%`;
  const budget = period.length === 7 ? c.budget : 0, over = budget > 0 ? c.amount - budget : 0;
  const status = of && c.amount < 0 ? 'More came back than you spent' : !budget ? (of ? `${Math.max(0, of.amount > 0 ? c.amount / of.amount * 100 : 0).toFixed(0)}% of ${escapeHtml(of.name)}` : `${Math.max(0, c.percentage).toFixed(0)}% of spending`)
    : over > 0 ? `<b class="is-over">${formatCurrency(over)} over</b> your ${formatCurrency(budget)}` : `${formatCurrency(-over)} left of ${formatCurrency(budget)}`;
  return `<button type="button" class="cat-row" data-category="${escapeHtml(c.name)}" data-period="${period}" style="--c:${lookOf(c.name)[0]}">
      ${badge(lookOf(c.name))}
      <span class="cat-text"><span><strong>${escapeHtml(c.name)}</strong><strong class="num">${formatCurrency(c.amount)}</strong></span>
        <span class="cat-bar"><i class="cat-budget" style="width:${pct(budget)}"></i><i class="cat-spent" style="width:${pct(over > 0 ? budget : c.amount)}"></i>${over > 0 ? `<i class="cat-over" style="left:${pct(budget)};width:${pct(over)}"></i>` : ''}</span>
        <small>${status}</small></span></button>`;
}
document.addEventListener('click', (ev) => {
  const b = ev.target.closest('.cat-row[data-category]');
  if (b) openCategory(b.dataset.category, b.dataset.period);
});

// ---------------------------------------------------------------- movements grouped by day
function dayName(date, withYear) {
  const start = (d) => new Date(d.getFullYear(), d.getMonth(), d.getDate()).getTime();
  const ago = Math.round((start(new Date()) - start(date)) / 864e5);
  if (ago === 0) return 'Today';
  if (ago === 1) return 'Yesterday';
  return date.toLocaleDateString('en-GB', { weekday: 'short', day: 'numeric', month: 'short', ...(withYear ? { year: 'numeric' } : {}) });
}

/** t: {id, type, description, category, account, amount (signed), date} */
function movementRow(t, withDate) {
  const { name, note, back } = readable(t.description);
  const look = t.type === 'income' ? IN_LOOK : t.type === 'transfer' ? MOVE_LOOK : lookOf(t.category);
  const tag = back ? (back === 'Refund' ? 'Refund' : 'Paid back') : t.type === 'expense' && t.category === 'Uncategorized' ? 'No category' : '';
  const sub = [withDate ? dayName(t.date) : '', note ? name : '', t.account].filter(Boolean).map(escapeHtml).join(' · ');
  const amount = t.type === 'transfer' ? formatCurrency(Math.abs(t.amount)) : signed(t.amount);
  const inner = `${badge(look)}<span class="mv-text"><strong>${escapeHtml(note || name)}</strong><small>${tag ? `<b>${tag}</b> · ` : ''}${sub}</small></span>
    <span class="num mv-amount ${t.type === 'transfer' ? 'is-move' : t.amount > 0 ? 'is-in' : ''}">${amount}</span>`;
  return t.id && (t.type !== 'transfer' || !usesNotion())
    ? `<button type="button" class="mv" data-edit="${escapeHtml(t.id)}" data-section="${t.type}s">${inner}</button>` : `<div class="mv">${inner}</div>`;
}

function movementList(list, limit, withYear) {
  const days = new Map();
  for (const t of list.slice(0, limit)) {
    const k = formatDateKey(t.date);
    if (!days.has(k)) days.set(k, []);
    days.get(k).push(t);
  }
  // a day cut in half by the limit still shows its full total
  const spent = {};
  for (const t of list) if (t.type === 'expense') { const k = formatDateKey(t.date); spent[k] = (spent[k] || 0) - t.amount; }
  return [...days].map(([k, rows]) => `<section class="day"><h3>${dayName(rows[0].date, withYear)}${spent[k] > 0 && days.get(k).length > 1 ? `<span class="num">${formatCurrency(spent[k])} spent</span>` : ''}</h3>
    ${rows.map(t => movementRow(t)).join('')}</section>`).join('');
}
const formatDateKey = (d) => `${d.getFullYear()}-${d.getMonth()}-${d.getDate()}`;

function renderLedger() {
  const list = getFilteredTransactions(), { shown, search, type } = state.table;
  el('txn-types').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(b.dataset.type === type)));
  el('ledger').innerHTML = (movementList(list, shown, Boolean(search)) || `<p class="empty-state">${search ? 'No movement matches your search.' : 'No movements here.'}</p>`)
    + (list.length > shown ? `<button type="button" class="btn btn-secondary btn-full" id="ledger-more">Show ${Math.min(40, list.length - shown)} more of ${list.length}</button>` : '');
}
el('txn-types').addEventListener('click', (ev) => {
  const b = ev.target.closest('[data-type]');
  if (b) { state.table.type = b.dataset.type; state.table.shown = 40; renderLedger(); }
});
el('txn-search-input').addEventListener('input', (ev) => { state.table.search = ev.target.value.trim(); state.table.shown = 40; renderLedger(); });
el('ledger').addEventListener('click', (ev) => { if (ev.target.id === 'ledger-more') { state.table.shown += 40; renderLedger(); } });

// ---------------------------------------------------------------- detail sheet
/**
 * What is open on top of the page, from the bottom up: levels of the sheet, and a form (manage.js). Each one is a step of the history of the
 * browser, so the back button of the phone closes them one by one. Closing by hand goes back the same steps.
 */
const layers = [];
let steps = 0;                      // how many of ours the history has
let goingBack = false;              // we asked it to go back, and it has not said that it did: it takes a moment, and more in a slow phone
if (history.state && history.state.layer) history.replaceState(null, '');       // the page was loaded again with something open
const catchUp = () => { while (steps < layers.length) { steps += 1; history.pushState({ layer: steps }, ''); } };
function goBack() {
  const extra = steps - layers.length;
  if (extra > 0) { steps = layers.length; goingBack = true; history.go(-extra); }
}
function openLayer(close) {
  layers.push(close);
  if (!goingBack) catchUp();
}
function closeLayers(left) {
  layers.splice(left).reverse().forEach(close => close());
  queueMicrotask(() => { if (!goingBack) goBack(); });            // several can close together: it goes back once
}
window.addEventListener('popstate', (ev) => {
  const at = (ev.state && ev.state.layer) || 0;
  if (goingBack) {                  // it was us. What was opened in the meantime stays
    goingBack = false;
    steps = at;
    goBack();
    if (!goingBack) catchUp();
    return;
  }
  const left = Math.min(at, layers.length);
  steps = left;
  layers.splice(left).reverse().forEach(close => close());
});

const sheet = {
  levels: [], back: null,           // a level: {draw, pick, name, at: where it was scrolled}
  get top() { return this.levels[this.levels.length - 1]; },
  get draw() { return this.top ? this.top.draw : null; },
};
const BEHIND = ['.top-navbar', '.app-body', '.mobile-bottom-nav'];

/** Opened from another one, it goes on top of it. `pick(key)`: what a tap on a bar does. */
function openSheet(draw, pick = null, name = '') {
  if (sheet.top) sheet.top.at = el('sheet-body').scrollTop;
  else sheet.back = document.activeElement;
  sheet.levels.push({ draw, pick, name });
  openLayer(hideLevel);
  drawSheet();
  el('sheet-body').scrollTop = 0;
  el('sheet').inert = false;
  document.body.classList.add('has-sheet');
  BEHIND.forEach(s => { document.querySelector(s).inert = true; });
  el('sheet').focus({ preventScroll: true });
}
function drawSheet() {
  if (!sheet.top) return;
  const below = sheet.levels[sheet.levels.length - 2];
  el('sheet-body').innerHTML = (below ? `<button type="button" class="text-btn sheet-up" data-sheet-up><svg width="16" height="16" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M15 5l-7 7 7 7"/></svg><span>${escapeHtml(below.name || 'Back')}</span></button>` : '') + sheet.top.draw();
}
function hideLevel() {
  sheet.levels.pop();
  if (sheet.top) {
    drawSheet();
    el('sheet-body').scrollTop = sheet.top.at || 0;
    el('sheet').focus({ preventScroll: true });
    return;
  }
  document.body.classList.remove('has-sheet');
  el('sheet').style.transform = '';
  el('sheet').inert = true;
  BEHIND.forEach(s => { document.querySelector(s).inert = false; });
  if (sheet.back && sheet.back.isConnected) sheet.back.focus({ preventScroll: true });
}
const closeSheet = () => { if (sheet.top) closeLayers(layers.length - sheet.levels.length); };
const sheetUp = () => { if (sheet.top) closeLayers(layers.length - 1); };
el('sheet-close').addEventListener('click', closeSheet);
el('sheet-veil').addEventListener('click', closeSheet);
const anyModalOpen = () => [...document.querySelectorAll('.modal-overlay')].some(m => m.style.display !== 'none');
// capture: an open form on top of the sheet takes the Escape key first
document.addEventListener('keydown', (ev) => { if (ev.key === 'Escape' && !anyModalOpen()) sheetUp(); }, true);

let drag = null;
el('sheet-grip').addEventListener('pointerdown', (ev) => { drag = ev.clientY; el('sheet-grip').setPointerCapture(ev.pointerId); el('sheet').classList.add('dragging'); });
el('sheet-grip').addEventListener('pointermove', (ev) => { if (drag !== null) el('sheet').style.transform = `translateY(${Math.max(0, ev.clientY - drag)}px)`; });
['pointerup', 'pointercancel'].forEach(t => el('sheet-grip').addEventListener(t, (ev) => {
  if (drag === null) return;
  const far = ev.clientY - drag > 90;
  drag = null;
  el('sheet').classList.remove('dragging');
  el('sheet').style.transform = '';
  if (far) closeSheet();
}));

/** items: [{key, label, value, title}]; negative values hang below the line. With `on` each bar is a switch. */
function barRow(items, selected) {
  const hi = Math.max(0, ...items.map(i => i.value)), lo = Math.min(0, ...items.map(i => i.value)), span = hi - lo || 1;
  return `<div class="bars">${items.map(i => `<button type="button" data-bar="${i.key}" ${i.key === selected ? 'aria-current="true"' : ''} ${'on' in i ? `aria-pressed="${i.on}"` : ''} aria-label="${escapeHtml(i.title)}">
    <span class="bar-value num">${escapeHtml(i.short)}</span>
    <i style="--up:${(hi / span * 100).toFixed(1)}%"><b class="${i.value < 0 ? 'neg' : ''}" style="height:${Math.max(2, Math.abs(i.value) / span * 100).toFixed(1)}%"></b></i><span>${i.label}</span></button>`).join('')}</div>`;
}
const shortMoney = (v) => (state.privacy ? '••' : Math.round(v).toLocaleString('de-DE'));

const expenseRow = (e) => ({ id: e.id, type: 'expense', description: e.expense || 'Expense', category: e.category || 'Uncategorized', account: e.account, amount: -e.amount, date: e.date });
const incomeRow = (i) => ({ id: i.id, type: 'income', description: i.income || 'Income', category: 'Income', account: i.account, amount: i.amount, date: i.date });
const newest = (a, b) => b.date - a.date;

/** The last six months up to the chosen one, or the twelve of a year. */
function periodsAround(period) {
  if (period.length === 4) return monthKeys().filter(m => m.startsWith(period));
  const months = monthKeys(), at = months.indexOf(period);
  return at < 0 ? months.slice(-6) : months.slice(Math.max(0, Math.min(at - 4, months.length - 6)), Math.max(at + 2, 6));
}

function openCategory(category, period) {
  let at = period;
  const months = periodsAround(period);
  const inPeriod = (key) => appData.expenses.filter(e => (e.category || 'Uncategorized') === category && matchesAccount(e) && getMonthKey(e.date).startsWith(key));
  const draw = () => {
    const rows = inPeriod(at).map(expenseRow).sort(newest), total = -sum(rows, r => r.amount);
    const budget = at.length === 7 ? appData.budgets[category] || 0 : 0;
    const places = {};
    for (const r of rows) {
      if (r.amount >= 0) continue;
      const { name, note } = readable(r.description), title = note || name, k = title.toLowerCase();
      places[k] = places[k] || { title, total: 0, times: 0 };
      places[k].total -= r.amount;
      places[k].times += 1;
    }
    const top = Object.values(places).sort((a, b) => b.total - a.total).slice(0, 5);
    const usual = months.filter(m => m !== at && m !== thisMonth());
    const average = usual.length ? sum(usual, m => sum(inPeriod(m), e => e.amount)) / usual.length : 0;
    return `<div class="sheet-head">${badge(lookOf(category))}<div><h2 id="sheet-title">${escapeHtml(category)}</h2><p>${at.length === 4 ? at : getMonthName(at)}</p></div></div>
      <p class="sheet-amount num">${formatCurrency(total)}</p>
      <p class="sheet-note">${budget ? (total > budget ? `<b class="is-over">${formatCurrency(total - budget)} over</b> your ${formatCurrency(budget)} budget` : `${formatCurrency(budget - total)} left of ${formatCurrency(budget)}`) + (average ? '. ' : '') : ''}${average ? `Other months here: ${formatCurrency(average)} on average` : ''}</p>
      <div class="bars-wrap" style="--c:${lookOf(category)[0]}">${barRow(months.map(m => { const v = sum(inPeriod(m), e => e.amount); return { key: m, label: monthLabel(m), value: v, short: shortMoney(v), title: `${getMonthName(m)}: ${formatCurrency(v)}` }; }), at)}</div>
      ${top.length > 1 ? `<h3 class="sheet-sub">Where you spend most</h3><ol class="places">${top.map(p => `<li><span>${escapeHtml(p.title)}${p.times > 1 ? ` <small>${p.times} times</small>` : ''}</span><strong class="num">${formatCurrency(p.total)}</strong><i style="width:${(p.total / top[0].total * 100).toFixed(0)}%;background:${lookOf(category)[0]}"></i></li>`).join('')}</ol>` : ''}
      <div class="sheet-title"><h3 class="sheet-sub">Movements</h3>${divideButton(category)}</div>${rows.map(r => movementRow(r, true)).join('') || '<p class="empty-state">Nothing spent.</p>'}`;
  };
  openSheet(draw, (key) => { at = key === at && period.length === 4 ? period : key; drawSheet(); }, category);
}

function openIncome(period) {
  openSheet(() => {
    const rows = appData.incomes.filter(i => matchesAccount(i) && getMonthKey(i.date).startsWith(period)).map(incomeRow).sort((a, b) => b.amount - a.amount);
    return `<div class="sheet-head">${badge(IN_LOOK)}<div><h2 id="sheet-title">Came in</h2><p>${getMonthName(period)}</p></div></div>
      <p class="sheet-amount num">${formatCurrency(sum(rows, r => r.amount))}</p>${rows.map(r => movementRow(r, true)).join('') || '<p class="empty-state">Nothing came in.</p>'}`;
  });
}
el('sheet-body').addEventListener('click', (ev) => { const b = ev.target.closest('[data-bar]'); if (b && sheet.top.pick) sheet.top.pick(b.dataset.bar); });
el('sheet-body').addEventListener('click', (ev) => { if (ev.target.closest('[data-sheet-up]')) sheetUp(); });

// ---------------------------------------------------------------- YEAR
const yearList = () => [...new Set(monthKeys().map(m => m.slice(0, 4)))].sort();

function renderYear() {
  if (state.isLoading) return;
  const years = yearList();
  if (!years.length) {
    el('year-title').textContent = 'No movements yet';
    ['year-kept', 'year-note', 'year-foot', 'year-bars'].forEach(id => { el(id).innerHTML = ''; });
    el('year-label').textContent = 'Here you will see each month next to the others: what came in, what went out and what you kept.';
    el('year-river').innerHTML = usesNotion() ? '<p class="empty-state">Nothing to show yet.</p>' : emptyScreen('And here, where the money of the whole year went. It fills in with your first statement.');
    return;
  }
  if (!years.includes(state.year)) state.year = years[years.length - 1];
  const year = state.year, data = getMonthlyData(year), keys = Object.keys(data).sort();
  const income = sum(keys, k => data[k].income), spent = sum(keys, k => data[k].expenses), kept = income - spent;
  el('year-title').textContent = year;
  el('year-prev').disabled = year === years[0];
  el('year-next').disabled = year === years[years.length - 1];
  el('year-hero').dataset.tone = kept >= 0 ? 'under' : 'over';
  el('year-label').textContent = kept >= 0 ? 'Kept' : 'Spent beyond what came in';
  countTo(el('year-kept'), Math.abs(kept));
  el('year-note').textContent = `${formatCurrency(income)} came in, ${formatCurrency(spent)} went out`;

  // both halves share one scale; each is only as tall as its own largest month
  const topIn = Math.max(...keys.map(k => data[k].income), 1), topOut = Math.max(...keys.map(k => data[k].expenses), 1);
  const part = (v, top) => `${Math.max(0, v / top * 100).toFixed(1)}%`;
  el('year-bars').style.setProperty('--in', topIn / (topIn + topOut));
  el('year-bars').innerHTML = Array.from({ length: 12 }, (_, i) => {
    const k = `${year}-${String(i + 1).padStart(2, '0')}`, m = data[k];
    const label = `<span>${monthLabel(k)[0]}</span>`;
    return m ? `<button type="button" data-month="${k}" aria-label="${getMonthName(k)}: ${formatCurrency(m.income)} in, ${formatCurrency(m.expenses)} out" title="${getMonthName(k)}: ${formatCurrency(m.income)} in, ${formatCurrency(m.expenses)} out">
      <i class="in"><b style="height:${part(m.income, topIn)}"></b></i><i class="out"><b style="height:${part(m.expenses, topOut)}"></b></i>${label}</button>` : `<div><i class="in"></i><i class="out"></i>${label}</div>`;
  }).join('');
  let ranked = keys.filter(k => k !== thisMonth());
  if (ranked.length < 2) ranked = keys;
  ranked.sort((a, b) => data[b].profit - data[a].profit);
  const long = (k) => monthLabel(k, { month: 'long' });
  el('year-foot').textContent = 'Above the line, what came in. Below, what went out.' + (ranked.length > 1 ? ` Best month: ${long(ranked[0])}, ${signed(data[ranked[0]].profit)}. Hardest: ${long(ranked[ranked.length - 1])}, ${signed(data[ranked[ranked.length - 1]].profit)}.` : '');
  drawRiver(year, income);
}
const stepYear = (by) => { const y = yearList(); state.year = y[y.indexOf(state.year) + by] || state.year; renderYear(); };
el('year-prev').addEventListener('click', () => stepYear(-1));
el('year-next').addEventListener('click', () => stepYear(1));
el('year-bars').addEventListener('click', (ev) => {
  const b = ev.target.closest('[data-month]');
  if (b) { state.selectedMonth = b.dataset.month; switchView('current-month'); window.scrollTo(0, 0); }
});

/** What came in on the left, where it ended up on the right; widths are proportional to the money. */
let riverYear = null;
function drawRiver(year, income) {
  const box = el('year-river'), w = box.clientWidth;
  if (!w) return;
  const cats = getCategoryBreakdown(year);
  const out = riverEnds(cats);
  const into = [{ name: 'Came in', value: income, color: IN_LOOK[0] }];
  const back = -sum(cats.filter(c => c.amount < 0), c => c.amount);
  if (back > 0) into.push({ name: 'Money back', value: back, color: '#12a0a8' });
  const gap = sum(into, i => i.value) - sum(out, o => o.value);
  if (gap > 0) out.unshift({ name: 'Kept', value: gap, color: IN_LOOK[0] });
  else if (gap < 0) into.push({ name: 'From savings', value: -gap, color: '#d2622a' });
  const total = sum(out, o => o.value);
  if (!total) { box.innerHTML = '<p class="empty-state">Nothing to show for this year.</p>'; return; }

  const left = into.filter(i => i.value > 0), wide = w > 640, k = (wide ? 380 : 330) / total, slot = 40, label = wide ? 190 : 128;
  let y = 0;
  for (const o of out) { o.h = Math.max(1.5, o.value * k); o.slot = Math.max(slot, o.h + 6); o.y = y + (o.slot - o.h) / 2; y += o.slot; }
  const height = y, x0 = 10, x1 = w - label;
  let ly = (height - total * k - (left.length - 1) * 8) / 2;
  for (const i of left) { i.y = ly; i.h = i.value * k; ly += i.h + 8; }
  // hand the left side out from top to bottom
  let src = 0, used = 0, bands = '';
  const mid = (x0 + x1) / 2;
  for (const o of out) {
    let rest = o.value, ry = o.y, shapes = '';
    while (rest > 0.005 && src < left.length) {
      const take = Math.min(rest, left[src].value - used), h = take * k, y0 = left[src].y + used * k, rh = o.h * take / o.value;
      shapes += `<path d="M${x0},${y0}C${mid},${y0} ${mid},${ry} ${x1},${ry}V${ry + rh}C${mid},${ry + rh} ${mid},${y0 + h} ${x0},${y0 + h}Z"/>`;
      ry += rh; rest -= take; used += take;
      if (left[src].value - used < 0.005) { src += 1; used = 0; }
    }
    const tap = o.category || o.group ? ` class="band is-tap${o.inside ? ' is-inside' : ''}" ${o.group ? `data-river-group="${escapeHtml(o.group)}"` : `data-river="${escapeHtml(o.category)}"`} role="button" tabindex="0" aria-label="${escapeHtml(o.name)}, ${formatCurrency(o.value)}${o.group ? '. See its categories' : ''}"` : ' class="band"';
    bands += `<g${tap} style="--c:${o.color}"><rect x="${x1 - 8}" y="${o.y + o.h / 2 - o.slot / 2}" width="${label + 8}" height="${o.slot}" fill="transparent"/><g class="stream">${shapes}</g><rect x="${x1}" y="${o.y}" width="4" height="${o.h}" rx="2" class="node"/>
      <text x="${x1 + 12}" y="${o.y + o.h / 2 - 3}">${escapeHtml(fitText(o.name, label - 14))}</text><text x="${x1 + 12}" y="${o.y + o.h / 2 + 12}" class="value">${formatCurrency(o.value)} · ${(o.value / total * 100).toFixed(0)}%</text></g>`;
  }
  const sources = left.map(i => `<rect x="${x0 - 6}" y="${i.y}" width="6" height="${i.h}" rx="3" fill="${i.color}"/>
    ${i.h > 34 ? `<text x="${x0 + 10}" y="${i.y + i.h / 2 - 3}" class="source">${i.name}</text><text x="${x0 + 10}" y="${i.y + i.h / 2 + 13}" class="value">${formatCurrency(i.value)}</text>` : ''}`).join('');
  const small = left.filter(i => i.h <= 34).map(i => `${i.name}: ${formatCurrency(i.value)}`).join(' · ');
  box.innerHTML = `<svg width="${w}" height="${height}" class="${riverYear === year ? '' : 'reveal'}" role="group" aria-label="Where the money of ${year} went">${bands}${sources}</svg>${small ? `<p class="panel-note">${small}</p>` : ''}`;
  riverYear = year;
}
const tapRiver = (ev) => {
  const g = ev.target.closest('[data-river]'), open = ev.target.closest('[data-river-group]');
  if (g) openCategory(g.dataset.river, state.year);
  else if (open) openRiver(open.dataset.riverGroup);
};
el('year-river').addEventListener('click', tapRiver);
el('year-river').addEventListener('keydown', (ev) => { if (ev.key === 'Enter' || ev.key === ' ') { ev.preventDefault(); tapRiver(ev); } });
let riverWidth = 0;
new ResizeObserver(() => {
  const w = el('year-river').clientWidth;
  if (w && w !== riverWidth && state.currentView === 'year-overview' && !state.isLoading) { riverWidth = w; renderYear(); }
}).observe(el('year-river'));

// ---------------------------------------------------------------- ACCOUNTS
const ACCOUNT_TINTS = ['#3b82d6', '#8b5cd6', '#12a0a8', '#c98a12', '#d9488b', '#2f9e64', '#e06a2c'];

/** Net worth at the end of each month, walking back from today's balances one month at a time. */
function worthHistory() {
  const { growth, months } = computeAccountGrowth();
  const change = (m) => sum(Object.values(growth), g => g[m] || 0);
  const worth = [];
  const total = (list) => sum(list, a => Math.round((Number(a.balance) || 0) * 100) / 100);
  let value = total(appData.accounts) + total(appData.archived.accounts);      // what you archived was yours then
  for (let i = months.length - 1; i >= 0; i--) { worth.unshift(value); value -= change(months[i]); }
  if (worth.length) worth[worth.length - 1] = total(appData.accounts);
  return { worth, months, change };
}

function renderAccounts() {
  if (state.isLoading) return;
  const accounts = [...appData.accounts].map(a => ({ ...a, balance: Math.round((Number(a.balance) || 0) * 100) / 100 })).sort((a, b) => b.balance - a.balance);
  const total = sum(accounts, a => a.balance);
  const { worth, months, change } = worthHistory();
  const latest = months[months.length - 1];
  const note = latest ? `${signed(change(latest))} in ${monthLabel(latest, { month: 'long' })}` : '';
  countTo(el('networth'), total);
  el('networth-note').textContent = note;
  worthLine.set({
    main: worth, ref: [], zero: false, label: `Net worth month by month. ${note}`,
    onPick: (i) => { el('networth-note').textContent = i === null ? note : `${getMonthName(months[i])}: ${formatCurrency(worth[i])} (${signed(change(months[i]))})`; },
  });

  const positive = sum(accounts.filter(a => a.balance > 0), a => a.balance) || 1;
  const tint = (a) => ACCOUNT_TINTS[appData.accounts.findIndex(x => x.id === a.id) % ACCOUNT_TINTS.length];
  el('accounts-list').innerHTML = `${placeCard()}<div class="split" aria-hidden="true">${accounts.filter(a => a.balance > 0).map(a => `<i style="flex:${a.balance / positive};background:${tint(a)}"></i>`).join('')}</div>
    ${accounts.map(a => `<button type="button" class="mv ${a.balance ? '' : 'is-empty'}" data-account="${escapeHtml(a.account)}">
      <span class="badge-icon letter" style="--c:${tint(a)}">${escapeHtml((a.account || '?')[0])}</span>
      <span class="mv-text"><strong>${escapeHtml(a.account)}</strong><small>${a.balance > 0 ? `${(a.balance / positive * 100).toFixed(0)}% of the total` : 'No balance'}</small></span>
      <span class="num mv-amount">${formatCurrency(a.balance)}</span></button>`).join('')}
    ${accounts.length || usesNotion() ? '' : emptyScreen('No accounts yet. The one of each bank appears on its own with its first statement. For cash, press New account.')}
    ${archivedList('accounts')}`;
}
el('accounts-list').addEventListener('click', (ev) => { const b = ev.target.closest('[data-account]'); if (b) openAccount(b.dataset.account); });

/** The bank of an account, unless its name already says it. */
const bankOf = (a) => { const f = appData.formats.find(x => x.key === a.bank); return f && !(a.account || '').toLowerCase().includes(f.name.toLowerCase()) ? f.name : ''; };

function openAccount(account) {
  const same = (x) => (x || '').trim() === account.trim();
  const { growth, months } = computeAccountGrowth();
  const mine = growth[account.trim()] || {}, shown = months.slice(-6);
  let at = null;
  openSheet(() => {
    const acc = appData.accounts.find(a => same(a.account)) || {};
    const rows = [
      ...appData.expenses.filter(e => same(e.account)).map(expenseRow), ...appData.incomes.filter(i => same(i.account)).map(incomeRow),
      ...appData.transfers.filter(t => same(t.from) || same(t.to)).map(t => ({ id: t.id, type: 'transfer', description: t.transaction || 'Transfer', account: same(t.to) ? `from ${t.from || ELSEWHERE}` : `to ${t.to || ELSEWHERE}`, amount: t.amount, date: t.date })),
    ].filter(r => !at || getMonthKey(r.date) === at).sort(newest);
    return `<div class="sheet-head"><div><h2 id="sheet-title">${escapeHtml(account)}</h2><p>${bankOf(acc) ? `${escapeHtml(bankOf(acc))} · ` : ''}Balance now</p></div></div>
      <p class="sheet-amount num">${formatCurrency(acc.balance)}</p>
      ${usesNotion() || !acc.id ? '' : `<button type="button" class="undo-btn" data-account-edit="${escapeHtml(acc.id)}">Edit account</button> <button type="button" class="undo-btn" data-balance-of="${escapeHtml(acc.id)}">${acc.type === 'investment' ? 'Update its value' : 'Correct the balance'}</button>`}
      ${Object.keys(mine).length ? `<h3 class="sheet-sub">Change each month</h3><div class="bars-wrap" style="--c:#3b82d6">${barRow(shown.map(m => ({ key: m, label: monthLabel(m), value: mine[m] || 0, short: shortMoney(mine[m] || 0), title: `${getMonthName(m)}: ${signed(mine[m] || 0)}` })), at)}</div>` : ''}
      <h3 class="sheet-sub">${at ? getMonthName(at) : 'Latest movements'}</h3>${rows.slice(0, 50).map(r => movementRow(r, true)).join('') || '<p class="empty-state">No movements.</p>'}
      ${rows.length > 50 ? `<p class="panel-note">Showing 50 of ${rows.length}. Tap a month above to narrow it down.</p>` : ''}`;
  }, (key) => { at = key === at ? null : key; drawSheet(); }, account);
}

// ---------------------------------------------------------------- hide amounts
function showPrivacy() {
  document.documentElement.classList.toggle('is-private', state.privacy);
  el('privacy-btn').setAttribute('aria-pressed', String(state.privacy));
  el('set-privacy').checked = state.privacy;
  el('privacy-btn').title = state.privacy ? 'Show amounts' : 'Hide amounts';
}
el('privacy-btn').addEventListener('click', () => {
  state.privacy = !state.privacy;
  localStorage.setItem('finance_privacy', state.privacy ? '1' : '0');
  showPrivacy();
  refreshAllViews();
});
showPrivacy();
el('go-forecast').addEventListener('click', () => { switchView('predictions'); window.scrollTo(0, 0); });
