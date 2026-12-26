// The file of a copy: how it is written, read and encrypted (docs/COPIAS.md). Without page: open-copy.mjs uses it too.
//
// A text file, because phones share texts and not every kind of file:
//   some lines for people / a line with JSON / the contents in base64
// With a password, the contents are AES-256-GCM, with a key made from it by PBKDF2-SHA-256. The line of JSON is authenticated.
globalThis.deviceCopy = (() => {
  const FORMAT = 'financetracker-copy', ROUNDS = 600000, MOST_ROUNDS = 10000000;
  const utf8 = (text) => new TextEncoder().encode(text);
  const random = (n) => crypto.getRandomValues(new Uint8Array(n));
  function base64(raw) {
    let out = '';
    for (let i = 0; i < raw.length; i += 32766) out += btoa(String.fromCharCode(...raw.subarray(i, i + 32766)));       // a multiple of 3
    return out;
  }
  const bytes = (text) => Uint8Array.from(atob(text), c => c.charCodeAt(0));

  async function key(password, salt, rounds, use) {
    const made = await crypto.subtle.importKey('raw', utf8(password.normalize('NFC')), 'PBKDF2', false, ['deriveKey']);
    return crypto.subtle.deriveKey({ name: 'PBKDF2', hash: 'SHA-256', salt, iterations: rounds }, made, { name: 'AES-GCM', length: 256 }, false, [use]);
  }

  /** `raw`: the .tar.gz of a copy. The text of the file. */
  async function write(raw, password, made) {
    const about = { format: FORMAT, version: 1, made, encryption: null };
    let body = raw;
    if (password) {
      const salt = random(16), iv = random(12);
      about.encryption = { name: 'AES-256-GCM', key: 'PBKDF2-SHA-256', iterations: ROUNDS, salt: base64(salt), iv: base64(iv) };
      const line = JSON.stringify(about);
      body = new Uint8Array(await crypto.subtle.encrypt({ name: 'AES-GCM', iv, additionalData: utf8(line) }, await key(password, salt, ROUNDS, 'encrypt'), raw));
    }
    return `This is a copy of your data in FinanceTracker${password ? ', protected with a password' : '. It is not encrypted: keep it somewhere private'}.\n`
      + 'To use it, open the app, go to Settings, choose "Restore a copy" and pick this file.\n\n'
      + `${JSON.stringify(about)}\n${base64(body).replace(/.{1,100}/g, '$&\n')}`;
  }

  /** What a file is: { raw } if it can be read, { locked: open(password) } if it has a password. Anything else is an error. */
  function read(contents) {
    if (contents[0] === 0x1f && contents[1] === 0x8b) return { raw: contents };
    const lines = new TextDecoder().decode(contents).split(/\r?\n/), at = lines.findIndex(l => l.startsWith('{'));
    let about = null;
    try { about = JSON.parse(lines[at]); } catch (e) { /* said below */ }
    if (about?.format !== FORMAT) throw new Error('This file is not a copy of FinanceTracker.');
    if (about.version !== 1) throw new Error('This copy was made by a newer version. Update the app first.');
    let body;
    try { body = bytes(lines.slice(at + 1).join('').replace(/\s/g, '')); } catch (e) { throw new Error('This copy is damaged or incomplete.'); }
    const how = about.encryption;
    if (!how) return { raw: body, made: about.made };
    if (how.name !== 'AES-256-GCM' || how.key !== 'PBKDF2-SHA-256' || !(how.iterations > 0 && how.iterations <= MOST_ROUNDS)) throw new Error('This copy is protected in a way that this version does not know.');
    return {
      made: about.made,
      locked: async (password) => {
        try {
          const secret = await key(password, bytes(how.salt), how.iterations, 'decrypt');
          return new Uint8Array(await crypto.subtle.decrypt({ name: 'AES-GCM', iv: bytes(how.iv), additionalData: utf8(lines[at]) }, secret, body));
        } catch (e) { throw new Error('That is not the password of this copy, or the file is damaged.'); }
      },
    };
  }
  return { write, read };
})();
