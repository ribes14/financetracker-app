/**
 * Review: one card at a time. Payments that may be money back, and spending without a category.
 * The next card comes up at once; saving goes on behind and anything that fails returns to the pile.
 * Uses the globals of app.js, flow.js and workflow.js.
 */
const deck = { list: null, categories: [], done: 0, choosing: false, saving: new Map(), queue: Promise.resolve(), shown: 6, drawn: '' };

/** Only a fallback for shops you have never put in a category yourself. */
const SHOP_HINTS = [
  [/mercadona|\bdia\b|lidl|carrefour|supermarket|consum|alcampo/i, 'Grocery|Groceries'], [/ryanair|vueling|hotel|booking|flight|iberia|renfe/i, 'Travel|Flights'],
  [/amazon|decathlon|pccomponentes|shein|zara|aliexpress/i, 'Shopping'], [/\bgym\b|fitness|protein|basicfit/i, 'Gym'],
  [/restaurant|dinner|lunch|\bbar\b|cafe|mcdonald|burger|kfc|starbucks|telepizza/i, 'Entertainment|Dining'], [/diesel|gasolina|repsol|uber|taxi|metro|cepsa/i, 'Transportation|Transit'],
  [/\brent\b|alquiler|comunidad/i, 'Home|Rent'], [/internet|vodafone|movistar|orange|electricidad|endesa|naturgy|\bagua\b/i, 'Bills'],
];

/** Categories as icons, the ones you use most first. attr(name) gives each button its data attributes. */
function categoryPicks(names, chosen, suggested, attr) {
  if (manyToPick(names.length)) return pickerHtml(names, { chosen, first: suggested, attr, note: (n) => (n === suggested ? '<small>suggested</small>' : '') });
  const used = timesUsed();
  const list = names.filter(n => n && n !== 'Uncategorized').sort((a, b) => (b === suggested) - (a === suggested) || (used[b] || 0) - (used[a] || 0));
  return `<div class="picks">${list.map(n => `<button type="button" class="pick" ${attr(n)} aria-pressed="${n === chosen}" style="--c:${lookOf(n)[0]}">${badge(lookOf(n))}<span>${escapeHtml(n)}</span>${n === suggested ? '<small>suggested</small>' : ''}</button>`).join('')}</div>`;
}

async function loadDeck() {
  const [clean, learned] = await Promise.all([getJson('/api/cleanup'), getJson('/api/suggest-categories').catch(() => ({}))]);
  const names = clean.categories, known = (n) => (n || '').split('|').find(x => names.includes(x)) || '';
  const incoming = [
    ...clean.items.map(i => ({ key: `in-${i.id}`, id: i.id, income: true, text: i.description, amount: i.amount, date: new Date(i.date), account: i.account, hint: i.hint, shop: i.shop, suggested: known(i.category) })),
    ...appData.expenses.filter(e => e.id && (!e.category || e.category === 'Uncategorized')).sort(newest).map(e => ({
      key: `out-${e.id}`, id: e.id, text: e.expense, amount: -e.amount, date: e.date, account: e.account,
      suggested: known(learned[e.id] || (SHOP_HINTS.find(([re]) => re.test(e.expense || '')) || [])[1]),
    })),
  ].filter(i => !deck.saving.has(i.key));
  // keep the order you left the pile in
  const place = new Map((deck.list || []).map((i, n) => [i.key, n]));
  const at = (i) => (place.has(i.key) ? place.get(i.key) : deck.undone ? -1 : place.size);
  deck.categories = names;
  deck.list = incoming.sort((a, b) => at(a) - at(b));
  deck.undone = false;
}

async function renderReview() {
  if (deck.list) drawDeck();           // at once: hiding amounts must not wait for the server
  await loadDeck();
  if (state.currentView === 'review') drawDeck();
}
function closeReview() { Object.assign(deck, { list: null, done: 0, choosing: false, drawn: '', shown: 6 }); }

function drawDeck(from = '') {
  const { list, done } = deck, top = list[0], total = list.length + done;
  const owed = list.filter(i => i.income), loose = list.length - owed.length;
  el('review-hero').dataset.tone = top ? 'flat' : 'under';
  el('review-title').textContent = top ? `${list.length} to decide` : 'All clear';
  el('review-note').textContent = top
    ? [owed.length && `${formatCurrency(sum(owed, i => i.amount))} that may not be income`, loose && `${loose} without a category`].filter(Boolean).join(', ')
    : done ? `You settled ${done}.` : 'Nothing is waiting for you.';
  el('review-progress').hidden = !done;
  el('review-progress').firstElementChild.style.width = `${total ? done / total * 100 : 0}%`;

  el('review-next').hidden = list.length < 2;
  el('review-next-count').textContent = Math.max(0, list.length - 1);
  el('review-next-list').innerHTML = list.slice(1, 1 + deck.shown).map(i => pileRow(i)).join('')
    + (list.length - 1 > deck.shown ? '<button type="button" class="btn btn-secondary btn-full" data-more>Show more</button>' : '');

  // a refresh behind must not wipe what you are typing on the same card
  const face = top ? `${top.key}${deck.choosing}${state.privacy}` : 'none';
  const stack = Math.min(2, list.length - 1);
  el('deck').dataset.behind = Math.max(0, stack);
  if (face === deck.drawn) return;
  deck.drawn = face;
  el('deck').innerHTML = top ? cardFace(top) : `<div class="deck-card is-clear">${badge([IN_LOOK[0], '<path d="M4 12.5l5.5 5.5L20 7"/>'])}<h2>Nothing to review</h2><p>${appData.setup && isNew() ? 'After your first statement, what the app is not sure about waits here, one card at a time.' : 'New doubts show up here after you import a statement.'}</p></div>`;
  const card = el('deck').firstElementChild;
  if (from && !calm.matches) {
    const start = from === 'next' ? { opacity: .4, transform: 'translateY(14px) scale(.95)' } : { opacity: 0, transform: 'translateX(24px)' };
    card.animate([start, { opacity: 1, transform: 'none' }], { duration: 300, easing: 'cubic-bezier(.2,.8,.2,1)' });
  }
  if (from) { const h = card.querySelector('h2'); h.tabIndex = -1; h.focus({ preventScroll: true }); }
}

/** The other spending of the same shop in the pile. What the bank writes after a number is that day's branch or receipt. */
const shopOf = (i) => { const n = plainText(readable(i.text).name).replace(/[\d*#].*$/, '').trim(); if (i.income) return usesNotion() ? '' : plainText(i.text); return i.amount > 0 || usesNotion() || n.length < 3 || /^(bizum|transf|to |from |a |de |fee|tax)/.test(n) ? '' : n; };
const alikeIn = (i) => { const shop = shopOf(i); return shop ? deck.list.filter(x => x !== i && Boolean(x.income) === Boolean(i.income) && shopOf(x) === shop) : []; };

function pileRow(i) {
  const { name } = readable(i.text);
  return `<button type="button" class="mv" data-front="${escapeHtml(i.key)}">${badge(i.income ? IN_LOOK : OTHER_LOOK)}<span class="mv-text"><strong>${escapeHtml(name)}</strong><small>${[dayName(i.date), i.account].filter(Boolean).map(escapeHtml).join(' · ')}</small></span>
    <span class="num mv-amount ${i.amount > 0 ? 'is-in' : ''}">${signed(i.amount)}</span></button>`;
}

function cardFace(i) {
  const { name, note } = readable(i.text);
  const pick = (ask) => `<p class="deck-ask">${ask}</p>${categoryPicks(deck.categories, '', i.suggested, n => `data-pick="${escapeHtml(n)}"`)}`;
  const body = !i.income
    ? `${alikeIn(i).length ? `<label class="remember deck-alike"><input type="checkbox" id="deck-alike" checked> Also the other ${alikeIn(i).length} of ${escapeHtml(name)}</label>` : ''}${pick('What was it?')}<input type="text" id="deck-note" class="search" maxlength="80" placeholder="Add a note first, if you like" aria-label="Note">`
    : deck.choosing ? `${pick('Which spending does it take off?')}<button type="button" class="text-btn" data-back>Back</button>`
      : `${alikeIn(i).length ? `<label class="remember deck-alike"><input type="checkbox" id="deck-alike"${/^bizum|^transf/i.test(i.text) && !/ (?:de|from) /i.test(i.text) ? '' : ' checked'}> Also the other ${alikeIn(i).length} like it</label>` : ''}${i.hint ? `<p class="deck-ask">Could be ${escapeHtml(i.hint)}.</p>` : ''}<div class="q-buttons"><button type="button" class="q-btn" data-refund>${i.shop ? 'It is a refund' : 'They paid me back'}</button>
        <button type="button" class="q-btn" data-income>It is income</button></div>`;
  return `<article class="deck-card">
    <p class="deck-when">${escapeHtml([dayName(i.date, true), i.account].filter(Boolean).join(' · '))}</p>
    <h2>${escapeHtml(note || name)}</h2>
    <p class="deck-amount num ${i.amount > 0 ? 'is-in' : ''}">${signed(i.amount)}</p>
    ${name.toLowerCase() === String(i.text || '').toLowerCase() ? '' : `<p class="deck-raw">${escapeHtml(i.text)}</p>`}
    ${body}
    ${deck.list.length > 1 && !deck.choosing ? '<button type="button" class="text-btn deck-later" data-later>Decide later</button>' : ''}</article>`;
}

/** Take the top card off and save it behind. Saves go one after another, as Notion wants them. */
function settle(url, body, text, more = []) {
  const item = deck.list.shift(), old = el('deck').firstElementChild;
  deck.list = deck.list.filter(i => !more.includes(i));
  deck.done += 1 + more.length;
  deck.choosing = false;
  [item, ...more].forEach(i => deck.saving.set(i.key, i));
  if (!calm.matches) {
    const ghost = old.cloneNode(true);
    ghost.classList.add('is-leaving');
    ghost.inert = true;
    el('review-grid').append(ghost);
    Object.assign(ghost.style, { top: `${old.offsetTop + el('deck').offsetTop}px`, left: `${el('deck').offsetLeft}px`, width: `${old.offsetWidth}px` });
    ghost.animate([{ transform: 'none', opacity: 1 }, { transform: 'translateX(60%) rotate(6deg)', opacity: 0 }], { duration: 320, easing: 'ease-in' }).finished.catch(() => {}).then(() => ghost.remove());
  }
  drawDeck('next');
  deck.queue = deck.queue.then(async () => {
    try {
      let r;
      for (const b of [].concat(body)) r = await postJson(url, b);
      showToast(text, Array.isArray(body) && body.length > 1 ? undefined : r.action_id);      // undoing only the last one would be a surprise: each one is in the history
    } catch (err) {
      if (deck.list) { deck.list.unshift(item, ...more); deck.done = Math.max(0, deck.done - 1 - more.length); deck.choosing = false; }
      showToast(`Not saved: ${err.message}`);
    }
    [item, ...more].forEach(i => deck.saving.delete(i.key));
    if (!deck.saving.size) await reloadAll();
    else if (deck.list && state.currentView === 'review') drawDeck();
  });
}

el('deck').addEventListener('click', (ev) => {
  const b = ev.target.closest('button'), top = deck.list && deck.list[0];
  if (!b || !top) return;
  const together = () => (deck.same || (el('deck-alike') && el('deck-alike').checked) ? alikeIn(top) : []);
  const decide = (more) => { const same = together(); deck.same = false; return [[top, ...same].map(i => ({ id: i.id, ...more })), same]; };
  if ('refund' in b.dataset) { deck.same = Boolean(el('deck-alike') && el('deck-alike').checked); deck.choosing = true; drawDeck('side'); }
  else if ('back' in b.dataset) { deck.same = false; deck.choosing = false; drawDeck('side'); }
  else if ('later' in b.dataset) { deck.list.push(deck.list.shift()); drawDeck('next'); }
  else if ('income' in b.dataset) { const [bodies, same] = decide({ decision: 'income' }); settle('/api/cleanup/decide', bodies, same.length ? `${bodies.length} kept as income` : 'Kept as income', same); }
  else if (b.dataset.pick && top.income) { const [bodies, same] = decide({ decision: 'refund', category: b.dataset.pick }); settle('/api/cleanup/decide', bodies, `${same.length ? `${bodies.length} as money` : 'Money'} back in ${b.dataset.pick}`, same); }
  else if (b.dataset.pick) {
    const note = el('deck-note').value.trim(), same = el('deck-alike') && el('deck-alike').checked ? alikeIn(top) : [];
    if (same.length && !note) {
      settle('/api/categories/move', { from: null, ids: [top, ...same].map(i => i.id), to: categoryNamed(b.dataset.pick).id }, `${same.length + 1} saved in ${b.dataset.pick}`, same);
      return;
    }
    settle('/api/transactions/edit', { section: 'expenses', id: top.id, category: b.dataset.pick, ...(note ? { note } : {}) }, `Saved in ${b.dataset.pick}`);
  }
});
el('review-next-list').addEventListener('click', (ev) => {
  if (ev.target.closest('[data-more]')) { deck.shown += 20; drawDeck(); return; }
  const b = ev.target.closest('[data-front]');
  if (!b) return;
  const at = deck.list.findIndex(i => i.key === b.dataset.front);
  deck.list.unshift(...deck.list.splice(at, 1));
  deck.choosing = false;
  drawDeck('next');
  el('review-hero').scrollIntoView({ behavior: calm.matches ? 'auto' : 'smooth' });
});
