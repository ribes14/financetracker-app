"""Python for the browser: what /device/ needs, downloaded from its official origin with a fixed version and checksum.

    python src/backend/device/runtime.py

Docker runs it when it builds the image. It is not in git (src/frontend/device/runtime/ is ignored). Running it again
downloads nothing if everything is already right. If a checksum is not the expected one, it stops and leaves nothing.
"""
import gzip
import hashlib
import io
import os
import sys
import tarfile
import urllib.request
import zipfile

VERSION = "314.0.8"
FOLDER = os.path.join(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))), "frontend", "device", "runtime")

PYODIDE = (f"https://github.com/pyodide/pyodide/releases/download/{VERSION}/pyodide-core-{VERSION}.tar.bz2",
           "ff3e5f9d9bc8e98ff30b99515535fc24d375994f47a978c61975d653e162ca37")
_PYPI = "https://files.pythonhosted.org/packages/"
# The same versions as requirements.txt, and what they need. Nothing of Notion: it is not used here
PACKAGES = (
    ("61/80/ffe1da13ad9300f87c93af113edd0638c75138c42a0994becfacac078c06/flask-3.0.3-py3-none-any.whl", "34e815dfaa43340d1d15a5c3a02b8476004037eb4840b34910c6e21679d288f3"),
    ("6c/69/05837f91dfe42109203ffa3e488214ff86a6d68b2ed6c167da6cdc42349b/werkzeug-3.0.6-py3-none-any.whl", "1bc0c2310d2fbb07b1dd1105eba2f7af72f322e1e455f2f93c993bee8c8a5f17"),
    ("62/a1/3d680cbfd5f4b8f15abc1d571870c5fc3e594bb582bc3b64ea099db13e56/jinja2-3.1.6-py3-none-any.whl", "85ece4451f492d0c13c5dd7c13a64681a86afae63a5f347908daf103ce6d2f67"),
    ("04/96/92447566d16df59b2a776c0fb82dbc4d9e07cd95062562af01e408583fc4/itsdangerous-2.2.0-py3-none-any.whl", "c6242fc49e35958c8b15141343aa660db5fc54d4f13a1db01a3f5891b98700ef"),
    ("31/7d/164b7ffc8624fe9efb4221bf9af485d5c1e41b9ae118045d2b6dc5457d8b/click-8.5.1-py3-none-any.whl", "8bb5376d2006950386f8c6427613334a2acadc5f559cb80e638d00b4df957e37"),
    ("10/cb/f2ad4230dc2eb1a74edf38f1a38b9b52277f75bef262d8908e60d957e13c/blinker-1.9.0-py3-none-any.whl", "ba0efaa9080b619ff2f3459d1d500c57bddea4a6b424b60a91141db6fd2f08bc"),
    ("38/9b/e422a865e1d5d57d0e509b4e0bf1c1a70a7f6382c29a5aa428df994c8bc8/markupsafe-3.0.4.tar.gz", "2e9ad7dd851bf45fab9f75cbff4cb493fee9979e8d8c7c9c3ee119022518edd6"),
)
# What is served, with the checksum of each file. LICENSES.txt is only to be read
FILES = {
    "pyodide.mjs": "1bb8cc14f9405aaa7cd4e00c12edd0a8539de9cc026618d6ee5a9663f367dc70",
    "pyodide.asm.mjs": "22514b8be6980e28a02c8b1d6387ce8dfe666fc4edf8d547cff5dce29ff4d972",
    "pyodide.asm.wasm": "e14d49ceca9b4a0e274ea918f3a898de2d3880b6e5573a6cfe1a2267ecc70329",
    "python_stdlib.zip": "2bd3394a145bfbbe5bbc9d9d6ab9136abbb986c6fef6c142b3a2962227aa5c28",
    "pyodide-lock.json": "5dc2fc119108bc148c7457dc86e7675b5c87e1cafd420b9c34c1eaef7b36c010",
    "packages.zip": "11cec8c89af652c6099861f110c086f90d0c3d1e4b80df6d7cfb9871805b5571",
    "LICENSES.txt": "c643fa5b6002fc886285770e0f8f4c147829e3a5bf68edb46f05f5bf200e64ee",
}
LICENSES = f"""What this folder has, and its licences

Pyodide {VERSION}    MPL-2.0. Not modified. Source: https://github.com/pyodide/pyodide/tree/{VERSION}
  It has inside:
  CPython 3.14.2     PSF-2.0. https://docs.python.org/3.14/license.html
  SQLite 3.39.0      Public domain. https://sqlite.org/copyright.html
  Emscripten         MIT or NCSA. https://github.com/emscripten-core/emscripten/blob/main/LICENSE

packages.zip has the .py files, not modified, of the packages whose licences follow.
"""


class RuntimeProblem(RuntimeError):
    pass


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def path_of(name):
    return os.path.join(FOLDER, VERSION, name)


def is_right(name):
    """Is the file there, both as it is and compressed, with the expected contents?"""
    try:
        with open(path_of(name), "rb") as f:
            raw = f.read()
        with gzip.open(path_of(name) + ".gz") as f:
            return digest(raw) == FILES[name] and f.read() == raw
    except (OSError, EOFError):
        return False


def _download(url, expected):
    print(f"  {url}", flush=True)
    with urllib.request.urlopen(url, timeout=120) as r:
        raw = r.read()
    if digest(raw) != expected:
        raise RuntimeProblem(f"{url} is not the expected file (sha256 {digest(raw)}). Nothing was saved.")
    return raw


def _python_files(name, raw):
    """({path: contents} of the .py files, text of the licences) of a wheel or of the source of MarkupSafe."""
    if name.endswith(".whl"):
        z = zipfile.ZipFile(io.BytesIO(raw))
        found = {n: z.read(n) for n in z.namelist() if not n.endswith("/")}
    else:                               # only this one has no wheel for every system. Without its C part it works the same
        with tarfile.open(fileobj=io.BytesIO(raw)) as t:
            found = {m.name.partition("/")[2].removeprefix("src/"): t.extractfile(m).read() for m in t if m.isfile()}
        found = {n: b for n, b in found.items() if n.startswith("markupsafe/") or n.startswith("LICENSE")}
    code = {n: b for n, b in found.items() if n.endswith(".py")}
    licences = [b.decode("utf-8", "replace") for n, b in sorted(found.items()) if os.path.basename(n).upper().startswith(("LICENSE", "COPYING"))]
    if not code or not licences:
        raise RuntimeProblem(f"{name} does not have what was expected")
    return code, "\n".join(licences)


def build():
    """{name: contents} of everything that is served, still without checking."""
    print("Downloading Python for the browser:")
    out = {}
    with tarfile.open(fileobj=io.BytesIO(_download(*PYODIDE)), mode="r:bz2") as t:
        for name in FILES:
            if name not in ("packages.zip", "LICENSES.txt"):
                out[name] = t.extractfile(f"pyodide/{name}").read()
    code, licences = {}, LICENSES
    for path, expected in PACKAGES:
        name = path.rsplit("/", 1)[1]
        files, text = _python_files(name, _download(_PYPI + path, expected))
        code.update(files)
        licences += f"\n{'=' * 78}\n{name}\n{'=' * 78}\n{text}\n"
    out["packages.zip"] = pack(code)
    out["LICENSES.txt"] = licences.encode()
    return out


def pack(files):
    """A .zip that is always the same for the same files: without dates, and without compressing (the server does it)."""
    raw = io.BytesIO()
    with zipfile.ZipFile(raw, "w", zipfile.ZIP_STORED) as z:
        for name in sorted(files):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.create_system = 3
            z.writestr(info, files[name])
    return raw.getvalue()


def prepare():
    if all(is_right(name) for name in FILES):
        print(f"Python for the browser {VERSION}: already there and checked.")
        return
    built = build()
    wrong = [f"{n}: {digest(b)}" for n, b in built.items() if digest(b) != FILES[n]]
    if wrong:
        raise RuntimeProblem("These files are not the expected ones, and nothing was saved:\n  " + "\n  ".join(wrong))
    os.makedirs(os.path.join(FOLDER, VERSION), exist_ok=True)
    for name, raw in built.items():
        for path, contents in ((path_of(name), raw), (path_of(name) + ".gz", gzip.compress(raw, 9, mtime=0))):
            with open(path + ".partial", "wb") as f:
                f.write(contents)
            os.replace(path + ".partial", path)
    print(f"Python for the browser {VERSION}: {sum(map(len, built.values())) / 1e6:.1f} MB in {os.path.join(FOLDER, VERSION)}")


if __name__ == "__main__":
    try:
        prepare()
    except (RuntimeProblem, OSError) as ex:
        sys.exit(f"ERROR: {ex}")
