// What the app does its own way inside Android. It runs before any script of the page, and gives platform.js
// (src/frontend/device/) the functions that it lets others replace. Bridge.java is at the other side of `androidApp`.
//
// Each request is a line of JSON with a number, and its answer has the same number. The bytes of a file go in the next message.
(() => {
  if (top !== window) return;
  const phone = window.androidApp, waiting = new Map();
  let last = 0, coming = null;
  const ask = (what, about = {}, bytes = null) => new Promise((ok, no) => {
    waiting.set(++last, { ok, no });
    phone.postMessage(JSON.stringify({ id: last, what, ...about }));
    if (bytes) phone.postMessage(bytes);
  });
  const end = (id, how, value) => { const w = waiting.get(id); waiting.delete(id); if (w) w[how](value); };
  const whole = () => { if (coming.got.length === coming.files.length) { const { id, files, text, got } = coming; coming = null; end(id, 'ok', { text, files: files.map((f, i) => ({ ...f, bytes: got[i] })) }); } };
  phone.onmessage = ({ data }) => {
    if (typeof data !== 'string') { coming.got.push(data); return whole(); }
    const m = JSON.parse(data);
    if (m.error) end(m.id, 'no', new Error(m.error));
    else if (m.files) { coming = { ...m, got: [] }; whole(); }
    else end(m.id, 'ok', m.answer);
  };

  const send = async (what, file) => ask(what, { name: file.name, type: file.type.split(';')[0] }, await file.arrayBuffer());
  window.devicePlatform = {
    web: false,
    version: window.androidVersion,
    save: (file) => send('save', file),
    canShare: () => true,
    share: (file) => send('share', file),
    received: async () => {
      const { files, text } = await ask('received');
      if (!files.length && !text) return null;
      return { text, files: files.map(f => new File([f.bytes], f.name, { type: 'text/csv' })), done: () => ask('done') };
    },
    keep: async () => true,                 // it goes away with the app. README.md says in which rare case it could before
    updates: async () => {},
  };

  // The bars of the phone have the colour of the page: green while it starts, and then the one of the light or dark mode
  let open = false;
  const paint = () => { if (open) ask('colour', { colour: getComputedStyle(document.documentElement).getPropertyValue('--bg-app').trim() }); };
  document.addEventListener('DOMContentLoaded', () => new MutationObserver(paint).observe(document.documentElement, { attributes: true, attributeFilter: ['data-theme'] }));
  window.addEventListener('device-open', () => { open = true; paint(); ask('open'); });
})();
