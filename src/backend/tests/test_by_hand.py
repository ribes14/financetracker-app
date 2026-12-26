"""Movements, categories and accounts added, changed and removed by hand. Synthetic data only."""
import io
import itertools
import json
import sqlite3
import threading
import zipfile

import pytest

from ft.backup import list_backups
from tests.test_api import api, sqlite_only  # noqa: F401 (fixture)
from tests.test_review import DATA, client
from tests.test_sqlite import I_HEAD, R_HEAD, TR_HEAD, balance, card, dump, reject, revolut, save, send, sql, sql_drop
from tests.test_storage import state
from tests.test_trades import BUYS, preview, row

IDS = itertools.count()


def rid():
    return f"request-{next(IDS):06d}"


def ids(api):  # noqa: F811
    d = api.load_data()
    return {a["account"]: a["id"] for a in d["accounts"]}, {c["category"]: c["id"] for c in d["categories"]}


def post(c, url, code=200, **body):
    r = c.post(f"/api/{url}", json=body)
    assert r.status_code == code, r.json
    return r.json


def add(c, api, amount, kind="expense", account="Revolut", day="2026-09-10", code=200, **kw):  # noqa: F811
    accounts, cats = ids(api)
    for k in ("from", "to"):
        if k in kw:
            kw[k] = accounts[kw[k]]
    if "category" in kw:
        kw["category"] = cats[kw["category"]]
    where = {} if kind == "transfer" else {"account": accounts[account]}
    return post(c, "transactions/add", code, **{"request_id": rid(), "kind": kind, "amount": amount, "date": day, **where, **kw})


def undo(c, done, code=200):
    return post(c, "history/undo", code, id=done["action_id"])


@pytest.fixture
def c(api):  # noqa: F811
    return client(api)


pytestmark = sqlite_only


# ------------------------------------------------------------------ adding
def test_every_kind_of_movement(c, api, tmp_path):  # noqa: F811
    before = {n: balance(api, n) for n in ("Revolut", "ImaginBank")}
    r = add(c, api, "12,30", category="Shopping", text="  Market   stall ", note="cash — only")
    assert (r["record"]["expense"], r["record"]["amount"], r["record"]["date"], r["record"]["typed"]) == ("Market stall — cash - only", 12.3, "2026-09-10", True)
    r = add(c, api, "100", kind="income", text="Gift")
    assert (r["record"]["income"], r["record"]["account"]) == ("Gift", "Revolut")
    r = add(c, api, "2,30", kind="refund", category="Shopping", text="Market stall")
    assert (r["record"]["expense"], r["record"]["amount"], r["record"]["category"]) == ("Refund - Market stall", -2.3, "Shopping")
    r = add(c, api, "50", kind="transfer", **{"from": "Revolut", "to": "ImaginBank"}, note="rent")
    assert (r["record"]["transaction"], r["record"]["from"], r["record"]["to"]) == ("Transfer — rent", "Revolut", "ImaginBank")
    assert round(balance(api, "Revolut") - before["Revolut"], 2) == 40.0 and balance(api, "ImaginBank") - before["ImaginBank"] == 50.0
    assert sql(tmp_path, "SELECT count(*) FROM movements WHERE import_id IS NULL") == [(4,)]
    a = c.get("/api/history").json["actions"][0]
    assert (a["type"], a["title"], a["total"], a["count"]["created"]) == ("add", "Transfer", 50.0, 1)
    assert any("_add." in n for n in list_backups(str(tmp_path)))


def test_without_text_the_category_says_what_it_was(c, api):  # noqa: F811
    assert add(c, api, "1", category="Shopping")["record"]["expense"] == "Shopping"
    assert add(c, api, "1")["record"]["expense"] == "Expense"


def test_undo_an_addition(c, api):  # noqa: F811
    before = api.load_data()
    undo(c, add(c, api, "5"))
    assert api.load_data() == before


def test_a_form_with_mistakes_saves_nothing_and_says_why(c, api, tmp_path):  # noqa: F811
    before, (accounts, cats) = state(api.store), ids(api)
    good = {"request_id": rid(), "kind": "expense", "amount": "5", "date": "2026-09-10", "account": accounts["Revolut"]}
    for wrong, text, code in (
            ({"kind": "gift"}, "Say whether", 400), ({"amount": "x"}, "not a number", 400), ({"date": ""}, "Choose the date", 400),
            ({"account": None}, "Choose the account", 400), ({"account": "nope"}, "no longer exists", 409), ({"category": "nope"}, "no longer exists", 409),
            ({"kind": "refund"}, "category this money goes back to", 400), ({"text": "x" * 200}, "too long", 400), ({"text": 5}, "not valid", 400),
            ({"kind": "transfer", "from": accounts["Revolut"], "to": accounts["Revolut"]}, "same account", 400),
            ({"kind": "transfer", "from": accounts["Revolut"]}, "goes to", 400), ({"request_id": None}, "request_id", 400), ({"request_id": "x"}, "request_id", 400)):
        assert text in post(c, "transactions/add", code, **{**good, **wrong})["message"], wrong
    assert c.post("/api/transactions/add", data="nothing").status_code == 400
    assert state(api.store) == before and not list_backups(str(tmp_path)) or all("_add." not in n for n in list_backups(str(tmp_path)))


def test_a_simulation_changes_nothing(c, api, tmp_path):  # noqa: F811
    accounts, cats = ids(api)
    before = dump(tmp_path)
    r = add(c, api, "5", category="Shopping", dry_run=True)
    assert r["summary"]["create"] == 1 and r["changes"][0]["after"]["amount"] == 5.0
    r = post(c, "categories/save", id=cats["Shopping"], name="Things", dry_run=True)
    assert r["changes"] == [{"action": "update", "section": "categories", "id": cats["Shopping"], "before": {"name": "Shopping"}, "after": {"name": "Things"}}]
    assert post(c, "accounts/save", name="Cash", type="cash", opening_balance="3", dry_run=True)["changes"][0]["after"] == \
        {"account": "Cash", "type": "cash", "initialAmount": 3.0}
    post(c, "transactions/remove", section="expenses", id="e1", dry_run=True)
    assert dump(tmp_path) == before


# ------------------------------------------------------------------ the same form twice
def test_a_form_sent_twice_is_saved_once(c, api):  # noqa: F811
    before, one = balance(api, "Revolut"), rid()
    first, again = (add(c, api, "5", request_id=one) for _ in range(2))
    assert again["repeated"] and again["action_id"] == first["action_id"] and again["record"] == first["record"]
    assert balance(api, "Revolut") == before - 5
    # what the page says is another movement cannot hide behind the first one
    assert "it did work" in add(c, api, "6", request_id=one, code=409)["message"]
    # two equal purchases are two forms
    add(c, api, "5")
    assert balance(api, "Revolut") == before - 10
    # a retry that arrives after the undo does not bring it back
    undo(c, first)
    assert add(c, api, "5", request_id=one)["action_id"] is None and balance(api, "Revolut") == before - 5


def test_two_taps_at_the_same_time(c, api):  # noqa: F811
    accounts, _ = ids(api)
    body, before, codes = {"request_id": rid(), "kind": "expense", "amount": "5", "date": "2026-09-10", "account": accounts["Revolut"]}, balance(api, "Revolut"), []
    many = [threading.Thread(target=lambda: codes.append(api.app.test_client().post("/api/transactions/add", json=body).status_code)) for _ in range(4)]
    [t.start() for t in many]
    [t.join() for t in many]
    assert codes == [200] * 4 and balance(api, "Revolut") == before - 5


def test_a_repeated_removal_or_category_is_not_an_error(c, api):  # noqa: F811
    one, two = rid(), rid()
    done = [post(c, "transactions/remove", section="expenses", id="e1", request_id=one) for _ in range(2)]
    assert done[0]["action_id"] == done[1]["action_id"] and done[1]["repeated"]
    done = [post(c, "categories/save", name="Pets", request_id=two) for _ in range(2)]
    assert done[0]["action_id"] == done[1]["action_id"]


@pytest.mark.parametrize("url,body", [
    ("transactions/add", lambda a, k: {"kind": "expense", "amount": "5", "date": "2026-09-10", "account": a["Revolut"]}),
    ("transactions/remove", lambda a, k: {"section": "expenses", "id": "e1"}), ("categories/save", lambda a, k: {"id": k["Shopping"], "name": "B"}),
    ("categories/save", lambda a, k: {"name": "B"}), ("categories/archive", lambda a, k: {"id": k["Shopping"], "archived": True}),
    ("accounts/save", lambda a, k: {"name": "B", "type": "cash"}), ("accounts/archive", lambda a, k: {"id": a["MyInvestor"], "archived": True})])
def test_a_failure_at_the_end_or_without_a_copy_leaves_nothing(c, api, tmp_path, monkeypatch, url, body):  # noqa: F811
    asked = {"request_id": rid(), **body(*ids(api))}
    reject(tmp_path, "INSERT ON action_steps")
    before = dump(tmp_path)
    assert c.post(f"/api/{url}", json=asked).status_code == 500 and dump(tmp_path) == before
    sql_drop(tmp_path)

    def full(*a):
        raise api.module.BackupError("disk full")
    with monkeypatch.context() as m:
        m.setattr(api.module, "make_backup", full)
        assert c.post(f"/api/{url}", json=asked).status_code == 503 and dump(tmp_path) == before
    assert c.post(f"/api/{url}", json=asked).status_code == 200 and dump(tmp_path) != before


# ------------------------------------------------------------------ removing
@pytest.mark.parametrize("section,mid", [("expenses", "e1"), ("incomes", "i1")])
def test_remove_and_undo_from_the_history(c, api, tmp_path, section, mid):  # noqa: F811
    before = api.load_data()
    r = post(c, "transactions/remove", section=section, id=mid)
    assert mid not in [m["id"] for m in api.load_data()[section]] and sql(tmp_path, "SELECT count(*) FROM movements WHERE deleted_at IS NOT NULL") == [(1,)]
    assert c.get("/api/history").json["actions"][0]["type"] == "remove"
    assert "no longer there" in post(c, "transactions/remove", 409, section=section, id=mid)["message"]
    undo(c, r)
    assert api.load_data() == before


def test_remove_a_transfer(c, api):  # noqa: F811
    before = balance(api, "ImaginBank")
    r = add(c, api, "50", kind="transfer", **{"from": "Revolut", "to": "ImaginBank"})
    post(c, "transactions/remove", section="transfers", id=r["record"]["id"])
    assert balance(api, "ImaginBank") == before and not api.load_data()["transfers"]


def test_what_the_bank_charged_together_goes_together(c, api):  # noqa: F811
    before = balance(api, "Revolut")
    save(c, send(c, R_HEAD + revolut("09-01", "Shop abroad", "-10", "90", fee="1")))
    for text in ("Shop abroad", "Fee - Shop abroad"):
        e = next(e for e in api.load_data()["expenses"] if e["expense"] == text)
        said = post(c, "transactions/remove", 409, section="expenses", id=e["id"])
        assert said["confirm"] and ("Fee - Shop abroad' (1,00 €)" if text == "Shop abroad" else "Shop abroad' (10,00 €)") in said["message"]
        assert balance(api, "Revolut") == before - 11
        r = post(c, "transactions/remove", section="expenses", id=e["id"], sure=True)
        assert balance(api, "Revolut") == before
        undo(c, r)
        assert balance(api, "Revolut") == before - 11


def test_an_old_fee_is_known_by_its_text(api):  # noqa: F811
    day = {"date": "2026-02-01T00:00:00", "account": "Revolut", "category": "Shopping"}
    c = client(api, dict(DATA, expenses=[{"id": "a", "expense": "Shop", "amount": 10.0, **day}, {"id": "b", "expense": "Fee - Shop", "amount": 1.0, **day},
                                         {"id": "x", "expense": "Fee - Other", "amount": 1.0, **day}]))
    for mid in ("a", "b"):
        assert post(c, "transactions/remove", 409, section="expenses", id=mid)["confirm"]
    post(c, "transactions/remove", section="expenses", id="x")


def test_investments_cannot_be_broken(c, api):  # noqa: F811
    done = save(c, preview(c, BUYS + row("10-01", "SELL", 5, 70, fee="-1.00", tax="-5.00")))
    d = api.load_data()
    parts = [("transfers", t) for t in d["transfers"] if "ACME" in t["transaction"]] + [("incomes", i) for i in d["incomes"] if i["income"].startswith("Realized")] \
        + [("expenses", e) for e in d["expenses"] if e["expense"].startswith(("Fee", "Tax"))]
    assert len(parts) >= 6
    before = state(api.store)
    for section, r in parts:
        for sure in (True, False):
            said = post(c, "transactions/remove", 409, section=section, id=r["id"], sure=sure)
            assert "part of an investment" in said["message"] and "undo the import" in said["message"] and "confirm" not in said
    assert state(api.store) == before
    undo(c, done)


def test_old_investments_without_their_trade_are_protected_too(api):  # noqa: F811
    d = "2026-02-01T00:00:00"
    c = client(api, dict(DATA, transfers=[{"id": "s", "transaction": "Sell ACME", "amount": 50.0, "date": d, "from": "Trade Republic - Wallet", "to": "Trade Republic"},
                                          {"id": "o", "transaction": "Correction", "amount": 5.0, "date": d, "from": "Trade Republic - Wallet", "to": "Trade Republic"}],
                         incomes=[{"id": "g", "income": "Realized gain - ACME", "amount": 9.0, "date": d, "account": "Trade Republic - Wallet"}],
                         expenses=[{"id": "f", "expense": "Fee - ACME", "amount": 1.0, "date": d, "account": "Trade Republic", "category": ""}]))
    for section, mid in (("transfers", "s"), ("incomes", "g"), ("expenses", "f")):
        assert "part of an investment" in post(c, "transactions/remove", 409, section=section, id=mid)["message"]
    post(c, "transactions/remove", section="transfers", id="o")
    typed = add(c, api, "5", kind="transfer", text="Buy gold", **{"from": "Trade Republic", "to": "Trade Republic - Wallet"})
    post(c, "transactions/remove", section="transfers", id=typed["record"]["id"])


def test_a_removed_movement_does_not_come_back_with_the_next_statement(c, api):  # noqa: F811
    body = R_HEAD + revolut("09-01", "Shop", "-10", "90")
    save(c, send(c, body))
    e = api.load_data()["expenses"][-1]
    gone = post(c, "transactions/remove", section="expenses", id=e["id"])
    p = send(c, body + revolut("09-03", "Other", "-1", "89"))
    old = next(x for x in p["entries"] if x["description"] == "Shop")
    assert old["status"] == "duplicate" and "you removed this movement" in old["notes"][-1] and p["summary"]["new"] == 1
    done = save(c, p, include_duplicates=[old["id"]])                                    # unless you ask for it
    assert "imported again" in undo(c, gone, 409)["message"]
    undo(c, done)
    undo(c, gone)
    p = send(c, body)
    assert p["summary"]["new"] == 0 and "removed" not in str(p["entries"][0]["notes"])


# ------------------------------------------------------------------ typed first, and then the statement comes
def only(p, status):
    return [e for e in p["entries"] if e["status"] == status]


def test_a_typed_movement_is_recognised_and_shown(c, api, tmp_path):  # noqa: F811
    r = add(c, api, "12,50", text="Taxi", category="Shopping", day="2026-09-12")
    now = balance(api, "Revolut")
    body = R_HEAD + revolut("09-10", "FREENOW 1111", "-12.50", "80")
    p = send(c, body)
    e, = p["entries"]
    assert (e["status"], p["summary"]["new"], p["summary"]["to_confirm"]) == ("duplicate", 0, 1)
    assert e["same_as"] == {"text": "Taxi", "note": "", "date": "2026-09-12", "account": "Revolut", "typed": True} and "by hand" in e["notes"][-1]
    assert c.get("/api/import/staged").json["count"] == 1                               # nothing is decided until you see it
    done = save(c, p)
    assert done["pushed"] == 0 and done["message"] == "Nothing new to add" and balance(api, "Revolut") == now
    assert c.get("/api/import/staged").json["count"] == 0
    assert sql(tmp_path, "SELECT movement_id, origin FROM movement_lines") == [(r["record"]["id"], "match")]
    e, = send(c, body)["entries"]
    assert e["status"] == "duplicate" and "same_as" not in e                            # now it is sure
    assert next(x for x in api.load_data()["expenses"] if x["id"] == r["record"]["id"])["category"] == "Shopping"


def test_a_typed_movement_does_not_hide_a_different_one(c, api):  # noqa: F811
    add(c, api, "10", text="Taxi", day="2026-09-10")
    now = balance(api, "Revolut")
    p = send(c, R_HEAD + revolut("09-11", "CINEMA", "-10", "80"))
    e, = p["entries"]
    save(c, p, include_duplicates=[e["id"]], overrides={e["id"]: {"category": "Shopping"}})      # "it is a different one"
    assert balance(api, "Revolut") == now - 10 and api.load_data()["expenses"][-1]["category"] == "Shopping"
    p = send(c, R_HEAD + revolut("09-11", "CINEMA", "-10", "80") + revolut("09-12", "TAXI", "-10", "70"))
    assert [(e["description"], bool(e.get("same_as"))) for e in only(p, "duplicate")] == [("TAXI", True), ("CINEMA", False)]


@pytest.mark.parametrize("day,amount,sign", [("09-15", "10", "-"), ("09-10", "10.01", "-"), ("09-10", "10", "")])
def test_far_days_other_amounts_and_the_other_direction_are_new(c, api, day, amount, sign):  # noqa: F811
    add(c, api, "10", text="Taxi", day="2026-09-10")
    assert send(c, R_HEAD + revolut(day, "Taxi", sign + amount, "80"))["summary"]["new"] == 1


def test_two_equal_purchases(c, api):  # noqa: F811
    coffees = I_HEAD + "COFFEE;10/10/2026;-1,50EUR;\n" * 2
    add(c, api, "1,5", account="ImaginBank", text="Coffee with Sam", day="2026-10-10")
    now = balance(api, "ImaginBank")
    p = send(c, coffees)
    assert (len(only(p, "new")), len(only(p, "duplicate"))) == (1, 1)                    # one typed, two bought
    save(c, p)
    assert balance(api, "ImaginBank") == now - 1.5 and send(c, coffees)["summary"]["new"] == 0
    # typed both, and one more the next day
    for _ in range(2):
        add(c, api, "2", account="ImaginBank", text="Tea", day="2026-10-20")
    now = balance(api, "ImaginBank")
    p = send(c, I_HEAD + "TEA;20/10/2026;-2,00EUR;\n" * 2 + "TEA;21/10/2026;-2,00EUR;\n")
    assert [e["date"][:10] for e in only(p, "new")] == ["2026-10-21"]
    save(c, p)
    assert balance(api, "ImaginBank") == now - 2


def test_the_next_days_coffee_is_not_the_typed_one_again(c, api):  # noqa: F811
    add(c, api, "2", text="Coffee", day="2026-09-10")
    save(c, send(c, R_HEAD + revolut("09-10", "CAFE", "-2", "80")))
    p = send(c, R_HEAD + revolut("09-11", "CAFE", "-2", "78"))
    e, = p["entries"]                                                                   # it looks like it, so it is asked
    assert e["same_as"]["typed"] is False and "another row of this bank" in e["notes"][-1]
    now = balance(api, "Revolut")
    save(c, p, include_duplicates=[e["id"]])
    assert balance(api, "Revolut") == now - 2


OUT = R_HEAD + revolut("10-20", "To JANE DOE", "-88.40", "0", kind="Transfer")
IN = I_HEAD + "TRANSFER INMEDIATA;20/10/2026;88,40EUR;120,00EUR\n"
BOTH = {"from": "Revolut", "to": "ImaginBank"}


@pytest.mark.parametrize("batches", [[(OUT, IN)], [(OUT,), (IN,)], [(IN,), (OUT,)]])
def test_a_typed_transfer_is_known_in_both_statements(c, api, tmp_path, batches):  # noqa: F811
    r = add(c, api, "88,40", kind="transfer", day="2026-10-21", **BOTH)
    now = balance(api, "Revolut"), balance(api, "ImaginBank")
    for files in batches:
        p = send(c, *files)
        assert p["summary"]["new"] == 0 and p["summary"]["to_confirm"] == 1, p["entries"]
        save(c, p)
    assert (balance(api, "Revolut"), balance(api, "ImaginBank")) == now
    assert sql(tmp_path, "SELECT movement_id, count(*) FROM movement_lines WHERE active = 1 GROUP BY 1") == [(r["record"]["id"], 2)]
    p = send(c, OUT, IN)
    assert p["summary"]["new"] == p["summary"]["to_confirm"] == 0


def test_a_second_equal_transfer_is_not_hidden(c, api):  # noqa: F811
    add(c, api, "88,40", kind="transfer", day="2026-10-20", **BOTH)
    p = send(c, OUT + revolut("10-20", "To JANE DOE", "-88.40", "1", kind="Transfer"), IN + "TRANSFER INMEDIATA;20/10/2026;88,40EUR;208,40EUR\n")
    assert (len(only(p, "new")), len(only(p, "duplicate"))) == (1, 1)
    now = balance(api, "Revolut")
    save(c, p)
    assert balance(api, "Revolut") == round(now - 88.4, 2)


def test_cash_from_a_machine_typed_as_a_transfer(c, api):  # noqa: F811
    post(c, "accounts/save", name="Cash", type="cash")
    add(c, api, "50", kind="transfer", day="2026-09-10", **{"from": "Revolut", "to": "Cash"})
    now = balance(api, "Revolut")
    p = send(c, R_HEAD + revolut("09-11", "Cash withdrawal", "-50", "80", kind="ATM"))
    assert only(p, "duplicate")[0]["same_as"]["account"] == "Revolut → Cash" and only(p, "duplicate")[0]["kind"] == "expense"
    save(c, p)
    assert (balance(api, "Revolut"), balance(api, "Cash")) == (now, 50.0)


def test_a_transfer_typed_as_an_expense_is_replaced_when_both_banks_tell(c, api):  # noqa: F811
    before = balance(api, "Revolut"), balance(api, "ImaginBank")
    add(c, api, "88,40", text="To savings", day="2026-10-20")
    p = send(c, OUT, IN)
    e, = p["entries"]
    assert (e["status"], e["kind"], [r["typed"] for r in p["repairs"]]) == ("new", "transfer", [True])
    done = save(c, p, repairs=[e["id"]])
    assert (balance(api, "Revolut"), balance(api, "ImaginBank")) == (round(before[0] - 88.4, 2), round(before[1] + 88.4, 2))
    assert send(c, OUT, IN)["summary"]["new"] == 0
    undo(c, done)
    assert (balance(api, "Revolut"), balance(api, "ImaginBank")) == (round(before[0] - 88.4, 2), before[1])


def test_the_closest_one_is_chosen(c, api, tmp_path):  # noqa: F811
    far, near = (add(c, api, "7", text=t, day=d)["record"]["id"] for t, d in (("A", "2026-09-08"), ("B", "2026-09-11")))
    save(c, send(c, R_HEAD + revolut("09-10", "X", "-7", "80")))
    assert sql(tmp_path, "SELECT movement_id FROM movement_lines") == [(near,)]


# ------------------------------------------------------------------ categories
def cat(api, name):  # noqa: F811
    return ids(api)[1][name]


def test_create_rename_and_undo_a_category(c, api):  # noqa: F811
    r = post(c, "categories/save", name=" Pets ")
    assert r["record"]["category"] == "Pets" and "Pets" in ids(api)[1]
    a = c.get("/api/history").json["actions"][0]
    assert (a["type"], a["title"], a["what"]) == ("category", "Pets", "New category")
    renamed = post(c, "categories/save", id=cat(api, "Pets"), name="Animals")
    assert "Undo that first" in undo(c, r, 409)["message"]
    undo(c, renamed)
    undo(c, r)
    assert "Pets" not in ids(api)[1] and not c.get("/api/data").json["archived"]["categories"]        # as if it had never been
    post(c, "categories/save", name="Pets")


def test_renaming_keeps_movements_budget_and_history(c, api):  # noqa: F811
    post(c, "settings", budgets={"Shopping": 40, "Entertainment": 5})
    edit = post(c, "transactions/edit", section="expenses", id="e1", category="Shopping")
    n = sum(e["category"] == "Shopping" for e in api.load_data()["expenses"])
    r = post(c, "categories/save", id=cat(api, "Shopping"), name="Things")
    assert sum(e["category"] == "Things" for e in api.load_data()["expenses"]) == n
    assert c.get("/api/settings").json["budgets"] == {"Things": 40.0, "Entertainment": 5.0}
    # a page that was open since before still sends the old name
    post(c, "settings", budgets={"Shopping": 45, "Entertainment": 5})
    assert c.get("/api/settings").json["budgets"] == {"Things": 45.0, "Entertainment": 5.0}
    undo(c, edit)
    undo(c, r)
    assert "Shopping" in ids(api)[1]


def test_names_of_categories(c, api):  # noqa: F811
    for name, code in (("shopping", 409), ("Uncategorized", 409), ("", 400), ("x" * 61, 400), ("All", 400), (None, 400)):
        assert post(c, "categories/save", code, name=name)["message"], name
    assert "already a category" in post(c, "categories/save", 409, id=cat(api, "Shopping"), name="Entertainment")["message"]
    assert post(c, "categories/save", id=cat(api, "Shopping"), name="Shopping")["action_id"] is None
    assert post(c, "categories/save", id=cat(api, "Shopping"), name="SHOPPING")["action_id"]
    post(c, "categories/save", 409, id="nope", name="x")


def test_archiving_a_category_loses_nothing(c, api):  # noqa: F811
    post(c, "settings", budgets={"Shopping": 40, "Entertainment": 5})
    before = api.load_data()
    r = post(c, "categories/archive", id=cat(api, "Shopping"), archived=True)
    now = api.load_data()
    assert now["expenses"] == before["expenses"] and [a["balance"] for a in now["accounts"]] == [a["balance"] for a in before["accounts"]]
    assert "Shopping" not in [k["category"] for k in now["categories"]] and c.get("/api/settings").json["budgets"] == {"Entertainment": 5.0}
    assert c.get("/api/data").json["archived"]["categories"][0]["category"] == "Shopping"
    assert "Shopping" not in c.get("/api/cleanup").json["categories"]
    post(c, "transactions/edit", 400, section="expenses", id="e1", category="Shopping")
    post(c, "settings", budgets={"Entertainment": 6})
    # by its undo, by its button or by its name: with its budget
    undo(c, r)
    assert c.get("/api/settings").json["budgets"] == {"Shopping": 40.0, "Entertainment": 6.0}
    cid = cat(api, "Shopping")
    post(c, "categories/archive", id=cid, archived=True)
    assert "an archived category" in post(c, "categories/save", 409, id=cat(api, "Entertainment"), name="Shopping")["message"]
    assert post(c, "categories/save", name="shopping")["record"] == {"id": cid, "category": "Shopping"}
    post(c, "categories/archive", id=cid, archived=True)
    post(c, "categories/archive", id=cid, archived=False)
    assert c.get("/api/settings").json["budgets"]["Shopping"] == 40.0 and api.load_data()["expenses"] == before["expenses"]


def test_a_budget_that_was_waiting_is_for_the_new_category(c, api):  # noqa: F811
    post(c, "settings", budgets={"Trips": 70})
    post(c, "categories/save", name="Trips")
    assert c.get("/api/settings").json["budgets"] == {"Trips": 70.0}
    assert next(k for k in api.load_data()["categories"] if k["category"] == "Trips")["monthlyBudget"] == 70


def test_losses_follow_the_investment_category(c, api):  # noqa: F811
    cid = post(c, "categories/save", name="Investment")["record"]["id"]
    post(c, "categories/save", id=cid, name="Markets")
    p = preview(c, row("09-01", "BUY", 10, 20) + row("09-05", "SELL", 5, 12))
    loss = next(e for e in p["entries"] if e["description"].startswith("Realized loss"))
    assert loss["category"] == "Markets"
    save(c, p)
    assert next(e for e in api.load_data()["expenses"] if e["expense"].startswith("Realized loss"))["category"] == "Markets"


def test_an_import_with_a_category_that_changed_meanwhile_asks_again(c, api):  # noqa: F811
    p = send(c, R_HEAD + revolut("09-01", "Shop", "-10", "90"))
    e, = p["entries"]
    post(c, "categories/save", id=cat(api, "Shopping"), name="Things")
    r = c.post("/api/import/commit", json={"batch_id": p["batch_id"], "overrides": {e["id"]: {"category": "Shopping"}}})
    assert r.status_code == 400 and "renamed or archived" in r.json["problems"][0]["error"]


# ------------------------------------------------------------------ accounts
def test_create_change_and_undo_an_account(c, api):  # noqa: F811
    r = post(c, "accounts/save", name="Cash", type="cash", opening_balance="1.020,50")
    assert balance(api, "Cash") == 1020.5
    changed = post(c, "accounts/save", id=ids(api)[0]["Cash"], name="Wallet", type="other", opening_balance="-3")
    a = next(a for a in api.load_data()["accounts"] if a["account"] == "Wallet")
    assert (a["balance"], a["initialAmount"], a["type"]) == (-3.0, -3.0, "other")
    undo(c, changed)
    assert balance(api, "Cash") == 1020.5
    spent = add(c, api, "5", account="Cash")
    assert "already has movements" in undo(c, r, 409)["message"] and balance(api, "Cash") == 1015.5
    undo(c, spent)
    undo(c, r)
    assert "Cash" not in ids(api)[0]
    for wrong in ({"name": "Cash"}, {"name": "", "type": "cash"}, {"name": "Cash", "type": "cash", "opening_balance": "x"}, {"name": "revolut", "type": "cash"}):
        assert c.post("/api/accounts/save", json=wrong).status_code in (400, 409)


def test_a_bank_account_created_by_hand_receives_its_statements(api, tmp_path):  # noqa: F811
    c = api.app.test_client()
    db = sqlite3.connect(tmp_path / "finance.db")
    db.execute("DELETE FROM accounts")                      # as a new installation
    db.commit()
    db.close()
    post(c, "accounts/save", name="Purse", type="cash")
    assert post(c, "accounts/save", name="REVOLUT", type="checking", opening_balance="100")["record"] | {"id": 0} == \
        {"id": 0, "account": "REVOLUT", "type": "checking", "initialAmount": 100.0, "bank": "revolut"}
    save(c, send(c, R_HEAD + revolut("09-01", "Shop", "-10", "90")))
    assert balance(api, "REVOLUT") == 90.0 and len(ids(api)[0]) == 2


def test_rules_follow_a_renamed_account(c, api, tmp_path):  # noqa: F811
    (tmp_path / "rules.json").write_text(json.dumps({"own_ibans": {"XX1": "MyInvestor"}, "revolut": {
        "card_topups": {"1111": "MyInvestor"}, "pockets": [{"match": "trip", "account": "MyInvestor"}], "self_transfer_hints": {"a": "MyInvestor"}},
        "imaginbank": {"links": [{"match": "x", "account": "MyInvestor"}]}}))
    r = post(c, "accounts/save", id=ids(api)[0]["MyInvestor"], name="Broker", type="investment")
    post(c, "accounts/save", id=ids(api)[0]["Broker"], name="My broker", type="investment")
    rules = api.store.rules()
    assert "MyInvestor" not in json.dumps(rules) and json.dumps(rules).count('"My broker"') == 5
    p = send(c, R_HEAD + revolut("09-01", "To trip", "-10", "90", kind="Transfer"))
    assert p["entries"][0]["to"] == "My broker"
    post(c, "accounts/save", name="MyInvestor", type="other")                            # the name means another account now
    assert api.store.rules()["own_ibans"] == {"XX1": "My broker"}
    assert "Undo that first" in undo(c, r, 409)["message"]


def test_an_account_with_money_is_not_archived_without_warning(c, api):  # noqa: F811
    aid = post(c, "accounts/save", name="Cash", type="cash", opening_balance="1234,5")["record"]["id"]
    said = post(c, "accounts/archive", 409, id=aid, archived=True)
    assert said["confirm"] and "1.234,50 €" in said["message"] and "Cash" in ids(api)[0]
    r = post(c, "accounts/archive", id=aid, archived=True, sure=True)
    assert "Cash" not in ids(api)[0] and c.get("/api/data").json["archived"]["accounts"] == [
        {"id": aid, "account": "Cash", "type": "cash", "initialAmount": 1234.5, "balance": 1234.5}]
    assert "it is archived" in post(c, "accounts/save", 409, name="cash", type="cash")["message"]
    undo(c, r)
    assert balance(api, "Cash") == 1234.5


def test_nothing_moves_in_an_archived_account(c, api):  # noqa: F811
    aid = post(c, "accounts/save", name="Cash", type="cash")["record"]["id"]
    into = add(c, api, "20", kind="transfer", **{"from": "Revolut", "to": "Cash"})
    spent = add(c, api, "20", account="Cash")
    post(c, "accounts/archive", id=aid, archived=True)
    before = state(api.store)
    assert spent["record"]["id"] in [e["id"] for e in api.load_data()["expenses"]]
    for r in (into, spent):
        assert "is archived" in undo(c, r, 409)["message"]
    assert "is archived" in post(c, "transactions/remove", 409, section="expenses", id=spent["record"]["id"])["message"]
    post(c, "transactions/add", 409, request_id=rid(), kind="expense", amount="5", date="2026-09-10", account=aid)
    assert state(api.store) == before
    back = post(c, "accounts/archive", id=aid, archived=False)
    undo(c, spent)
    assert "has money in it now" in undo(c, back, 409)["message"] and balance(api, "Cash") == 20


def test_an_archived_bank_is_not_missed_and_comes_back_with_a_statement(c, api):  # noqa: F811
    post(c, "accounts/archive", id=ids(api)[0]["ImaginBank"], archived=True, sure=True)
    assert [b["bank"] for b in c.get("/api/status").json["banks"]] == ["Revolut", "Trade Republic"]
    save(c, send(c, I_HEAD + "SHOP;10/10/2026;-1,50EUR;\n"))
    assert "ImaginBank" in ids(api)[0]


# ------------------------------------------------------------------ copies, export and older databases
def test_the_export_and_the_copy_have_it_all(c, api, tmp_path):  # noqa: F811
    aid = post(c, "accounts/save", name="Cash", type="cash", opening_balance="20", request_id=rid())["record"]["id"]
    add(c, api, "5", account="Cash", category="Shopping", text="Stall")
    post(c, "categories/archive", id=cat(api, "Shopping"), archived=True)
    with zipfile.ZipFile(io.BytesIO(c.get("/api/export").data)) as z:
        d = json.loads(z.read("data.json"))
    assert d["schema"] == 6 and d["balances"][aid] == 1500
    assert [m["description"] for m in d["tables"]["movements"] if m["from_account_id"] == aid] == ["Stall"]
    assert next(k for k in d["tables"]["categories"] if k["name"] == "Shopping")["archived_at"]
    assert [a["type"] for a in d["tables"]["actions"]] == ["account", "add", "category"] and d["tables"]["actions"][0]["request_id"]
