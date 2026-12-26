// Opens a copy outside the app: gives the .tar.gz that is inside. The format is in docs/COPIAS.md.
//
//     node open-copy.mjs "FinanceTracker copy 2026-01-31.txt" copy.tar.gz          (it asks for the password if there is one)
import { existsSync, readFileSync, writeFileSync } from 'node:fs';
import { createInterface } from 'node:readline/promises';
import './copy.js';

const [from, to] = process.argv.slice(2);
if (!from || !to || existsSync(to)) { console.error('node open-copy.mjs <copy> <new file.tar.gz>'); process.exit(2); }
try {
  const found = deviceCopy.read(new Uint8Array(readFileSync(from)));
  let raw = found.raw;
  if (!raw) {
    const ask = createInterface({ input: process.stdin, output: process.stderr });
    raw = await found.locked(await ask.question('Password (it is seen while you type): '));
    ask.close();
  }
  writeFileSync(to, raw, { mode: 0o600 });
  console.error(`Done: ${to}. Inside, finance.db opens with any SQLite program.`);
} catch (e) { console.error(e.message); process.exit(1); }
