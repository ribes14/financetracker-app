"""How the public site is built (device/build.py). The site itself is tried in a browser: tests/device/*.test.mjs."""
import gzip
import io
import json
import os
import re
import subprocess
import zipfile
from importlib.metadata import version
from pathlib import Path

import pytest

from device import build, runtime

ABOUT = {"url": "https://example.net/finance/", "source": "https://example.com/code"}


@pytest.fixture
def python(tmp_path, monkeypatch):
    """Python for the browser, without downloading it, and the prepared start, without making it."""
    files = {n: f"{n} for the test".encode() for n in runtime.FILES}
    monkeypatch.setattr(runtime, "FILES", {n: runtime.digest(b) for n, b in files.items()})
    monkeypatch.setattr(runtime, "build", lambda: files)
    monkeypatch.setattr(runtime, "FOLDER", str(tmp_path / "runtime"))

    def prepare(made, cache):
        for n in build.MADE:
            (Path(made) / n).write_bytes(gzip.compress(n.encode(), mtime=0))
    monkeypatch.setattr(build, "_prepare", prepare)


@pytest.fixture
def site(python):
    return build.site(ABOUT)[0]


def policy(html):
    text = re.search(r'http-equiv="Content-Security-Policy" content="([^"]+)"', html)[1]
    return {d.split()[0]: d.split()[1:] for d in text.split("; ")}


def test_the_same_code_gives_the_same_files(site, python):
    assert build.site(ABOUT)[0] == site
    sums = dict(reversed(line.split("  ")) for line in site["SHA256SUMS.txt"].decode().splitlines())
    assert sums == {n: build.digest(b) for n, b in site.items() if n != "SHA256SUMS.txt"}
    assert json.loads(site["version.json"])["source"] == ABOUT["source"]


def test_any_change_is_another_version(python, monkeypatch):
    read, first = build.read, build.site(ABOUT)[1]
    for name in ("style.css", "worker.js", "sw.js", "index.html"):
        monkeypatch.setattr(build, "read", lambda *path: read(*path) + (b"\n" if path[-1] == name else b""))
        assert build.site(ABOUT)[1] != first, name


def test_the_code_for_the_browser_is_only_code():
    code = build.code()
    assert {"app.py", "rules.default.json", "ft/storage/sqlite.py", "ft/migrations/0001_initial.sql", "device/browser.py"} <= set(code)
    assert not [n for n in code if not re.fullmatch(r"(app\.py|rules\.default\.json|device/(__init__|browser)\.py|ft/[\w/]+\.(py|sql))", n)]
    assert not [n for n in code if "storage/notion" in n]
    assert zipfile.ZipFile(io.BytesIO(runtime.pack(code))).testzip() is None


def test_every_page_uses_only_files_of_the_site(site):
    pages = [n for n in site if n.endswith(".html")]
    assert len(pages) == 11
    for name in pages:
        text = site[name].decode()
        base = "/finance/" if name == "404.html" else ""
        for tag, url in re.findall(r'<(link|script|img)\b[^>]*?\b(?:src|href)="([^"]+)"', text):
            if url.startswith(ABOUT["url"]):            # canonical: said, not asked
                continue
            path = url.removeprefix(base) if base else os.path.normpath(os.path.join(os.path.dirname(name), url))
            assert path in site, f"{name}: {url}"
        for url in re.findall(r'<a\b[^>]*?href="([^"]+)"', text):
            if url.startswith(ABOUT["source"]) or url.startswith("#"):
                continue
            path = os.path.normpath(os.path.join(os.path.dirname(name), (url.removeprefix(base) if base else url).split("?")[0]))
            assert any(p in site for p in (path, os.path.normpath(f"{path}/index.html"))), f"{name}: {url}"
        assert not re.search(r"<script(?![^>]*\bsrc=)|\son\w+=\"|\{\{|<!--if|<!--end|\{(?:policy|start|here)\}", text), name


def test_each_part_can_connect_only_where_it_has_to(site):
    for name in (n for n in site if n.endswith(".html")):
        p = policy(site[name].decode())
        assert p["default-src"] == p["form-action"] == p["base-uri"] == ["'none'"], name
        assert p.get("connect-src", ["'none'"]) == (["'self'"] if name == "app/loader/index.html" else ["'none'"]), name
        assert "http" not in str(p) and "*" not in str(p) and "'unsafe-eval'" not in str(p) and "'unsafe-inline'" not in p["script-src"], name
        assert ("blob:" in p["script-src"]) == (name == "app/index.html")


def test_the_headers_do_not_mix_two_policies(site):
    rules, now = {}, None
    for line in site["_headers"].decode().splitlines():
        assert len(line) <= 2000
        if line.startswith("/"):
            now = rules.setdefault(line, {})
        else:
            k, v = line.strip().split(": ", 1)
            now[k] = v
    assert all(r.startswith("/finance/") for r in rules) and len(rules) <= 100

    def seen(path):
        fit = [h for r, h in rules.items() if re.fullmatch(re.escape(r).replace(r"\*", ".*"), path)]
        names = [k for h in fit for k in h]
        assert len(names) == len(set(names)), f"{path} has two of the same"
        return {k: v for h in fit for k, v in h.items()}
    for name in site:
        h = seen("/finance/" + name.removesuffix("index.html"))
        assert h["X-Content-Type-Options"] == "nosniff"
        if name.endswith("index.html"):
            assert "frame-ancestors" in h["Content-Security-Policy"], name
    assert "connect-src 'none'" in seen("/finance/app/")["Content-Security-Policy"] and "connect-src 'self'" in seen("/finance/app/sw.js")["Content-Security-Policy"]
    assert "immutable" in seen(f"/finance/{next(n for n in site if n.endswith('start.bin'))}")["Cache-Control"] and "Cache-Control" not in seen("/finance/app/")


def test_the_page_of_the_app_has_everything_of_the_normal_one(site):
    page, shared = build.page()
    text = site["app/index.html"].decode()
    used = re.findall(r'<(?:script src|link rel="stylesheet" href)="v/\w+/([^"]+)"', text)
    assert [n for n in used if n in shared] == shared and used.index("boot.js") < used.index("app.js") < used.index("device.js")
    assert "fonts.g" not in text and "/logout" not in text and "user-scalable=no" not in text


def test_a_page_that_is_not_known_stops(python, monkeypatch):
    read = build.read
    monkeypatch.setattr(build, "read", lambda *path: read(*path).replace(b"<title>", b"<title >") if path[-1] == "index.html" and path[0] == build.FRONTEND else read(*path))
    with pytest.raises(build.BuildProblem, match="index.html changed"):
        build.site(ABOUT)


def test_a_file_that_is_too_large_stops(python, monkeypatch):
    monkeypatch.setattr(build, "LARGEST", 1000)
    with pytest.raises(build.BuildProblem, match="Too large"):
        build.site(ABOUT)


def test_without_address_nor_code_it_also_works(python):
    files, _ = build.site({"url": "", "source": ""})
    text = files["index.html"].decode()
    assert "example" not in text and 'rel="canonical"' not in text and "El enlace estará aquí" in text


def test_it_never_deletes_a_folder_that_is_not_its_own(tmp_path):
    (tmp_path / "mine.txt").write_text("x")
    with pytest.raises(build.BuildProblem, match="other things"):
        build.write({"a": b""}, str(tmp_path))
    build.write({"a/b": b"1", "SHA256SUMS.txt": b""}, str(tmp_path / "site"))
    build.write({"c": b"2", "SHA256SUMS.txt": b""}, str(tmp_path / "site"))
    assert sorted(p.name for p in (tmp_path / "site").iterdir()) == ["SHA256SUMS.txt", "c"]


def test_the_installed_app_takes_statements_only_once_it_can(site):
    before, after = (json.loads(site[f"app/{n}.webmanifest"]) for n in ("manifest", "manifest-share"))
    assert "share_target" not in before and after.pop("share_target")["action"] == "./share-target" and after == before
    assert all(not re.match(r"/|\w+:", u) for u in [before["start_url"], before["scope"], *(i["src"] for i in before["icons"])])


def test_a_python_file_that_is_not_the_expected_one_is_not_saved(python, monkeypatch):
    runtime.prepare()
    with open(runtime.path_of("pyodide.asm.wasm"), "ab") as f:
        f.write(b"something else")
    monkeypatch.setattr(runtime, "build", lambda: {n: b"not what was expected" for n in runtime.FILES})
    with pytest.raises(runtime.RuntimeProblem, match="nothing was saved"):
        runtime.prepare()


def test_a_download_with_another_checksum_stops(monkeypatch):
    monkeypatch.setattr(runtime.urllib.request, "urlopen", lambda url, timeout: io.BytesIO(b"something else"))
    with pytest.raises(runtime.RuntimeProblem, match="not the expected file"):
        runtime.build()


def test_the_packages_are_the_versions_of_the_server():
    pinned = dict(line.split("==") for line in (Path(build.BACKEND) / "requirements.txt").read_text().split())
    here = {m[1]: m[2] for p, _ in runtime.PACKAGES if (m := re.search(r"/([a-z]+)-([\d.]+)(?:-py|\.tar)", p))}
    assert here["flask"] == pinned["Flask"] and here["werkzeug"] == pinned["Werkzeug"] and version("flask") == here["flask"]


COPY = """import './copy.js';
const raw = new Uint8Array(100000).map((_, i) => i * 7), same = (a) => a.length === raw.length && a.every((x, i) => x === raw[i]);
const bytes = (t) => new TextEncoder().encode(t), wrong = async (f) => { try { await f(); return false; } catch (e) { return e.message; } };
const open = await deviceCopy.write(raw, '', '2026-01-01'), locked = await deviceCopy.write(raw, 'contraseña larga', '2026-01-01'), again = await deviceCopy.write(raw, 'contraseña larga', '2026-01-01');
const found = deviceCopy.read(bytes(locked.replace(/\\n/g, '\\r\\n')));
console.log(JSON.stringify({ gz: Boolean(deviceCopy.read(new Uint8Array([31, 139, 8])).raw), open: same(deviceCopy.read(bytes(open)).raw), locked: same(await found.locked('contraseña larga')), hidden: !found.raw,
  different: locked !== again, password: await wrong(() => found.locked('contraseña larg')), touched: await wrong(() => deviceCopy.read(bytes(locked.replace('2026-01-01', '2026-01-02'))).locked('contraseña larga')),
  cut: await wrong(() => deviceCopy.read(bytes(locked.slice(0, -60))).locked('contraseña larga')), other: await wrong(async () => deviceCopy.read(bytes('a,b\\n1,2'))), newer: await wrong(async () => deviceCopy.read(bytes(open.replace('"version":1', '"version":2')))) }));
"""


def test_the_file_of_a_copy():
    done = subprocess.run(["node", "--input-type=module", "-e", COPY], cwd=build.DEVICE, capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    said = json.loads(done.stdout)
    assert said.pop("password") == said.pop("touched") == said.pop("cut") == "That is not the password of this copy, or the file is damaged."
    assert "not a copy" in said.pop("other") and "newer version" in said.pop("newer")
    assert set(said.values()) == {True}
