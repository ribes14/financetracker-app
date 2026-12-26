"""Taking everything away: the export and the copy that can be downloaded. Synthetic data only."""
import csv
import io
import json
import re
import sqlite3
import subprocess
import tarfile
import threading
import zipfile
from collections import defaultdict
from decimal import Decimal

import pytest

from ft.backup import list_backups
from ft.export import _decimal
from ft.storage.sqlite import SqliteStorage
from tests.test_api import answers, api, notion_only, sqlite_only, upload  # noqa: F401 (fixture)
from tests.test_backup import kinds, start_over, tree, zip_file
from tests.test_review import DATA, client
from tests.test_sqlite import README


@pytest.fixture
def lived(api, tmp_path):  # noqa: F811
    """A database with some of everything: imported statements, edits, money back, something undone and settings."""
    c = client(api)
    plan = upload(c).json
    ov = answers(plan)
    for o in ov.values():
        o["remember"] = True
    move = next(e for e in plan["entries"] if e["kind"] == "transfer" and e["status"] == "new" and not e.get("trade"))
    ov[move["id"]] = {"from": move["from"], "to": move["to"], "remember": True}
    done = c.post("/api/import/commit", json={"batch_id": plan["batch_id"], "overrides": ov})
    assert done.status_code == 200, done.json
    assert c.post("/api/transactions/edit", json={"section": "expenses", "id": "e1", "note": "dinner, with \"quotes\"; ñ"}).status_code == 200
    assert c.post("/api/cleanup/decide", json={"id": "i1", "decision": "refund", "category": "Shopping"}).status_code == 200
    kept = c.post("/api/cleanup/decide", json={"id": "i3", "decision": "refund", "category": "Shopping"}).json
    assert c.post("/api/history/undo", json={"id": kept["action_id"]}).status_code == 200
    assert c.post("/api/settings", json={"budgets": {"Shopping": 12.34}, "savings_target": 30}).status_code == 200
    assert c.post("/api/groups/save", json={"name": "Free time", "categories": ["c1"], "budget": 50}).status_code == 200
    api.store.save_analysis({}, {"bar": "5812"})
    return c


def take(c):
    r = c.get("/api/export")
    assert r.status_code == 200 and r.mimetype == "application/zip" and r.headers["Cache-Control"] == "no-store"
    assert re.search(r"attachment; filename=financetracker-export-\d{4}-\d\d-\d\d\.zip", r.headers["Content-Disposition"])
    with zipfile.ZipFile(io.BytesIO(r.data)) as z:
        assert z.testzip() is None
        return {n: z.read(n) for n in z.namelist()}


def sheet(files, name):
    return list(csv.DictReader(io.StringIO(files[f"csv/{name}.csv"].decode("utf-8-sig"), newline="")))


def query(folder, sql):
    db = sqlite3.connect(folder / "finance.db")
    db.row_factory = sqlite3.Row
    try:
        return [dict(r) for r in db.execute(sql)]
    finally:
        db.close()


@sqlite_only
def test_the_export_has_every_row_of_every_table(lived, tmp_path):
    files = take(lived)
    data = json.loads(files["data.json"])
    tables = [r["name"] for r in query(tmp_path, "SELECT name FROM sqlite_master WHERE type = 'table'")]
    assert data["format"] == "financetracker-export" and data["version"] == 1 and set(data["tables"]) == set(tables)
    for t in tables:
        assert data["tables"][t] == query(tmp_path, f"SELECT * FROM {t} ORDER BY rowid"), t
        assert len(sheet(files, t)) == len(data["tables"][t]), t
    # and what this test is about is really there
    assert not [t for t in tables if not data["tables"][t] and t not in ("account_identifiers", "statement_formats", "statement_layouts")]      # test_formats.py
    assert any(m["deleted_at"] for m in data["tables"]["movements"]) and any(a["undone_at"] for a in data["tables"]["actions"])
    assert files["rules.json"] == (tmp_path / "rules.json").read_bytes()
    assert set(files) == {"README.txt", "data.json", "rules.json", *(f"csv/{t}.csv" for t in tables)}


@sqlite_only
def test_movements_and_balances_can_be_rebuilt_from_the_sheets_alone(lived):
    """Only the csv module and the README of the export: nothing of the app."""
    files, shown = take(lived), lived.get("/api/data").json
    balance = defaultdict(Decimal, {a["name"]: Decimal(a["opening_balance"]) for a in sheet(files, "accounts")})
    rebuilt = defaultdict(list)
    for m in sheet(files, "movements"):
        if m["deleted_at"]:
            continue
        amount = Decimal(m["amount"])
        if m["from_account"]:
            balance[m["from_account"]] -= amount
        if m["to_account"]:
            balance[m["to_account"]] += amount
        rebuilt[m["kind"]].append((m["id"], m["date"], float(amount), m["from_account"] or m["to_account"], m["category"] or None))
    assert {a["account"]: Decimal(str(a["balance"])) for a in shown["accounts"]} == balance and any(balance.values())
    assert {a["name"]: Decimal(a["balance"]) for a in sheet(files, "accounts")} == balance
    for kind in ("expense", "income", "transfer"):
        assert rebuilt[kind] == [(r["id"], r["date"][:10], r["amount"], r.get("from") or r["account"],
                                  None if r.get("category") == "Uncategorized" else r.get("category")) for r in shown[kind + "s"]], kind
    note, = [m["note"] for m in sheet(files, "movements") if m["id"] == "e1"]
    assert note == "dinner, with \"quotes\"; ñ"


@sqlite_only
def test_the_app_can_be_rebuilt_from_the_json(lived, api, tmp_path):  # noqa: F811
    files = take(lived)
    data = json.loads(files["data.json"])
    (tmp_path / "new").mkdir()
    (tmp_path / "new" / "rules.json").write_bytes(files["rules.json"])
    new = SqliteStorage(str(tmp_path / "new"), threading.RLock())
    db = sqlite3.connect(tmp_path / "new" / "finance.db")
    for t, rows in data["tables"].items():
        db.execute(f"DELETE FROM {t}")          # the app read rules.json when it started
        for r in rows:
            db.execute(f"INSERT INTO {t} ({', '.join(r)}) VALUES ({', '.join('?' * len(r))})", list(r.values()))
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    db.commit()
    db.close()
    old = api.store
    for what in ("load", "history", "trades", "settings", "covered", "rules"):
        assert getattr(new, what)() == getattr(old, what)(), what
    assert {a["id"]: round(a["balance"] * 100) for a in new.load()["accounts"]} == {
        i: b for i, b in data["balances"].items() if i in {a["id"] for a in new.load()["accounts"]}}


@sqlite_only
def test_the_export_has_no_secrets_and_changes_nothing(lived, api, tmp_path, monkeypatch):  # noqa: F811
    api.APP_PASSWORD = "s3cret-pass"
    lived.post("/login", data={"password": "s3cret-pass"})
    key = (tmp_path / "secret_key").read_text()
    monkeypatch.setenv("NOTION_TOKEN", "ntn_secret")
    before = tree(tmp_path)
    files = take(lived)
    assert tree(tmp_path) == before
    for secret in (key, "ntn_secret", "s3cret-pass"):
        assert not [n for n, raw in files.items() if secret.encode() in raw]


@sqlite_only
def test_an_empty_app_can_be_exported(api, tmp_path):  # noqa: F811
    api.save_data({k: [] for k in DATA})
    assert sheet(take(api.app.test_client()), "movements") == []


def test_exact_decimals():
    assert [_decimal(v, 2) for v in (0, 5, -5, 1234, -123400)] == ["0.00", "0.05", "-0.05", "12.34", "-1234.00"]
    assert [_decimal(v, 8) for v in (0, 1, 150000000, 200000000)] == ["0.0", "0.00000001", "1.5", "2.0"]


# ------------------------------------------------------------------ the copy
@sqlite_only
def test_the_downloaded_copy_restores_with_the_commands_of_the_readme(lived, api, tmp_path):  # noqa: F811
    r = lived.post("/api/backup")
    assert r.status_code == 200 and r.headers["Cache-Control"] == "no-store" and "Content-Encoding" not in r.headers
    name = re.search(r"filename=(\d{8}T\d{12}Z_manual\.tar\.gz)", r.headers["Content-Disposition"]).group(1)
    assert name in list_backups(str(tmp_path))
    with tarfile.open(fileobj=io.BytesIO(r.data)) as tar:
        assert set(tar.getnames()) == {"finance.db", "rules.json", "storage_in_use"}
    # another computer, with nothing but that file
    (tmp_path / "downloads").mkdir()
    (tmp_path / "downloads" / name).write_bytes(r.data)
    data = tmp_path / "other"
    SqliteStorage(str(data), threading.RLock())
    with open(README, encoding="utf-8") as f:
        text = f.read()
    put, = re.findall(r"sh -c '(mkdir -p [^']*20261225T101500000000Z_manual[^']*)' < 20261225T101500000000Z_manual\.tar\.gz", text)
    restore, = re.findall(r"sh -c '\n(  COPY=.*?)'\n", text, re.S)
    for script, stdin in ((put, r.data), (restore, b"")):
        script = re.sub(r"20261225T101500000000Z_\w+\.tar\.gz", name, script).replace("/app/data", str(data))
        done = subprocess.run(["sh", "-c", script], input=stdin, capture_output=True)
        assert done.returncode == 0, done.stderr
    back = SqliteStorage(str(data), threading.RLock())
    assert back.load() == api.store.load() and back.history() == api.store.history() and back.rules() == api.store.rules()


@sqlite_only
def test_without_a_good_copy_nothing_is_downloaded(lived, api, tmp_path, monkeypatch):  # noqa: F811
    from ft import backup

    def broken(*a):
        raise sqlite3.DatabaseError("damaged")
    monkeypatch.setattr(backup, "_copy_database", broken)
    r = lived.post("/api/backup")
    assert r.status_code == 503 and "Nothing was changed" in r.json["message"] and "manual" not in kinds(tmp_path)


# ------------------------------------------------------------------ who can
def test_both_downloads_need_the_login(api, tmp_path):  # noqa: F811
    api.APP_PASSWORD = "s3cret"
    c = api.app.test_client()
    assert c.get("/api/export").status_code == c.post("/api/backup").status_code == 401
    assert list_backups(str(tmp_path)) == []
    c.post("/login", data={"password": "s3cret"})
    assert c.get("/api/export").status_code == c.post("/api/backup").status_code == (409 if api.store.outside else 200)
    assert c.get("/api/backup").status_code == 404          # a link or a page that loads ahead cannot make copies


@notion_only
def test_with_notion_there_is_nothing_to_take_from_here(api, tmp_path):  # noqa: F811
    c = client(api)
    for r in (c.get("/api/export"), c.post("/api/backup")):
        assert r.status_code == 409 and "not kept in this app" in r.json["message"]
    assert list_backups(str(tmp_path)) == []


# ------------------------------------------------------------------ the .zip that takes the place of the data
@sqlite_only
@pytest.mark.parametrize("left", ["everything", "only archived movements", "only a category"])
def test_a_zip_never_replaces_data_that_is_only_here(api, tmp_path, left):  # noqa: F811
    if left == "only a category":
        api.save_data({**{k: [] for k in DATA}, "categories": DATA["categories"][:1]})
    else:
        client(api)
        if left == "only archived movements":
            client(api, {k: [] for k in DATA})
            assert api.load_data()["incomes"] == []
    before = tree(tmp_path)
    r = api.app.test_client().post("/api/upload", data=zip_file(), content_type="multipart/form-data")
    assert r.status_code == 409 and "already has data" in r.json["error"] and "Notion" not in r.json["error"]
    assert tree(tmp_path) == before


@sqlite_only
def test_a_zip_with_some_tables_after_a_restart_changes_nothing(api, tmp_path):  # noqa: F811
    client(api)
    api.module.store = api.module.open_storage(api.DATA_DIR, api.data_lock)
    before, files = api.load_data(), tree(tmp_path)
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("Categories.csv", "Category,Monthly Budget\nFood,5\n")
    buf.seek(0)
    r = api.app.test_client().post("/api/upload", data={"file": (buf, "x.zip")}, content_type="multipart/form-data")
    assert r.status_code == 409 and api.load_data() == before and tree(tmp_path) == files
    assert before["incomes"] and before["expenses"]


@sqlite_only
def test_a_zip_can_start_an_empty_app(api, tmp_path):  # noqa: F811
    start_over(api, tmp_path)
    c = api.app.test_client()
    assert c.post("/api/upload", data=zip_file(), content_type="multipart/form-data").json["data"]["incomes"] == 1
    assert kinds(tmp_path) == ["rules", "upload"] and [i["income"] for i in c.get("/api/data").json["incomes"]] == ["Test"]
    assert c.post("/api/upload", data=zip_file(), content_type="multipart/form-data").status_code == 409


# ------------------------------------------------------------------ words
@sqlite_only
def test_the_server_never_talks_about_notion_with_the_database(lived, api):  # noqa: F811
    """Every answer that a person can see, right and wrong."""
    plan = upload(lived).json
    said = [plan, *(lived.get(f"/api/{u}").json for u in ("data", "history", "status", "settings", "portfolio", "audit", "cleanup", "suggest-categories"))]
    for url, body in (("transactions/edit", {"section": "expenses", "id": "nope", "note": "x"}), ("update-expense-category", {}),
                      ("cleanup/decide", {"id": "nope", "decision": "income"}), ("import/commit", {"batch_id": "x"}), ("history/undo", {"id": "x"}),
                      ("update-expense-category", {"expense_id": "nope", "category_id": "c1"}),
                      ("cleanup/decide", {"id": "i4", "decision": "refund", "category": "Shopping", "dry_run": True})):
        r = lived.post(f"/api/{url}", json=body)
        said.append(r.json)
    text = json.dumps(said).lower()
    assert "notion" not in text and not re.search(r"\bsync(ed)? (now|and|with|first)", text)


@sqlite_only
def test_the_import_says_what_it_did(api):  # noqa: F811
    c = api.app.test_client()
    plan = upload(c).json
    r = c.post("/api/import/commit", json={"batch_id": plan["batch_id"], "overrides": answers(plan)}).json
    assert r["message"] == f"Imported {r['pushed']} movements"
    r = c.post("/api/import/commit", json={"batch_id": upload(c).json["batch_id"], "overrides": {}}).json
    assert "Notion" not in r["message"]
