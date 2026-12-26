"""What only the database does: all or nothing, bank lines and duplicates, threads, starting from zero. Synthetic data only."""
import importlib
import io
import json
import os
import random
import re
import shutil
import sqlite3
import subprocess
import threading

import pytest

from ft import migrate
from ft.backup import list_backups, make_backup
from ft.storage import StorageError, UndoIncomplete, open_storage
from ft.storage.sqlite import SqliteStorage
from tests.storages import sqlite
from tests.test_api import answers, api, sqlite_only, upload  # noqa: F401 (fixture)
from tests.test_backup import tree
from tests.test_review import DATA, client
from tests.test_storage import BACK, BACKEND, START, entry, everything, reviewed, state, texts
from tests.test_trades import BUYS, commit, preview, row, sale

R_HEAD = "Type,Product,Started Date,Completed Date,Description,Amount,Fee,Currency,State,Balance\n"
I_HEAD = "Concepto;Fecha;Importe;Saldo disponible\n"
TR_HEAD = '"datetime","date","account_type","category","type","asset_class","name","symbol","shares","price","amount","fee","tax","currency",' \
          '"original_amount","original_currency","fx_rate","description","transaction_id","counterparty_name","counterparty_iban","payment_reference","mcc_code"\n'


def card(day, name, amount, ref, **kw):
    v = {"type": "CARD_TRANSACTION", "who": "", "iban": "", "text": name, **kw}
    vals = [f"2026-{day}T10:00:00Z", f"2026-{day}", "DEFAULT", "CASH", v["type"], "", name, "", "", "", amount, "", "", "EUR", "", "", "", v["text"], ref,
            v["who"], v["iban"], "", ""]
    return ",".join(f'"{x}"' for x in vals) + "\n"


def revolut(day, text, amount, balance, fee="0", kind="Card Payment"):
    return f"{kind},Current,2026-{day} 10:00:00,2026-{day} 10:00:00,{text},{amount},{fee},EUR,COMPLETED,{balance}\n"


def send(c, *files):
    """Analyse some statements."""
    r = c.post("/api/import/preview", data={"files": [(io.BytesIO(t.encode()), f"{i}.csv") for i, t in enumerate(files)]}, content_type="multipart/form-data")
    assert r.status_code == 200, r.json
    return r.json


def say_account(c, p, **accounts):
    """Answer whose each file is, when the review asks: the one with the name of its bank, unless it is said here."""
    ids = {a["account"]: a["id"] for a in c.get("/api/data").json["accounts"]}
    while p.get("unassigned"):
        f = next(f for f in p["files"] if f["file"] == p["unassigned"][0])
        r = c.post("/api/import/assign", json={"id": f["id"], "account": ids[accounts.get(f["format"], f["bank"])]})
        assert r.status_code == 200, r.json
        p = r.json
    return p


def save(c, p, **kw):
    r = commit(c, p, **kw)
    assert r.status_code == 200, r.json
    return r.json


def sql(folder, query, *args):
    db = sqlite3.connect(folder / "finance.db")
    try:
        return db.execute(query, args).fetchall()
    finally:
        db.close()


def balance(api, name):  # noqa: F811
    return next(a["balance"] for a in api.load_data()["accounts"] if a["account"] == name)


# ------------------------------------------------------------------ starting
def test_the_app_does_not_start_on_a_newer_database(tmp_path, monkeypatch):
    s, _ = sqlite(tmp_path, START)
    db = migrate.connect(str(tmp_path / "finance.db"))
    db.execute("PRAGMA user_version = 99")
    db.close()
    before = tree(tmp_path)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("STORAGE", "sqlite")
    with pytest.raises(migrate.MigrationError, match="newer version"):
        importlib.reload(importlib.import_module("app"))
    assert tree(tmp_path) == before


def test_a_new_installation_works_with_nothing_configured(tmp_path, monkeypatch):
    for k in ("NOTION_TOKEN", "APP_PASSWORD", "STORAGE"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    import app
    app = importlib.reload(app)
    c = app.app.test_client()
    assert c.get("/api/health").json == {"status": "healthy", "notion_configured": False, "auth_enabled": False}
    assert c.get("/api/data").json == {**{k: [] for k in ("incomes", "expenses", "transfers", "categories", "accounts", "groups")}, "last_synced": None,
                                     "archived": {"categories": [], "accounts": []}, "storage": {"kind": "database", "notice": None},
                                     "formats": [{"key": "imaginbank", "name": "ImaginBank", "trades": False}, {"key": "revolut", "name": "Revolut", "trades": False},
                                                 {"key": "trade_republic", "name": "Trade Republic", "trades": True},
                                                 {"key": "myinvestor", "name": "MyInvestor", "trades": False}],
                                     "setup": {"steps": {}, "other": [], "closed": False, "example": False, "empty": True, "can_example": True, "names": [], "banks": []}}
    for url in ("predictions", "cleanup", "history", "status", "settings", "portfolio", "suggest-categories", "audit"):
        assert c.get(f"/api/{url}").status_code == 200, url
    assert c.post("/api/settings", json={"budgets": {"Food": 12.34}, "savings_target": 20}).status_code == 200
    # the accounts of the statements appear with the first one, and the import works
    p = send(c, R_HEAD + revolut("09-01", "Shop", "-10.10", "89.90"), TR_HEAD + card("09-02", "Cafe", "-2.20", "a1"))
    assert p["accounts"] == ["Revolut", "Trade Republic"] and p["warning"] is None and not p["refreshed"]
    assert save(c, p)["pushed"] == 2
    assert [(a["account"], a["balance"]) for a in c.get("/api/data").json["accounts"]] == [("Revolut", -10.1), ("Trade Republic", -2.2)]
    assert c.get("/api/settings").json == {"budgets": {"Food": 12.34}, "savings_target": 20.0}


# ------------------------------------------------------------------ all or nothing
LAST_WRITE = {
    # the table where each operation writes at the end, so everything else was already done when it fails
    "import": ("rules", lambda s: s.commit_import(everything(s))),
    "refund": ("action_steps", lambda s: s.replace_income("i1", dict(BACK))),
    "edit": ("action_steps", lambda s: s.edit("expenses", "e1", {"text": "Trattoria Roma — x", "category": "Shopping"})),
    "confirm": ("action_steps", lambda s: s.confirm_income("i1")),
    "analysis": ("merchant_types", lambda s: s.save_analysis({"n": dict(id="n", date="2026-01-01", side="BUY", asset="N", name="N", shares=1.0, price=1.0,
                                                                       amount=1.0, fee=0.0, tax=0.0)}, {"bar": "1"})),
    "covered": ("statement_files", lambda s: s.mark_covered([{"bank": "Revolut", "to": "2026-01-01"}])),
    "settings": ("settings", lambda s: s.save_settings({"budgets": {"Shopping": 5.0}, "savings_target": 9.0})),
}


def reject(folder, when):
    db = sqlite3.connect(folder / "finance.db")
    db.execute(f"CREATE TRIGGER test_failure BEFORE {when} BEGIN SELECT RAISE(ABORT, 'disk trouble'); END")
    db.commit()
    db.close()


def dump(folder):
    db = sqlite3.connect(folder / "finance.db")
    try:
        return [x for x in db.iterdump() if "test_failure" not in x]
    finally:
        db.close()


@pytest.mark.parametrize("op", LAST_WRITE)
def test_a_failure_at_the_end_leaves_nothing(tmp_path, op):
    store, _ = sqlite(tmp_path, START)
    everything(store)                                       # the trade of the sale is already known
    table, run = LAST_WRITE[op]
    reject(tmp_path, f"INSERT ON {table}")
    before = dump(tmp_path)
    try:
        assert run(store).failed                            # an import says it entry by entry
    except StorageError as ex:
        assert "disk trouble" in str(ex)
    assert dump(tmp_path) == before
    sql_drop(tmp_path)
    run(store)
    assert dump(tmp_path) != before


def sql_drop(folder):
    db = sqlite3.connect(folder / "finance.db")
    db.execute("DROP TRIGGER test_failure")
    db.commit()
    db.close()


def test_a_failure_in_the_middle_of_undo_categories_or_zip_leaves_nothing(tmp_path):
    store, _ = sqlite(tmp_path, START)
    done = store.commit_import(everything(store))
    reject(tmp_path, "UPDATE OF undone_at ON actions")
    before = dump(tmp_path)
    with pytest.raises(StorageError):
        store.undo(done.action_id)
    with pytest.raises(StorageError):
        store.categorize([("e1", "c2"), ("nope", "c2")])
    with pytest.raises(StorageError):
        store.replace_sections([("incomes", []), ("expenses", [{"expense": "x", "amount": 1.005, "date": "2026-01-01", "account": "Revolut"}])])
    assert dump(tmp_path) == before


def test_a_simulation_touches_no_file_even_if_it_is_large(tmp_path):
    store, _ = sqlite(tmp_path, START)
    before = tree(tmp_path)
    many = [[entry(f"n{i}", note="x" * 60)] for i in range(3000)]
    seen, stop = set(), threading.Event()

    def watch():
        while not stop.is_set():
            seen.update(os.listdir(tmp_path))
    t = threading.Thread(target=watch)
    t.start()
    r = store.commit_import(reviewed(store, *many), simulate=True)
    stop.set()
    t.join()
    assert len(r.steps) == 3000 and tree(tmp_path) == before and seen == {"finance.db"}


# ------------------------------------------------------------------ two at once
def test_two_threads_never_mix_their_changes(tmp_path):
    lock_a, lock_b = threading.RLock(), threading.RLock()
    sqlite(tmp_path, START)
    # a lock each, as if they were two processes: the database alone has to keep the order
    stores = [SqliteStorage(str(tmp_path), lock_a), SqliteStorage(str(tmp_path), lock_b)]
    errors, sizes, start = [], set(), threading.Barrier(3)

    def write(n):
        try:
            start.wait()
            for i in range(8):
                r = stores[n].commit_import(reviewed(stores[n], [entry(f"{n}-{i}-a"), entry(f"{n}-{i}-b")]))
                assert r.saved, r.failed
        except Exception as ex:
            errors.append(ex)

    def read():
        start.wait()
        while any(t.is_alive() for t in writers):
            sizes.add(len(stores[0].load()["expenses"]) % 2)
    writers = [threading.Thread(target=write, args=(n,)) for n in (0, 1)]
    reader = threading.Thread(target=read)
    for t in (*writers, reader):
        t.start()
    for t in (*writers, reader):
        t.join()
    assert errors == [] and sizes <= {len(DATA["expenses"]) % 2}         # never half of an import
    history = stores[0].history()
    assert len(history) == 16 and all(len(a["steps"]) == 2 for a in history) and len(texts(stores[0])) == 8 + 32
    assert sql(tmp_path, "PRAGMA integrity_check") == [("ok",)]


@sqlite_only
def test_the_same_review_sent_twice_at_once_is_saved_once(api):  # noqa: F811
    c = api.app.test_client()
    p = send(c, R_HEAD + revolut("09-01", "Shop", "-10.10", "89.90"))
    codes = []
    threads = [threading.Thread(target=lambda: codes.append(commit(api.app.test_client(), p).status_code)) for _ in range(2)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    assert 200 in codes and len(api.load_data()["expenses"]) == 1


# ------------------------------------------------------------------ bank lines
@sqlite_only
def test_import_undo_and_import_again(api, tmp_path):  # noqa: F811
    c = api.app.test_client()
    p = upload(c).json
    first = save(c, p, overrides=answers(p))
    lines = sql(tmp_path, "SELECT * FROM statement_lines ORDER BY id")
    assert len(lines) == 9 + 3 + 5 - 1 and upload(c).json["summary"]["new"] == 0         # one Revolut row was reverted
    money = {a["account"]: a["balance"] for a in api.load_data()["accounts"]}
    assert c.post("/api/history/undo", json={"id": first["action_id"]}).status_code == 200
    assert api.store.covered() and all(a["balance"] == 0 for a in api.load_data()["accounts"])
    p2 = upload(c).json
    assert p2["summary"] == p["summary"]
    save(c, p2, overrides=answers(p2))
    assert {a["account"]: a["balance"] for a in api.load_data()["accounts"]} == money
    assert sql(tmp_path, "SELECT * FROM statement_lines ORDER BY id") == lines            # each line is stored once
    assert sql(tmp_path, "SELECT count(*) FROM movement_lines WHERE active = 1 GROUP BY line_id, part HAVING count(*) > 1") == []


@sqlite_only
def test_undoing_an_import_only_uncovers_its_own_days(api):  # noqa: F811
    c = api.app.test_client()
    save(c, send(c, R_HEAD + revolut("09-01", "Shop", "-1", "9")))
    later = save(c, send(c, R_HEAD + revolut("09-05", "Shop", "-1", "8")))
    assert api.store.covered() == {"Revolut": "2026-09-05"}
    c.post("/api/history/undo", json={"id": later["action_id"]})
    assert api.store.covered() == {"Revolut": "2026-09-01"}


@sqlite_only
def test_names_and_ibans_of_the_lines_never_leave_the_server(api, tmp_path):  # noqa: F811
    c = api.app.test_client()
    body = TR_HEAD + card("09-01", "", "-7.00", "r1", type="TRANSFER_OUTBOUND", who="Sam Secret", iban="XX55SECRETIBAN", text="Outgoing transfer")
    p = c.post("/api/import/preview", data={"files": [(io.BytesIO(body.encode()), "t.csv")]}, content_type="multipart/form-data")
    e, = p.json["entries"]
    assert e["person"] == "Sam Secret"                      # this was already there: the review asks about people
    assert "XX55SECRETIBAN" not in p.text and "statement" not in p.json and p.text.count("Sam Secret") == 1
    save(c, p.json)
    assert sql(tmp_path, "SELECT counterparty, counterparty_iban, line_key FROM statement_lines") == [("Sam Secret", "XX55SECRETIBAN", "ref:r1")]
    for url in ("data", "history", "status", "audit", "cleanup"):
        assert "SECRETIBAN" not in c.get(f"/api/{url}").text


def test_with_notion_the_review_does_not_even_have_the_lines(api, tmp_path):  # noqa: F811
    p = upload(api.app.test_client()).json
    kept = json.loads((tmp_path / "batches" / f"{p['batch_id']}.json").read_text())
    assert ("statement" in kept) == api.store.keeps_lines and "statement" not in p


@sqlite_only
def test_the_same_reference_with_other_content_is_asked(api):  # noqa: F811
    c = api.app.test_client()
    save(c, send(c, TR_HEAD + card("09-01", "Shop", "-20.00", "same")))
    p = send(c, TR_HEAD + card("09-01", "Shop", "-20.00", "same") + card("09-10", "Garage", "-35.00", "same"))
    new, = [e for e in p["entries"] if e["status"] == "new"]
    assert (new["description"], new["needs_input"], new["conf"]) == ("Garage", True, "needs_input")
    assert "2026-09-01, -20.00 €" in new["notes"][0] and p["summary"]["needs_input"] == 1
    save(c, p)
    assert balance(api, "Trade Republic") == -55.0
    again = send(c, TR_HEAD + card("09-01", "Shop", "-20.00", "same") + card("09-10", "Garage", "-35.00", "same"))
    assert again["summary"]["new"] == 0 and again["summary"]["duplicates"] == 2          # answered: not asked again


@sqlite_only
def test_a_changed_reference_that_looks_stored_is_shown_not_hidden(api):  # noqa: F811
    c = api.app.test_client()
    save(c, send(c, TR_HEAD + card("09-01", "Shop", "-20.00", "same")))
    p = send(c, TR_HEAD + card("09-02", "Shop renamed", "-20.00", "same") + card("09-20", "Other", "-1.00", "x"))
    e = next(e for e in p["entries"] if e["description"] == "Shop renamed")
    assert e["status"] == "duplicate" and e["dup_fuzzy"] and any("already used this row's reference" in n for n in e["notes"])


@sqlite_only
def test_one_statement_with_the_same_reference_twice(api):  # noqa: F811
    p = send(api.app.test_client(), TR_HEAD + card("09-01", "Shop", "-20.00", "same") * 2 + card("09-01", "Shop", "-21.00", "same"))
    assert sorted((e["amount"], e["status"], e["needs_input"]) for e in p["entries"]) == [
        (20.0, "duplicate", False), (20.0, "new", False), (21.0, "new", True)]


@sqlite_only
def test_a_reference_shared_by_two_trades_never_loses_one(api):  # noqa: F811
    c = api.app.test_client()
    save(c, preview(c, row("09-01", "BUY", 4, 50, tid="same")))
    p = preview(c, row("09-01", "BUY", 4, 50, tid="same") + row("09-05", "BUY", 1, 70, tid="same"))
    assert [(e["amount"], e["status"], e["needs_input"]) for e in p["entries"]] == [(70.0, "new", True), (200.0, "duplicate", False)]
    assert [t["amount"] for t in api.store.trades().values()] == [200.0]                 # not in the ledger until you say so
    save(c, p)
    assert sorted(t["amount"] for t in api.store.trades().values()) == [70.0, 200.0] and balance(api, "Trade Republic - Wallet") == 270.0
    p = preview(c, row("09-01", "BUY", 4, 50, tid="same") + row("09-05", "BUY", 1, 70, tid="same"))
    assert p["summary"]["new"] == 0 and len(api.store.trades()) == 2


@sqlite_only
def test_a_purchase_and_a_sale_with_the_same_reference_are_analysed(api):  # noqa: F811
    c = api.app.test_client()
    p = preview(c, row("09-01", "BUY", 4, 50, tid="same") + row("09-05", "SELL", 4, 70, tid="same"))
    assert next(e for e in p["entries"] if e["description"] == "Sell ACME")["trade"]["cost"] == 200.0
    save(c, p)
    assert balance(api, "Trade Republic - Wallet") == 0.0 and c.get("/api/portfolio").json["realized"] == 80.0


@sqlite_only
def test_a_fund_with_a_new_name_is_the_same_trade(api):  # noqa: F811
    c = api.app.test_client()
    save(c, preview(c, row("09-01", "BUY", 4, 50, tid="r1")))
    p = preview(c, row("09-01", "BUY", 4, 50, tid="r1", asset="ACME Global"))
    assert p["summary"]["new"] == 0 and [t["name"] for t in api.store.trades().values()] == ["ACME Global"]


@sqlite_only
def test_two_identical_purchases_without_reference_are_two(api):  # noqa: F811
    c = api.app.test_client()
    coffee = "COFFEE;01/10/2026;-1,50EUR;\n"
    assert save(c, send(c, I_HEAD + coffee * 2))["pushed"] == 2
    p = send(c, I_HEAD + coffee * 3)
    assert (p["summary"]["new"], p["summary"]["duplicates"]) == (1, 2)


@sqlite_only
def test_a_line_is_recognised_even_after_editing_or_turning_it_into_money_back(api):  # noqa: F811
    c = client(api)
    body = I_HEAD + "WWW.SHOPLAND;10/10/2026;30,00EUR;\n"
    save(c, send(c, body), overrides={})
    inc = api.load_data()["incomes"][-1]
    done = c.post("/api/cleanup/decide", json={"id": inc["id"], "decision": "refund", "category": "Shopping"}).json
    p = send(c, body)
    assert p["summary"]["new"] == 0 and balance(api, "ImaginBank") == 1500 + 21.3 - 12 + 30
    back = api.load_data()["expenses"][-1]
    assert (back["expense"], back["amount"], back["date"]) == ("Refund - WWW.SHOPLAND", -30.0, "2026-10-10T00:00:00")
    assert c.post("/api/history/undo", json={"id": done["action_id"]}).status_code == 200
    assert send(c, body)["summary"]["new"] == 0 and api.load_data()["incomes"][-1]["id"] == inc["id"]


@sqlite_only
def test_an_old_movement_is_tied_to_its_line_when_you_import(api, tmp_path):  # noqa: F811
    old = {"id": "old", "expense": "My own words", "amount": 9.0, "date": "2026-09-01T00:00:00", "account": "Trade Republic", "category": "Shopping"}
    c = client(api, dict(DATA, expenses=[old]))
    body = TR_HEAD + card("09-01", "Shop", "-9.00", "r1") + card("09-20", "Other", "-1.00", "r2")
    p = send(c, body)
    assert next(e for e in p["entries"] if e["description"] == "Shop")["dup_fuzzy"]
    save(c, p)
    assert sql(tmp_path, "SELECT movement_id, origin FROM movement_lines WHERE origin = 'match'") == [("old", "match")]
    e = next(e for e in send(c, body)["entries"] if e["description"] == "Shop")
    assert e["status"] == "duplicate" and not e.get("dup_fuzzy")
    # saying that it was another purchase after all unties it
    p = send(c, body)
    assert save(c, p, include_duplicates=[e["id"]])["pushed"] == 1 and len(api.load_data()["expenses"]) == 3


@sqlite_only
def test_a_resemblance_is_not_tied_without_a_review(api, tmp_path):  # noqa: F811
    old = {"id": "old", "expense": "My own words", "amount": 9.0, "date": "2026-09-01T00:00:00", "account": "Trade Republic", "category": "Shopping"}
    c = client(api, dict(DATA, expenses=[old]))
    body = TR_HEAD + card("09-01", "Shop", "-9.00", "r1")
    assert send(c, body)["summary"]["new"] == 0
    assert api.store.covered() == {"Trade Republic": "2026-09-01"} and sql(tmp_path, "SELECT count(*) FROM movement_lines") == [(0,)]
    assert send(c, body)["entries"][0]["dup_fuzzy"]


@sqlite_only
def test_a_line_cannot_be_forced_in_twice(api):  # noqa: F811
    c = api.app.test_client()
    body = TR_HEAD + card("09-01", "Shop", "-9.00", "r1")
    save(c, send(c, body))
    p = send(c, body + card("09-20", "Other", "-1.00", "r2"))
    before = state(api.store)
    dup = next(e["id"] for e in p["entries"] if e["status"] == "duplicate")
    for dry in (True, False):
        r = commit(c, p, include_duplicates=[dup], dry_run=dry)
        assert r.status_code == 207 and "already saved as 'Shop' (2026-09-01)" in r.json["failed"][0]["error"]
    assert len(r.json["failed"]) == 2 and state(api.store) == before


@sqlite_only
def test_a_row_without_money_does_not_stop_the_import(api):  # noqa: F811
    c = api.app.test_client()
    body = R_HEAD + revolut("09-01", "Card check", "0.00", "10") + revolut("09-02", "Shop", "-1", "9")
    save(c, send(c, body))
    assert balance(api, "Revolut") == -1.0 and send(c, body)["summary"]["new"] == 0


@sqlite_only
def test_a_second_equal_purchase_in_a_later_statement_is_shown(api):  # noqa: F811
    c = api.app.test_client()
    save(c, send(c, R_HEAD + revolut("09-01", "Cafe", "-2", "8")))
    p = send(c, R_HEAD + revolut("09-01", "Cafe", "-2", "6"))                             # another balance: another coffee
    e, = p["entries"]
    assert (e["status"], e["dup_fuzzy"]) == ("duplicate", True) and "another row of this bank" in e["notes"][-1]
    save(c, p, include_duplicates=[e["id"]])
    assert balance(api, "Revolut") == -4.0
    assert send(c, R_HEAD + revolut("09-01", "Cafe", "-2", "8") + revolut("09-01", "Cafe", "-2", "6"))["summary"]["new"] == 0


@sqlite_only
@pytest.mark.parametrize("seed", [0, 1, 2, 3, 4, 5, 11])
def test_random_statements_in_any_order_leave_the_balance_of_the_bank(api, tmp_path, seed):  # noqa: F811
    """Nothing lost and nothing twice, whatever comes first. Every doubt is answered with "it is a new one"."""
    r, c = random.Random(seed), api.app.test_client()
    rows = {"r": [], "i": [], "t": []}
    for n in range(12):
        day, amount, sign = f"{r.randint(1, 28):02d}", r.choice([2, 10, 20.25, 88.4]), r.choice([-1, 1])
        rows["r"].append((amount * sign, revolut(f"09-{day}", r.choice(["To JANE DOE", "Shop", "Cafe"]), amount * sign, 1000 + n,
                                                 kind=r.choice(["Transfer", "Card Payment"]))))
        rows["i"].append((amount * -sign, f"{r.choice(['TRANSFER INMEDIATA', 'BIZUM RECIBIDO', 'SHOP'])};{day}/09/2026;"
                                          f"{str(amount * -sign).replace('.', ',')}EUR;{n},00EUR\n"))
        rows["t"].append((amount * sign, card(f"09-{day}", r.choice(["Shop", "Cafe"]), amount * sign, f"t{r.randint(1, 9)}")))
    parts = [(k, n) for k in rows for n in (0, 1)]
    r.shuffle(parts)
    text = lambda k, half: {"r": R_HEAD, "i": I_HEAD, "t": TR_HEAD}[k] + "".join(x for _, x in half)
    done = []
    for k, n in [*parts, (None, 0)]:
        files = [text(k, rows[k][n * 6:n * 6 + 6])] if k else [text(k, v) for k, v in rows.items()]
        p = say_account(c, send(c, *files))                             # made-up halves of the same days: it cannot know
        assert k or p["summary"]["new"] == 0, [e for e in p["entries"] if e["status"] == "new"]
        ov = {**answers(p), **{e["id"]: {"from": e["from"] or "MyInvestor", "to": e["to"] or "MyInvestor"} for e in p["entries"]
                               if e["kind"] == "transfer" and e["status"] == "new"}}
        extra = [e["id"] for e in p["entries"] if e.get("dup_fuzzy")] if k else []
        if p["summary"]["new"] or extra:
            done.append(save(c, p, overrides=ov, repairs=[x["entry_id"] for x in p["repairs"]], include_duplicates=extra)["action_id"])
    seen = sql(tmp_path, "SELECT a.name, sum(l.amount_minor) FROM statement_lines l JOIN accounts a ON a.id = l.account_id GROUP BY 1")
    assert {n: v / 100 for n, v in seen} == {n: balance(api, n) for n, _ in seen}
    assert {n: v for n, v in seen}["Revolut"] == round(sum(a for a, _ in rows["r"]) * 100)
    for a in reversed(done):
        assert c.post("/api/history/undo", json={"id": a}).status_code == 200
    d = api.load_data()
    assert not d["incomes"] + d["expenses"] + d["transfers"] and all(a["balance"] == 0 for a in d["accounts"])


# ------------------------------------------------------------------ own transfers, refunds and sales
OUT = R_HEAD + revolut("10-20", "To JANE DOE", "-88.40", "0", kind="Transfer")
IN = I_HEAD + "TRANSFER INMEDIATA;20/10/2026;88,40EUR;120,00EUR\n"


@sqlite_only
def test_a_transfer_in_two_statements_uploaded_together_has_two_lines(api, tmp_path):  # noqa: F811
    c = api.app.test_client()
    assert save(c, send(c, OUT, IN))["pushed"] == 1
    assert (balance(api, "Revolut"), balance(api, "ImaginBank")) == (-88.4, 88.4)
    assert sql(tmp_path, "SELECT count(*), count(DISTINCT movement_id) FROM movement_lines WHERE active = 1") == [(2, 1)]
    for files in ((OUT,), (IN,), (OUT, IN)):
        assert send(c, *files)["summary"]["new"] == 0


@sqlite_only
def test_a_transfer_whose_second_statement_comes_later(api, tmp_path):  # noqa: F811
    c = api.app.test_client()
    p = send(c, OUT)
    save(c, p, overrides={p["entries"][0]["id"]: {"to": "ImaginBank"}})
    assert send(c, IN)["summary"]["new"] == 0 and (balance(api, "Revolut"), balance(api, "ImaginBank")) == (-88.4, 88.4)
    assert sql(tmp_path, "SELECT count(*), count(DISTINCT movement_id) FROM movement_lines WHERE active = 1") == [(2, 1)]


@sqlite_only
@pytest.mark.parametrize("first", [OUT, IN])
def test_a_half_stored_in_another_way_is_replaced_not_doubled(api, first):  # noqa: F811
    """The first statement alone gave a wrong guess (MyInvestor) or a plain income. The second one tells the truth."""
    c = api.app.test_client()
    save(c, send(c, first))
    before = {a["account"]: a["balance"] for a in api.load_data()["accounts"]}
    p = send(c, OUT, IN)
    e, = p["entries"]
    assert (e["status"], e["needs_input"], e["from"], e["to"]) == ("new", True, "Revolut", "ImaginBank")
    assert [r["entry_id"] for r in p["repairs"]] == [e["id"]] and "already stored in another way" in e["notes"][-1]
    assert next(r for r in p["reconcile"] if r["account"] == "Revolut")["projected"] == -88.4
    assert commit(c, p).status_code == 207                                              # both at once would count it twice
    p = send(c, OUT, IN)
    done = save(c, p, repairs=[e["id"]])
    assert (balance(api, "Revolut"), balance(api, "ImaginBank"), balance(api, "MyInvestor")) == (-88.4, 88.4, 0.0)
    assert send(c, OUT, IN)["summary"]["new"] == 0
    assert c.post("/api/history/undo", json={"id": done["action_id"]}).status_code == 200
    assert {a["account"]: a["balance"] for a in api.load_data()["accounts"]} == before


@sqlite_only
def test_sale_with_profit_is_tied_to_its_trade(api, tmp_path):  # noqa: F811
    c = api.app.test_client()
    save(c, preview(c, BUYS + row("10-01", "SELL", 5, 70, fee="-1.00", tax="-5.00")))
    assert sorted(sql(tmp_path, "SELECT m.subtype, m.amount_minor, t.side, l.part FROM movements m JOIN trades t ON t.id = m.trade_id "
                      "JOIN movement_lines l ON l.movement_id = m.id AND l.line_id = t.line_id")) == [
        ("fee", 100, "SELL", "fee"), ("purchase", 20000, "BUY", "main"), ("purchase", 36000, "BUY", "main"),
        ("realized_result", 9000, "SELL", "result"), ("sale", 35000, "SELL", "main"), ("tax", 500, "SELL", "tax")]
    assert (balance(api, "Trade Republic - Wallet"), balance(api, "Trade Republic")) == (300.0, -560 + 350 - 6)
    p = c.get("/api/portfolio").json
    assert (p["cost"], p["realized"]) == (300.0, 90.0)


@sqlite_only
def test_typed_cost_is_tied_too_and_undo_forgets_it(api, tmp_path):  # noqa: F811
    c = api.app.test_client()
    p = preview(c, row("10-01", "SELL", 5, 70))
    done = save(c, p, overrides={sale(p)["id"]: {"cost": "300"}})
    assert sorted(sql(tmp_path, "SELECT part, active FROM movement_lines")) == [("main", 1), ("result", 1)]
    assert [t["manual_cost"] for t in api.store.trades().values()] == [300.0]
    c.post("/api/history/undo", json={"id": done["action_id"]})
    assert all("manual_cost" not in t for t in api.store.trades().values())


@sqlite_only
def test_money_back_reduces_the_spending_of_its_category(api, tmp_path):  # noqa: F811
    c = client(api, dict(DATA, expenses=[], incomes=[]))
    save(c, send(c, TR_HEAD + card("09-01", "WWW.SHOP", "-20.00", "a")), overrides={})
    e = api.load_data()["expenses"][0]
    c.post("/api/transactions/edit", json={"section": "expenses", "id": e["id"], "category": "Shopping"})
    p = send(c, TR_HEAD + card("09-03", "WWW.SHOP", "20.00", "b"))
    assert (p["entries"][0]["kind"], p["entries"][0]["category"]) == ("refund", "Shopping")
    save(c, p, overrides={p["entries"][0]["id"]: {"note": "one item"}})
    assert api.load_data()["expenses"][-1]["expense"] == "Refund - WWW.SHOP — one item" and balance(api, "Trade Republic") == 0
    assert sql(tmp_path, "SELECT description, note, subtype, amount_minor FROM movements WHERE amount_minor < 0") == [("WWW.SHOP", "one item", "refund", -2000)]


# ------------------------------------------------------------------ amounts, texts and outside data
def test_amounts_are_exact(tmp_path):
    store, _ = sqlite(tmp_path, START)
    values = [0.1, 0.2, 0.3, 1.15, 2.675 - 0.005, 1234567.89, 0.07, 4.35, 8.2]
    values = [round(v, 2) for v in values]
    store.commit_import(reviewed(store, *[[entry(f"v{i}", amount=v)] for i, v in enumerate(values)]))
    assert [e["amount"] for e in store.load()["expenses"][3:]] == values
    assert sum(r[0] for r in sql(tmp_path, "SELECT amount_minor FROM movements WHERE description LIKE 'Text v%'")) == round(sum(values) * 100)


@pytest.mark.parametrize("text,amount", [("Shop", 1.0), ("Refund - Shop", 1.0), ("Refund - Shop — x", -1.0), ("Paid back - A — b — c", -1.0),
                                         ("Shop — ", 1.0), (" — ", 1.0), ("", 1.0), ("Refund - ", -1.0), ("Shop —x", -1.0)])
def test_the_text_on_screen_is_always_the_same(tmp_path, text, amount):
    store, _ = sqlite(tmp_path, dict(START, expenses=[{"id": "x", "expense": text, "amount": amount, "date": "2026-01-01", "account": "Revolut"}]))
    assert store.load()["expenses"][0]["expense"] == text


def test_outside_data_that_is_incomplete_is_kept_and_marked(tmp_path):
    store, _ = sqlite(tmp_path, START)
    store.replace_sections([
        ("accounts", [{"account": "Revolut", "balance": 99.0, "initialAmount": 10.5}]),
        ("categories", [{"category": "Food", "monthlyBudget": 50.0}]),
        ("expenses", [{"expense": "a", "amount": 2.5, "date": "2026-01-01T00:00:00", "account": "Closed bank", "category": "Gone"},
                      {"expense": "b", "amount": 1.0, "date": "2026-01-01T00:00:00", "account": "", "category": ""}])])
    d = store.load()
    assert [(e["expense"], e["account"], e["category"]) for e in d["expenses"]] == [("a", "Closed bank", "Gone"), ("b", "", "Uncategorized")]
    assert list(store.accounts()) == ["Revolut"] and [c["category"] for c in d["categories"]] == ["Food"]
    assert d["accounts"][0]["initialAmount"] == 10.5 and store.settings() == {"budgets": {"Food": 50.0}}
    assert sql(tmp_path, "SELECT description, needs_review FROM movements WHERE kind = 'expense' AND deleted_at IS NULL ORDER BY description") == [("a", 0), ("b", 1)]
    assert sql(tmp_path, "SELECT count(*) FROM movements WHERE deleted_at IS NOT NULL") == [(3,)]              # the old ones can be recovered


def test_a_budget_waits_for_its_category(tmp_path):
    store, _ = sqlite(tmp_path, START)
    store.save_settings({"budgets": {"Shopping": 5.0, "Trips": 7.5}})
    assert store.settings() == {"budgets": {"Shopping": 5.0, "Trips": 7.5}}
    store.replace_sections([("categories", [{"category": "Shopping", "monthlyBudget": 99.0}, {"category": "Trips"}])])
    assert store.settings() == {"budgets": {"Shopping": 5.0, "Trips": 7.5}}
    assert sql(tmp_path, "SELECT value FROM settings WHERE key = 'budgets'") == [("{}",)]


def test_the_history_can_talk_about_a_movement_that_is_gone(tmp_path):
    """Deleted by hand in Notion before migrating. Only undoing that change fails, not the whole history."""
    store, _ = sqlite(tmp_path, START)
    db = sqlite3.connect(tmp_path / "finance.db")
    db.executemany("INSERT INTO actions (id, seq, at, type, title) VALUES (?, ?, '2026-01-01T10:00:00Z', ?, 'x')", [("a1", 1, "edit"), ("a2", 2, "refund"), ("a3", 3, "keep")])
    db.executemany("INSERT INTO action_steps VALUES (?, 1, ?, 'movement', 'gone', ?, ?)", [
        ("a1", "update", '{"category_id": null}', '{"category_id": null}'), ("a2", "archive", None, None), ("a3", "update", '{"income_confirmed": 0}', '{"income_confirmed": 1}')])
    db.commit()
    db.close()
    assert [len(a["steps"]) for a in store.history()] == [1, 1, 0]
    for action in ("a1", "a2"):
        with pytest.raises(UndoIncomplete, match="no longer exists"):
            store.undo(action)
    store.undo("a3")
    assert [a["undone"] for a in store.history()] == [False, False, True]


# ------------------------------------------------------------------ restoring, with the commands of the README
README = next((p for n in ("docs/SERVER.md", "README.md") if os.path.exists(p := os.path.join(os.path.dirname(BACKEND), "..", n))), "")


@pytest.mark.skipif(not os.path.exists(README), reason="only in the repository")
def test_the_restore_commands_of_the_readme(tmp_path, monkeypatch):
    with open(README, encoding="utf-8") as f:
        script, = re.findall(r"sh -c '\n(  COPY=.*?)'\n", f.read(), re.S)
    data = tmp_path / "data"
    store, _ = sqlite(data, START)
    (data / "rules.json").write_text('{"own_names": ["Before"]}')
    before = state(store)
    name = make_backup(str(data), "edit")
    store.commit_import(everything(store))
    store.save_settings({"savings_target": 5.0})
    after = state(store)
    (data / "rules.json").write_text('{"own_names": ["After"]}')
    (data / "finance.db-journal").write_bytes(b"left by a power cut" * 50)
    script = script.replace("20261225T101500000000Z_manual.tar.gz", name).replace("/app/data", str(data))
    done = subprocess.run(["sh", "-c", script], capture_output=True, text=True)
    assert done.returncode == 0, done.stderr
    assert not (data / "finance.db-journal").exists()
    back = SqliteStorage(str(data), threading.RLock())
    assert state(back) == before != after and back.rules()["own_names"] == ["Before"]
    aside, = data.glob("before-restore-*")                      # what was there can still be recovered
    assert {"finance.db", "finance.db-journal", "rules.json"} <= set(os.listdir(aside))


def test_a_copy_of_an_older_version_is_updated_when_the_app_starts(tmp_path, monkeypatch):
    store, _ = sqlite(tmp_path / "data", START)
    before = state(store)
    folder = tmp_path / "migrations"
    shutil.copytree(migrate.FOLDER, folder)
    (folder / f"{len(os.listdir(folder)) + 1:04d}_more.sql").write_text("ALTER TABLE accounts ADD COLUMN color TEXT;")
    monkeypatch.setattr(migrate.migrate, "__defaults__", (str(folder),))
    assert state(SqliteStorage(str(tmp_path / "data"), threading.RLock())) == before
    assert [n.split("_")[1] for n in list_backups(str(tmp_path / "data"))] == ["migration.tar.gz"]
