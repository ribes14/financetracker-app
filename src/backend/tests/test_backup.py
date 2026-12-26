"""Safety copies (what, when, how many, failures) and simulations. Synthetic data only."""
import io
import json
import os
import shutil
import tarfile
import threading
import zipfile
from datetime import datetime, timedelta, timezone

import pytest

from ft import backup
from tests.test_api import ACCOUNTS, answers, api, upload  # noqa: F401 (fixture)
from tests.test_review import DATA, client

NOW = datetime(2026, 5, 20, 12, tzinfo=timezone.utc)


def write(folder, **files):
    for name, value in files.items():
        (folder / f"{name}.json").write_text(json.dumps(value))


def kinds(folder):
    return [n.split("_")[1].split(".")[0] for n in backup.list_backups(str(folder))]


def inside(folder, name):
    with tarfile.open(folder / "backups" / name) as tar:
        return {m.name: json.load(tar.extractfile(m)) for m in tar.getmembers()}


def rules_read(api, folder):  # noqa: F811
    """The app has already read its rules.json, as when it starts. (These tests write it later, and reading it makes its own copy.)"""
    api.store.rules()
    shutil.rmtree(folder / "backups", ignore_errors=True)


def restored(api, folder, name, out):
    """The storage on what the copy has inside, and nothing else: the copy has to be enough."""
    with tarfile.open(folder / "backups" / name) as tar:
        tar.extractall(out, filter="data")
    return type(api.store)(str(out), threading.RLock())


def tree(folder):
    """Every file with its content and date: nothing at all may change in a simulation."""
    return {str(p.relative_to(folder)): (p.read_bytes(), p.stat().st_mtime_ns) for p in folder.rglob("*") if p.is_file()}


# ------------------------------------------------------------------ the copies
def test_copy_has_the_data_but_no_key_statements_or_older_copies(tmp_path):
    write(tmp_path, trades={"a": 1}, journal=[1])
    for d in ("processed", "uploads", "staging", "batches"):
        (tmp_path / d).mkdir()
        write(tmp_path / d, x=d)
    (tmp_path / "secret_key").write_text("s")
    backup.make_backup(str(tmp_path), "edit", NOW)
    name = backup.make_backup(str(tmp_path), "import", NOW)
    assert inside(tmp_path, name) == {"trades.json": {"a": 1}, "journal.json": [1], "processed/x.json": "processed"}
    assert (tmp_path / "backups").stat().st_mode & 0o777 == 0o700
    assert (tmp_path / "backups" / name).stat().st_mode & 0o777 == 0o600


def test_nothing_to_copy_yet(tmp_path):
    assert backup.make_backup(str(tmp_path), "sync") is None and backup.list_backups(str(tmp_path)) == []


def test_many_edits_do_not_push_out_the_other_copies(tmp_path):
    write(tmp_path, journal=[])
    backup.make_backup(str(tmp_path), "sync", NOW)                       # first of the day
    kept = backup.make_backup(str(tmp_path), "import", NOW + timedelta(seconds=1))
    for i in range(40):
        last = backup.make_backup(str(tmp_path), "edit", NOW + timedelta(minutes=1 + i))
    names = backup.list_backups(str(tmp_path))
    assert kinds(tmp_path) == ["sync", "import"] + ["edit"] * backup.KEEP_PER_KIND
    assert kept in names and names[-1] == last


def test_first_copy_of_each_day_is_kept_for_a_month(tmp_path):
    write(tmp_path, journal=[])
    for day in range(60):
        for hour in range(3):
            backup.make_backup(str(tmp_path), "edit", NOW + timedelta(days=day, hours=hour))
    names = backup.list_backups(str(tmp_path))
    days = {n[:8] for n in names}
    assert len(days) == backup.KEEP_DAYS and max(days) == f"{NOW + timedelta(days=59):%Y%m%d}"
    assert len(names) <= backup.KEEP_DAYS + backup.KEEP_PER_KIND


def test_newest_copy_survives_a_clock_that_went_back(tmp_path):
    write(tmp_path, journal=[])
    for i in range(backup.KEEP_PER_KIND + 2):
        backup.make_backup(str(tmp_path), "edit", NOW + timedelta(minutes=i))
    name = backup.make_backup(str(tmp_path), "edit", NOW - timedelta(days=90))
    assert name in backup.list_backups(str(tmp_path))


def test_failed_copy_leaves_nothing_half_written(tmp_path, monkeypatch):
    write(tmp_path, journal=[])

    def full(*a, **k):
        raise OSError(28, "No space left on device", str(tmp_path / "secret-place"))
    monkeypatch.setattr(backup.tarfile.TarFile, "add", full)
    with pytest.raises(backup.BackupError, match="No space left") as ex:
        backup.make_backup(str(tmp_path), "edit")
    assert str(tmp_path) not in str(ex.value) and os.listdir(tmp_path / "backups") == []


def test_an_old_copy_that_cannot_be_removed_does_not_stop_anything(tmp_path, monkeypatch):
    write(tmp_path, journal=[])
    monkeypatch.setattr(backup, "KEEP_PER_KIND", 1)

    def locked(path):
        raise PermissionError(13, "denied")
    monkeypatch.setattr(backup.os, "remove", locked)
    for i in range(3):
        backup.make_backup(str(tmp_path), "edit", NOW + timedelta(minutes=i))
    assert len(backup.list_backups(str(tmp_path))) == 3


# ------------------------------------------------------------------ every operation that writes
def zip_file():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("incomes.csv", "Income,Account,Amount,Date\nTest,Revolut,5,2026-01-01\n")
    buf.seek(0)
    return {"file": (buf, "x.zip")}


def start_over(api, folder):  # noqa: F811
    """A database that has never had anything: the only one a .zip can fill."""
    os.remove(folder / "finance.db")
    api.store.__init__(str(folder), threading.RLock())


OPERATIONS = {
    "upload": lambda c: c.post("/api/upload", data=zip_file(), content_type="multipart/form-data"),
    "sync": lambda c: c.post("/api/sync-notion"),
    "preview": lambda c: upload(c),
    "cleanup": lambda c: c.post("/api/cleanup/decide", json={"id": "i1", "decision": "refund", "category": "Shopping"}),
    "keep": lambda c: c.post("/api/cleanup/decide", json={"id": "i1", "decision": "income"}),
    "edit": lambda c: c.post("/api/transactions/edit", json={"section": "expenses", "id": "e1", "note": "x"}),
    "category": lambda c: c.post("/api/update-expense-category", json={"expense_id": "e1", "category_id": "c2"}),
    "batch": lambda c: c.post("/api/update-expenses-batch", json={"updates": [{"expense_id": "e1", "category_id": "c2"}]}),
    "settings": lambda c: c.post("/api/settings", json={"savings_target": 30}),
}


@pytest.mark.parametrize("op", OPERATIONS)
def test_operation_copies_the_state_it_found(api, tmp_path, op):  # noqa: F811
    if op == "sync" and not api.store.can_sync:
        pytest.skip("nothing to sync with")
    c = client(api)
    if op == "upload" and not api.store.can_replace:
        start_over(api, tmp_path)
    rules_read(api, tmp_path)
    before = api.load_data()
    r = OPERATIONS[op](c)
    assert r.status_code == 200, r.json
    name, = backup.list_backups(str(tmp_path))                           # one request, one copy
    assert kinds(tmp_path) == [{"keep": "cleanup", "batch": "category"}.get(op, op)]
    old = restored(api, tmp_path, name, tmp_path / "out")
    assert old.load() == before and old.history() == [] and old.settings() == {}
    assert ("finance.db" in [m.name for m in tarfile.open(tmp_path / "backups" / name).getmembers()]) == old.keeps_lines


def no_copy(*a):
    raise backup.BackupError("Nothing was changed: no copy") from OSError()


@pytest.mark.parametrize("op", OPERATIONS)
def test_operation_does_not_write_without_a_copy(api, tmp_path, op):  # noqa: F811
    if op == "sync" and not api.store.can_sync:
        pytest.skip("nothing to sync with")
    c = client(api)
    if op == "upload" and not api.store.can_replace:
        start_over(api, tmp_path)
    before = tree(tmp_path)
    api.make_backup = no_copy
    r = OPERATIONS[op](c)
    assert r.status_code == 503 and "Nothing was changed" in r.json["message"] and "Nothing was changed" in r.json["error"]
    assert tree(tmp_path) == before and api.notion.created == api.notion.archived == []


def ready_import(api, tmp_path):  # noqa: F811
    c = api.app.test_client()
    plan = upload(c).json
    return c, {"batch_id": plan["batch_id"], "overrides": answers(plan)}


def test_import_and_undo_copy_first_or_do_nothing(api, tmp_path):  # noqa: F811
    c, body = ready_import(api, tmp_path)
    real, api.make_backup = api.make_backup, no_copy
    before = tree(tmp_path)
    assert c.post("/api/import/commit", json=body).status_code == 503
    assert tree(tmp_path) == before and api.notion.created == []
    api.make_backup = real
    done = c.post("/api/import/commit", json=body).json
    copy = next(n for n in backup.list_backups(str(tmp_path)) if "_import" in n)
    assert restored(api, tmp_path, copy, tmp_path / "out").load()["expenses"] == []
    before, api.make_backup = tree(tmp_path), no_copy
    assert c.post("/api/history/undo", json={"id": done["action_id"]}).status_code == 503
    assert tree(tmp_path) == before and api.notion.archived == []
    api.make_backup = real
    assert c.post("/api/history/undo", json={"id": done["action_id"]}).status_code == 200
    copy = next(n for n in backup.list_backups(str(tmp_path)) if "_undo" in n)
    saved = restored(api, tmp_path, copy, tmp_path / "out2").history()
    assert len(next(a for a in saved if a["type"] == "import")["steps"]) == done["pushed"]


def test_unstage_needs_a_copy_too(api, tmp_path):  # noqa: F811
    c = api.app.test_client()
    fid = upload(c).json["files"][0]["id"]
    before, api.make_backup = tree(tmp_path), no_copy
    assert c.post("/api/import/unstage", json={"id": fid}).status_code == 503 and tree(tmp_path) == before


def test_rejected_or_read_only_requests_make_no_copy(api, tmp_path):  # noqa: F811
    c = client(api)
    rules_read(api, tmp_path)
    c.post("/api/settings", json={"savings_target": 0})
    c.post("/api/transactions/edit", json={"section": "expenses", "id": "e1", "category": "Nope"})
    c.post("/api/import/preview", data={}, content_type="multipart/form-data")
    for url in ("/api/data", "/api/status", "/api/history", "/api/settings", "/api/audit"):
        assert c.get(url).status_code == 200
    assert backup.list_backups(str(tmp_path)) == []


def test_copies_are_not_served(api, tmp_path):  # noqa: F811
    c = client(api)
    OPERATIONS["edit"](c)
    name, = backup.list_backups(str(tmp_path))
    for url in (f"/backups/{name}", f"/data/backups/{name}", f"/../backups/{name}", f"/..%2f..%2fdata%2fbackups%2f{name}",
                f"/{tmp_path}/backups/{name}", f"/api/backups/{name}"):
        assert c.get(url).status_code == 404, url


# ------------------------------------------------------------------ simulation
def forbid_writes(api):  # noqa: F811
    if api.store.keeps_lines:           # everything is in the folder, and no file may change
        return lambda: None

    def boom(**kw):
        raise AssertionError("a simulation wrote to Notion")
    old = api.notion.pages.create, api.notion.pages.update
    api.notion.pages.create = api.notion.pages.update = boom

    def allow():
        api.notion.pages.create, api.notion.pages.update = old
    return allow


def simulate(api, tmp_path, c, url, body):  # noqa: F811
    allow, before = forbid_writes(api), tree(tmp_path)
    r = c.post(url, json=dict(body, dry_run=True))
    assert tree(tmp_path) == before
    allow()
    return r


def test_simulated_import_says_exactly_what_the_real_one_does(api, tmp_path):  # noqa: F811
    c, body = ready_import(api, tmp_path)
    r = simulate(api, tmp_path, c, "/api/import/commit", body)
    assert r.status_code == 200 and r.json["dry_run"] and not r.json["failed"]
    text = json.dumps(r.json).lower()
    assert not [w for w in ("notion", "page", "relation", "properties", "acc-", "simulated-") if w in text]
    done = c.post("/api/import/commit", json=body).json                  # the batch is still there
    stored = api.load_data()
    title = {"expenses": "expense", "incomes": "income", "transfers": "transaction"}
    real = sorted((s, x[t], x["date"][:10], x["amount"]) for s, t in title.items() for x in stored[s])
    said = sorted((x["section"], x["after"]["description"], x["after"]["date"], x["after"]["amount"]) for x in r.json["changes"])
    assert said == real and r.json["summary"] == {"create": done["pushed"], "update": 0, "archive": 0, "restore": 0}
    assert all(x["id"] is None and x["before"] is None for x in r.json["changes"])


def test_simulated_import_with_problems_and_remembered_answers(api, tmp_path):  # noqa: F811
    c, body = ready_import(api, tmp_path)
    wrong = {i: {"kind": "transfer", "from": "Nowhere", "to": "Nowhere"} for i in body["overrides"]} if api.store.can_manage else {}         # the database asks for no answer
    r = simulate(api, tmp_path, c, "/api/import/commit", dict(body, overrides=wrong))
    assert r.status_code == 400 and r.json["problems"]
    for o in body["overrides"].values():
        o["remember"] = True
    assert simulate(api, tmp_path, c, "/api/import/commit", body).status_code == 200      # learned.json untouched


def test_simulated_import_lists_old_records_it_would_archive(api, tmp_path):  # noqa: F811
    c, body = ready_import(api, tmp_path)
    path = tmp_path / "batches" / f"{body['batch_id']}.json"
    plan = json.loads(path.read_text())
    e = next(x for x in plan["entries"] if x["kind"] == "transfer" and x["status"] == "new" and not x.get("trade"))
    plan["repairs"] = [{"entry_id": e["id"], "transfer_id": "old1", "transfer": "Old"}]
    path.write_text(json.dumps(plan))
    d = api.load_data()
    d["transfers"].append({"id": "old1", "transaction": "Old", "amount": 5.0, "date": "2026-01-01", "from": "", "to": "Revolut"})
    api.save_data(d)
    r = simulate(api, tmp_path, c, "/api/import/commit", dict(body, repairs=[e["id"]])).json
    gone, = [x for x in r["changes"] if x["action"] == "archive"]
    assert (gone["id"], gone["section"], gone["after"], gone["before"]["description"]) == ("old1", "transfers", None, "Old")


@pytest.mark.parametrize("op,url,body,actions", [
    ("refund", "/api/cleanup/decide", {"id": "i1", "decision": "refund", "category": "Shopping"}, ["archive", "create"]),
    ("keep", "/api/cleanup/decide", {"id": "i1", "decision": "income"}, []),
    ("edit", "/api/transactions/edit", {"section": "expenses", "id": "e1", "category": "Shopping", "note": "x"}, ["update"]),
    ("same", "/api/transactions/edit", {"section": "expenses", "id": "e1", "note": ""}, []),
    ("category", "/api/update-expense-category", {"expense_id": "e1", "category_id": "c2"}, ["update"]),
    ("batch", "/api/update-expenses-batch", {"updates": [{"expense_id": "e1", "category_id": "c2"}, {}]}, ["update"]),
])
def test_other_simulations(api, tmp_path, op, url, body, actions):  # noqa: F811
    r = simulate(api, tmp_path, client(api), url, body)
    assert r.status_code == 200 and r.json["dry_run"], r.json
    assert [x["action"] for x in r.json["changes"]] == actions
    if op == "edit":
        assert r.json["changes"][0]["before"] == {"category": "Entertainment", "description": "Trattoria Roma"}
        assert r.json["changes"][0]["after"] == {"category": "Shopping", "description": "Trattoria Roma — x"}
    if op == "category":
        assert r.json["changes"][0]["after"] == {"category": "Shopping"}


def test_simulated_undo(api, tmp_path):  # noqa: F811
    c = client(api)
    undo = lambda a: simulate(api, tmp_path, c, "/api/history/undo", {"id": a}).json["changes"]
    a = OPERATIONS["cleanup"](c).json["action_id"]
    assert sorted((x["action"], x["section"]) for x in undo(a)) == [("archive", "expenses"), ("restore", "incomes")]
    a = OPERATIONS["edit"](c).json["action_id"]
    (x,) = undo(a)
    assert x["after"] == {"description": "Trattoria Roma"} and x["before"] == {"description": "Trattoria Roma — x"}
    assert c.post("/api/history/undo", json={"id": a}).status_code == 200
