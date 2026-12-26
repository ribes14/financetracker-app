// What Month and Year add up, with the real code of the page and without a browser: node panels.js < data.json (see test_panels.py)
const fs = require('fs'), path = require('path'), vm = require('vm');
const nothing = () => new Proxy(function () {}, { get: (t, k) => (k === Symbol.toPrimitive ? () => '' : k === Symbol.iterator ? [][Symbol.iterator] : k === 'length' ? 0 : nothing()), apply: () => nothing(), construct: () => nothing(), set: () => true });
const kept = {}, page = {
  document: nothing(), history: { state: null }, location: { search: '', hash: '' }, navigator: {}, console, performance, fetch: () => new Promise(() => {}), setTimeout: () => 0, setInterval: () => 0, clearTimeout() {}, requestAnimationFrame() {}, cancelAnimationFrame() {},
  localStorage: { getItem: (k) => (k in kept ? kept[k] : null), setItem: (k, v) => { kept[k] = String(v); }, removeItem: (k) => { delete kept[k]; } },
  ResizeObserver: class { observe() {} }, URLSearchParams, crypto, queueMicrotask, addEventListener() {}, matchMedia: () => ({ matches: true, addEventListener() {} }), Event: class {},
};
page.window = page;
vm.createContext(page);
const front = path.join(__dirname, '..', '..', 'frontend');
const code = ['app.js', 'looks.js', 'flow.js', 'forecast.js', 'review.js', 'workflow.js', 'manage.js', 'formats.js', 'rules.js', 'groups.js', 'start.js'].map(f => fs.readFileSync(path.join(front, f), 'utf8')).join('\n;\n');
vm.runInContext(`${code}
;globalThis.totals = (data, account) => {
  Object.assign(appData, data, { expenses: data.expenses.map(e => ({ ...e, date: readDate(e.date) })), incomes: data.incomes.map(e => ({ ...e, date: readDate(e.date) })) });
  storage.kind = 'database';
  state.globalAccount = account;
  const months = getMonthlyData(), cents = (v) => Math.round(v * 100);
  const out = { groups: byGroups(), budgets: cents(totalBudget()), periods: {} };
  for (const p of [...Object.keys(months), ...new Set(Object.keys(months).map(m => m.slice(0, 4)))]) {
    const cats = getCategoryBreakdown(p), nodes = spendingNodes(cats);
    const river = (open) => { riverGroup = open; return riverEnds(cats); };
    out.periods[p] = { spent: cents(sum(nodes, n => n.amount)), share: Math.round(sum(nodes, n => n.percentage)), flat: cents(sum(cats, c => c.amount)), leaves: nodes.flatMap(n => (n.group ? n.parts : [n])).length,
      river: cents(sum(river(null), r => r.value)), rivers: appData.groups.map(g => cents(sum(river(g.id), r => r.value))), ends: river(null).map(r => r.name) };
  }
  return out;
};`, page);
const { cases } = JSON.parse(fs.readFileSync(0, 'utf8'));
process.stdout.write(JSON.stringify(cases.map(c => page.totals(c.data, c.account || 'ALL'))));
