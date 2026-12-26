// FT_LOGIN_GUARD: if the session expired, any API call answers 401 -> go to the login page.
(() => { const f = window.fetch.bind(window); window.fetch = async (...a) => { const r = await f(...sayWhatIsShown(a)); if (r.status === 401 && String(a[0]).startsWith('/api/')) { location.href = '/login'; } return r; }; })();

/** With each change goes what this page shows, the example or your data: in another tab it may be the other one by now (start.js). */
function sayWhatIsShown([url, options]) {
  if (!options || options.method !== 'POST' || !String(url).startsWith('/api/') || !syncState.connected || usesNotion()) return [url, options];
  return [url, { ...options, headers: { ...options.headers, 'X-Showing': isExample() ? 'example' : 'data' } }];
}

/**
 * ==============================================================================
 * FINANCETRACKER PRO - MODERN FRONT-END ENGINE
 * Comprehensive dashboard controller, visualizations, insights & data workflows
 * ==============================================================================
 */

// ------------------------------------------------------------------------------
// 1. GLOBAL STATE & CONFIGURATION
// ------------------------------------------------------------------------------
const state = {
  theme: localStorage.getItem('finance_theme') || (window.matchMedia('(prefers-color-scheme: dark)').matches ? 'dark' : 'light'),
  currentView: 'current-month',
  isLoading: true,
  globalAccount: 'ALL',
  selectedMonth: null,
  selectedYear: null,
  table: {
    search: '',
    type: 'ALL',
    shown: 40
  },
  lastSyncTime: localStorage.getItem('last_notion_sync') || null,
  parsedBankCSV: null,
  privacy: localStorage.getItem('finance_privacy') === '1',
  savingsRateTarget: parseFloat(localStorage.getItem('finance_savings_rate_target') || '20')
};

// Single source of truth for sync & connection state
const syncState = {
  connected: false,
  syncing: false,
  lastSyncTime: localStorage.getItem('last_notion_sync') || null
};

/**
 * Where the data is: 'notion' (the app has a copy to refresh) or 'database' (its own). The server says it with the data;
 * what it said last time is only used until it answers. What belongs to one of them has data-only in the page.
 */
const storage = { kind: localStorage.getItem('finance_storage'), notice: null };
const usesNotion = () => storage.kind === 'notion';
const isEmpty = () => ['incomes', 'expenses', 'transfers', 'categories', 'accounts'].every(k => !appData[k].length);

function drawStorage() {
  document.body.dataset.storage = storage.kind || '';
  const notice = document.getElementById('storage-notice');
  notice.textContent = storage.notice || '';
  notice.hidden = !storage.notice;
  // The file takes the place of everything. With its own database there is no other copy, so only an empty app offers it.
  const zip = document.getElementById('zip-panel');
  zip.hidden = !storage.kind || !(usesNotion() || (syncState.connected && isEmpty()));
}

/**
 * Updates sidebar net worth using central appData.accounts
 */
function updateSidebarNetWorth() {
  const totalNetWorth = (appData.accounts || []).reduce((sum, acc) => sum + (Number(acc.balance) || 0), 0);
  const sidebarVal = document.getElementById('sidebar-networth-val');
  if (sidebarVal) {
    sidebarVal.textContent = formatCurrency(totalNetWorth);
  }
}

// Data Store
let appData = {
  incomes: [],
  expenses: [],
  transfers: [],
  categories: [],
  groups: [],                                   // of categories: [{id, group, color, icon, monthlyBudget}], in order
  accounts: [],
  formats: [],                                  // [{key, name}]: the bank statements that the app can read
  archived: { categories: [], accounts: [] },   // put away by hand: only the app's own database has them
  setup: null,                                  // where you are in the first steps, or null if there is nothing to guide (start.js)
  budgets: {}
};

// ------------------------------------------------------------------------------
// 2. NUMBER & DATE FORMATTING UTILITIES (EUR & LOCALIZED)
// ------------------------------------------------------------------------------

/**
 * Format currency in EUR standard format (e.g. 1.234,56 €)
 */
function formatCurrency(amount) {
  if (amount === null || amount === undefined || isNaN(amount)) return '0,00\u00A0€';
  if (state.privacy) return '••••\u00A0€';
  const num = Number(amount);
  const isNegative = num < 0;
  const absFormatted = Math.abs(num).toLocaleString('de-DE', {
    minimumFractionDigits: 2,
    maximumFractionDigits: 2
  });
  return (isNegative ? '-' : '') + absFormatted + '\u00A0€';
}

/**
 * Format date localized (e.g. 03 oct 2026)
 */
function formatDate(date) {
  if (!date) return '';
  const d = new Date(date);
  if (isNaN(d.getTime())) return '';
  return d.toLocaleDateString('en-GB', {
    day: '2-digit',
    month: 'short',
    year: 'numeric'
  });
}

/**
 * Format date for short inputs (YYYY-MM-DD)
 */
function formatDateISO(date) {
  if (!date) return '';
  const d = new Date(date);
  if (isNaN(d.getTime())) return '';
  return d.toISOString().split('T')[0];
}

/**
 * Get Month Key from Date (YYYY-MM)
 */
function getMonthKey(date) {
  if (!date) return '';
  const d = new Date(date);
  if (isNaN(d.getTime())) return '';
  const y = d.getFullYear();
  const m = String(d.getMonth() + 1).padStart(2, '0');
  return `${y}-${m}`;
}

/**
 * Format Month Key to Human Name (e.g. "October 2026")
 */
function getMonthName(monthKey) {
  if (!monthKey) return '';
  const [y, m] = monthKey.split('-');
  if (!y || !m) return monthKey;
  const d = new Date(parseInt(y, 10), parseInt(m, 10) - 1, 1);
  return d.toLocaleDateString('en-GB', { month: 'long', year: 'numeric' });
}

function cleanNotionLink(text) {
  if (!text) return '';
  let str = String(text).trim().replace(/^"/, '').replace(/"$/, '');
  const urlIndex = str.indexOf('https://');
  if (urlIndex > 0) str = str.substring(0, urlIndex).trim();
  return str;
}

/**
 * Escape HTML special characters for safe injection
 */
function escapeHtml(text) {
  if (text === null || text === undefined) return '';
  return String(text)
    .replace(/&/g, '&amp;')
    .replace(/</g, '&lt;')
    .replace(/>/g, '&gt;')
    .replace(/"/g, '&quot;')
    .replace(/'/g, '&#039;');
}

// ------------------------------------------------------------------------------
// 3. THEME
// ------------------------------------------------------------------------------
function initTheme() {
  document.documentElement.setAttribute('data-theme', state.theme);
  const themeBtn = document.getElementById('theme-toggle-btn');
  if (themeBtn) {
    themeBtn.addEventListener('click', toggleTheme);
  }
}

function toggleTheme() {
  state.theme = state.theme === 'dark' ? 'light' : 'dark';
  document.documentElement.setAttribute('data-theme', state.theme);
  localStorage.setItem('finance_theme', state.theme);
}

// ------------------------------------------------------------------------------
// 4. DATA ENGINE & STATISTICAL AGGREGATORS
// ------------------------------------------------------------------------------

/**
 * Filter items by global account selection
 */
function matchesAccount(item) {
  if (!state.globalAccount || state.globalAccount === 'ALL') return true;
  const acc = (item.account || item.from || item.to || '').trim().toLowerCase();
  return acc === state.globalAccount.toLowerCase();
}

/**
 * Aggregates monthly totals (income, expenses, profit, savingsRate)
 */
const isRealizedResult = (text) => /^Realized (gain|loss) - /.test(text || '');

function getMonthlyData(targetYear = null) {
  const monthly = {};
  const realized = {};   // profit/loss of investment sales: part of the net result, not of the savings rate

  // Incomes
  appData.incomes.forEach(inc => {
    if (!matchesAccount(inc)) return;
    const key = getMonthKey(inc.date);
    if (targetYear && !key.startsWith(targetYear)) return;
    if (!monthly[key]) monthly[key] = { income: 0, expenses: 0, profit: 0, savingsRate: 0 };
    monthly[key].income += inc.amount;
    if (isRealizedResult(inc.income)) (realized[key] = realized[key] || { gain: 0, loss: 0 }).gain += inc.amount;
  });

  // Expenses
  appData.expenses.forEach(exp => {
    if (!matchesAccount(exp)) return;
    const key = getMonthKey(exp.date);
    if (targetYear && !key.startsWith(targetYear)) return;
    if (!monthly[key]) monthly[key] = { income: 0, expenses: 0, profit: 0, savingsRate: 0 };
    monthly[key].expenses += exp.amount;
    if (isRealizedResult(exp.expense)) (realized[key] = realized[key] || { gain: 0, loss: 0 }).loss += exp.amount;
  });

  // Calculate profits & savings rates
  Object.keys(monthly).forEach(k => {
    const item = monthly[k];
    item.profit = item.income - item.expenses;
    const r = realized[k] || { gain: 0, loss: 0 };
    item.realized = r.gain - r.loss;
    const regularIncome = item.income - r.gain;
    item.savingsRate = regularIncome > 0 ? ((item.profit - item.realized) / regularIncome) * 100 : 0;
  });

  return monthly;
}

/**
 * Determine the latest month with available transaction data
 */
function getLatestMonth() {
  const monthly = getMonthlyData();
  const keys = Object.keys(monthly).sort();
  return keys.length > 0 ? keys[keys.length - 1] : null;
}

/**
 * Spending by category for a period: 'YYYY-MM' or 'YYYY'
 */
function getCategoryBreakdown(monthKey = null) {
  const catTotals = {};

  appData.expenses.forEach(exp => {
    if (monthKey && !getMonthKey(exp.date).startsWith(monthKey)) return;
    if (!matchesAccount(exp)) return;
    const cat = exp.category || 'Uncategorized';
    catTotals[cat] = (catTotals[cat] || 0) + exp.amount;
  });

  const total = Object.values(catTotals).reduce((a, b) => a + b, 0);

  return Object.entries(catTotals)
    .map(([name, amount]) => {
      const budget = appData.budgets[name] || 0;
      const usage = budget > 0 ? (amount / budget) * 100 : 0;
      const pct = total > 0 ? (amount / total) * 100 : 0;
      return { name, amount, budget, usage, percentage: pct };
    })
    .sort((a, b) => b.amount - a.amount);
}

// ------------------------------------------------------------------------------
// 9. BUDGETS & SAVINGS GOAL
// ------------------------------------------------------------------------------
function openBudgetModal() {
  const modal = document.getElementById('budget-modal');
  const list = document.getElementById('budget-inputs-list');
  if (!modal || !list) return;

  const allCategories = appData.categories.map(c => c.category).filter(Boolean);
  // Unique category set. With its own database, a category that is only in old movements is an archived one
  const catSet = new Set(allCategories);
  if (usesNotion()) appData.expenses.forEach(e => { if (e.category) catSet.add(e.category); });

  const input = (cat) => {
    const curBudget = appData.budgets[cat] || 0;
    return `
      <div class="budget-input-item">
        <label class="form-label" style="flex: 1;">${escapeHtml(cat)}</label>
        <div style="display: flex; align-items: center; gap: 6px;">
          <input type="number" step="10" min="0" value="${curBudget}" class="form-control budget-edit-input" data-cat="${escapeHtml(cat)}" aria-label="Budget for ${escapeHtml(cat)}" style="width: 120px; text-align: right;">
          <span style="font-weight: 600;">€</span>
        </div>
      </div>
    `;
  };
  list.innerHTML = hasGroups() ? groupBudgetInputs(input) : Array.from(catSet).sort().map(input).join('');

  modal.style.display = 'flex';
}

function saveBudgetsFromModal() {
  const inputs = document.querySelectorAll('.budget-edit-input');
  inputs.forEach(inp => {
    const cat = inp.getAttribute('data-cat');
    const val = parseFloat(inp.value) || 0;
    appData.budgets[cat] = val;
  });

  const done = saveSettings({ budgets: appData.budgets });
  if (hasGroups()) done.then(saveGroupBudgets);
  closeBudgetModal();
  refreshAllViews();
}

function closeBudgetModal() {
  const modal = document.getElementById('budget-modal');
  if (modal) modal.style.display = 'none';
}

function openSavingsRateModal() {
  const modal = document.getElementById('savings-rate-modal');
  const input = document.getElementById('savings-target-input');
  if (!modal) return;
  if (input) {
    input.value = state.savingsRateTarget || 20;
  }
  modal.style.display = 'flex';
  if (input) {
    input.focus();
    input.select();
  }
}

function closeSavingsRateModal() {
  const modal = document.getElementById('savings-rate-modal');
  if (modal) modal.style.display = 'none';
}

function saveSavingsRateModal() {
  const input = document.getElementById('savings-target-input');
  if (!input) return;
  let val = parseFloat(input.value);
  if (isNaN(val) || val <= 0) val = 1;
  if (val > 100) val = 100;
  state.savingsRateTarget = Math.round(val);
  saveSettings({ savings_target: state.savingsRateTarget });
  closeSavingsRateModal();
  refreshAllViews();
}

// ------------------------------------------------------------------------------
// 11. MOVEMENTS: FILTER & EXPORT (drawn by flow.js)
// ------------------------------------------------------------------------------
/** Movements of the selected month, newest first. A search looks through every month. */
function getFilteredTransactions() {
  const month = state.table.search ? '' : (state.selectedMonth || getLatestMonth() || '');
  const txns = [];

  // Incomes
  if (state.table.type === 'ALL' || state.table.type === 'income') {
    appData.incomes.forEach(inc => {
      if (!getMonthKey(inc.date).startsWith(month)) return;
      if (!matchesAccount(inc)) return;
      txns.push({
        id: inc.id,
        type: 'income',
        description: inc.income || 'Income',
        category: 'Income',
        account: inc.account || 'Account',
        amount: inc.amount,
        grossAmount: inc.grossAmount,
        withholdingTax: inc.withholdingTax,
        date: new Date(inc.date)
      });
    });
  }

  // Expenses
  if (state.table.type === 'ALL' || state.table.type === 'expense') {
    appData.expenses.forEach(exp => {
      if (!getMonthKey(exp.date).startsWith(month)) return;
      if (!matchesAccount(exp)) return;
      txns.push({
        id: exp.id,
        type: 'expense',
        description: exp.expense || 'Expense',
        category: exp.category || 'Uncategorized',
        account: exp.account || 'Account',
        amount: -exp.amount,
        date: new Date(exp.date)
      });
    });
  }

  // Transfers
  if (state.table.type === 'ALL' || state.table.type === 'transfer') {
    appData.transfers.forEach(trn => {
      if (!getMonthKey(trn.date).startsWith(month)) return;
      if (!matchesAccount(trn)) return;
      txns.push({
        id: trn.id,
        type: 'transfer',
        description: trn.transaction || 'Transfer',
        category: 'Transfer',
        account: usesNotion() ? `${trn.from || 'Account'} → ${trn.to || 'Account'}` : `${trn.from || ELSEWHERE} → ${trn.to || ELSEWHERE}`,
        amount: trn.amount,
        date: new Date(trn.date)
      });
    });
  }

  // Search Filter
  let filtered = txns;
  if (state.table.search) {
    const q = state.table.search.toLowerCase();
    filtered = filtered.filter(t =>
      t.description.toLowerCase().includes(q) ||
      t.account.toLowerCase().includes(q) ||
      t.category.toLowerCase().includes(q)
    );
  }

  filtered.sort((a, b) => b.date - a.date);
  return filtered;
}

function exportCurrentTransactionsToCSV() {
  const txns = getFilteredTransactions();
  if (txns.length === 0) {
    alert('No transactions to export.');
    return;
  }

  const headers = ['Date', 'Description', 'Category', 'Account', 'Type', 'Amount (EUR)'];
  const rows = txns.map(t => [
    formatDateISO(t.date),
    `"${t.description.replace(/"/g, '""')}"`,
    `"${t.category.replace(/"/g, '""')}"`,
    `"${t.account.replace(/"/g, '""')}"`,
    t.type,
    t.amount.toFixed(2)
  ]);

  const csvContent = '\uFEFF' + [headers.join(','), ...rows.map(r => r.join(','))].join('\n');
  const blob = new Blob([csvContent], { type: 'text/csv;charset=utf-8;' });
  const url = URL.createObjectURL(blob);
  const a = document.createElement('a');
  a.href = url;
  a.download = `transactions_${state.table.search ? 'search' : state.selectedMonth || 'export'}.csv`;
  document.body.appendChild(a);
  a.click();
  document.body.removeChild(a);
  URL.revokeObjectURL(url);
}

// ------------------------------------------------------------------------------
// 14. ACCOUNTS & GROWTH BY MONTH
// ------------------------------------------------------------------------------
function computeAccountGrowth() {
  const knownAccounts = new Set([...appData.accounts, ...appData.archived.accounts].map(a => (a.account || '').trim()).filter(Boolean));
  const growthByAccount = {};
  const allMonths = new Set();

  const ensure = acc => {
    if (!acc || !knownAccounts.has(acc)) return false;
    if (!growthByAccount[acc]) growthByAccount[acc] = {};
    return true;
  };

  appData.incomes.forEach(inc => {
    const m = getMonthKey(inc.date);
    const a = (inc.account || '').trim();
    if (ensure(a)) {
      allMonths.add(m);
      growthByAccount[a][m] = (growthByAccount[a][m] || 0) + inc.amount;
    }
  });

  appData.expenses.forEach(exp => {
    const m = getMonthKey(exp.date);
    const a = (exp.account || '').trim();
    if (ensure(a)) {
      allMonths.add(m);
      growthByAccount[a][m] = (growthByAccount[a][m] || 0) - exp.amount;
    }
  });

  appData.transfers.forEach(trn => {
    const m = getMonthKey(trn.date);
    const from = (trn.from || '').trim();
    const to = (trn.to || '').trim();
    if (ensure(from)) {
      allMonths.add(m);
      growthByAccount[from][m] = (growthByAccount[from][m] || 0) - trn.amount;
    }
    if (ensure(to)) {
      allMonths.add(m);
      growthByAccount[to][m] = (growthByAccount[to][m] || 0) + trn.amount;
    }
  });

  return {
    growth: growthByAccount,
    months: Array.from(allMonths).sort()
  };
}

// ------------------------------------------------------------------------------
// 16. NOTION SYNC, BANK STATEMENTS & ZIP RESTORE
// ------------------------------------------------------------------------------
function setupUploadsAndSync() {
  // ---------------------------------------------------------------------------
  // SECTION 1: NOTION DIRECT SYNC
  // ---------------------------------------------------------------------------
  const syncBtn = document.getElementById('sync-notion-btn');
  const quickSyncBtn = document.getElementById('btn-quick-sync');
  const syncStatus = document.getElementById('sync-status');
  const headerIndicator = document.getElementById('header-sync-indicator');

  const executeSync = async () => {
    if (syncBtn) syncBtn.disabled = true;
    if (headerIndicator) headerIndicator.classList.add('syncing');
    if (syncStatus) {
      syncStatus.textContent = 'Contacting Notion databases... Please wait.';
      syncStatus.className = 'upload-status loading';
    }

    try {
      syncState.syncing = true;
      updateSyncUI();

      const res = await fetch('/api/sync-notion', { method: 'POST' });
      if (!res.ok) {
        const err = await res.json();
        throw new Error(err.error || 'Notion sync failed');
      }
      const result = await res.json();
      
      const now = new Date();
      const syncTs = result.last_synced || (now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) + ' on ' + now.toLocaleDateString());
      syncState.connected = true;
      syncState.syncing = false;
      syncState.lastSyncTime = syncTs;
      state.lastSyncTime = syncTs;
      localStorage.setItem('last_notion_sync', syncTs);
      updateSyncUI();

      if (syncStatus) {
        syncStatus.textContent = `✓ Synced: ${result.data.incomes} incomes, ${result.data.expenses} expenses, ${result.data.transfers} transfers.`;
        syncStatus.className = 'upload-status success';
      }

      await loadDataFromBackend();

      setTimeout(() => {
        if (syncStatus) syncStatus.textContent = '';
      }, 5000);

    } catch (err) {
      console.error('Sync error:', err);
      syncState.syncing = false;
      updateSyncUI();
      if (syncStatus) {
        syncStatus.textContent = `✗ Sync failed: ${err.message}`;
        syncStatus.className = 'upload-status error';
      }
    } finally {
      if (syncBtn) syncBtn.disabled = false;
    }
  };

  if (syncBtn) syncBtn.addEventListener('click', executeSync);
  if (quickSyncBtn) quickSyncBtn.addEventListener('click', executeSync);
  if (headerIndicator) headerIndicator.addEventListener('click', () => usesNotion() ? executeSync() : reloadAll());

  // ---------------------------------------------------------------------------
  // SECTION 2: BANK STATEMENTS - the server parses, classifies and de-duplicates;
  // the browser only lets you review and correct before anything is saved.
  // ---------------------------------------------------------------------------
  const fileInput = document.getElementById('bank-csv-file');
  const browseBankBtn = document.getElementById('btn-browse-bank-csv');
  const dropZone = document.getElementById('bank-drop-zone');
  const uploadBankBtn = document.getElementById('upload-bank-btn');
  const cancelImportBtn = document.getElementById('import-cancel-btn');
  const bankCsvStatus = document.getElementById('bank-csv-status');
  const bankSyncStatus = document.getElementById('bank-sync-status');
  const reviewBox = document.getElementById('import-review');
  const showDupsBox = document.getElementById('import-show-dups');

  let importPlan = null;
  const imp = { overrides: {}, skip: new Set(), includeDups: new Set(), repairs: new Set(), open: new Set(), moving: new Set(), balances: {} };

  const KIND_LABEL = { expense: 'Expense', income: 'Income', refund: 'Money back', transfer: 'Transfer' };
  const CONF_TEXT = { matched: 'Found in both statements.', rule: 'Sorted by your naming rule.', check: 'The app is not sure about this one.' };
  /** Why the app says that it is this. If you change it, it is you who says it. */
  const whyText = (e0) => {
    const said = imp.overrides[e0.id] || {};
    if (['kind', 'from', 'to', 'category'].some(k => said[k] !== undefined && said[k] !== e0[k])) return 'You said it.';
    return [e0.conf === 'check' ? CONF_TEXT.check : '', ...(e0.why || [CONF_TEXT[e0.conf === 'check' ? '' : e0.conf] || ''])].filter(Boolean).join(' ');
  };
  const ruleButton = (e0) => (usesNotion() || e0.trade || !isFresh(e0) || e0.conf === 'matched' || unanswered(e0) ? '' : `<button type="button" class="text-btn q-skip" data-rule-of="${e0.id}">Make a rule</button>`);

  if (browseBankBtn && fileInput) {
    browseBankBtn.addEventListener('click', (e) => { e.preventDefault(); e.stopPropagation(); fileInput.click(); });
  }
  if (dropZone) {
    dropZone.addEventListener('dragover', (e) => { e.preventDefault(); dropZone.classList.add('drag-over'); });
    dropZone.addEventListener('dragleave', (e) => { if (!dropZone.contains(e.relatedTarget)) dropZone.classList.remove('drag-over'); });
    dropZone.addEventListener('drop', (e) => {
      e.preventDefault();
      dropZone.classList.remove('drag-over');
      if (e.dataTransfer && e.dataTransfer.files.length) previewBankFiles(Array.from(e.dataTransfer.files));
    });
  }
  if (fileInput) {
    fileInput.addEventListener('change', (e) => {
      if (e.target.files.length) previewBankFiles(Array.from(e.target.files));
      fileInput.value = '';
    });
  }

  function setBankStatus(msg, cls) {
    if (bankCsvStatus) { bankCsvStatus.textContent = msg; bankCsvStatus.className = 'upload-status ' + (cls || ''); }
  }

  async function loadReview(files, keep) {
    // `files` may be empty: the server keeps statements shared earlier on a "shelf" and analyses all of them together.
    setBankStatus(files.length ? `${usesNotion() ? 'Refreshing from Notion and analysing' : 'Analysing'} ${files.length} file(s)…` : 'Analysing the statements you shared…', 'loading');
    if (bankSyncStatus) bankSyncStatus.textContent = '';
    const fd = new FormData();
    files.forEach(f => fd.append('files', f));
    try {
      const res = await fetch('/api/import/preview', { method: 'POST', body: fd });
      const plan = await res.json();
      if (!res.ok || !plan.success) throw new Error(plan.message || 'Analysis failed');
      showPlan(plan, keep);
    } catch (err) {
      setBankStatus('✗ ' + err.message, 'error');
    }
  }

  /** `keep`: the same files analysed again. What you had answered stays, in the movements that are still the same. */
  function showPlan(plan, keep) {
    const was = new Map((keep && importPlan ? importPlan.entries : []).map(e => [e.id, e.status]));
    const same = new Set(plan.entries.filter(e => was.get(e.id) === e.status).map(e => e.id));
    const still = (ids) => new Set([...ids].filter(id => same.has(id)));
    const unticked = keep && importPlan ? (importPlan.repairs || []).map(r => r.entry_id).filter(id => !imp.repairs.has(id)) : [];
    importPlan = plan;
    imp.overrides = Object.fromEntries(Object.entries(imp.overrides).filter(([id]) => same.has(id)));
    imp.skip = still(imp.skip); imp.includeDups = still(imp.includeDups); imp.open = still(imp.open); imp.moving = new Set();
    answered = null;
    imp.repairs = new Set((plan.repairs || []).map(r => r.entry_id).filter(id => !(same.has(id) && unticked.includes(id))));
    if (showDupsBox) showDupsBox.checked = false;
    setBankStatus(plan.warning || '', plan.warning ? 'error' : '');
    renderImportPlan();
    const first = (plan.unknown || []).find(f => !later.has(f.id));
    if (first && !form.now && !sheet.draw && state.currentView === 'upload') teachFile(first);
    if (nothingToSay(plan)) {
      reviewBox.classList.add('is-direct');
      document.getElementById('import-title').textContent = 'Adding your money';
      uploadBankBtn.click();
    }
  }

  /** The first statement goes straight in, if the app has no doubt and no warning: what matters is to see your money. It can be undone. */
  const nothingToSay = (plan, but = false) => isNew() && !isExample() && !usesNotion() && plan.summary.new > 0 && !uploadBankBtn.disabled && !plan.warning
    && !['errors', 'unknown', 'unassigned', 'own', 'gaps', ...(but ? [] : ['who'])].some(k => (plan[k] || []).length) && !Object.keys(plan.foreign || {}).length && !plan.files.some(f => (f.notes || []).length);

  function closePlan() {
    importPlan = null;
    reviewBox.classList.remove('is-direct', 'is-one-question');
    imp.balances = {};
    reviewBox.style.display = 'none';
    drawImportHero(null);
  }

  async function previewBankFiles(files) {
    if (files.length) await loadReview(files);      // what is not a CSV comes back with what to do instead
  }

  async function unstageFile(id) {
    try {
      const res = await fetch('/api/import/unstage', { method: 'POST', headers: { 'Content-Type': 'application/json' }, body: JSON.stringify({ id }) });
      const r = await res.json();
      if (r.empty) { closePlan(); setBankStatus('No statements waiting.'); }
      else showPlan(r);
    } catch (err) { setBankStatus('✗ ' + err.message, 'error'); }
  }

  /** An account was changed somewhere else: what it says now (its cards, its bank) can answer something here. */
  window.checkImportAgain = () => { if (importPlan) loadReview([], true); };

  // ---- which account each file is of. The server only leaves the ones that it cannot know
  const isLost = (f) => (importPlan.unassigned || []).includes(f.file);
  const formatName = (key) => (appData.formats.find(x => x.key === key) || {}).name || '';
  function fileCard(f) {
    const about = [f.file, f.from && `${shortDate(f.from)} to ${shortDate(f.to)}`, `${f.rows} row${f.rows === 1 ? '' : 's'}`, f.iban && `account ending in ${f.iban}`].filter(Boolean).join(' · ');
    return `<article class="q-card" data-file="${f.id}">
      <div class="q-head"><div><strong>${escapeHtml(formatName(f.format))} statement</strong><span class="q-meta">${escapeHtml(about)}</span></div></div>
      <p class="q-hint">${isLost(f) ? 'Nothing in the file says for sure which account it is of. Its movements appear when you choose.' : f.options.length ? 'Changing the account checks again what you already have and the balance.' : ''}</p>
      <div class="q-buttons">${f.options.filter(o => !o.archived).map(o => `<button type="button" class="q-btn ${o.account === f.account ? 'on' : ''}" data-assign="${f.id}" data-account="${escapeHtml(o.id)}" aria-pressed="${o.account === f.account}">${escapeHtml(o.account)}</button>`).join('')}
        ${f.options.length ? `<button type="button" class="q-btn" data-assign-new="${f.id}">New account…</button>` : ''}</div>
      ${f.layout ? `<button type="button" class="text-btn q-skip" data-teach="${f.id}">Change how this file is read</button>` : ''}
      ${isLost(f) ? '' : `<button type="button" class="text-btn q-skip" data-move="${f.id}">Leave it in ${escapeHtml(f.account)}</button>`}
    </article>`;
  }
  // ---- files of a bank that the app does not know yet
  const teachFile = (f) => teachBank({ file: f.id, fileName: f.file, like: f.like, layout: f.layout }, () => loadReview([], true));
  const teachCard = (f) => `<article class="q-card"><div class="q-head"><div><strong>${escapeHtml(f.file)}</strong><span class="q-meta">${f.rows} row${f.rows === 1 ? '' : 's'}</span></div></div>
      <p class="q-hint">The app does not know the files of this bank. Say once what each column is, and it remembers it.</p>
      <div class="q-buttons"><button type="button" class="q-btn on" data-teach="${f.id}">Set it up</button><button type="button" class="q-btn" data-unstage="${f.id}">Remove the file</button></div></article>`;

  async function assignFile(id, account) {
    reviewBox.querySelectorAll('#import-accounts button').forEach(b => { b.disabled = true; });
    try {
      showPlan(await postJson('/api/import/assign', { id, account }), true);
    } catch (err) { showToast(err.message); if (importPlan) renderImportPlan(); }
  }

  // Opened from the Android share sheet (or something was shared earlier and not imported yet): show the review.
  (async () => {
    const q = new URLSearchParams(location.search);
    if (q.get('share_error')) setBankStatus('✗ ' + q.get('share_error'), 'error');
    let count = 0;
    try { count = (await (await fetch('/api/import/staged')).json()).count || 0; } catch (e) { /* offline */ }
    if (count > 0 && (q.has('staged') || location.hash === '#upload')) loadReview([]);
    if (q.has('staged') || q.has('share_error')) history.replaceState(null, '', location.pathname + '#upload');
  })();

  // One that only looks like a movement you have (same_as) is yours to decide. If you say it is another, it is like any new one.
  const isFresh = (e) => e.status === 'new' || Boolean(e.same_as && imp.includeDups.has(e.id));
  const reachable = (account) => usesNotion() || account === '?' || (importPlan.accounts || []).includes(account);
  const effective = (e) => Object.assign({}, e, imp.overrides[e.id] || {});
  const sideName = (account) => (account === '?' ? ELSEWHERE : account || '?');
  const accountOptions = (selected, placeholder) =>
    `<option value="">${placeholder}</option>${usesNotion() ? '' : `<option value="?"${selected === '?' ? ' selected' : ''}>Another bank, not here yet</option>`}` + (importPlan.accounts || []).map(a =>
      `<option value="${escapeHtml(a)}"${a === selected ? ' selected' : ''}>${escapeHtml(a)}</option>`).join('');

  const unanswered = (e0) => !!(e0.ask && e0.needs_input && !(imp.overrides[e0.id] || {}).kind);
  const missingCategory = (e0) => { const e = effective(e0); return e.kind === 'refund' && !e.category && (usesNotion() || (imp.overrides[e0.id] || {}).kind === 'refund') && (importPlan.categories || []).length > 0; };

  function categoryPicker(e0) {
    const e = effective(e0);
    if (e0.trade || !isFresh(e0) || !['expense', 'refund'].includes(e.kind) || unanswered(e0)) return '';
    if (manyToPick((importPlan.categories || []).length)) return cardPicks(e0);
    const suggested = e0.category && e.category === e0.category;
    return `<div class="cat-pick"><select data-id="${e0.id}" data-field="category" aria-label="Category" class="${missingCategory(e0) ? 'is-missing' : ''}">
      <option value="">${e.kind === 'refund' ? 'Back to category…' : 'Category…'}</option>${(importPlan.categories || []).map(c =>
      `<option value="${escapeHtml(c)}"${c === e.category ? ' selected' : ''}>${escapeHtml(c)}</option>`).join('')}</select>${suggested ? ' <span class="cat-hint">suggested</span>' : ''}</div>`;
  }

  const cardPicks = (e0) => {
    const e = effective(e0);
    if (e0.trade || !['expense', 'refund'].includes(e.kind) || unanswered(e0)) return '';
    return `${e.kind === 'refund' ? '<p class="deck-ask">Which spending does it take off?</p>' : ''}${categoryPicks(importPlan.categories || [], e.category, e0.category || e0.split_category, n => `data-act="category" data-category="${escapeHtml(n)}" data-id="${e0.id}"`)}`;
  };

  // Rows that cannot be imported without an answer. Decided from the plan, not from the answer, so cards stay put.
  const isQuestion = (e0) => isFresh(e0) && (e0.needs_input || (usesNotion() && e0.kind === 'refund' && !e0.category));
  // Spending the app knows nothing about (a new shop), and what somebody paid you: an answer is useful, never required.
  const isUnexplained = (e0) => isFresh(e0) && !isQuestion(e0) && !e0.trade && ((e0.kind === 'expense' && !e0.category) || (e0.ask && !e0.rule && e0.kind === 'income' && !usesNotion()));
  const isUnresolved = (e0) => {
    const e = effective(e0);
    return costMissing(e0) || unanswered(e0) || missingCategory(e0) || (e.kind === 'transfer' && (!e.from || !e.to || e.from === e.to || !reachable(e.from) || !reachable(e.to)));
  };

  function cardHtml(e0) {
    const e = effective(e0), ov = imp.overrides[e0.id] || {}, skipped = imp.skip.has(e0.id);
    const required = isQuestion(e0);
    const out = e.kind === 'expense' || (e.kind === 'transfer' && e.from === (e0.sources[0] || {}).bank);
    let body = '';
    if (skipped) body = '';
    else if (e0.trade) body = tradeHtml(e0);
    else if (e0.ask) body = `<div class="q-buttons">
        <button type="button" class="q-btn ${ov.kind === 'refund' ? 'on' : ''}" data-act="answer" data-kind="refund" data-id="${e0.id}">They paid me back</button>
        <button type="button" class="q-btn ${ov.kind === 'income' ? 'on' : ''}" data-act="answer" data-kind="income" data-id="${e0.id}">It is income</button></div>
        ${e0.hint && !ov.kind ? `<p class="q-hint">Could be ${escapeHtml(e0.hint)}</p>` : ''}
        ${cardPicks(e0)}
        ${e0.person && ov.kind ? `<label class="remember"><input type="checkbox" data-id="${e0.id}" data-field="remember" ${ov.remember ? 'checked' : ''}> always for ${escapeHtml(e0.person)}</label>` : ''}`;
    else if (e.kind === 'transfer') body = sideButtons(e0) || `<p class="q-hint">Which accounts did this move between?</p>${routeCell(e0)}`;
    else body = cardPicks(e0);
    const note = skipped || e0.trade || e.kind === 'transfer' || (required && isUnresolved(e0)) ? ''
      : `<input type="text" class="q-note" maxlength="80" data-id="${e0.id}" data-field="note" value="${escapeHtml(ov.note || '')}" placeholder="Add a note: dinner, gift…" aria-label="Note">`;
    const sided = !e0.trade && e.kind === 'transfer' && sideButtons(e0);
    const notes = (e0.notes || []).filter(n => !sided || !n.startsWith('pick the ')).map(n => `<div class="row-note">${escapeHtml(n)}</div>`).join('');
    return `<article data-card="${e0.id}" class="q-card ${skipped ? 'is-skipped' : required && !isUnresolved(e0) ? 'is-done' : ''}">
      <div class="q-head"><div><strong>${escapeHtml(e0.person || readable(e0.description).name)}</strong>
        <span class="q-meta">${formatDate(new Date(e0.date))} · ${escapeHtml(e.account || (e0.sources[0] || {}).bank || '')}${e0.person ? ' · ' + escapeHtml(e0.description) : ''}</span></div>
        <span class="q-amount ${out ? '' : 'is-in'}">${out ? '-' : '+'}${formatCurrency(e0.amount)}</span></div>
      ${usesNotion() || skipped || !(e0.why || []).length ? '' : `<p class="row-note">${escapeHtml(whyText(e0))}</p>`}${notes}${body}${note}${skipped ? '' : ruleButton(e0)}
      <button type="button" class="text-btn q-skip" data-act="skip" data-id="${e0.id}">${skipped ? 'Include it again' : "Don't import this one"}</button>
    </article>`;
  }

  /** The bank's row next to the movement it looks like. Saying nothing means that they are the same one. */
  function sameHtml(e0) {
    const s = e0.same_as, other = imp.includeDups.has(e0.id);
    const plus = ['income', 'refund'].includes(e0.kind) || (e0.kind === 'transfer' && e0.to === (e0.sources[0] || {}).bank);
    return `<article class="q-card">
      <div class="q-head"><div><strong>${escapeHtml(readable(e0.description).name)}</strong><span class="q-meta">${shortDate(e0.date)} · ${escapeHtml((e0.sources[0] || {}).bank || '')}</span></div>
        <span class="q-amount ${plus ? 'is-in' : ''}">${plus ? '+' : '-'}${formatCurrency(e0.amount)}</span></div>
      <p class="q-hint">${s.typed ? 'You added' : 'You already have'} <strong>${escapeHtml(s.note || readable(s.text).name)}</strong>, ${shortDate(s.date)}, ${escapeHtml(s.account)}</p>
      <div class="q-buttons"><button type="button" class="q-btn ${other ? '' : 'on'}" data-act="same" data-id="${e0.id}" data-kind="same" aria-pressed="${!other}">It is the same</button>
        <button type="button" class="q-btn ${other ? 'on' : ''}" data-act="same" data-id="${e0.id}" data-kind="other" aria-pressed="${other}">It is another one</button></div>
    </article>`;
  }

  /** A transfer of which one side is sure: only the other one is asked, with a tap. */
  function sideButtons(e0) {
    const bank = (e0.sources[0] || {}).bank, side = e0.from === bank && !e0.to ? 'to' : e0.to === bank && !e0.from ? 'from' : '';
    const list = (importPlan.accounts || []).filter(a => a !== bank && !/ - Wallet$/.test(a) && (appData.accounts.find(x => x.account === a) || {}).type !== 'investment');      // money gets there by buying
    if (usesNotion() || !side || list.length > 6) return '';
    const now = effective(e0)[side], button = (value, label) => `<button type="button" class="q-btn ${now === value ? 'on' : ''}" data-act="side" data-id="${e0.id}" data-kind="${side}" data-account="${escapeHtml(value)}" aria-pressed="${now === value}">${label}</button>`;
    return `<p class="q-hint">${side === 'to' ? 'This went to another account of yours. Which one?' : 'This came from another account of yours. Which one?'}</p>
      <div class="q-buttons is-many">${list.map(a => button(a, escapeHtml(a))).join('')}${button('?', 'Another bank, not here yet')}</div>
      ${now === '?' ? '<p class="row-note">It waits for the statement of that bank, and counts as neither spending nor income.</p>' : ''}`;
  }

  function routeCell(e0) {
    const e = effective(e0);
    if (e.kind !== 'transfer') return categoryPicker(e0);
    if (e0.trade) return '';
    return `<div class="route-edit"><select data-id="${e0.id}" data-field="from">${accountOptions(e.from, 'from…')}</select> →
      <select data-id="${e0.id}" data-field="to">${accountOptions(e.to, 'to…')}</select>
      <label class="remember"><input type="checkbox" data-id="${e0.id}" data-field="remember" ${(imp.overrides[e0.id] || {}).remember ? 'checked' : ''}> remember</label></div>`;
  }

  const costMissing = (e0) => {
    if (!e0.trade || e0.trade.role !== 'sale' || e0.trade.cost !== null) return false;
    const c = (imp.overrides[e0.id] || {}).cost;
    return c === undefined || c === '' || !(Number(c) >= 0);
  };

  function tradeHtml(e0) {
    const t = e0.trade;
    if (!t || t.role !== 'sale') return '';
    const typed = (imp.overrides[e0.id] || {}).cost;
    const cost = t.cost !== null ? t.cost : (costMissing(e0) ? null : Number(typed));
    const gain = cost === null ? null : t.proceeds - cost;
    const input = t.cost === null && isFresh(e0)
      ? ` <label>What you paid for them <input type="number" min="0" step="0.01" class="cost-input" data-id="${e0.id}" data-field="cost" value="${escapeHtml(String(typed || ''))}"> €</label>${costMissing(e0) && !usesNotion() ? ` <button type="button" class="text-btn" data-act="no-cost" data-id="${e0.id}">I do not know: count no profit</button>` : ''}` : '';
    return `<div class="trade-detail">${t.shares} shares · sold ${formatCurrency(t.proceeds)}${cost === null ? '' : ` · cost ${formatCurrency(cost)} · <strong class="${gain >= 0 ? 'positive' : 'negative'}">${gain >= 0 ? 'gain +' : 'loss '}${formatCurrency(gain)}</strong>`}${t.fee ? ` · fee ${formatCurrency(t.fee)} (separate expense)` : ''}${input}</div>`;
  }

  /** One line per movement; tapping it opens what can be changed. */
  function importRowHtml(e0) {
    const e = effective(e0), isDup = !isFresh(e0);
    const included = isDup ? imp.includeDups.has(e0.id) : !imp.skip.has(e0.id);
    const unresolved = included && !isDup && isUnresolved(e0), open = imp.open.has(e0.id) || unresolved;
    const { name } = readable(e0.description);
    const move = e.kind === 'transfer', plus = ['income', 'refund'].includes(e.kind);
    const look = move ? MOVE_LOOK : e.kind === 'income' ? IN_LOOK : lookOf(e.category);
    const what = e0.trade ? (e0.trade.role === 'sale' ? 'Sale' : e.kind === 'income' ? 'Gain' : 'Loss')
      : move ? `${sideName(e.from)} → ${sideName(e.to)}` : e.kind === 'income' ? 'Income' : `${e.kind === 'refund' ? 'Money back, ' : ''}${e.category || 'No category'}`;
    const kinds = ['income', 'refund'].includes(e0.kind) ? ['income', 'refund', 'transfer'] : ['expense', 'income', 'transfer'];
    const notes = (e0.notes || []).map(n => `<p class="row-note">${escapeHtml(n)}</p>`).join('');
    const why = whyText(e0);
    return `<div class="imp-row ${included ? '' : 'is-skipped'}">
      <div class="imp-line"><input type="checkbox" class="tick" data-id="${e0.id}" data-field="include" ${included ? 'checked' : ''} aria-label="Import ${escapeHtml(name)}">
        <button type="button" class="mv" data-act="open" data-id="${e0.id}" aria-expanded="${open}">${badge(look)}<span class="mv-text"><strong>${escapeHtml(e0.person || name)}</strong><small>${shortDate(e0.date)} · ${escapeHtml(what)}</small></span>
          <span class="num mv-amount ${move ? 'is-move' : plus ? 'is-in' : ''}">${move ? '' : plus ? '+' : '-'}${formatCurrency(e0.amount)}</span></button></div>
      ${tradeHtml(e0)}${notes}
      ${open ? `<div class="imp-edit"><p>${escapeHtml(e0.description)}${e.account ? ` · ${escapeHtml(e.account)}` : ''}${isDup ? '. You already have it.' : why ? `. ${escapeHtml(why)}` : ''}</p>
        ${e0.trade || isDup ? '' : `<label>Type<select data-id="${e0.id}" data-field="kind">${unanswered(e0) ? '<option value="" selected>Choose…</option>' : ''}${kinds.map(k => `<option value="${k}"${k === e.kind && !unanswered(e0) ? ' selected' : ''}>${KIND_LABEL[k]}</option>`).join('')}</select></label>`}${isDup ? '' : routeCell(e0)}${ruleButton(e0)}</div>` : ''}</div>`;
  }

  // ---- the same request as Import, but the server only says what it would do
  const dryRunBtn = document.getElementById('import-dry-run-btn'), dryRunBox = document.getElementById('import-dry-run');
  let dryRunTurn = 0;
  /** An answer that changed makes the last simulation (or one still on its way) wrong. */
  function closeDryRun() { dryRunTurn += 1; dryRunBox.hidden = true; dryRunBox.innerHTML = ''; }

  const DRY_VERB = { create: 'New', update: 'Changed', archive: 'Archived', restore: 'Restored' };
  function dryRunRow(c) {
    const m = c.after || c.before, move = c.section === 'transfers';
    const amount = c.section === 'expenses' ? -m.amount : m.amount;
    const look = move ? MOVE_LOOK : c.section === 'incomes' ? IN_LOOK : lookOf(m.category);
    const what = move ? `${m.from || ELSEWHERE} → ${m.to || ELSEWHERE}` : [m.account, m.category].filter(Boolean).join(' · ');
    return `<div class="mv">${badge(look)}<span class="mv-text"><strong>${escapeHtml(readable(m.description).name)}</strong><small>${DRY_VERB[c.action]} · ${shortDate(m.date)} · ${escapeHtml(what)}</small></span>
      <span class="num mv-amount ${move ? 'is-move' : amount > 0 ? 'is-in' : ''}">${move ? formatCurrency(m.amount) : signed(amount)}</span></div>`;
  }

  dryRunBtn.addEventListener('click', async () => {
    closeDryRun();
    const turn = dryRunTurn;
    dryRunBtn.disabled = true;
    try {
      const r = await postJson('/api/import/commit', { ...importRequest(), dry_run: true });
      if (turn !== dryRunTurn) return;
      const n = r.summary, old = (r.retired || []).filter(x => x.error);
      dryRunBox.innerHTML = `<header class="panel-head"><h2>What would change</h2><span class="step-count">${n.create} new${n.archive ? `, ${n.archive} archived` : ''}</span></header>
        <p class="panel-note">Nothing has been saved yet.</p>${old.map(x => `<p class="notice warn">${escapeHtml(x.error)}</p>`).join('')}${r.changes.map(dryRunRow).join('')}`;
      dryRunBox.hidden = false;
      dryRunBox.scrollIntoView({ block: 'start', behavior: calm.matches ? 'auto' : 'smooth' });
    } catch (err) {
      if (turn === dryRunTurn) showToast(err.message);
    } finally {
      if (importPlan) updateImportButton();
    }
  });

  const importRequest = () => ({
    batch_id: importPlan.batch_id, overrides: imp.overrides,
    skip: Array.from(imp.skip), include_duplicates: Array.from(imp.includeDups), repairs: Array.from(imp.repairs),
    ...((importPlan.openings || []).length ? { balances: openingAnswers(importPlan, imp.balances) } : {})
  });

  function renderImportPlan() {
    closeDryRun();
    const p = importPlan, held = document.activeElement, was = held && reviewBox.contains(held) ? { ...held.dataset } : null;
    const settled = new Set(p.entries.filter(e => isQuestion(e) && !isUnresolved(e)).map(e => e.id));
    reviewBox.style.display = 'block';
    document.getElementById('import-files').innerHTML = p.files.map(f =>
      `<span class="file-chip"><strong>${escapeHtml(f.bank)}</strong>${isLost(f) ? ' <em>which account?</em>' : ''}${f.options && (f.options.length || f.layout) && f.account && !isLost(f) ? `<button type="button" class="chip-move" data-move="${f.id}" aria-expanded="${imp.moving.has(f.id)}" aria-label="Change the account of ${escapeHtml(f.file)}${f.layout ? ', or how it is read' : ''}">Change</button>` : ''} · ${f.rows} rows${f.from ? `, ${shortDate(f.from)} to ${shortDate(f.to)}` : ''}${f.ignored ? ` · <em>${f.ignored} ignored</em>` : ''}
        ${f.of ? '' : `<button type="button" class="chip-x" data-unstage="${f.id}" aria-label="Remove this file">×</button>`}</span>`).join('');
    const s = p.summary, same = p.entries.filter(e => e.same_as && e.status === 'duplicate');
    const strange = p.unknown || [];
    document.getElementById('import-teach-box').style.display = strange.length ? '' : 'none';
    document.getElementById('import-teach-count').textContent = strange.length;
    document.getElementById('import-teach').innerHTML = strange.map(teachCard).join('');
    const lost = p.files.filter(isLost), foreign = Object.entries(p.foreign || {});
    const asked = p.files.filter(f => isLost(f) || imp.moving.has(f.id));
    document.getElementById('import-accounts-box').style.display = asked.length ? '' : 'none';
    document.getElementById('import-accounts-count').textContent = lost.length ? `${lost.length} left` : '';
    document.getElementById('import-accounts').innerHTML = asked.map(fileCard).join('');
    document.getElementById('import-summary').innerHTML = s.new || same.length || lost.length || foreign.length || strange.length || !p.files.length
      ? '' : '<p class="notice ok">Everything in these files is already in your dashboard. Nothing to import.</p>';
    document.getElementById('import-dup-count').textContent = s.duplicates - same.length;

    const own = p.own || [], put1 = (id, html, count) => {
      document.getElementById(`${id}-box`).style.display = html ? '' : 'none';
      document.getElementById(id).innerHTML = html;
      if (count !== undefined) document.getElementById(`${id}-count`).textContent = count;
    };
    document.querySelector('#import-own-box h2').textContent = own.length ? 'Is this your own money?' : 'Already recognised';
    put1('import-own', ownCards(p) + joinedCards(p), own.length ? 'optional' : '');
    put1('import-who', own.length ? '' : whoCard(p));                // the sure question goes first
    if (!document.getElementById('import-openings').contains(held)) put1('import-openings', openingRows(p, imp.balances));
    const checked = (p.reconcile || []).filter(r => !r.first && !(r.basis === 'cost' && appData.accounts.some(a => a.account === r.account && a.initialAmount)));       // an account with the value that you wrote is not at its cost
    document.getElementById('import-reconcile').innerHTML = checked.length ? '<header class="panel-head"><h2>Balance check</h2></header>' + checked.map(r => {
      const unknown = r.projected === null || r.projected === undefined;
      const ok = !unknown && Math.abs(r.diff) < 0.01;
      const flag = unknown ? `<span class="recon-flag muted">dashboard balance unknown${usesNotion() ? ' - press Sync Now first' : ''}</span>`
        : ok ? '<span class="recon-flag">✓ matches</span>' : `<span class="recon-flag">⚠ differs by ${formatCurrency(r.diff)}</span>`;
      return `<div class="recon-row ${unknown ? '' : ok ? 'ok' : 'off'}"><strong>${escapeHtml(r.account)}</strong>
        ${r.basis === 'cost' ? 'cost of what you still own' : 'bank says'} ${formatCurrency(r.bank_balance)} (${r.bank_date})${unknown ? '' : ` · dashboard after import ${formatCurrency(r.projected)}`} ${flag}</div>`;
    }).join('') : '';

    const looked = new Set(p.entries.filter(e => e.conf === 'check').map(e => e.id));           // those are already in "Worth a look"
    const halves = (p.repairs || []).filter(r => r.half && !looked.has(r.entry_id)), old = (p.repairs || []).filter(r => !r.half);
    document.getElementById('import-repairs').innerHTML = (halves.length ? `<header class="panel-head"><h2>Transfers that are now complete</h2></header><p class="panel-note">You already had the half of the other bank. They stay as one transfer between your accounts.</p>${halves.map(r =>
      `<div class="recon-row ok"><strong>${formatCurrency(r.amount)}</strong> ${shortDate(r.date)}, ${escapeHtml(readable(r.transfer).name)}</div>`).join('')}` : '')
      + (old.length ? '<header class="panel-head"><h2>Fix old records</h2></header>' + old.map(r =>
      `<label class="repair-row"><input type="checkbox" data-repair="${r.entry_id}" ${imp.repairs.has(r.entry_id) ? 'checked' : ''}>
       ${r.typed ? `Put the whole transfer in the place of “${escapeHtml(r.transfer || '')}” (${formatCurrency(r.amount)}, ${r.date}), the half that you added by hand.`
    : `Retire the old transfer “${escapeHtml(r.transfer || '')}” (${formatCurrency(r.amount)}, ${r.date}) - it has no origin account - and replace it with the correct row below.`}</label>`).join('') : '');

    const ign = document.getElementById('import-ignored');
    if ((p.ignored || []).length) {
      ign.style.display = 'block';
      ign.querySelector('summary').textContent = `${p.ignored.length} row(s) were not imported (click to see why)`;
      document.getElementById('import-ignored-list').innerHTML = p.ignored.map(i => `<li>${escapeHtml(i.file)} row ${i.row}: ${escapeHtml(i.reason)}</li>`).join('');
    } else { ign.style.display = 'none'; }

    const failed = (p.errors || []).map(x => `<p class="notice warn"><strong>${escapeHtml(x.file)}:</strong> ${escapeHtml(x.error)} <button type="button" class="text-btn" data-unstage="${x.id}">Remove this file</button></p>`).join('');
    document.getElementById('import-gaps').innerHTML = failed + p.files.flatMap(f => (f.notes || []).map(n =>
      `<p class="notice warn"><strong>${escapeHtml(f.file)}:</strong> ${escapeHtml(n)}. <button type="button" class="text-btn" data-teach="${f.id}">See how it is read</button></p>`)).join('') + foreign.map(([currency, n]) =>
      `<p class="notice warn"><strong>${n} movement${n > 1 ? 's' : ''} in ${escapeHtml(currency)} left out.</strong> The app only understands euros, and saving ${n > 1 ? 'them' : 'it'} would count a wrong amount. ${usesNotion() ? '' : `You can add ${n > 1 ? 'them' : 'it'} by hand in euros.`}</p>`).join('') + (p.gaps || []).map(g =>
      `<p class="notice warn"><strong>${escapeHtml(g.bank)}:</strong> your data ends on ${formatDate(new Date(g.last))} and this file starts on ${formatDate(new Date(g.first))}. If there were movements in between, add a statement that covers them.</p>`).join('');

    const showDups = showDupsBox && showDupsBox.checked;
    const asking = new Set(own.flatMap(q => q.pairs.flatMap(x => x.ids)));       // whose money it is comes before what it was
    const fresh = p.entries.filter(e => isFresh(e) && !asking.has(e.id));
    const questions = fresh.filter(isQuestion), loose = fresh.filter(isUnexplained);
    const details = loose.length > MANY_DETAILS && !usesNotion() ? [] : loose;          // a first statement has hundreds: they are sorted later, in Review
    const rest = fresh.filter(e => !isQuestion(e) && !details.includes(e));
    const check = rest.filter(e => e.conf === 'check' || e.dup_fuzzy);
    const ready = rest.filter(e => !check.includes(e)).concat(showDups ? p.entries.filter(e => e.status === 'duplicate' && !e.same_as) : []);
    const put = (box, count, list, target, html, n = list.length) => {
      document.getElementById(box).style.display = list.length ? '' : 'none';
      document.getElementById(count).textContent = n;
      document.getElementById(target).innerHTML = list.map(html).join('');
    };
    const left = questions.filter(e => !imp.skip.has(e.id) && isUnresolved(e)).length;
    put('import-questions-box', 'import-questions-count', questions, 'import-questions', cardHtml, left ? `${left} left` : 'All answered');
    put('import-same-box', 'import-same-count', same, 'import-same', sameHtml);
    put('import-details-box', 'import-details-count', details, 'import-details', cardHtml);
    put('import-check-box', 'import-check-count', check, 'import-tbody-check', importRowHtml);
    put('import-ready-box', 'import-ready-count', ready, 'import-tbody', importRowHtml, rest.length - check.length);
    if (s.duplicates > same.length) document.getElementById('import-ready-box').style.display = '';
    if (rest.some(e => !imp.skip.has(e.id) && isUnresolved(e))) document.getElementById('import-ready-box').open = true;
    document.getElementById('import-later').hidden = details.length === loose.length;
    updateImportButton();
    const oneQuestion = (p.who || []).length > 0 && nothingToSay(p, true);           // the only thing between somebody new and their money
    reviewBox.classList.toggle('is-one-question', oneQuestion);
    drawImportHero({ who: oneQuestion, fresh: s.new, dups: s.duplicates, asked: questions.length + lost.length + strange.length, left: left + lost.length + strange.length, same: same.length });
    // drawing again must not lose the keyboard's place
    if (was) {
      const same = [...reviewBox.querySelectorAll('[data-id]')].find(n => ['id', 'field', 'act', 'kind', 'category'].every(k => n.dataset[k] === was[k]));
      if (same) same.focus({ preventScroll: true });
    }
    // on phones the questions sit side by side: a finished one lets the next in
    const justDone = questions.find(e => answered && !answered.has(e.id) && settled.has(e.id));
    answered = settled;
    const next = justDone && questions.find(e => !imp.skip.has(e.id) && isUnresolved(e));
    if (next) slideTo(document.querySelector(`#import-questions [data-card="${next.id}"]`));
  }
  let answered = null;
  const MANY_DETAILS = 12;
  async function sayOwn(body) {
    reviewBox.querySelectorAll('#import-own button, #import-who button').forEach(b => { b.disabled = true; });
    try { showPlan(await postJson('/api/import/own', body), true); } catch (err) { showToast(err.message); if (importPlan) renderImportPlan(); }
  }
  function slideTo(card) {
    const row = card.parentElement;
    if (row.scrollWidth > row.clientWidth) row.scrollTo({ left: card.offsetLeft - row.offsetLeft - 18, behavior: calm.matches ? 'auto' : 'smooth' });
  }

  function pendingEntries() {
    return importPlan.entries.filter(e => e.status === 'new' && !imp.skip.has(e.id)).concat(
      importPlan.entries.filter(e => e.status === 'duplicate' && imp.includeDups.has(e.id)));
  }

  function updateImportButton() {
    const list = pendingEntries(), lost = (importPlan.unassigned || []).length;
    const unresolved = [...list.filter(isUnresolved), ...Array(lost)];
    const agree = !list.length && importPlan.summary.to_confirm > 0;       // nothing to add, but the matches are worth keeping
    uploadBankBtn.disabled = (list.length === 0 && !agree) || unresolved.length > 0;
    dryRunBtn.disabled = list.length === 0 || unresolved.length > 0;
    uploadBankBtn.textContent = unresolved.length ? `${unresolved.length} answer${unresolved.length > 1 ? 's' : ''} left` : (list.length ? `Import ${list.length} movement${list.length > 1 ? 's' : ''}` : agree ? 'Yes, the same' : (importPlan.unknown || []).length ? 'Set up the new file' : 'Nothing to import');
    cancelImportBtn.textContent = importPlan.summary.new || agree || list.length || (importPlan.unknown || []).length ? 'Cancel' : 'Done';
  }

  if (showDupsBox) showDupsBox.addEventListener('change', () => importPlan && renderImportPlan());

  reviewBox.addEventListener('change', (ev) => {
    const t = ev.target;
    if (t.dataset.repair) { t.checked ? imp.repairs.add(t.dataset.repair) : imp.repairs.delete(t.dataset.repair); closeDryRun(); return; }
    if (t.dataset.opening) { imp.balances[importPlan.openings[t.dataset.opening].account] = t.type === 'checkbox' ? t.checked && undefined : t.value; closeDryRun(); return; }
    const id = t.dataset.id, field = t.dataset.field;
    if (!id || !field) return;
    const e0 = importPlan.entries.find(x => x.id === id);
    const ov = imp.overrides[id] = imp.overrides[id] || {};
    if (field === 'include') {
      if (e0.status === 'duplicate') { t.checked ? imp.includeDups.add(id) : imp.includeDups.delete(id); }
      else {   // a sale and its profit go together
        importPlan.entries.filter(x => x.id === id || (e0.group && x.group === e0.group))
          .forEach(x => t.checked ? imp.skip.delete(x.id) : imp.skip.add(x.id));
      }
    } else if (field === 'kind') {
      ov.kind = t.value;
      if (t.value === 'transfer') imp.open.add(id);
      else if (!effective(e0).account) ov.account = (e0.sources[0] || {}).bank;
    } else if (field === 'remember') {
      ov.remember = t.checked;
    } else { ov[field] = t.value; }
    renderImportPlan();
  });
  reviewBox.addEventListener('click', (ev) => {
    const u = ev.target.closest('[data-unstage]');
    if (u) { unstageFile(u.dataset.unstage); return; }
    const strange = ev.target.closest('[data-teach]');
    if (strange) { teachFile([...importPlan.files, ...(importPlan.unknown || [])].find(f => f.id === strange.dataset.teach)); return; }
    const move = ev.target.closest('[data-move]'), to = ev.target.closest('[data-assign]'), made = ev.target.closest('[data-assign-new]');
    if (move) {
      const id = move.dataset.move;
      if (!imp.moving.delete(id)) imp.moving.add(id);
      renderImportPlan();
      const first = reviewBox.querySelector(`[data-file="${id}"] button`) || reviewBox.querySelector(`[data-move="${id}"]`);
      if (first) first.focus();
      return;
    }
    if (to) { assignFile(to.dataset.assign, to.dataset.account); return; }
    if (made) {
      const f = importPlan.files.find(x => x.id === made.dataset.assignNew);
      openAccountForm(null, (r) => { closeForm(); if (r) assignFile(f.id, r.record.id); }, { bank: f.format });
      return;
    }
    const asRule = ev.target.closest('[data-rule-of]');
    if (asRule) {
      const e0 = importPlan.entries.find(x => x.id === asRule.dataset.ruleOf), e = effective(e0);
      ruleFrom({ text: e0.description, kind: e.kind, category: e.category, from: e.from, to: e.to, out: e.from === (e0.sources[0] || {}).bank });
      return;
    }
    const a = ev.target.closest('[data-act="answer"]');
    if (a) {
      const ov = imp.overrides[a.dataset.id] = Object.assign(imp.overrides[a.dataset.id] || {}, { kind: a.dataset.kind });
      const e0 = importPlan.entries.find(x => x.id === a.dataset.id);
      if (ov.kind === 'refund' && !ov.category && !e0.category && e0.split_category) ov.category = e0.split_category;
      renderImportPlan();
      return;
    }
    const mine = ev.target.closest('[data-own]'), who = ev.target.closest('[data-who]');
    if (mine) {
      const q = (mine.dataset.joined ? importPlan.joined : importPlan.own)[mine.dataset.own];
      sayOwn({ ids: q.pairs.flatMap(p => p.ids), names: q.names, mine: Boolean(mine.dataset.mine) });
      return;
    }
    if (who) { sayOwn(who.dataset.who ? { names: [importPlan.who[who.dataset.who]], mine: true } : { nobody: true }); return; }
    const side = ev.target.closest('[data-act="side"]');
    if (side) {
      const { id, kind, account } = side.dataset, e0 = importPlan.entries.find(x => x.id === id), bank = (e0.sources[0] || {}).bank;
      // the same transfer every month is one question
      const alike = importPlan.entries.filter(x => x.id !== id && isQuestion(x) && x.kind === 'transfer' && !x[kind] && x.description === e0.description && (x.sources[0] || {}).bank === bank && !imp.skip.has(x.id) && isUnresolved(x));
      for (const x of [e0, ...alike]) imp.overrides[x.id] = Object.assign(imp.overrides[x.id] || {}, { [kind]: account });
      if (alike.length) showToast(`The same for the other ${alike.length} like it. You can change each one.`);
      renderImportPlan();
      return;
    }
    const m = ev.target.closest('[data-act="same"]');
    if (m) {
      m.dataset.kind === 'other' ? imp.includeDups.add(m.dataset.id) : imp.includeDups.delete(m.dataset.id);
      renderImportPlan();
      return;
    }
    const none = ev.target.closest('[data-act="no-cost"]');
    if (none) {
      const { id } = none.dataset;
      imp.overrides[id] = Object.assign(imp.overrides[id] || {}, { cost: String(importPlan.entries.find(x => x.id === id).trade.proceeds) });
      renderImportPlan();
      return;
    }
    const k = ev.target.closest('[data-act="skip"]');
    if (k && imp.includeDups.delete(k.dataset.id)) { renderImportPlan(); return; }
    if (k) {
      const e0 = importPlan.entries.find(x => x.id === k.dataset.id), on = !imp.skip.has(e0.id);
      importPlan.entries.filter(x => x.id === e0.id || (e0.group && x.group === e0.group))
        .forEach(x => on ? imp.skip.add(x.id) : imp.skip.delete(x.id));
      renderImportPlan();
      return;
    }
    const c = ev.target.closest('[data-act="category"]');
    if (c) {
      const e0 = importPlan.entries.find(x => x.id === c.dataset.id), same = effective(e0).category === c.dataset.category;
      imp.overrides[e0.id] = Object.assign(imp.overrides[e0.id] || {}, { category: same ? '' : c.dataset.category });
      renderImportPlan();
      return;
    }
    const b = ev.target.closest('[data-act="open"]');
    if (b) { if (!imp.open.delete(b.dataset.id)) imp.open.add(b.dataset.id); renderImportPlan(); }
  });

  if (cancelImportBtn) cancelImportBtn.addEventListener('click', async () => {
    try { await fetch('/api/import/clear', { method: 'POST' }); } catch (e) { /* ignore */ }
    closePlan(); setBankStatus('');
    refreshWorkflow();
  });

  if (uploadBankBtn) {
    uploadBankBtn.addEventListener('click', async () => {
      if (!importPlan) return;
      uploadBankBtn.disabled = dryRunBtn.disabled = true;
      closeDryRun();
      bankSyncStatus.textContent = usesNotion() ? 'Pushing to Notion… this takes about a third of a second per transaction.' : 'Saving…';
      bankSyncStatus.className = 'upload-status loading';
      try {
        const res = await fetch('/api/import/commit', {
          method: 'POST', headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify(importRequest())
        });
        const r = await res.json();
        if (res.status === 400 && r.problems) {
          throw new Error(r.message + ' ' + r.problems.map(p => `${p.description}: ${p.error}`).join('; '));
        }
        if (!res.ok && res.status !== 207) throw new Error(r.message || 'Import failed');
        const failed = (r.failed || []).map(f => `${f.description}: ${f.error}`);
        bankSyncStatus.textContent = (r.success ? '✓ ' : '⚠ ') + r.message + (failed.length ? ' — ' + failed.join(' | ') : '');
        bankSyncStatus.className = 'upload-status ' + (r.success ? 'success' : 'error');
        if (r.pushed || r.success) {
          closePlan(); setBankStatus('');
          if (r.success) showToast(r.message, r.action_id);
          reloadAll().then(async () => { if (r.first && !r.waiting) { await renderStatus(); openSummary(); } });
          if (r.waiting) loadReview([]);            // one of the files is still waiting for you to say how to read it
          if (usesNotion()) setTimeout(() => { const b = document.getElementById('sync-notion-btn'); if (b) b.click(); }, 800);
        } else { reviewBox.classList.remove('is-direct'); updateImportButton(); }
      } catch (err) {
        console.error('Bank import error:', err);
        reviewBox.classList.remove('is-direct');
        bankSyncStatus.textContent = '✗ ' + err.message;
        bankSyncStatus.className = 'upload-status error';
        updateImportButton();
      }
    });
  }

  // ---------------------------------------------------------------------------
  // SECTION 4: BACKUP ZIP ARCHIVE IMPORT
  // ---------------------------------------------------------------------------
  const zipInput = document.getElementById('zip-file');
  const browseZipBtn = document.getElementById('btn-browse-zip');
  const zipBtn = document.getElementById('upload-zip-btn');
  const zipStatus = document.getElementById('zip-status');
  let selectedZip = null;

  if (browseZipBtn && zipInput) {
    browseZipBtn.addEventListener('click', (e) => {
      e.preventDefault();
      e.stopPropagation();
      zipInput.click();
    });
  }

  if (zipInput) {
    zipInput.addEventListener('change', (e) => {
      if (e.target.files.length > 0) {
        selectedZip = e.target.files[0];
        if (zipStatus) {
          zipStatus.textContent = `Selected: ${selectedZip.name} (${(selectedZip.size / (1024 * 1024)).toFixed(2)} MB)`;
          zipStatus.className = 'upload-status success';
        }
        if (zipBtn) zipBtn.disabled = false;
      }
    });
  }

  if (zipBtn) {
    zipBtn.addEventListener('click', async () => {
      if (!selectedZip) return;
      zipBtn.disabled = true;

      zipStatus.textContent = 'Reading the file…';
      zipStatus.className = 'upload-status loading';

      const formData = new FormData();
      formData.append('file', selectedZip);
      try {
        const res = await fetch('/api/upload', { method: 'POST', body: formData });
        if (!res.ok) throw new Error(usesNotion() ? 'ZIP processing failed' : (await res.json().catch(() => ({}))).error || 'The file could not be read');

        zipStatus.textContent = 'Done. Your data is now what the file contains.';
        zipStatus.className = 'upload-status success';

        if (usesNotion()) {
          const now = new Date();
          state.lastSyncTime = now.toLocaleTimeString([], { hour: '2-digit', minute: '2-digit' }) + ' on ' + now.toLocaleDateString();
          localStorage.setItem('last_notion_sync', state.lastSyncTime);
          updateLastSyncLabels();
        } else {
          showToast('Done. Your data is now what the file contains.');      // this panel goes away with the data
        }

        selectedZip = null;
        if (zipInput) zipInput.value = '';
        zipBtn.disabled = true;

        await loadDataFromBackend();

      } catch (err) {
        zipStatus.textContent = err.message;
        zipStatus.className = 'upload-status error';
        zipBtn.disabled = false;
      }
    });
  }

}

/**
 * Single source of truth for header and upload sync indicators
 */
function updateSyncUI() {
  const headerIndicator = document.getElementById('header-sync-indicator');
  const headerText = document.getElementById('header-sync-text');
  drawStorage();
  if (!usesNotion()) {
    drawOwnStorage(headerIndicator, headerText);
    return;
  }
  headerIndicator.hidden = false;
  const ageDays = (() => { const h = syncAgeHours(syncState.lastSyncTime); return h === null ? null : Math.floor(h / 24); })();
  document.getElementById('sync-hero').dataset.tone = syncState.syncing || !syncState.lastSyncTime ? 'flat' : !syncState.connected || ageDays > 0 ? 'over' : 'under';
  document.getElementById('storage-title').textContent = syncState.syncing ? 'Syncing…' : !syncState.connected ? 'No connection'
    : ageDays === null ? 'Not synced yet' : ageDays > 0 ? `${ageDays} day${ageDays > 1 ? 's' : ''} behind Notion` : 'In step with Notion';
  document.getElementById('storage-note').textContent = syncState.lastSyncTime ? `Last synced at ${syncState.lastSyncTime}` : 'Never synced';

  if (syncState.syncing) {
    if (headerIndicator) {
      headerIndicator.className = 'sync-indicator syncing';
      headerIndicator.title = 'Syncing Notion databases...';
    }
    if (headerText) headerText.textContent = 'Syncing...';
  } else if (syncState.connected) {
    if (headerIndicator) {
      headerIndicator.className = 'sync-indicator connected';
      headerIndicator.title = `Connected to Notion API • Last synced: ${syncState.lastSyncTime || 'Never'}`;
    }
    const ageH = syncAgeHours(syncState.lastSyncTime);
    if (headerIndicator && ageH !== null && ageH > 24) headerIndicator.className = 'sync-indicator stale';
    if (headerText) {
      if (syncState.lastSyncTime && ageH !== null && ageH > 24) {
        headerText.textContent = `Stale: synced ${Math.floor(ageH / 24)}d ago`;
      } else if (syncState.lastSyncTime) {
        headerText.textContent = `Synced (${syncState.lastSyncTime.split(' on ')[0]})`;
      } else {
        headerText.textContent = 'Connected • Not synced';
      }
    }
  } else {
    if (headerIndicator) {
      headerIndicator.className = 'sync-indicator disconnected';
      headerIndicator.title = 'Cannot connect to backend server';
    }
    if (headerText) headerText.textContent = 'Disconnected';
  }
}

/** With its own database there is nothing to be behind of. The only news is that the server does not answer. */
function drawOwnStorage(indicator, text) {
  const lost = !syncState.connected && !state.isLoading;
  indicator.hidden = !lost;
  indicator.className = 'sync-indicator disconnected';
  indicator.title = 'The server does not answer. Tap to try again';
  text.textContent = 'No connection';
  const all = [...appData.incomes, ...appData.expenses, ...appData.transfers];
  const days = all.map(m => m.date.getTime()).filter(t => !isNaN(t));
  document.getElementById('sync-hero').dataset.tone = lost ? 'over' : 'flat';
  document.getElementById('storage-title').textContent = lost ? 'No connection' : !syncState.connected ? '\u00A0'
    : all.length ? `${all.length.toLocaleString('de-DE')} movement${all.length > 1 ? 's' : ''}` : 'No movements yet';
  document.getElementById('storage-note').textContent = lost ? 'The server does not answer' : !days.length ? '\u00A0'
    : `From ${formatDate(new Date(days.reduce((a, b) => Math.min(a, b))))} to ${formatDate(new Date(days.reduce((a, b) => Math.max(a, b))))}`;
}

// 'HH:MM on DD/MM/YYYY' (as written by the backend) -> hours since then, or null if unparseable
function syncAgeHours(label) {
  const m = /(\d{1,2}):(\d{2}) on (\d{1,2})\/(\d{1,2})\/(\d{4})/.exec(label || '');
  if (!m) return null;
  const t = new Date(+m[5], +m[4] - 1, +m[3], +m[1], +m[2]);
  return (Date.now() - t.getTime()) / 36e5;
}

function updateLastSyncLabels() {
  updateSyncUI();
}

// ------------------------------------------------------------------------------
// 17. BACKEND DATA FETCHER & INITIALIZATION
// ------------------------------------------------------------------------------
/** A day without time is that day here, not midnight in Greenwich. */
const readDate = (iso) => new Date(/^\d{4}-\d\d-\d\d$/.test(iso) ? `${iso}T00:00:00` : iso);

async function loadDataFromBackend() {
  try {
    const res = await fetch('/api/data');
    if (!res.ok) throw new Error('Data endpoint returned non-200');

    const data = await res.json();

    appData.incomes = (data.incomes || []).map(i => ({
      ...i,
      amount: Number(i.amount) || 0,
      grossAmount: i.grossAmount !== undefined ? Number(i.grossAmount) : Number(i.amount),
      withholdingTax: i.withholdingTax !== undefined ? Number(i.withholdingTax) : 0,
      netAmount: i.netAmount !== undefined ? Number(i.netAmount) : Number(i.amount),
      date: readDate(i.date)
    }));

    appData.expenses = (data.expenses || []).map(e => ({
      ...e,
      amount: Number(e.amount) || 0,
      date: readDate(e.date)
    }));

    appData.transfers = (data.transfers || []).map(t => ({
      ...t,
      amount: Number(t.amount) || 0,
      date: readDate(t.date)
    }));

    appData.categories = data.categories || [];
    appData.groups = data.groups || [];
    appData.accounts = data.accounts || [];
    appData.formats = data.formats || [];
    appData.setup = data.setup || null;
    appData.archived = data.archived || { categories: [], accounts: [] };

    Object.assign(storage, data.storage);
    localStorage.setItem('finance_storage', storage.kind);

    // Sync connection status and last sync time from backend single source of truth
    syncState.connected = true;
    if (data.last_synced) {
      syncState.lastSyncTime = data.last_synced;
      state.lastSyncTime = data.last_synced;
      localStorage.setItem('last_notion_sync', syncState.lastSyncTime);
    }
    updateSyncUI();
    updateSidebarNetWorth();

    // Load budgets
    appData.budgets = {};
    const saved = await loadSettings();
    if (saved.budgets) appData.budgets = { ...saved.budgets };
    if (saved.savings_target) state.savingsRateTarget = saved.savings_target;

    appData.categories.forEach(c => {
      if (c.category && c.monthlyBudget > 0 && appData.budgets[c.category] === undefined) {
        appData.budgets[c.category] = Number(c.monthlyBudget);
      }
    });

    populateSelectors();
    refreshAllViews();
    return appData;
  } catch (err) {
    console.error('Failed to load data from backend:', err);
    syncState.connected = false;
    updateSyncUI();
    throw err;
  }
}

function populateSelectors() {
  const monthly = getMonthlyData();
  const months = Object.keys(monthly).sort();

  // Default to actual calendar month if available in data, else latest month with data
  const now = new Date();
  const actualCalendarMonth = `${now.getFullYear()}-${String(now.getMonth() + 1).padStart(2, '0')}`;
  if (!state.selectedMonth) {
    state.selectedMonth = months.includes(actualCalendarMonth) ? actualCalendarMonth : (getLatestMonth() || actualCalendarMonth);
  } else if (months.length > 0 && !months.includes(state.selectedMonth)) {
    state.selectedMonth = months.includes(actualCalendarMonth) ? actualCalendarMonth : (getLatestMonth() || months[months.length - 1]);
  }

  const [curY] = (state.selectedMonth || actualCalendarMonth).split('-');
  state.selectedYear = curY;

  // Global Account Selector in Header
  const accSelect = document.getElementById('global-account-filter');
  if (accSelect) {
    const accounts = Array.from(new Set(appData.accounts.map(a => a.account).filter(Boolean)));
    if (!accounts.includes(state.globalAccount)) state.globalAccount = 'ALL';      // it was renamed or archived
    accSelect.innerHTML = '<option value="ALL">All Accounts</option>' +
      accounts.map(a => `<option value="${escapeHtml(a)}" ${a === state.globalAccount ? 'selected' : ''}>${escapeHtml(a)}</option>`).join('');
  }
}

function refreshAllViews() {
  updateSidebarNetWorth();

  if (state.currentView === 'current-month') {
    renderMonth();
  } else if (state.currentView === 'year-overview') {
    renderYear();
  } else if (state.currentView === 'accounts') {
    renderAccounts();
  } else if (state.currentView === 'predictions') {
    loadPredictions();
  }
  updateLastSyncLabels();
  drawStart();
  drawSheet();
  if (window.refreshWorkflow) refreshWorkflow();
}

const VALID_VIEWS = ['current-month', 'year-overview', 'accounts', 'predictions', 'upload', 'review', 'settings'];

function switchView(viewName, updateHash = true) {
  if (viewName === 'historical') {
    viewName = 'current-month';
  }
  if (!VALID_VIEWS.includes(viewName)) {
    viewName = 'current-month';
  }
  state.currentView = viewName;
  document.body.dataset.view = viewName;
  updateSidebarNetWorth();

  if (updateHash && window.location.hash !== '#' + viewName) {
    if (window.history && window.history.pushState) {
      window.history.pushState(null, '', '#' + viewName);
    } else {
      window.location.hash = '#' + viewName;
    }
  }

  document.querySelectorAll('.view-container').forEach(v => v.classList.remove('active'));
  document.querySelectorAll('.nav-item').forEach(btn => {
    btn.classList.toggle('active', btn.getAttribute('data-view') === viewName);
  });
  document.querySelectorAll('.mobile-nav-btn').forEach(btn => {
    btn.classList.toggle('active', btn.getAttribute('data-view') === viewName);
  });

  const targetView = document.getElementById(`${viewName}-view`);
  if (targetView) targetView.classList.add('active');

  // Close mobile sidebar if open
  closeMobileSidebar();

  refreshAllViews();
}

// Listen for browser back / forward buttons
window.addEventListener('hashchange', () => {
  const hash = window.location.hash.replace(/^#/, '');
  if (hash && VALID_VIEWS.includes(hash) && hash !== state.currentView) {
    switchView(hash, false);
  }
});

function closeMobileSidebar() {
  const sidebar = document.getElementById('app-sidebar');
  const backdrop = document.getElementById('sidebar-backdrop');
  if (sidebar) sidebar.classList.remove('open');
  if (backdrop) backdrop.classList.remove('active');
}

// ------------------------------------------------------------------------------
// 18. EVENT LISTENERS & DOM SETUP
// ------------------------------------------------------------------------------
function setupEventListeners() {
  // Navigation tabs (Desktop + Mobile)
  document.querySelectorAll('.nav-item, .mobile-nav-btn').forEach(btn => {
    btn.addEventListener('click', (e) => {
      e.preventDefault();
      const view = btn.getAttribute('data-view');
      if (view) switchView(view, true);
    });
  });

  // Mobile menu toggle
  const mobileMenuBtn = document.getElementById('mobile-menu-btn');
  const sidebar = document.getElementById('app-sidebar');
  const backdrop = document.getElementById('sidebar-backdrop');
  if (mobileMenuBtn && sidebar && backdrop) {
    mobileMenuBtn.addEventListener('click', () => {
      sidebar.classList.toggle('open');
      backdrop.classList.toggle('active');
    });
    backdrop.addEventListener('click', closeMobileSidebar);
  }

  // Global Account Filter Change
  const globalAccSelect = document.getElementById('global-account-filter');
  if (globalAccSelect) {
    globalAccSelect.addEventListener('change', (e) => {
      state.globalAccount = e.target.value;
      populateSelectors();
      refreshAllViews();
    });
  }

  // Budget Modal triggers
  const editBudgetsBtn = document.getElementById('btn-edit-budgets');
  const closeBudgetBtn = document.getElementById('btn-close-budget-modal');
  const cancelBudgetBtn = document.getElementById('btn-cancel-budget');
  const saveBudgetBtn = document.getElementById('btn-save-budget');
  const budgetModal = document.getElementById('budget-modal');

  if (editBudgetsBtn) editBudgetsBtn.addEventListener('click', openBudgetModal);
  if (closeBudgetBtn) closeBudgetBtn.addEventListener('click', closeBudgetModal);
  if (cancelBudgetBtn) cancelBudgetBtn.addEventListener('click', closeBudgetModal);
  if (saveBudgetBtn) saveBudgetBtn.addEventListener('click', saveBudgetsFromModal);
  if (budgetModal) {
    budgetModal.addEventListener('click', (e) => {
      if (e.target === budgetModal) closeBudgetModal();
    });
  }

  // Savings Rate Modal triggers
  const closeSavingsBtn = document.getElementById('btn-close-savings-modal');
  const cancelSavingsBtn = document.getElementById('btn-cancel-savings');
  const saveSavingsBtn = document.getElementById('btn-save-savings');
  const savingsModal = document.getElementById('savings-rate-modal');
  const savingsInput = document.getElementById('savings-target-input');

  if (closeSavingsBtn) closeSavingsBtn.addEventListener('click', closeSavingsRateModal);
  if (cancelSavingsBtn) cancelSavingsBtn.addEventListener('click', closeSavingsRateModal);
  if (saveSavingsBtn) saveSavingsBtn.addEventListener('click', saveSavingsRateModal);

  document.querySelectorAll('.preset-savings-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      const rate = btn.getAttribute('data-rate');
      if (rate && savingsInput) {
        savingsInput.value = rate;
      }
    });
  });

  if (savingsModal) {
    savingsModal.addEventListener('click', (e) => {
      if (e.target === savingsModal) closeSavingsRateModal();
    });
  }

  if (savingsInput) {
    savingsInput.addEventListener('keydown', (e) => {
      if (e.key === 'Enter') {
        e.preventDefault();
        saveSavingsRateModal();
      } else if (e.key === 'Escape') {
        closeSavingsRateModal();
      }
    });
  }

  // CSV Export Buttons
  const exportTableBtn = document.getElementById('btn-export-table-csv');
  if (exportTableBtn) exportTableBtn.addEventListener('click', exportCurrentTransactionsToCSV);

}

// ------------------------------------------------------------------------------
// 19. APP LAUNCHER
// ------------------------------------------------------------------------------
document.addEventListener('DOMContentLoaded', async () => {
  initTheme();
  setupEventListeners();
  setupUploadsAndSync();
  updateSyncUI();

  // Read initial URL hash for active tab
  const initialHash = window.location.hash.replace(/^#/, '');
  if (initialHash && VALID_VIEWS.includes(initialHash)) {
    switchView(initialHash, false);
  } else {
    switchView('current-month', true);
  }

  try {
    await loadDataFromBackend();
  } catch (err) {
    console.warn('Backend unavailable, dashboard initialized with empty state.');
  } finally {
    state.isLoading = false;
    refreshAllViews();
  }
});