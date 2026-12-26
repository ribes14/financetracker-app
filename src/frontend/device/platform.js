// Everything that depends on where the app runs: choosing, saving, sharing and receiving files, installing and updating.
// This is the version for a browser. Another container (for example, an Android app that shows these same files) can bring
// its own: an object with these functions in window.devicePlatform, before this script runs. Nothing else has to change.
//
// The <input type="file"> of Import is the one of the browser: a WebView answers it in its onShowFileChooser. The files that the
// rest of the app saves go through `save` too, because of the listener at the end.
(() => {
  const base = {
    /** The person can install it, and has to be told about copies and new versions. */
    web: true,
    /** The version of the app that contains the site, if there is one. */
    version: '',

    /** One file, or null if the person changes their mind. */
    pick: (accept) => new Promise(ok => {
      const input = document.createElement('input');
      input.type = 'file';
      input.accept = accept;
      input.hidden = true;
      const end = () => { input.remove(); ok(input.files[0] || null); };
      input.onchange = end;
      input.oncancel = end;
      document.body.append(input);
      input.click();
    }),

    /** `file`: a File. True when it is in the hands of the browser. */
    save: async (file) => {
      const link = document.createElement('a');
      link.href = URL.createObjectURL(file);
      link.download = file.name;
      document.body.append(link);
      link.click();
      link.remove();
      setTimeout(() => URL.revokeObjectURL(link.href), 60000);      // phones may still be asking where to put it
      return true;
    },

    canShare: (file) => { try { return Boolean(navigator.canShare?.({ files: [file] })); } catch (e) { return false; } },
    /** False if the person closes the menu. */
    share: async (file) => {
      try { await navigator.share({ files: [file], title: file.name }); return true; }
      catch (e) { if (e.name === 'AbortError') return false; throw e; }
    },

    /** Statements shared from another app: { files: [File], text, done() }, or null. sw.js left them in the device. */
    received: async () => {
      if (!window.isSecureContext) return null;
      const asked = (r) => new Promise((ok, no) => { r.onsuccess = () => ok(r.result); r.onerror = () => no(r.error); });
      const r = indexedDB.open('ft-device-shared', 1);
      r.onupgradeneeded = () => r.result.createObjectStore('files', { autoIncrement: true });
      const db = await asked(r), store = (mode) => db.transaction('files', mode).objectStore('files');
      const [found, keys] = await Promise.all([asked(store('readonly').getAll()), asked(store('readonly').getAllKeys())]);
      if (!found.length) { db.close(); return null; }
      return { files: found.flatMap(f => f.files), text: found.map(f => f.text).find(Boolean) || '', done: async () => { for (const k of keys) await asked(store('readwrite').delete(k)); db.close(); } };
    },

    /** Ask the system not to delete the data. True, false, or null when it cannot be known. */
    keep: async (ask) => {
      try { return await navigator.storage.persisted() || (ask ? await navigator.storage.persist() : false); } catch (e) { return null; }
    },

    /** Open without connection, and know about new versions. `found(use)`: there is one, and `use()` changes to it.
        `changed()`: another window changed to it. */
    updates: async (found, changed) => {
      if (!('serviceWorker' in navigator)) return;
      const had = Boolean(navigator.serviceWorker.controller);
      let mine = false;
      navigator.serviceWorker.addEventListener('controllerchange', () => { if (mine) location.reload(); else if (had) changed(); });
      const all = await navigator.serviceWorker.register('sw.js', { scope: './', updateViaCache: 'none' });
      const look = () => { if (all.waiting && all.active) { const next = all.waiting; found(() => { mine = true; next.postMessage('go'); }); } };
      const follow = (sw) => sw?.addEventListener('statechange', look);
      look();
      follow(all.installing);
      all.addEventListener('updatefound', () => follow(all.installing));
      let last = Date.now();
      document.addEventListener('visibilitychange', () => {
        if (document.visibilityState === 'visible' && Date.now() - last > 6 * 3600e3) { last = Date.now(); all.update().catch(() => {}); }
      });
      // Until now nothing could receive a shared file, and it would have gone to the server. The browser only offers it from here on
      navigator.serviceWorker.ready.then(() => { document.getElementById('device-manifest').href = 'manifest-share.webmanifest'; });
    },
  };
  window.devicePlatform = Object.assign(base, window.devicePlatform);
  if (!window.devicePlatform.web) {               // a WebView does not know how to download a blob
    const { createObjectURL } = URL, last = new Map();
    URL.createObjectURL = (what) => { const url = createObjectURL.call(URL, what); last.clear(); last.set(url, what); return url; };
    document.addEventListener('click', (e) => {
      const link = e.target.closest?.('a[download][href^="blob:"]'), blob = link && last.get(link.href);
      if (!blob) return;
      e.preventDefault();
      window.devicePlatform.save(new File([blob], link.download, { type: blob.type }));
    }, true);
  }
})();
