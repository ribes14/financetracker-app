"""What the app does with Notion and its local files, step by step: order of writes, retries, failures half-way.
Written before the storage layer so that moving the code could not change it. Synthetic data only."""
import io
import json
import os
import zipfile

import httpx
import pytest
from notion_client.errors import APIResponseError

from tests.test_api import ACCOUNTS, FakeNotion, api, notion_only, upload  # noqa: F401 (fixture)
from tests.test_backup import zip_file
from tests.test_review import DATA, client
from tests.test_trades import BUYS, commit, preview, row, sale

pytestmark = notion_only


def api_error(status, message="error"):
    return APIResponseError(httpx.Response(status, request=httpx.Request("POST", "http://notion.invalid")), message, "code")


def stored(folder, name):
    path = folder / "processed" / "finance_data.json" if name == "data" else folder / f"{name}.json"
    return json.loads(path.read_text()) if path.exists() else None


@pytest.fixture
def log(api, monkeypatch):  # noqa: F811
    """Every write, in order: calls to Notion and local files."""
    events, pages = [], api.notion.pages
    create, update, replace = pages.create, pages.update, os.replace

    def logged_create(**kw):
        page = create(**kw)
        events.append(f"create {page['id']}")
        return page

    def logged_update(page_id, **kw):
        update(page_id, **kw)
        events.append(f"{ {True: 'archive', False: 'restore', None: 'update'}[kw.get('archived')]} {page_id}")

    def logged_replace(src, dst):
        replace(src, dst)
        name = os.path.basename(dst)
        events.append("backup " + name.split("_")[1].split(".")[0] if name.endswith(".tar.gz") else name)
    pages.create, pages.update = logged_create, logged_update
    monkeypatch.setattr(os, "replace", logged_replace)
    return events


# ------------------------------------------------------------------ sync
def title(text):
    return {"type": "title", "title": [{"plain_text": t} for t in text]}


def number(n):
    return {"type": "number", "number": n}


def formula(n):
    return {"type": "formula", "formula": {"type": "number", "number": n}}


def relation(*ids):
    return {"type": "relation", "relation": [{"id": i} for i in ids]}


def date(d):
    return {"type": "date", "date": {"start": d} if d else None}


PAGES = {
    "CATEGORIES": [("c1", {"Category": title(["Foo", "d"]), "Monthly Budget": number(50), "Expense This Month": formula(12.5),
                           "Usage": {"type": "rich_text", "rich_text": [{"plain_text": "25%"}]}})],
    "ACCOUNTS": [("a1", {"Account": title(["Bank (https://x.invalid/a)"]), "Balance": formula(10.5), "Initial Amount": number(None),
                         "Total Expenses": formula(3), "Total Income": formula(4)}),
                 ("a2", {"Account": title(["Other"])})],
    "INCOMES": [("i1", {"Income": title(["Pay"]), "Amount": number(80), "Gross Amount": number(100), "Withholding Tax": number(20),
                        "Date": date("2026-01-02T10:00:00"), "Accounts": relation("a1", "a2"), "Account": relation("a2")}),
                ("i2", {"Income": title(["Old"]), "Amount": number(5), "Date": date("2026-01-03"), "Account": relation("a2")}),
                ("i0", {"Income": title(["Zero"]), "Amount": number(0)})],
    "EXPENSES": [("e1", {"Expense": title(["Shop"]), "Amount": number(-7), "Date": date("2026-01-04"), "Account": relation("a1"),
                         "Category": relation("c1")}),
                 ("e2", {"Expense": title(["Gone"]), "Amount": number(1), "Date": date("2026-01-04"), "Account": relation("zz"),
                         "Category": relation()})],
    "TRANSFERS": [("t1", {"Transactions": title(["Move"]), "Amount": number(9), "Date": date("2026-01-05"), "Account": relation("a1"),
                          "From Account": relation("a1"), "To Account": relation("a2")})],
}


def serve(api, pages):  # noqa: F811
    """Notion answers one row per request, so every page has to be asked for."""
    asked = []

    def query(database_id, start_cursor=None):
        asked.append(database_id)
        n, rows = int(start_cursor or 0), pages[database_id]
        return {"results": [{"id": i, "properties": p} for i, p in rows[n:n + 1]], "has_more": n + 1 < len(rows),
                "next_cursor": str(n + 1)}
    api.notion.databases.query = query
    return asked


def test_sync_stores_every_database_with_names_instead_of_ids(api, tmp_path, log):  # noqa: F811
    c = client(api)
    asked, log[:] = serve(api, PAGES), []
    r = c.post("/api/sync-notion")
    d = stored(tmp_path, "data")
    assert r.json == {"success": True, "message": "Synced from Notion", "last_synced": d["last_synced"],
                      "data": {"incomes": 2, "expenses": 2, "transfers": 1, "categories": 1, "accounts": 2}}
    assert asked == ["CATEGORIES"] + ["ACCOUNTS"] * 2 + ["INCOMES"] * 3 + ["EXPENSES"] * 2 + ["TRANSFERS"]
    assert log == ["backup sync", "finance_data.json"]
    assert d["categories"] == [{"id": "c1", "category": "Food", "monthlyBudget": 50.0, "expenseThisMonth": 12.5, "usage": 25.0}]
    assert d["accounts"] == [
        {"id": "a1", "account": "Bank", "balance": 10.5, "initialAmount": 0.0, "totalExpenses": 3.0, "totalIncome": 4.0},
        {"id": "a2", "account": "Other", "balance": 0.0, "initialAmount": 0.0, "totalExpenses": 0.0, "totalIncome": 0.0}]
    assert d["incomes"] == [
        {"id": "i1", "income": "Pay", "amount": 80.0, "grossAmount": 100.0, "withholdingTax": 20.0, "netAmount": 80.0,
         "date": "2026-01-02T00:00:00", "account": "Bank"},
        {"id": "i2", "income": "Old", "amount": 5.0, "grossAmount": 5.0, "withholdingTax": 0.0, "netAmount": 5.0,
         "date": "2026-01-03T00:00:00", "account": "Other"}]
    assert d["expenses"] == [
        {"id": "e1", "expense": "Shop", "amount": -7.0, "date": "2026-01-04T00:00:00", "category": "Food", "account": "Bank"},
        {"id": "e2", "expense": "Gone", "amount": 1.0, "date": "2026-01-04T00:00:00", "category": "Uncategorized", "account": "zz"}]
    assert d["transfers"] == [{"id": "t1", "transaction": "Move", "amount": 9.0, "date": "2026-01-05T00:00:00", "account": "Bank",
                               "from": "Bank", "to": "Other"}]
    assert c.get("/api/data").json == dict(d, storage={"kind": "notion", "notice": None})


def test_failed_sync_changes_nothing(api, tmp_path, log):  # noqa: F811
    c = client(api)
    log.clear()
    api.notion.databases.query = lambda **kw: (_ for _ in ()).throw(RuntimeError("offline"))
    r = c.post("/api/sync-notion")
    assert (r.status_code, r.json) == (500, {"error": "offline"})
    assert log == [] and stored(tmp_path, "data") == DATA
    p = upload(c).json                                     # an analysis goes on with the last data, and says so
    assert not p["refreshed"] and "Could not refresh from Notion first (offline)" in p["warning"]


# ------------------------------------------------------------------ retries
@pytest.mark.parametrize("errors,status,calls", [([429, 500, 503], 200, 4), ([502] * 4, 502, 4), ([400], 502, 1)])
def test_temporary_errors_are_retried(api, monkeypatch, errors, status, calls):  # noqa: F811
    c, waits, made = client(api), [], []
    monkeypatch.setattr("time.sleep", waits.append)

    def update(page_id, **kw):
        made.append(kw)
        if errors:
            raise api_error(errors.pop(0))
    api.notion.pages.update = update
    r = c.post("/api/transactions/edit", json={"section": "expenses", "id": "e1", "note": "x"})
    assert r.status_code == status and len(made) == calls and waits == [1.5, 3.0, 4.5][:calls - 1]


# ------------------------------------------------------------------ without a token
def test_every_route_without_a_token(api, tmp_path):  # noqa: F811
    c = client(api)
    p = preview(c, BUYS)
    api.save_data(DATA)                                     # the fake sync emptied it
    a = c.post("/api/cleanup/decide", json={"id": "i1", "decision": "income"}).json["action_id"]
    b = c.post("/api/transactions/edit", json={"section": "expenses", "id": "e1", "note": "x"}).json["action_id"]
    api.notion = None
    no = "NOTION_TOKEN is not configured on the server"
    posts = {
        ("/api/sync-notion", 500): {},
        ("/api/import/commit", 503): {"batch_id": p["batch_id"]},
        ("/api/update-expense-category", 500): {"expense_id": "e1", "category_id": "c2"},
        ("/api/update-expenses-batch", 500): {"updates": [{"expense_id": "e1", "category_id": "c2"}]},
        ("/api/cleanup/decide", 502): {"id": "i3", "decision": "refund", "category": "Shopping"},
        ("/api/transactions/edit", 502): {"section": "expenses", "id": "e2", "note": "x"},
        ("/api/history/undo", 502): {"id": b}}
    for dry in (False, True):
        for (url, code), body in posts.items():
            r = c.post(url, json=dict(body, dry_run=dry))
            assert r.status_code == code and no in (r.json.get("message") or r.json["error"]), url
    assert c.get("/api/health").json == {"status": "healthy", "notion_configured": False, "auth_enabled": False}
    assert c.post("/api/history/undo", json={"id": a}).status_code == 200          # nothing of it is in Notion
    assert not preview(c, BUYS)["refreshed"]


# ------------------------------------------------------------------ import
INCOME = {"id": "x1", "kind": "income", "status": "new", "description": "Dividend", "amount": 8.0, "date": "2026-02-01T09:00:00",
          "account": "Revolut", "gross_amount": 10, "withholding_tax": 2, "sources": [{"bank": "Revolut"}]}
MOVE = {"id": "x2", "kind": "transfer", "status": "new", "description": "Move", "amount": 5.0, "date": "2026-02-02", "from": "Revolut",
        "to": "ImaginBank", "account": None, "sources": [{"bank": "ImaginBank"}]}
SPEND = {"id": "x3", "kind": "expense", "status": "new", "description": "Shop", "amount": 3.0, "date": "2026-02-03", "account": "Revolut",
         "category": "Shopping", "sources": [{"bank": "Revolut"}]}


def batch(folder, entries, **extra):
    plan = {"batch_id": "0123456789ab", "entries": entries, "repairs": [], "learn_ibans": {},
            "files": [{"bank": "Revolut", "from": "2026-02-01", "to": "2026-02-03"}], **extra}
    (folder / "batches" / "0123456789ab.json").write_text(json.dumps(plan))
    return {"batch_id": plan["batch_id"]}


def test_import_writes_in_order(api, tmp_path, log):  # noqa: F811
    c = client(api)
    body = batch(tmp_path, [INCOME, MOVE, SPEND], learn_ibans={"XX00": "Revolut"})
    log.clear()
    r = c.post("/api/import/commit", json=body)
    assert r.json == {"success": True, "message": "Pushed 3 new transactions to Notion", "pushed": 3, "failed": [], "retired": [],
                      "action_id": stored(tmp_path, "journal")[0]["id"]}
    assert log == ["backup import", "create page-1", "journal.json", "create page-2", "journal.json", "create page-3", "journal.json",
                   "finance_data.json", "learned.json", "journal.json", "coverage.json"]
    acc = lambda n: {"relation": [{"id": f"acc-{n}"}]}
    text = lambda t: {"title": [{"text": {"content": t}}]}
    assert api.notion.created == [
        ("INCOMES", {"Amount": {"number": 8.0}, "Date": {"date": {"start": "2026-02-01T09:00:00"}}, "Income": text("Dividend"),
                     "Account": acc("Revolut"), "Accounts": acc("Revolut"), "Gross Amount": {"number": 10.0},
                     "Withholding Tax": {"number": 2.0}}),
        ("TRANSFERS", {"Amount": {"number": 5.0}, "Date": {"date": {"start": "2026-02-02"}}, "Transactions": text("Move"),
                       "From Account": acc("Revolut"), "To Account": acc("ImaginBank"), "Account": acc("ImaginBank")}),
        ("EXPENSES", {"Amount": {"number": 3.0}, "Date": {"date": {"start": "2026-02-03"}}, "Expense": text("Shop"),
                      "Account": acc("Revolut"), "Category": {"relation": [{"id": "c2"}]}})]
    d, (action,) = stored(tmp_path, "data"), stored(tmp_path, "journal")
    assert d["incomes"][-1] == {"id": "page-1", "income": "Dividend", "amount": 8.0, "grossAmount": 10, "withholdingTax": 2,
                                "netAmount": 8.0, "date": "2026-02-01T09:00:00", "account": "Revolut"}
    assert d["transfers"] == [{"id": "page-2", "transaction": "Move", "amount": 5.0, "date": "2026-02-02", "account": "Revolut",
                               "from": "Revolut", "to": "ImaginBank"}]
    assert d["expenses"][-1] == {"id": "page-3", "expense": "Shop", "amount": 3.0, "date": "2026-02-03", "category": "Shopping",
                                 "account": "Revolut"}
    assert (action["type"], action["title"], action["files"], action["total"], action["undone"]) == (
        "import", "Statement import", ["Revolut 2026-02-01 to 2026-02-03"], 3, False)
    assert action["steps"] == [{"op": "created", "section": s, "record": d[s][-1]} for s in ("incomes", "transfers", "expenses")]
    assert action["learned"] == {"ibans": ["XX00"], "people": {}, "hints": [], "costs": []}
    assert stored(tmp_path, "learned")["ibans"] == {"XX00": "Revolut"} and stored(tmp_path, "coverage") == {"Revolut": "2026-02-03"}
    assert not (tmp_path / "batches" / "0123456789ab.json").exists()


def with_old_transfers(api, tmp_path):  # noqa: F811
    old = [{"id": i, "transaction": i, "amount": 5.0, "date": "2026-02-02", "from": "", "to": "Revolut"} for i in ("old1", "old2")]
    c = client(api, dict(DATA, transfers=old))
    repairs = [{"entry_id": e, "transfer_id": t, "transfer": "Old"} for e, t in (("x1", "old1"), ("x2", None), ("x3", "old2"))]
    return c, dict(batch(tmp_path, [INCOME, MOVE, SPEND], repairs=repairs), repairs=["x1", "x2", "x3"])


def test_import_retires_old_transfers_and_undo_brings_them_back(api, tmp_path, log):  # noqa: F811
    c, body = with_old_transfers(api, tmp_path)
    log.clear()
    r = c.post("/api/import/commit", json=body)
    assert r.status_code == 200 and r.json["retired"] == [
        {"id": "x1", "retired": "Old"}, {"id": "x2", "error": "old transfer has no stored id - run Sync Now once and retry"},
        {"id": "x3", "retired": "Old"}]
    assert log[:7] == ["backup import", "create page-1", "journal.json", "archive old1", "create page-2", "journal.json", "create page-3"]
    assert [t["id"] for t in stored(tmp_path, "data")["transfers"]] == ["page-2"]
    log.clear()
    assert c.post("/api/history/undo", json={"id": r.json["action_id"]}).json == {"success": True}
    one = ["journal.json", "finance_data.json"]
    assert log == ["backup undo", "restore old2", *one, "archive page-3", *one, "archive page-2", *one, "restore old1", *one,
                   "archive page-1", *one, "journal.json", "learned.json", "coverage.json"]
    assert [t["id"] for t in stored(tmp_path, "data")["transfers"]] == ["old2", "old1"] and stored(tmp_path, "coverage") == {}


def test_import_with_an_old_transfer_that_cannot_be_retired(api, tmp_path):  # noqa: F811
    c, body = with_old_transfers(api, tmp_path)
    api.notion.pages.update = lambda page_id, **kw: (_ for _ in ()).throw(RuntimeError("locked"))
    r = c.post("/api/import/commit", json=body)
    assert r.status_code == 207 and r.json["pushed"] == 3 and r.json["message"].endswith(" - 2 FAILED (see details)")
    assert r.json["failed"] == [{"id": "x1", "description": "Dividend", "error": "locked"}, {"id": "x3", "description": "Shop", "error": "locked"}]
    assert len(stored(tmp_path, "data")["transfers"]) == 3 and stored(tmp_path, "coverage") is None     # not everything went in


def test_import_where_nothing_goes_in(api, tmp_path, log):  # noqa: F811
    c = client(api)
    api.notion.fail_on = "Shop"
    log.clear()
    r = c.post("/api/import/commit", json=batch(tmp_path, [SPEND]))
    assert r.status_code == 207 and r.json["action_id"] is None and r.json["pushed"] == 0
    assert log == ["backup import", "learned.json"] and stored(tmp_path, "data") == DATA


def test_half_a_sale_that_cannot_be_taken_back_is_reported(api):  # noqa: F811
    c = api.app.test_client()
    p = preview(c, BUYS + row("10-01", "SELL", 5, 70))
    api.notion.fail_on = "Realized gain"
    api.notion.pages.update = lambda page_id, **kw: (_ for _ in ()).throw(RuntimeError("offline"))
    r = commit(c, p)
    assert r.status_code == 207 and [f["error"].partition(" page ")[0] for f in r.json["failed"]] == ["boom - and Notion"] * 2
    assert r.json["failed"][0]["error"].endswith("could not be undone, delete it by hand (offline)")


def test_what_an_import_learned_is_forgotten_on_undo(api, tmp_path):  # noqa: F811
    c = client(api)
    (tmp_path / "learned.json").write_text(json.dumps({"ibans": {"OLD": "Revolut"}, "hints": [{"old": 1}], "people": {"pat": "income"}}))
    pat = dict(INCOME, id="x4", ask=True, needs_input=True, person="Pat", category="Shopping")
    body = dict(batch(tmp_path, [pat, MOVE], learn_ibans={"NEW": "Revolut"}),
                overrides={"x2": {"remember": True}, "x4": {"kind": "refund", "remember": True}})
    before = stored(tmp_path, "learned")
    a = c.post("/api/import/commit", json=body).json["action_id"]
    hint = {"source": "ImaginBank", "description": "Move", "direction": "in", "account": "Revolut"}
    assert stored(tmp_path, "learned") == {"ibans": {"OLD": "Revolut", "NEW": "Revolut"}, "hints": [{"old": 1}, hint],
                                           "people": {"pat": "refund"}}
    assert stored(tmp_path, "journal")[0]["learned"] == {"ibans": ["NEW"], "people": {"pat": "income"}, "hints": [hint], "costs": []}
    assert c.post("/api/history/undo", json={"id": a}).status_code == 200
    assert stored(tmp_path, "learned") == before


def test_typed_cost_is_forgotten_on_undo(api, tmp_path, log):  # noqa: F811
    c = api.app.test_client()
    p = preview(c, row("10-01", "SELL", 5, 70))
    log.clear()
    a = commit(c, p, overrides={sale(p)["id"]: {"cost": "300"}}).json["action_id"]
    assert log[-5:] == ["finance_data.json", "trades.json", "learned.json", "journal.json", "coverage.json"]
    (tid, trade), = stored(tmp_path, "trades").items()
    assert trade["manual_cost"] == 300.0 and stored(tmp_path, "journal")[0]["learned"]["costs"] == [tid]
    c.post("/api/history/undo", json={"id": a})
    assert "manual_cost" not in stored(tmp_path, "trades")[tid]


# ------------------------------------------------------------------ clean-up, edits and undo
def test_refund_and_edit_write_in_order(api, tmp_path, log):  # noqa: F811
    c = client(api)
    log.clear()
    c.post("/api/cleanup/decide", json={"id": "i1", "decision": "refund", "category": "Shopping"})
    assert log == ["backup cleanup", "create page-1", "archive i1", "journal.json", "finance_data.json"]
    rec = stored(tmp_path, "data")["expenses"][-1]
    assert rec["date"] == "2026-05-10T00:00:00" and api.notion.created[0][1]["Date"] == {"date": {"start": "2026-05-10"}}
    log.clear()
    sent, update = [], api.notion.pages.update
    api.notion.pages.update = lambda page_id, **kw: (sent.append(kw), update(page_id, **kw))
    c.post("/api/transactions/edit", json={"section": "expenses", "id": "e1", "note": "x", "category": "Shopping"})
    assert log == ["backup edit", "update e1", "journal.json", "finance_data.json"]
    assert sent == [{"properties": {"Expense": {"title": [{"text": {"content": "Trattoria Roma — x"}}]},
                                    "Category": {"relation": [{"id": "c2"}]}}}]
    c.post("/api/transactions/edit", json={"section": "incomes", "id": "i2", "note": "y"})
    assert sent[-1] == {"properties": {"Income": {"title": [{"text": {"content": "Salary — y"}}]}}}


def test_refund_left_half_done_says_which_page_to_delete(api, tmp_path):  # noqa: F811
    c = client(api)
    api.notion.pages.update = lambda page_id, **kw: (_ for _ in ()).throw(RuntimeError("offline"))
    r = c.post("/api/cleanup/decide", json={"id": "i1", "decision": "refund", "category": "Shopping"})
    assert (r.status_code, r.json["message"]) == (502, "Half done: delete Notion page page-1 by hand (offline)")
    assert stored(tmp_path, "data") == DATA and stored(tmp_path, "journal") is None


def test_refund_of_an_income_whose_account_is_unknown(api):  # noqa: F811
    c = client(api, dict(DATA, accounts=[]))
    r = c.post("/api/cleanup/decide", json={"id": "i1", "decision": "refund", "category": "Shopping"})
    assert (r.status_code, r.json["message"]) == (400, "Account 'ImaginBank' was not found - sync and try again.")


@pytest.mark.parametrize("error,status", [(api_error(404), 200), (api_error(400, "page is archived"), 200), (api_error(400), 502)])
def test_undo_accepts_pages_already_deleted_by_hand(api, tmp_path, error, status):  # noqa: F811
    c = client(api)
    a = c.post("/api/import/commit", json=batch(tmp_path, [SPEND])).json["action_id"]
    api.notion.pages.update = lambda page_id, **kw: (_ for _ in ()).throw(error)
    assert c.post("/api/history/undo", json={"id": a}).status_code == status
    assert len(stored(tmp_path, "data")["expenses"]) == (3 if status == 200 else 4)


def test_undo_stops_if_the_movement_changed_or_is_gone(api, tmp_path):  # noqa: F811
    c = client(api)
    a = c.post("/api/transactions/edit", json={"section": "expenses", "id": "e1", "note": "x"}).json["action_id"]
    d = stored(tmp_path, "data")
    for change, why in ((lambda e: dict(e, expense="z"), "it was changed again in Notion"), (None, "the movement no longer exists")):
        api.save_data(dict(d, expenses=[change(e) if e["id"] == "e1" else e for e in d["expenses"]] if change else []))
        r = c.post("/api/history/undo", json={"id": a})
        assert (r.status_code, r.json["message"]) == (
            502, f"1 movement(s) could not be undone yet: {why}. Press Undo again to continue.")
    assert c.post("/api/history/undo", json={"id": "nope"}).status_code == 404


# ------------------------------------------------------------------ old category endpoints
def test_batch_of_categories_stops_at_the_first_failure(api, tmp_path, log):  # noqa: F811
    c = client(api)
    update = api.notion.pages.update

    def flaky(page_id, **kw):
        if page_id == "e2":
            raise RuntimeError("offline")
        update(page_id, **kw)
    api.notion.pages.update = flaky
    log.clear()
    pairs = [{"expense_id": e, "category_id": "c2"} for e in ("e1", "undefined", "e2", "e3")]
    r = c.post("/api/update-expenses-batch", json={"updates": pairs})
    assert (r.status_code, r.json) == (500, {"success": False, "message": "offline"})
    assert log == ["backup category", "update e1"]          # neither the local copy nor the history change here
    assert stored(tmp_path, "data") == DATA
    api.notion.pages.update = update
    r = c.post("/api/update-expenses-batch", json={"updates": pairs})
    assert r.json == {"success": True, "message": "Successfully categorized 4 expenses!"}
    r = c.post("/api/update-expense-category", json={"expense_id": "e1", "category_id": "c1"})
    assert r.json == {"success": True, "message": "Category updated successfully"}


# ------------------------------------------------------------------ ZIP and reading
CSV = {
    "Incomes.csv": 'Income,Account,Amount,Date\nPay (https://x.invalid),Bank,"€1,000.50","January 2, 2026"\nZero,Bank,0,2026-01-01\n',
    "Expenses.csv": "Expense,Account,Amount,Category,Date\nShop,Bank,-3,Food,02/01/2026\n",
    "Transfers.csv": "Transactions,Account,Amount,Date,From Account,To Account\nMove,Bank,5,2026-01-03T10:00:00,Bank,Other\n",
    "Categories.csv": "Category,Expense This Month,Monthly Budget,Usage\nFood,€3,€50,6%\n",
    "Accounts.csv": "Account,Balance,Initial Amount,Total Expenses,Total income,Total TransferIn,Total TransferOut\nBank,1,2,3,4,5,6\n"}


def send_zip(c, files):
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        for name, text in files.items():
            z.writestr(name, text)
    buf.seek(0)
    return c.post("/api/upload", data={"file": (buf, "x.zip")}, content_type="multipart/form-data")


def test_zip_replaces_the_local_data(api, tmp_path):  # noqa: F811
    r = send_zip(api.app.test_client(), CSV)
    assert r.json["data"] == {k: 1 for k in ("incomes", "expenses", "transfers", "categories", "accounts")}
    assert stored(tmp_path, "data") == {
        "incomes": [{"income": "Pay", "account": "Bank", "amount": 1000.5, "date": "2026-01-02T00:00:00"}],
        "expenses": [{"expense": "Shop", "account": "Bank", "amount": -3.0, "category": "Food", "date": "2026-01-02T00:00:00"}],
        "transfers": [{"transaction": "Move", "account": "Bank", "amount": 5.0, "date": "2026-01-03T00:00:00", "from": "Bank", "to": "Other"}],
        "categories": [{"category": "Food", "expenseThisMonth": 3.0, "monthlyBudget": 50.0, "usage": 6.0}],
        "accounts": [{"account": "Bank", "balance": 1.0, "initialAmount": 2.0, "totalExpenses": 3.0, "totalIncome": 4.0,
                      "totalTransferIn": 5.0, "totalTransferOut": 6.0}]}
    assert not (tmp_path / "processed" / "temp").exists()


def test_zip_with_some_tables_keeps_the_others(api, tmp_path):  # noqa: F811
    c = api.app.test_client()
    send_zip(c, CSV)
    send_zip(c, {"Incomes.csv": "Income,Account,Amount,Date\n"})
    d = stored(tmp_path, "data")
    assert d["incomes"] == [] and len(d["expenses"]) == 1
    r = send_zip(c, {"Expenses.csv": "Expense,Amount\n", "Categories.csv": "Category,Usage\nFood,lots\n"})
    assert r.status_code == 500 and r.json["error"].startswith("Error processing file: ") and stored(tmp_path, "data") == d
    send_zip(c, {"Transfers.csv": "Transactions\n"})
    assert stored(tmp_path, "data") == dict(d, transfers=[])          # nothing of the failed file was kept in memory


def restart(api):  # noqa: F811
    api.module.store = api.module.open_storage(api.DATA_DIR, api.data_lock)


def test_zip_with_some_tables_after_a_restart_keeps_the_others(api, tmp_path):  # noqa: F811
    api.save_data(dict(DATA, last_synced="10:00 on 01/01/2026"))
    restart(api)
    c = api.app.test_client()
    r = send_zip(c, {"Categories.csv": CSV["Categories.csv"]})
    assert r.json["data"] == dict({k: len(DATA[k]) for k in DATA}, categories=1)
    d = stored(tmp_path, "data")
    assert [k["category"] for k in d["categories"]] == ["Food"]
    assert {k: v for k, v in d.items() if k != "categories"} == \
        dict({k: v for k, v in DATA.items() if k != "categories"}, last_synced="10:00 on 01/01/2026")
    assert c.get("/api/data").json["expenses"] == DATA["expenses"]


def test_zip_starts_from_what_is_stored_and_not_from_what_was_seen_before(api, tmp_path):  # noqa: F811
    c = api.app.test_client()
    send_zip(c, CSV)
    api.save_data(DATA)                                     # an edit or an import, later
    send_zip(c, {"Categories.csv": CSV["Categories.csv"]})
    assert stored(tmp_path, "data")["expenses"] == DATA["expenses"]


@pytest.mark.parametrize("breaks", ["dump", "replace"])
def test_zip_that_cannot_be_saved_changes_nothing(api, tmp_path, monkeypatch, breaks):  # noqa: F811
    c = api.app.test_client()
    send_zip(c, CSV)
    path = tmp_path / "processed" / "finance_data.json"
    before, shown = path.read_bytes(), c.get("/api/data").json
    with monkeypatch.context() as m:
        if breaks == "dump":
            def half(data, f, **kw):
                f.write('{"incomes": [')
                raise OSError("disk full")
            m.setattr("ft.storage.notion.json.dump", half)
        else:
            replace = os.replace

            def no(src, dst):
                if str(dst) == str(path):
                    raise OSError("disk full")
                replace(src, dst)
            m.setattr(os, "replace", no)
        assert send_zip(c, {"Incomes.csv": "Income,Account,Amount,Date\n"}).status_code == 500
    assert path.read_bytes() == before and c.get("/api/data").json == shown
    send_zip(c, {"Transfers.csv": "Transactions\n"})
    assert len(stored(tmp_path, "data")["incomes"]) == 1    # the failed one did not stay in memory


def test_data_before_and_after_the_first_file(api, tmp_path):  # noqa: F811
    c = api.app.test_client()
    empty = {k: [] for k in ("incomes", "expenses", "transfers", "categories", "accounts")}
    assert c.get("/api/data").json == dict(empty, last_synced=None, storage={"kind": "notion", "notice": None})
    assert c.get("/api/predictions").json["average_monthly_income"] == 0
    c.post("/api/upload", data=zip_file(), content_type="multipart/form-data")
    path = tmp_path / "processed" / "finance_data.json"
    path.write_text(json.dumps(dict(empty, incomes=[{"date": "2026-01-01", "amount": 5}])))
    os.utime(path, (0, 0))
    assert c.get("/api/data").json["last_synced"].endswith("1970")                   # never synced: the date of the file
    assert c.get("/api/predictions").json["average_monthly_income"] == 5
    path.unlink()
    assert c.get("/api/data").json["incomes"][0]["income"] == "Test"                 # still in memory


def test_damaged_history_is_noticed(api, tmp_path):  # noqa: F811
    c = client(api)
    (tmp_path / "journal.json").write_text("{")
    with pytest.raises(json.JSONDecodeError):
        api.app.testing = True
        c.get("/api/history")
