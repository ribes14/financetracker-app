"""The part that runs in the browser, inside worker.js: it puts the app on top of the files that the device keeps.

`start` is done when the site is built, without any data, and its result is a snapshot of the memory (snapshot.mjs). That is
why nothing here can keep a JavaScript object, and why `opened` is needed after the data is in its folder.
"""
import io
import json
import os
import random
import shutil
import sqlite3
import sys
import tarfile
import urllib.parse

DATA, DATABASE = "/data", "finance.db"
# The copies that the app makes by itself before each change. All of them are read when it opens, so here there are fewer
COPIES_PER_KIND, COPIES_DAYS, COPIES_BYTES = 3, 7, 6_000_000
_seen = {}              # {path: (date, size)} of what is already saved in the device
app = None


def _json_valid(text):
    if text is None:
        return None
    try:
        json.loads(text)
    except ValueError:
        return 0
    return 1


def _modern_sqlite(connect=sqlite3.connect):
    """Pyodide has SQLite 3.39, where json_valid(NULL) is 0 and not NULL. With that, the checks of the tables refuse every
    movement. This gives each connection the answer of the SQLite of the server."""
    def connected(*args, **kwargs):
        db = connect(*args, **kwargs)
        db.create_function("json_valid", 1, _json_valid, deterministic=True)
        return db
    sqlite3.connect = connected


def start():
    global app
    _modern_sqlite()
    from ft import backup
    backup.KEEP_PER_KIND, backup.KEEP_DAYS = COPIES_PER_KIND, COPIES_DAYS
    os.environ.update(DATA_DIR=DATA, STORAGE="sqlite")
    import app as module
    app = module
    # What the first requests load, so that it is in the snapshot too
    for path in ("data", "status", "settings", "rules", "history", "portfolio", "cleanup"):
        call("GET", f"/api/{path}", [], b"")
    call("POST", "/api/import/preview", [["content-type", "application/x-www-form-urlencoded"]], b"")
    wipe()


def wipe():
    """An empty data folder. What was saved in the device is still known, to delete it there too."""
    for name in os.listdir(DATA):
        path = os.path.join(DATA, name)
        shutil.rmtree(path) if os.path.isdir(path) else os.remove(path)
    for folder in (app.UPLOAD_FOLDER, app.PROCESSED_FOLDER, app.BATCH_FOLDER, app.STAGE_FOLDER):
        os.makedirs(folder, exist_ok=True)


def opened():
    """The saved files are in the folder: use them, and update the database if it is of an older version."""
    random.seed()                       # the snapshot is the same for everybody
    saved()
    app.store = app.open_storage(DATA, app.data_lock)


def _look():
    out = {}
    for root, _, names in os.walk(DATA):
        for n in names:
            path = os.path.join(root, n)
            st = os.stat(path)
            out[path] = (st.st_mtime_ns, st.st_size)
    return out


def changes():
    """([path, date in ms, contents] of what is not saved yet, paths that are gone)."""
    _limit()
    now, new = _look(), []
    for path, about in now.items():
        if _seen.get(path) != about:
            with open(path, "rb") as f:
                new.append([path, about[0] / 1e6, f.read()])
    return new, [p for p in _seen if p not in now]


def saved():
    _seen.clear()
    _seen.update(_look())


def _bytes(sent):
    """What JavaScript sends, as Python wants it."""
    return sent if isinstance(sent, bytes) else sent.to_bytes()


def call(method, url, headers, body):
    """One request to the app, as a server would do it: (status, headers, contents)."""
    body, headers = _bytes(body), {k.lower(): v for k, v in (headers if isinstance(headers, list) else headers.to_py())}
    path, _, query = url.partition("?")
    environ = {
        "REQUEST_METHOD": method, "SCRIPT_NAME": "", "PATH_INFO": urllib.parse.unquote(path, "latin-1"), "QUERY_STRING": query,
        "SERVER_NAME": "device", "SERVER_PORT": "80", "SERVER_PROTOCOL": "HTTP/1.1", "HTTP_HOST": "device",
        "CONTENT_TYPE": headers.pop("content-type", ""), "CONTENT_LENGTH": str(len(body)), "wsgi.version": (1, 0), "wsgi.url_scheme": "http",
        "wsgi.input": io.BytesIO(body), "wsgi.errors": sys.stderr, "wsgi.multithread": False, "wsgi.multiprocess": False, "wsgi.run_once": False,
    }
    environ |= {f"HTTP_{k.upper().replace('-', '_')}": v for k, v in headers.items()}
    said = {}

    def begin(status, headers, exc_info=None):
        said.update(status=int(status.split(" ", 1)[0]), headers=headers)
    answer = app.app.wsgi_app(environ, begin)
    try:
        contents = b"".join(answer)
    finally:
        getattr(answer, "close", lambda: None)()
    return said["status"], [list(h) for h in said["headers"]], contents


def _folder():
    from ft.backup import FOLDER
    return os.path.join(DATA, FOLDER)


def _limit():
    """The oldest copies go when all of them take too much. The last two always stay."""
    from ft.backup import list_backups
    names = list_backups(DATA)
    sizes = {n: os.path.getsize(os.path.join(_folder(), n)) for n in names}
    for n in names[:-2]:
        if sum(sizes.values()) <= COPIES_BYTES:
            break
        os.remove(os.path.join(_folder(), n))
        del sizes[n]


def _copy_of(kind):
    """The contents of a new copy, that is not left here. b"" if there is nothing yet."""
    from ft.backup import make_backup
    name = make_backup(DATA, kind)
    if not name:
        return "", b""
    path = os.path.join(_folder(), name)
    with open(path, "rb") as f:
        raw = f.read()
    os.remove(path)
    return name, raw


def make_copy():
    """(name, contents) of a copy to keep somewhere else. The same file as "Download a backup" with a server."""
    return _copy_of("manual")


def copies():
    """[name] of the copies that the app has made here, the newest first."""
    from ft.backup import list_backups
    return list_backups(DATA)[::-1]


def _count(data):
    dates = [str(m.get("date") or "")[:10] for kind in ("incomes", "expenses", "transfers") for m in data.get(kind) or []]
    return {"movements": len(dates), "last": max(dates, default="")}


def about():
    """What there is, without the invented data of the example."""
    return json.dumps({"movements": 0, "last": ""} if app.store.example else _count(app.store.load()))


def _unpack(raw, folder):
    shutil.rmtree(folder, ignore_errors=True)
    os.makedirs(folder)
    with tarfile.open(fileobj=io.BytesIO(raw), mode="r:gz") as tar:
        for m in tar:
            name = os.path.normpath(m.name)
            if m.isfile() and (name == DATABASE or name.endswith(".json") and os.path.dirname(name) in ("", "processed")):
                to = os.path.join(folder, name)
                os.makedirs(os.path.dirname(to), exist_ok=True)
                with open(to, "wb") as f:
                    f.write(tar.extractfile(m).read())
    if not os.path.exists(os.path.join(folder, DATABASE)):
        raise ValueError("it is not a copy of this app")


def restore(raw, only_look):
    """Put a copy in the place of the data: one made here, or by the app on a server. `raw` can be the name of one of `copies`.
    Answers in JSON: what it has, or what is wrong with it. It is tried apart first, so a bad file changes nothing.
    What there was before stays as one more copy, to go back to it."""
    trial = "/trial"
    try:
        if isinstance(raw, str):
            if raw not in copies():
                raise ValueError("that copy is no longer here")
            with open(os.path.join(_folder(), raw), "rb") as f:
                raw = f.read()
        _unpack(_bytes(raw), trial)
        found = _count(app.open_storage(trial, app.data_lock).load())
    except Exception as ex:
        print(f"copy not valid: {ex!r}")
        shutil.rmtree(trial, ignore_errors=True)
        said = "it is damaged or is not a copy of this app" if isinstance(ex, (tarfile.TarError, OSError, EOFError, sqlite3.Error)) else str(ex)
        return json.dumps({"wrong": f"This file cannot be used: {said}."})
    if not only_look:
        name, before = _copy_of("replaced")
        others = {}
        for n in copies():
            with open(os.path.join(_folder(), n), "rb") as f:
                others[n] = f.read()
        wipe()
        shutil.copytree(trial, DATA, dirs_exist_ok=True)
        os.makedirs(_folder(), exist_ok=True)
        for n, contents in {**others, **({name: before} if name else {})}.items():
            with open(os.path.join(_folder(), n), "wb") as f:
                f.write(contents)
        app.store = app.open_storage(DATA, app.data_lock)
    shutil.rmtree(trial, ignore_errors=True)
    return json.dumps(found)
