/**
 * Predictions: your net worth so far, carried on at the pace of your last finished months.
 * Uses the globals of app.js and flow.js.
 */
const forecast = { span: 6, cuts: {}, out: new Set() };
const forecastLine = flowLine(el('forecast-chart'));

/** The header's account filter is for Month and Year; net worth always means everything. */
function withAllAccounts(fn) {
  const chosen = state.globalAccount;
  state.globalAccount = 'ALL';
  try { return fn(); } finally { state.globalAccount = chosen; }
}

/** Average of the finished months still ticked. Profit from selling investments is left out: it does not repeat. */
function forecastBase() {
  return withAllAccounts(() => {
    const monthly = getMonthlyData();
    const months = Object.keys(monthly).filter(m => m < thisMonth()).sort().slice(-6);
    const kept = (m) => monthly[m].profit - monthly[m].realized;
    let used = months.filter(m => !forecast.out.has(m));
    if (!used.length) used = months;
    const pace = used.length ? sum(used, kept) / used.length : 0;
    const spread = used.length > 1 ? Math.sqrt(sum(used, m => (kept(m) - pace) ** 2) / (used.length - 1)) : 0;
    const spent = {};
    for (const m of used) for (const c of getCategoryBreakdown(m)) spent[c.name] = (spent[c.name] || 0) + c.amount / used.length;
    const cats = Object.entries(spent).map(([name, amount]) => ({ name, amount })).filter(c => c.amount >= 5).sort((a, b) => b.amount - a.amount).slice(0, 6);
    return { months, used, kept, pace, spread, cats };
  });
}

const monthsAhead = (n) => { const d = new Date(); return getMonthKey(new Date(d.getFullYear(), d.getMonth() + n, 1)); };

/** The next round figure, or how long the money lasts when it shrinks. */
function milestone(now, rate) {
  if (rate < 0) {
    const left = now / -rate;
    return now > 0 && left < 60 ? `At this pace your money would last ${Math.max(1, Math.round(left))} month${Math.round(left) > 1 ? 's' : ''}.` : '';
  }
  const step = now < 5000 ? 1000 : now < 50000 ? 5000 : 25000;
  const goal = (Math.floor(now / step) + 1) * step, wait = Math.ceil((goal - now) / rate);
  return rate > 0 && wait <= 60 ? `At this pace you pass ${formatCurrency(goal)} around ${getMonthName(monthsAhead(wait))}.` : '';
}

function loadPredictions() {
  if (state.isLoading) return;
  const base = forecastBase();
  if (!base.used.length) {
    el('forecast-label').textContent = '';
    el('forecast-amount').textContent = '–';
    el('forecast-note').textContent = 'You need at least one finished month to see this.';
    return;
  }
  el('forecast-cuts').innerHTML = base.cats.map(c => `<label class="cut" style="--c:${lookOf(c.name)[0]}">${badge(lookOf(c.name))}
      <span class="cat-text"><span><strong>${escapeHtml(c.name)}</strong><span class="num" data-now></span></span>
      <input type="range" min="0" max="100" step="5" value="${100 - (forecast.cuts[c.name] || 0)}" data-cut="${escapeHtml(c.name)}" aria-label="${escapeHtml(c.name)}: part of today's spending"></span></label>`).join('');
  el('forecast-months').innerHTML = barRow(base.months.map(m => {
    const v = base.kept(m);
    return { key: m, label: monthLabel(m), value: v, short: shortMoney(v), on: base.used.includes(m), title: `${getMonthName(m)}: ${signed(v)}` };
  }));
  drawForecast(base);
}

function drawForecast(base = forecastBase()) {
  const { span } = forecast, { worth, months } = worthHistory();
  const saved = sum(base.cats, c => c.amount * (forecast.cuts[c.name] || 0) / 100);
  const rate = base.pace + saved, now = worth.length ? worth[worth.length - 1] : 0;
  const past = worth.slice(-6), at = past.length - 1, keys = months.slice(-6);
  const ahead = Array.from({ length: span }, (_, i) => now + rate * (i + 1));
  const wide = (i) => base.spread * Math.sqrt(i + 1);
  const end = ahead[span - 1], until = getMonthName(monthsAhead(span));

  el('forecast-hero').dataset.tone = rate >= 0 ? 'under' : 'over';
  el('forecast-span').querySelectorAll('button').forEach(b => b.setAttribute('aria-pressed', String(+b.dataset.span === span)));
  const label = `In ${until} you would have`;
  const note = `${signed(rate)} a month${base.spread ? `. Likely between ${formatCurrency(end - wide(span - 1))} and ${formatCurrency(end + wide(span - 1))}` : ''}`;
  el('forecast-label').textContent = label;
  countTo(el('forecast-amount'), end);
  el('forecast-note').textContent = note;
  el('forecast-foot').textContent = `${milestone(now, rate)}${base.spread ? ' The shaded band is how much your months differ from each other.' : ''}`.trim();
  forecastLine.set({
    main: [...past, ...ahead], ref: [], zero: false, from: at, label: `${label} ${formatCurrency(end)}. ${note}`,
    lo: [...past, ...ahead.map((v, i) => v - wide(i))], hi: [...past, ...ahead.map((v, i) => v + wide(i))],
    onPick: (i) => {
      if (i === null) el('forecast-note').textContent = note;
      else if (i < at) el('forecast-note').textContent = `${getMonthName(keys[i])}: ${formatCurrency(past[i])}`;
      else if (i === at) el('forecast-note').textContent = `Now: ${formatCurrency(now)}`;
      else { const k = i - at - 1; el('forecast-note').textContent = `${getMonthName(monthsAhead(k + 1))}: ${formatCurrency(ahead[k])}, give or take ${formatCurrency(wide(k))}`; }
    },
  });

  el('forecast-gain').textContent = saved ? `${formatCurrency(saved)} less a month. By ${until} that is ${formatCurrency(saved * span)} more.` : 'Slide a category down to see what it would add.';
  el('forecast-reset').hidden = !saved;
  el('forecast-cuts').querySelectorAll('[data-cut]').forEach(r => {
    const c = base.cats.find(x => x.name === r.dataset.cut), cut = forecast.cuts[c.name] || 0;
    r.style.setProperty('--at', `${100 - cut}%`);
    r.setAttribute('aria-valuetext', `${formatCurrency(c.amount * (1 - cut / 100))} a month`);
    r.closest('.cut').querySelector('[data-now]').innerHTML = cut ? `<s>${formatCurrency(c.amount)}</s> <strong>${formatCurrency(c.amount * (1 - cut / 100))}</strong>` : `<strong>${formatCurrency(c.amount)}</strong>`;
  });
}

el('forecast-cuts').addEventListener('input', (ev) => { forecast.cuts[ev.target.dataset.cut] = 100 - ev.target.value; drawForecast(); });
el('forecast-reset').addEventListener('click', () => { forecast.cuts = {}; loadPredictions(); });
el('forecast-span').addEventListener('click', (ev) => { const b = ev.target.closest('[data-span]'); if (b) { forecast.span = +b.dataset.span; drawForecast(); } });
el('forecast-months').addEventListener('click', (ev) => {
  const b = ev.target.closest('[data-bar]');
  if (!b) return;
  const m = b.dataset.bar, on = b.getAttribute('aria-pressed') === 'true';
  if (on && forecastBase().used.length === 1) { showToast('Keep at least one month'); return; }
  if (on) forecast.out.add(m); else forecast.out.delete(m);
  loadPredictions();
  el('forecast-months').querySelector(`[data-bar="${m}"]`).focus();
});
