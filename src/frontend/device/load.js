// The page with the data cannot connect to anything, not even to its own server. This other one, hidden inside it, brings
// the files of the app and hands them over. It never gets any data: the only thing it is told is which files are needed.
(() => {
  if (parent === window) return;
  const HERE = new URL('../', location.href), hex = (b) => [...new Uint8Array(b)].map(x => x.toString(16).padStart(2, '0')).join('');

  async function bring([url, size, sum], more) {
    for (let turn = 1; ; turn++) {
      let had = 0;
      try {
        const r = await fetch(new URL(url, HERE), { cache: turn > 1 ? 'reload' : 'default' });
        if (!r.ok) throw Object.assign(new Error(`${r.status}`), { gone: r.status === 404 });
        const out = new Uint8Array(size), reader = r.body.getReader();
        for (let part; !(part = await reader.read()).done;) {
          if (had + part.value.length > size) throw new Error('it is not the expected file');
          out.set(part.value, had);
          had += part.value.length;
          more(part.value.length);
        }
        // Only with https the browser can check it
        if (had !== size || (crypto.subtle && hex(await crypto.subtle.digest('SHA-256', out)) !== sum)) throw new Error('it is not the expected file');
        return out.buffer;
      } catch (e) {
        more(-had);
        if (e.gone || turn === 3) throw e;
      }
    }
  }

  onmessage = async ({ data, source }) => {
    if (source !== parent) return;
    const say = (what, move = []) => parent.postMessage(what, location.origin, move);
    let done = 0, last = 0;
    const all = data.files.reduce((n, [, [, size]]) => n + size, 0);
    const more = (n) => { done += n; if (performance.now() - last > 80 || done === all) { last = performance.now(); say({ done, all }); } };
    try {
      const files = Object.fromEntries(await Promise.all(data.files.map(async ([name, about]) => [name, await bring(about, more)])));
      say({ files }, Object.values(files));
    } catch (e) { say({ wrong: e.gone ? 'gone' : navigator.onLine === false ? 'offline' : e.message }); }
  };
  parent.postMessage({ ready: true }, location.origin);
})();
