"""Accounts known by their type, bank and id, and not by their name. Statements in other currencies. Synthetic data only."""
import io
import json
import sqlite3
import zipfile

import pytest

from ft.readers import BY_NAME
from tests.test_api import answers, api, sqlite_only, upload  # noqa: F401 (fixture)
from tests.test_by_hand import ids, post, undo
from tests.test_review import client
from tests.test_sqlite import I_HEAD, R_HEAD, TR_HEAD, balance, card, revolut, save, say_account, send, sql
from tests.test_trades import BUYS, HEAD, row, sale

IBAN, OTHER = "ES0000000000000000000000", "ES0011111111111111111111"
BANKS = ("Revolut", "ImaginBank", "Trade Republic", "Trade Republic - Wallet")
NEW_NAMES = {"Revolut": "Daily", "ImaginBank": "Payroll", "Trade Republic": "Broker", "Trade Republic - Wallet": "Shares"}


@pytest.fixture
def c(api):  # noqa: F811
    return client(api)


pytestmark = sqlite_only


def change(c, api, account, code=200, **fields):  # noqa: F811
    a = next(a for a in api.load_data()["accounts"] if a["account"] == account)
    return post(c, "accounts/save", code, **{"id": a["id"], "name": account, "type": a["type"], "opening_balance": a["initialAmount"], **fields})


def new(c, name, **fields):
    return post(c, "accounts/save", **{"name": name, "type": "checking", "bank": None, **fields})["record"]["id"]


def rename_all(c, api):  # noqa: F811
    return [change(c, api, old, name=now) for old, now in NEW_NAMES.items()]


def i_file(rows, iban=None):
    return (f"IBAN;Saldo disponible;Periodo\n{iban};1,00;x\n" if iban else "") + I_HEAD + rows


def the_file(p):
    assert len(p["files"]) == 1
    return p["files"][0]


def place(p):
    return the_file(p)["account"], the_file(p)["how"]


def told(answer):
    """An answer with the new names, as it was with the old ones and without ids."""
    text = json.dumps(answer, sort_keys=True, ensure_ascii=False)
    for old, now in sorted(NEW_NAMES.items(), key=lambda n: -len(n[0])):
        text = text.replace(f'"{now}"', f'"{old}"')
    return json.loads(text)


# ------------------------------------------------------------------ any account can be renamed
def test_everything_goes_on_after_renaming_every_account(c, api, tmp_path):  # noqa: F811
    p = upload(c).json
    save(c, p, overrides={**answers(p), **{e["id"]: {"from": "Revolut", "to": "MyInvestor"} for e in p["entries"] if e["kind"] == "transfer" and e["needs_input"]}})
    lines = sql(tmp_path, "SELECT count(*) FROM statement_lines")
    before = {u: c.get(f"/api/{u}").json for u in ("status", "portfolio", "predictions")}
    done = rename_all(c, api)
    assert {u: told(c.get(f"/api/{u}").json) for u in before} == before

    again = upload(c).json
    assert again["summary"]["new"] == 0 and {f["account"] for f in again["files"]} == {"Daily", "Payroll", "Broker"}
    assert sql(tmp_path, "SELECT count(*) FROM statement_lines") == lines and len(ids(api)[0]) == 6      # nothing twice, no new account

    p = say_account(c, send(c, HEAD + BUYS + row("10-01", "SELL", 5, 70)), trade_republic="Broker")
    s, gain = sale(p), next(e for e in p["entries"] if (e.get("trade") or {}).get("role") == "result")
    assert (s["from"], s["to"], gain["account"], gain["amount"]) == ("Shares", "Broker", "Shares", 90.0)
    was = balance(api, "Shares")
    sold = save(c, p)
    assert round(balance(api, "Shares") - was, 2) == 560 - 350 + 90
    undo(c, sold)
    assert balance(api, "Shares") == was

    for d in reversed(done):
        undo(c, d)
    assert set(BANKS) < set(ids(api)[0]) and upload(c).json["summary"]["new"] == 0


def test_the_cost_of_old_shares_is_typed_in_a_renamed_wallet(c, api):  # noqa: F811
    rename_all(c, api)
    p = send(c, HEAD + row("10-01", "SELL", 2, 50))
    save(c, p, overrides={sale(p)["id"]: {"cost": "60"}})
    assert [(i["income"], i["account"]) for i in api.load_data()["incomes"]][-1] == ("Realized gain - ACME", "Shares")


def test_the_rules_of_the_file_follow_a_renamed_bank(c, api, tmp_path):  # noqa: F811
    (tmp_path / "rules.json").write_text(json.dumps({"own_ibans": {IBAN: "Revolut"}, "revolut": {"card_topups": {"1111": "ImaginBank"}}}))
    rename_all(c, api)
    p = send(c, R_HEAD + revolut("09-01", "Top-Up by *1111", "50", "50", kind="Topup"), TR_HEAD + card("09-03", "", "-7", "t1", type="TRANSFER_OUTBOUND", iban=IBAN))
    assert {(e["from"], e["to"]) for e in p["entries"]} == {("Payroll", "Daily"), ("Broker", "Daily")}


def test_a_review_that_was_open_follows_the_new_names_even_if_they_are_swapped(c, api):  # noqa: F811
    p = send(c, R_HEAD + revolut("09-01", "Shop", "-10", "90"), i_file("Kiosk;01/09/2026;-4,00EUR;6,00EUR\n"))
    change(c, api, "Revolut", name="x")
    change(c, api, "ImaginBank", name="Revolut")
    change(c, api, "x", name="ImaginBank")
    shop = next(e for e in p["entries"] if e["description"] == "Shop")
    save(c, p, overrides={shop["id"]: {"account": "Revolut"}})
    assert {(e["expense"], e["account"]) for e in api.load_data()["expenses"]} >= {("Shop", "ImaginBank"), ("Kiosk", "Revolut")}
    assert send(c, R_HEAD + revolut("09-01", "Shop", "-10", "90"))["summary"]["new"] == 0


# ------------------------------------------------------------------ several accounts of one bank
MINE = R_HEAD + revolut("09-01", "Shop", "-10", "90") + revolut("09-05", "Cafe", "-2", "88")
JOINT = R_HEAD + revolut("09-02", "Rent", "-400", "600") + revolut("09-04", "Power", "-50", "550")


def two_revoluts(c, api):  # noqa: F811
    save(c, send(c, MINE))
    return new(c, "Joint", bank="revolut")


def test_it_asks_whose_a_statement_is_and_then_knows(c, api):  # noqa: F811
    joint = two_revoluts(c, api)
    before = api.load_data()
    p = send(c, JOINT)
    f = the_file(p)
    assert (f["account"], f["how"], p["unassigned"], p["entries"], p["reconcile"]) == (None, "ask", ["0.csv"], [], [])
    assert {"Revolut", "Joint"} <= {o["account"] for o in f["options"]} and "Trade Republic - Wallet" not in str(f["options"])
    refused = c.post("/api/import/commit", json={"batch_id": p["batch_id"]})
    assert refused.status_code == 400 and "0.csv" in refused.json["message"] and api.load_data() == before

    p = post(c, "import/assign", id=f["id"], account=joint)
    assert place(p) == ("Joint", "chosen") and {e["account"] for e in p["entries"]} == {"Joint"} and p["reconcile"][0]["account"] == "Joint"
    assert place(c.post("/api/import/preview").json) == ("Joint", "chosen")                    # opening the review again does not ask again
    save(c, p)
    assert (balance(api, "Joint"), balance(api, "Revolut")) == (-450.0, -14.6)

    # the next ones: by a row that is already there, or because it goes on from the money there was
    change(c, api, "Joint", opening_balance="1000")
    assert place(send(c, JOINT + revolut("09-10", "Water", "-20", "530"))) == ("Joint", "lines")
    c.post("/api/import/clear")
    assert place(send(c, R_HEAD + revolut("09-10", "Water", "-20", "530"))) == ("Joint", "balance")
    c.post("/api/import/clear")
    assert place(send(c, R_HEAD + revolut("09-20", "Gas", "-5", "7"))) == (None, "ask")


def test_changing_the_account_does_duplicates_and_balances_again(c, api):  # noqa: F811
    joint = two_revoluts(c, api)
    p = send(c, MINE + revolut("09-08", "Book", "-8", "80"))
    assert place(p) == ("Revolut", "lines") and p["summary"]["new"] == 1 and p["summary"]["duplicates"] == 2
    moved = post(c, "import/assign", id=the_file(p)["id"], account=joint)
    assert moved["summary"]["new"] == 3 and moved["summary"]["duplicates"] == 0 and moved["reconcile"][0]["projected"] == -20
    back = post(c, "import/assign", id=the_file(p)["id"], account=ids(api)[0]["Revolut"])
    assert back["entries"] == p["entries"] and back["reconcile"] == p["reconcile"]


def test_the_iban_of_the_file_decides_and_is_remembered(c, api, tmp_path):  # noqa: F811
    a, b = i_file("Kiosk;01/09/2026;-4,00EUR;6,00EUR\n", IBAN), i_file("Rent;03/09/2026;-40,00EUR;7,00EUR\n", OTHER)
    p = send(c, a)
    assert place(p) == ("ImaginBank", "only") and the_file(p)["iban"] == "0000"
    done = save(c, p)
    assert sql(tmp_path, "SELECT value, origin FROM account_identifiers WHERE kind = 'iban'") == [(IBAN, "learned")]
    p = send(c, b)
    assert place(p) == (None, "ask")                        # there is a single account of this bank, but it is not this one
    second = new(c, "Second", bank="imaginbank")
    save(c, post(c, "import/assign", id=the_file(p)["id"], account=second))
    p = send(c, i_file("Rent;03/10/2026;-40,00EUR;1,00EUR\n", OTHER))
    assert place(p) == ("Second", "iban") and the_file(p)["options"] == []
    assert "account number of 'Second'" in post(c, "import/assign", 409, id=the_file(p)["id"], account=ids(api)[0]["ImaginBank"])["message"]
    c.post("/api/import/clear")
    undo(c, done)
    assert sql(tmp_path, "SELECT value FROM account_identifiers WHERE kind = 'iban'") == [(OTHER,)]


def test_two_files_of_two_accounts_at_once_are_not_mixed(c, api):  # noqa: F811
    p = send(c, i_file("Kiosk;01/09/2026;-4,00EUR;6,00EUR\n", IBAN), i_file("Rent;03/09/2026;-40,00EUR;7,00EUR\n", OTHER))
    assert len(p["unassigned"]) == 2 and not p["entries"]
    c.post("/api/import/clear")
    p = send(c, R_HEAD + "".join(revolut(f"09-0{d}", "A", "-1", str(50 - d)) for d in range(1, 6)), R_HEAD + "".join(revolut(f"09-0{d}", "B", "-1", str(90 - d)) for d in range(1, 6)))
    assert len(p["unassigned"]) == 2


def test_an_account_of_no_bank_can_be_the_one_and_undoing_gives_it_back(c, api, tmp_path):  # noqa: F811
    db = sqlite3.connect(tmp_path / "finance.db")
    db.execute("DELETE FROM accounts")
    db.commit()
    db.close()
    mine = new(c, "Everyday")
    p = send(c, MINE)
    assert place(p) == (None, "ask") and [o["account"] for o in the_file(p)["options"]] == ["Everyday"] and p["accounts"] == ["Everyday"]
    done = save(c, post(c, "import/assign", id=the_file(p)["id"], account=mine))
    bank = lambda: next(a["bank"] for a in api.load_data()["accounts"] if a["id"] == mine)
    assert bank() == "revolut" and place(send(c, R_HEAD + revolut("10-01", "Pen", "-1", "87"))) == ("Everyday", "only")
    change(c, api, "Everyday", name="Main")
    undo(c, done)                                           # a later change of name is not in the way
    assert bank() is None and "Main" in ids(api)[0]


def test_an_account_that_the_review_created_by_mistake_goes_away(c, api, tmp_path):  # noqa: F811
    db = sqlite3.connect(tmp_path / "finance.db")
    db.execute("DELETE FROM accounts")
    db.commit()
    db.close()
    p = send(c, HEAD + BUYS)
    assert place(p) == ("Trade Republic", "new") and set(ids(api)[0]) == {"Trade Republic", "Trade Republic - Wallet"}
    mine = new(c, "Broker", bank="trade_republic")
    p = post(c, "import/assign", id=the_file(p)["id"], account=mine)
    assert set(ids(api)[0]) == set(p["accounts"]) == {"Broker", "Broker - Wallet"}
    assert {t["account"] for t in api.store.trades().values()} == {"Broker - Wallet"}
    save(c, p)
    assert balance(api, "Broker - Wallet") == 560


def test_each_broker_account_has_its_own_shares(c, api):  # noqa: F811
    """The profit of a sale comes from what that account paid, even if both have the same shares."""
    save(c, send(c, HEAD + row("09-01", "BUY", 4, 50)))
    other = new(c, "Partner", bank="trade_republic")
    p = send(c, HEAD + row("09-02", "BUY", 4, 80, tid="p1") + row("10-01", "SELL", 4, 100, tid="p2"))
    p = post(c, "import/assign", id=the_file(p)["id"], account=other)
    s = sale(p)
    assert (s["from"], s["to"], s["trade"]["cost"], s["trade"]["gain"]) == ("Partner - Wallet", "Partner", 320.0, 80.0)
    save(c, p)
    assert (balance(api, "Partner - Wallet"), balance(api, "Trade Republic - Wallet")) == (0.0, 200.0)
    assert [(x["shares"], x["cost"]) for x in c.get("/api/portfolio").json["positions"]] == [(4.0, 200.0)]


def test_a_file_of_savings_is_for_the_savings_account_if_there_is_one(c, api):  # noqa: F811
    text = R_HEAD + "".join(r.replace(",Current,", ",Savings,") for r in (revolut("09-01", "To EUR Savings", "100", "100", kind="Transfer"), revolut("09-02", "Interest", "0.5", "100.5", kind="Interest")))
    main = R_HEAD + revolut("09-01", "To EUR Savings", "-100", "20", kind="Transfer")
    p = send(c, text)
    assert (the_file(p)["account"], the_file(p)["rows"]) == ("Revolut - Savings", 2) and not p["unassigned"] and not p["ignored"]
    c.post("/api/import/clear")
    new(c, "Pot", bank="revolut", type="savings")
    p = send(c, text, main)
    assert {(f["account"], f["rows"]) for f in p["files"]} == {("Pot", 2), ("Revolut", 1)} and not p["unassigned"]
    assert {(e["kind"], e["from"], e["to"], e["account"]) for e in p["entries"]} == {("transfer", "Revolut", "Pot", None), ("income", None, None, "Pot")}


def test_an_archived_account_does_not_get_in_the_way(c, api):  # noqa: F811
    two_revoluts(c, api)
    post(c, "accounts/archive", id=ids(api)[0]["Joint"], archived=True)
    p = send(c, R_HEAD + revolut("10-20", "Gas", "-5", "7"))
    assert place(p) == ("Revolut", "only")


# ------------------------------------------------------------------ IBAN and cards, from the web
TOPUP = R_HEAD + revolut("09-01", "Top-Up by *2222", "50", "50", kind="Topup")


def identifiers(c, name):
    a = next(a for a in c.get("/api/data").json["accounts"] if a["account"] == name)
    return [(i["kind"], i["value"], i["origin"]) for i in a["identifiers"] if i["value"] != "1111"]          # the one in the rules.json of these tests


def test_a_topup_with_the_card_of_another_bank_is_set_up_from_the_web(c, api):  # noqa: F811
    assert send(c, TOPUP)["entries"][0]["from"] == "?"
    done = change(c, api, "ImaginBank", cards="2222, *3333", ibans=[IBAN.lower()])
    e = c.post("/api/import/preview").json["entries"][0]
    assert (e["from"], e["to"], e["needs_input"], e["notes"]) == ("ImaginBank", "Revolut", False, [])
    assert identifiers(c, "ImaginBank") == [("iban", IBAN, "user"), ("card_last4", "2222", "user"), ("card_last4", "3333", "user")]
    dry = change(c, api, "ImaginBank", cards="2222", dry_run=True)
    assert [(x["before"], x["after"]) for x in dry["changes"]] == [({"card": "3333"}, {"card": None})]
    less = change(c, api, "ImaginBank", cards="2222")
    assert identifiers(c, "ImaginBank") == [("iban", IBAN, "user"), ("card_last4", "2222", "user")]         # what is not said stays
    assert "Undo that first" in undo(c, done, 409)["message"]
    undo(c, less)
    undo(c, done)
    assert identifiers(c, "ImaginBank") == []


def test_the_answer_about_a_topup_remembers_the_card(c, api, tmp_path):  # noqa: F811
    p = send(c, TOPUP)
    done = save(c, p, overrides={p["entries"][0]["id"]: {"from": "ImaginBank", "remember": True}})
    assert identifiers(c, "ImaginBank") == [("card_last4", "2222", "learned")]
    assert send(c, R_HEAD + revolut("10-01", "Top-Up by *2222", "70", "120", kind="Topup"))["entries"][0]["from"] == "ImaginBank"
    undo(c, done)
    assert identifiers(c, "ImaginBank") == [] and sql(tmp_path, "SELECT count(*) FROM rules WHERE origin = 'learned'") == [(0,)]


def test_what_rules_json_said_is_changed_from_the_web(c, api, tmp_path):  # noqa: F811
    raw = json.dumps({"own_ibans": {IBAN: "MyInvestor"}, "revolut": {"card_topups": {"2222": "MyInvestor"}}})
    (tmp_path / "rules.json").write_text(raw)
    assert send(c, TOPUP)["entries"][0]["from"] == "MyInvestor"
    for more in ({"cards": "2222"}, {"ibans": IBAN}):
        assert "already of 'MyInvestor'" in change(c, api, "ImaginBank", 409, **more)["message"]
    assert change(c, api, "MyInvestor", cards="2222")["action_id"] is None                       # it already says so
    assert identifiers(c, "MyInvestor") == [("iban", IBAN, "user"), ("card_last4", "2222", "user")]
    change(c, api, "MyInvestor", cards="")
    change(c, api, "ImaginBank", cards="2222")
    assert (tmp_path / "rules.json").read_text() == raw and send(c, TOPUP)["entries"][0]["from"] == "ImaginBank"


def test_looking_at_the_accounts_creates_no_file(c, api, tmp_path):  # noqa: F811
    """The page asks for several things at once, and each one would try to create it."""
    (tmp_path / "rules.json").unlink(missing_ok=True)
    assert c.get("/api/data").status_code == c.get("/api/status").status_code == 200 and not (tmp_path / "rules.json").exists()


def test_what_does_not_fit_is_refused_and_changes_nothing(c, api, tmp_path):  # noqa: F811
    save(c, send(c, HEAD + BUYS))
    save(c, say_account(c, send(c, MINE)))
    change(c, api, "ImaginBank", cards="2222")
    accounts, before = ids(api)[0], c.get("/api/data").json
    for name, fields, code, why in (
            ("Revolut", {"cards": "2222"}, 409, "already of 'ImaginBank'"), ("Revolut", {"cards": "12"}, 400, "four digits"), ("Revolut", {"ibans": "hello"}, 400, "not an IBAN"),
            ("Revolut", {"bank": "nope"}, 409, "does not know"), ("Revolut", {"bank": "imaginbank"}, 409, "already has statements of Revolut"),
            ("Revolut", {"type": "cash", "bank": "revolut"}, 409, "cannot have a bank"), ("Revolut", {"type": "investment"}, 409, "cannot have a bank"),
            ("Trade Republic - Wallet", {"cash": accounts["Revolut"]}, 409, "paid from it"), ("Trade Republic - Wallet", {"type": "other"}, 409, "paid from it"),
            ("MyInvestor", {"type": "investment", "cash": accounts["Trade Republic"]}, 409, "already goes to"),
            ("MyInvestor", {"type": "investment", "cash": accounts["Trade Republic - Wallet"]}, 409, "account with money"), ("Revolut", {"name": "imaginbank"}, 409, "already an account")):
        assert why in change(c, api, name, code, **fields)["message"], fields
    assert c.get("/api/data").json == before


def test_bank_and_paying_account_can_be_chosen_and_undone(c, api):  # noqa: F811
    accounts = ids(api)[0]
    done = change(c, api, "MyInvestor", type="investment", cash=accounts["Revolut"])
    look = lambda: next((a["type"], a["bank"], a["cashAccount"]) for a in api.load_data()["accounts"] if a["account"] == "MyInvestor")
    assert look() == ("investment", None, accounts["Revolut"])
    undo(c, done)
    assert look() == ("other", None, None)
    change(c, api, "MyInvestor", type="savings", bank="imaginbank")
    assert look() == ("savings", "imaginbank", None) and "MyInvestor" in [b["bank"] for b in c.get("/api/status").json["banks"]]
    change(c, api, "MyInvestor", name="Pot")                # a form that does not say the bank leaves it as it is
    assert next(a["bank"] for a in api.load_data()["accounts"] if a["account"] == "Pot") == "imaginbank"


def test_the_export_has_the_banks_and_the_identifiers(c, api):  # noqa: F811
    change(c, api, "ImaginBank", cards="2222")
    with zipfile.ZipFile(io.BytesIO(c.get("/api/export").data)) as z:
        d = json.loads(z.read("data.json"))["tables"]
        assert "ImaginBank" in z.read("csv/account_identifiers.csv").decode("utf-8-sig")
    assert [i["value"] for i in d["account_identifiers"]] == ["2222"] and {a["bank"] for a in d["accounts"]} == {None, *(r.key for r in BY_NAME.values())}


# ------------------------------------------------------------------ other currencies
def test_a_row_in_another_currency_is_not_saved_and_it_is_said(c, api):  # noqa: F811
    yen = revolut("09-01", "Ramen", "-5000.00", "100").replace("EUR", "JPY")
    p = send(c, R_HEAD + yen + revolut("09-02", "Shop", "-10", "90"), i_file("Pub;01/09/2026;-4,00GBP;6,00GBP\n"), TR_HEAD + card("09-03", "Diner", "-9", "t1").replace("EUR", "USD"))
    assert [e["description"] for e in p["entries"]] == ["Shop"] and p["foreign"] == {"JPY": 1, "GBP": 1, "USD": 1}
    assert len([i for i in p["ignored"] if "only understands euros" in i["reason"]]) == 3 and not p["unassigned"]
    save(c, p)
    assert balance(api, "Revolut") == -12.6


def test_a_file_only_in_another_currency_saves_nothing(c, api):  # noqa: F811
    before = api.load_data()
    p = send(c, R_HEAD + revolut("09-01", "Ramen", "-5000.00", "100").replace("EUR", "JPY"))
    assert p["foreign"] == {"JPY": 1} and not p["entries"] and api.load_data() == before
