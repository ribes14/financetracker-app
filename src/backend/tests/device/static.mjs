// A server of files, as simple as any other, that writes down everything that it receives. For the tests of the site.
//
//     node static.mjs <folder> [--headers] [--base /some/folder/] [--port 0] [--lan]
//
// --headers: follows the file _headers, as Cloudflare Pages does. Without it, it is as GitHub Pages: no header of its own.
import { existsSync, readFileSync, statSync } from 'node:fs';
import { createServer } from 'node:http';
import { extname, join } from 'node:path';
import { fileURLToPath } from 'node:url';

const TYPES = { '.html': 'text/html; charset=utf-8', '.css': 'text/css', '.js': 'text/javascript', '.mjs': 'text/javascript', '.json': 'application/json', '.webmanifest': 'application/manifest+json',
  '.wasm': 'application/wasm', '.svg': 'image/svg+xml', '.png': 'image/png', '.webp': 'image/webp', '.woff2': 'font/woff2', '.txt': 'text/plain; charset=utf-8', '.zip': 'application/zip' };

/** [[pattern, {name: value}]] of a _headers file: https://developers.cloudflare.com/pages/configuration/headers/ */
export function readRules(text) {
  const rules = [];
  for (const line of text.split('\n').filter(Boolean)) {
    if (/^\s/.test(line)) { const at = line.indexOf(':'); rules.at(-1)[1][line.slice(0, at).trim()] = line.slice(at + 1).trim(); }
    else rules.push([new RegExp(`^${line.trim().replace(/[.+?^${}()|[\]\\]/g, '\\$&').replace('*', '.*')}$`), {}]);
  }
  return rules;
}
export function headersFor(rules, path) {
  const out = {};
  for (const [pattern, set] of rules) if (pattern.test(path)) for (const [k, v] of Object.entries(set)) out[k] = out[k] ? `${out[k]}, ${v}` : v;
  return out;
}

export async function serveFolder(folder, { headers = false, base = '/', port = 0, host = '127.0.0.1' } = {}) {
  const received = [];
  let root = folder;
  const server = createServer((q, r) => {
    const body = [];
    q.on('data', d => body.push(d));
    q.on('end', () => {
      const url = new URL(q.url, 'http://x'), path = decodeURIComponent(url.pathname);
      let file = path.startsWith(base) ? join(root, path.slice(base.length), path.endsWith('/') ? 'index.html' : '') : null;
      if (!file?.startsWith(root) || !existsSync(file) || statSync(file).isDirectory()) file = null;
      const status = q.method !== 'GET' && q.method !== 'HEAD' ? 405 : file ? 200 : 404;
      received.push({ method: q.method, path, query: url.search.slice(1), headers: q.headers, body: Buffer.concat(body).toString('latin1'), status });
      const rules = headers ? readRules(readFileSync(join(root, '_headers'), 'utf8')) : [];
      const lost = join(root, '404.html'), contents = status === 200 ? readFileSync(file) : status === 404 && existsSync(lost) ? readFileSync(lost) : 'No';
      r.writeHead(status, { 'Content-Type': TYPES[file ? extname(file) : '.html'] || 'application/octet-stream', 'Cache-Control': headers ? 'public, max-age=0, must-revalidate' : 'max-age=600', ...headersFor(rules, path) }).end(q.method === 'HEAD' ? '' : contents);
    });
  });
  await new Promise((ok, no) => { server.once('error', no); server.listen(port, host, ok); });
  const at = server.address().port;
  return {
    port: at, base, url: `http://localhost:${at}${base.replace(/\/$/, '')}`, requests: () => received,
    /** From now on, the files of another folder: a new version was published. */
    publish: (other) => { root = other; },
    stop: () => new Promise(ok => { server.close(ok); server.closeAllConnections(); }),
  };
}

if (process.argv[1] === fileURLToPath(import.meta.url)) {
  const args = process.argv.slice(2), after = (name) => (args.includes(name) ? args[args.indexOf(name) + 1] : undefined);
  const s = await serveFolder(args[0], { headers: args.includes('--headers'), base: after('--base') || '/', port: Number(after('--port') || 0), host: args.includes('--lan') ? '0.0.0.0' : '127.0.0.1' });
  console.log(s.url + '/');
}
