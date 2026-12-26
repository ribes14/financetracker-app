"""Builds the public site: the page that explains the app, and the app itself, that runs in the browser.

    python3 src/backend/device/build.py --out build/site --url https://... --source https://github.com/...

The result is a folder of files for any web server. The same code always gives the same files, byte by byte: anybody can
build it and compare it with what a site serves (`--compare https://...`). It needs Python 3.11 or newer and Node 22 or newer.

`--url` is the public address, only for the preview of a link and to know the folder in `_headers`. `--source` is where
the code is. Without them it also works, with fewer links. `--android` says in the pages that there is an Android app, in the
releases of `--source`: only once it is there.
"""
import argparse
import hashlib
import html
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import urllib.error
import urllib.parse
import urllib.request

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from device import runtime  # noqa: E402

BACKEND = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SRC = os.path.dirname(BACKEND)
FRONTEND, WEB = os.path.join(SRC, "frontend"), os.path.join(SRC, "web")
DEVICE = os.path.join(FRONTEND, "device")
ANDROID = os.path.join(os.path.dirname(SRC), "android")

FIRST = ("version.js", "platform.js", "copy.js", "boot.js")                # before the scripts of the app
LAST = ("device.js", "measure.js")                          # and after them
LOADED = ("worker.js", "load.js", "device.css")
LARGEST = 25 * 1024 * 1024                                  # of one file, in Cloudflare Pages
LONGEST = 2000                                              # of one line of _headers

# What each part of the site may do. It goes inside the pages, so it also works where a server cannot send headers.
# The worker, that is where the data is, has the policy of the page: it is made from a blob, and inherits it. It can connect to nothing.
_NOTHING = "default-src 'none'; form-action 'none'; base-uri 'none'"
POLICIES = {
    "web": f"{_NOTHING}; script-src 'self'; style-src 'self'; img-src 'self'; font-src 'self'",
    "app": f"{_NOTHING}; script-src 'self' blob: 'wasm-unsafe-eval'; worker-src 'self' blob:; connect-src 'none'; frame-src 'self'; style-src 'self' 'unsafe-inline'; "
           "img-src 'self' data: blob:; font-src 'self'; manifest-src 'self'",
    "loader": f"{_NOTHING}; script-src 'self'; connect-src 'self'",         # it brings the files of the app, and never has data
    "sw": f"{_NOTHING}; script-src 'self'; connect-src 'self'",
}
EVERYWHERE = {
    "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer", "Cross-Origin-Opener-Policy": "same-origin",
    "Permissions-Policy": "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
}

# What changes in the page of the app: (what it says, what it says here). Each one has to be there exactly once
CHANGES = (
    ('<head>\n  <meta charset="UTF-8">\n', '<head>\n  <meta charset="UTF-8">\n  <meta http-equiv="Content-Security-Policy" content="{policy}">\n'),
    ('maximum-scale=1.0, user-scalable=no">', 'viewport-fit=cover">'),
    ('<title>Personal Finance Dashboard</title>', '<title>FinanceTracker</title>\n  <meta name="robots" content="noindex">\n  <meta name="apple-mobile-web-app-capable" content="yes">\n'
     '  <meta name="mobile-web-app-capable" content="yes">\n  <meta name="apple-mobile-web-app-title" content="FinanceTracker">'),
    ('href="/manifest.webmanifest"', 'id="device-manifest" href="manifest.webmanifest"'),
    ('  <link rel="stylesheet" href="flow.css">\n', '  <link rel="stylesheet" href="flow.css">\n  <link rel="stylesheet" href="device.css">\n'),
    ('              <a class="set-row" href="/logout"><span><strong>Log out</strong></span></a>\n', ''),
    ('<body>\n', '<body>\n{start}'),
    ('  <script src="app.js"></script>\n', "".join(f'  <script src="{n}"></script>\n' for n in FIRST) + '  <script src="app.js"></script>\n'),
    ('  <script>if ("serviceWorker" in navigator) navigator.serviceWorker.register("/sw.js").catch(() => {});</script>\n', "".join(f'  <script src="{n}"></script>\n' for n in LAST)),
)
# Words that are only right with a server
TEXTS = (("The server did not answer", "The app did not answer"), ("The server does not answer", "The app is not answering"),
         ("Changes apply on all your devices.", ""))
START = """  <div id="device-start">
    <img src="/icons/icon.svg" width="72" height="72" alt="">
    <h1>FinanceTracker</h1>
    <p id="device-step" role="status">Opening…</p>
    <div class="device-bar" id="device-bar"><i></i></div>
    <div id="device-more"><p class="device-late">Taking too long? Reload the page.</p><noscript>The app needs JavaScript, and your browser has it turned off.</noscript></div>
  </div>
"""


class BuildProblem(RuntimeError):
    pass


def read(*path):
    with open(os.path.join(*path), "rb") as f:
        return f.read()


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


# The app asks this once, about data that came from Notion. Here there is none, so the rest of that code does not travel
NOTHING_MIGRATED = b'"""Nothing here comes from Notion."""\n\n\ndef replaceable(db):\n    return False\n\n\ndef mark(db, at):\n    pass\n'


def code():
    """The app for the browser: {path: contents}. Only what is in the repository, never anything from a data folder."""
    out = {n: read(BACKEND, n) for n in ("app.py", "rules.default.json", "device/__init__.py", "device/browser.py")}
    out |= {"ft/notion_import/__init__.py": b"", "ft/notion_import/build.py": NOTHING_MIGRATED}
    for root, folders, names in os.walk(os.path.join(BACKEND, "ft")):
        folders[:] = sorted(f for f in folders if f not in ("__pycache__", "notion_import"))
        for n in names:
            if n.endswith((".py", ".sql")) and not n.startswith("notion"):
                out[os.path.relpath(os.path.join(root, n), BACKEND).replace(os.sep, "/")] = read(root, n)
    return out


def page():
    """(the page of the app, still with its files side by side, [the files of the frontend that it uses])."""
    text = read(FRONTEND, "index.html").decode("utf-8")
    shared = re.findall(r'<(?:script src|link rel="stylesheet" href)="([^"/:]+)"', text)
    for old, new in CHANGES:
        if text.count(old) != 1:
            raise BuildProblem(f"index.html changed, and build.py does not know it: {old.strip()!r}")
        text = text.replace(old, new.replace("{policy}", POLICIES["app"]).replace("{start}", START))
    return text, shared


def _app(made, about):
    """The files of the app in /app/, and its version. Everything that can change goes in a folder with the name of the
    version, so a page never uses files of another one."""
    text, shared = page()
    inner = {}
    for n in shared:
        raw = read(FRONTEND, n)
        if n.endswith(".js"):
            for old, new in TEXTS:
                raw = raw.replace(old.encode(), new.encode())
        inner[n] = raw
    inner |= {n: read(DEVICE, n) for n in FIRST[1:] + LAST + LOADED}
    inner |= {f"fonts/{n}": read(FRONTEND, "fonts", n) for n in sorted(os.listdir(os.path.join(FRONTEND, "fonts"))) if n.endswith(".woff2")}
    inner |= {n: read(made, n) for n in ("app.bin", "start.bin")}
    python = {n: read(runtime.path_of(n)) for n in ("pyodide.mjs", "pyodide.asm.mjs", "pyodide.asm.wasm", "python_stdlib.zip", "pyodide-lock.json")}
    python["packages.bin"] = read(made, "packages.bin")
    engine = digest("".join(f"{n} {digest(b)}\n" for n, b in sorted(python.items())).encode())[:12]
    outer = {"manifest.webmanifest": None, "manifest-share.webmanifest": None}
    base = json.loads(read(DEVICE, "manifest.webmanifest"))
    outer["manifest-share.webmanifest"] = _json(base)
    outer["manifest.webmanifest"] = _json({k: v for k, v in base.items() if k != "share_target"})
    loader = read(DEVICE, "loader.html").decode().replace("{policy}", POLICIES["loader"])
    sw = read(DEVICE, "sw.js")

    seen = hashlib.sha256(json.dumps(about, sort_keys=True).encode())
    for n, raw in sorted((inner | {"index": text.encode(), "loader": loader.encode(), "sw": sw, "engine": engine.encode()} | outer).items()):
        seen.update(f"{n}\0{len(raw)}\0".encode() + raw)
    version = seen.hexdigest()[:12]
    here, there = f"v/{version}/", f"python/{engine}/"
    bring = {"worker": here + "worker.js", "app": here + "app.bin", "start": here + "start.bin", "packages": there + "packages.bin", "pyodide": there + "pyodide.mjs",
             "module": there + "pyodide.asm.mjs", "wasm": there + "pyodide.asm.wasm", "stdlib": there + "python_stdlib.zip", "lock": there + "pyodide-lock.json"}
    out = {here + n: raw for n, raw in inner.items()} | {there + n: raw for n, raw in python.items()}
    files = {k: [url, len(out[url]), digest(out[url])] for k, url in bring.items()}
    out[here + "version.js"] = f"window.FT = {json.dumps({'version': version, 'python': runtime.VERSION, **about, 'files': files}, indent=1)};\n".encode()

    def moved(m):
        return f'{m[1]}="{here}{m[2]}"' if here + m[2] in out else m[0]
    text = re.sub(r'\b(src|href)="([^"/:]+)"', moved, text).replace('="/icons/', '="../icons/')
    if left := re.findall(r'\b(?:src|href)="(?:/|\w+:)[^"]*"', text):
        raise BuildProblem(f"The page of the app uses something that is not in the site: {left}")
    out["index.html"] = text.encode()
    out["loader/index.html"] = loader.replace("{here}", f"../{here}").encode()
    out |= outer
    keep = ["./", "loader/", *outer, "../icons/icon.svg", "../icons/icon-192.png"]
    lists = {"VERSION": version, "ENGINE": engine, "PAGES": keep,
             "FILES": {n: digest(b) for n, b in sorted(out.items()) if n.startswith("v/")}, "PYTHON": {n: digest(b) for n, b in sorted(out.items()) if n.startswith("python/")}}
    out["sw.js"] = "".join(f"const {k} = {json.dumps(v)};\n" for k, v in lists.items()).encode() + sw
    return {f"app/{n}": raw for n, raw in out.items()}, version


def _json(what):
    return (json.dumps(what, indent=2, ensure_ascii=False) + "\n").encode()


def _pages(about, version):
    """The pages that explain the app, in both languages. `{{name}}` is a value, and <!--if name-->...<!--end--> needs it."""
    layout = read(WEB, "layout.html").decode()
    out, texts = {}, json.loads(read(WEB, "pages.json"))
    for path, p in texts["pages"].items():
        words = texts["words"][p["lang"]]
        up = (urllib.parse.urlsplit(about["url"]).path or "/") if path == "404.html" else "../" * path.count("/") or "./"      # that one is seen at any address
        other = texts["pages"].get(p.get("other")) and p["other"]
        body = read(WEB, p["body"]).decode()
        if "{{licences}}" in body:
            body = body.replace("{{licences}}", html.escape(read(runtime.path_of("LICENSES.txt")).decode() + "\n" + "=" * 78 + "\n" + read(FRONTEND, "fonts", "OFL.txt").decode()
                                + ("\n" + "=" * 78 + "\n" + read(ANDROID, "licences.txt").decode() if about.get("android") else "")))
        values = {**words, **{k: html.escape(v) for k, v in about.items() if v}, "title": p["title"], "description": p["description"], "lang": p["lang"], "up": up, "version": version,
                  "python": runtime.VERSION, "policy": POLICIES["web"], "path": path, "other_url": None if other is None else up + (other or "?es"), "page": p["body"].rpartition("/")[2].removesuffix(".html"),
                  "picture": f"{about['url'] or up}pictures/link-{p['lang']}.png"}
        text = layout.replace("{{body}}", body)
        text = re.sub(r"<!--if (\w+)-->(.*?)(?:<!--else-->(.*?))?<!--end-->", lambda m: m[2] if values.get(m[1]) else m[3] or "", text, flags=re.S)
        text = re.sub(r"\{\{(\w+)\}\}", lambda m: str(values[m[1]]), text)
        out[path + "index.html" if not path.endswith(".html") else path] = text.encode()
    for n in ("web.css", "web.js"):
        out[n] = read(WEB, n)
    out |= {f"pictures/{n}": read(WEB, "pictures", n) for n in sorted(os.listdir(os.path.join(WEB, "pictures"))) if n.endswith((".webp", ".png"))}
    out |= {f"icons/{n}": read(FRONTEND, "icons", n) for n in sorted(os.listdir(os.path.join(FRONTEND, "icons"))) if n.endswith((".svg", ".png"))}
    out |= {f"fonts/{n}": read(FRONTEND, "fonts", n) for n in sorted(os.listdir(os.path.join(FRONTEND, "fonts"))) if n.endswith(".woff2")}
    out["robots.txt"] = b"User-agent: *\nAllow: /\n"
    return out


def headers(files, base="/"):
    """`_headers` for Cloudflare Pages. When two rules fit a file it joins their values, so no header is in two rules."""
    rules = [("/*", EVERYWHERE)]
    rules += [(f"/{n.removesuffix('index.html')}", {"Content-Security-Policy": f"{POLICIES['web']}; frame-ancestors 'none'"})
              for n in sorted(files) if n.endswith("index.html") and not n.startswith("app/")]
    rules += [("/app/", {"Content-Security-Policy": f"{POLICIES['app']}; frame-ancestors 'none'"}),
              ("/app/loader/", {"Content-Security-Policy": f"{POLICIES['loader']}; frame-ancestors 'self'"}),
              ("/app/sw.js", {"Content-Security-Policy": POLICIES["sw"], "Cache-Control": "no-cache"}),
              ("/app/v/*", {"Cache-Control": "public, max-age=31536000, immutable"}),
              ("/app/python/*", {"Cache-Control": "public, max-age=31536000, immutable"})]
    text = "".join(f"{base.rstrip('/')}{path}\n" + "".join(f"  {k}: {v}\n" for k, v in what.items()) for path, what in rules)
    if max(map(len, text.splitlines())) > LONGEST or len(rules) > 100:
        raise BuildProblem("_headers is over the limits of Cloudflare Pages")
    return text.encode()


MADE = ("app.bin", "start.bin", "packages.bin")


def _prepare(made, cache):
    """app.bin, start.bin and packages.bin in the folder `made`."""
    zipped = runtime.pack(code())
    key = digest(zipped + read(BACKEND, "device", "snapshot.mjs") + json.dumps(runtime.FILES).encode())[:16]
    kept = cache and os.path.join(cache, key)
    if kept and all(os.path.exists(os.path.join(kept, n)) for n in MADE):
        for n in MADE:
            shutil.copy(os.path.join(kept, n), made)
        return
    with open(os.path.join(made, "app.zip"), "wb") as f:
        f.write(zipped)
    print("Preparing the start of the app (about a minute)…", flush=True)
    env = {k: v for k, v in os.environ.items() if k in ("PATH", "HOME", "SYSTEMROOT", "TEMP", "TMP")} | {"TZ": "UTC", "LANG": "C"}
    subprocess.run(["node", os.path.join(BACKEND, "device", "snapshot.mjs"), os.path.dirname(runtime.path_of("x")), f.name, made], check=True, env=env)
    if kept:
        os.makedirs(kept, exist_ok=True)
        for n in MADE:
            shutil.copy(os.path.join(made, n), kept)


def site(about, cache=None):
    """{path: contents} of the whole site. `cache`: a folder where the slow part stays, to build again without waiting."""
    runtime.prepare()
    with tempfile.TemporaryDirectory() as made:
        _prepare(made, cache)
        out, version = _app(made, about)
    out |= _pages(about, version)
    out["version.json"] = _json({"version": version, "python": runtime.VERSION, **about})
    out["_headers"] = headers(out, urllib.parse.urlsplit(about["url"]).path or "/")
    if heavy := [n for n, b in out.items() if len(b) > LARGEST]:
        raise BuildProblem(f"Too large for Cloudflare Pages: {heavy}")
    out["SHA256SUMS.txt"] = "".join(f"{digest(b)}  {n}\n" for n, b in sorted(out.items())).encode()
    return out, version


def write(files, folder):
    """The folder ends with these files and nothing else. One that was not made here is not touched."""
    if os.path.isdir(folder) and os.listdir(folder):
        if not os.path.exists(os.path.join(folder, "SHA256SUMS.txt")):
            raise BuildProblem(f"{folder} has other things. Choose an empty folder.")
        shutil.rmtree(folder)
    for name, raw in files.items():
        path = os.path.join(folder, *name.split("/"))
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "wb") as f:
            f.write(raw)


def compare(address):
    """Is what that site serves what this code builds? [what is different]"""
    address = address.rstrip("/") + "/"

    def get(name):
        ask = urllib.request.Request(address + urllib.parse.quote(name.removesuffix("index.html")), headers={"User-Agent": "FinanceTracker build check"})
        try:
            with urllib.request.urlopen(ask, timeout=120) as r:
                return r.read()
        except urllib.error.HTTPError as ex:
            return f"HTTP {ex.code}".encode()
    said = json.loads(get("version.json"))
    mine, version = site({"url": said.get("url", ""), "source": said.get("source", "")} | {k: v for k, v in said.items() if k == "android"})
    print(f"The site says version {said['version']}, and this code gives {version}.")
    return [n for n, raw in sorted(mine.items()) if n not in ("_headers", "404.html") and get(n) != raw]        # those two are not served by their name


def _address(text, end=""):
    text = text.strip()
    if text and not re.fullmatch(r"https?://[\w.-]+(?::\d+)?(?:/[\w./~-]*)?", text):
        raise BuildProblem(f"{text!r} is not an address")
    return text.rstrip("/") + end if text else ""


def main():
    ask = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ask.add_argument("--out", default=os.path.join(os.path.dirname(SRC), "build", "site"))
    ask.add_argument("--url", default=os.environ.get("SITE_URL", ""))
    ask.add_argument("--source", default=os.environ.get("SOURCE_URL", ""))
    ask.add_argument("--android", action="store_true", default=bool(os.environ.get("ANDROID_APP")), help="there is an Android app to download, in the releases of --source")
    ask.add_argument("--cache", metavar="FOLDER", help="keep the slow part there, to work on the screens")
    ask.add_argument("--compare", metavar="ADDRESS", help="is that site what this code builds?")
    asked = ask.parse_args()
    if asked.compare:
        different = compare(_address(asked.compare))
        print("Different: " + ", ".join(different) if different else "Every file is the same.")
        sys.exit(bool(different))
    about = {"url": _address(asked.url, "/"), "source": _address(asked.source)}
    if asked.android:                                       # not there at all if there is no app: the site is the same as before
        if not about["source"]:
            raise BuildProblem("--android needs --source: the app is downloaded from its releases")
        about["android"] = "yes"
    files, version = site(about, asked.cache)
    write(files, asked.out)
    first = sum(len(b) for n, b in files.items() if n.startswith("app/"))
    print(f"Version {version}: {len(files)} files, {sum(map(len, files.values())) / 1e6:.1f} MB ({first / 1e6:.1f} MB are the app) in {os.path.abspath(asked.out)}")
    print(f"Checksum of the whole site: {digest(files['SHA256SUMS.txt'])}")
    for k in about:
        if not about[k]:
            print(f"NOTE: without --{k}, " + {"url": "the preview of a shared link has no picture, and _headers is for the root of a site.", "source": "the pages do not link to the code."}[k])


if __name__ == "__main__":
    try:
        main()
    except (BuildProblem, runtime.RuntimeProblem, OSError, subprocess.CalledProcessError) as ex:
        sys.exit(f"ERROR: {ex}")
