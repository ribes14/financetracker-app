// The first page is in Spanish. Who has the browser in another language goes to the English one, unless they chose this one.
if (document.body.classList.contains('is-home') && document.documentElement.lang === 'es') {
  const spanish = (navigator.languages || [navigator.language]).some(l => /^(es|ca|gl|eu|ast)\b/i.test(l));
  const chosen = location.search === '?es' || document.referrer.startsWith(location.origin + '/');
  if (!spanish && !chosen) location.replace('en/');
}
