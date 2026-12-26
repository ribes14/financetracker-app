"""An installation that came from Notion and was working before accounts had a type is updated, and nobody notices. What changes on purpose is in
`foreseen`, one by one. tests/upgrade/session.py says where the expected answers come from. Synthetic data only."""
import importlib
import json
import os
import shutil
import sqlite3

import pytest

from ft.backup import list_backups
from tests.upgrade.session import visit

FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "upgrade")
OWN_IBAN = "ES0000000000000000000000"           # in the statement of ImaginBank


@pytest.fixture
def old(tmp_path, monkeypatch):
    """The data folder as the old version left it."""
    db = sqlite3.connect(tmp_path / "finance.db")
    with open(os.path.join(FOLDER, "from_notion.sql"), encoding="utf-8") as f:
        db.executescript(f.read())
    db.close()
    shutil.copy(os.path.join(FOLDER, "rules.json"), tmp_path)
    for k in ("NOTION_TOKEN", "APP_PASSWORD"):
        monkeypatch.delenv(k, raising=False)
    monkeypatch.setenv("DATA_DIR", str(tmp_path))
    monkeypatch.setenv("STORAGE", "sqlite")
    return tmp_path


def tables(folder):
    db = sqlite3.connect(folder / "finance.db")
    db.row_factory = sqlite3.Row
    try:
        return {t: [dict(r) for r in db.execute(f'SELECT * FROM "{t}" ORDER BY rowid')] for t, in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
    finally:
        db.close()


def start():
    import app
    return importlib.reload(app)


def foreseen(name, a):
    """The new answer without what was added on purpose. What is not here has to be the same."""
    what = name.partition(",")[0]
    if what == "data":
        a.pop("formats")                                            # which statements the app can read
        assert a.pop("groups") == []                                # nobody has made any
        for x in a["accounts"]:
            [x.pop(k) for k in ("bank", "cashAccount", "identifiers")]      # and what can be edited of each account
    if "files" in a and "entries" in a:
        assert a.pop("unassigned") == [] and a.pop("unknown") == []         # nothing new is asked
        for f in a["files"]:
            assert f["account"] == f["bank"]
            [f.pop(k) for k in ("account", "format", "how", "iban", "options")]
        assert all(e.pop("why") for e in a["entries"])                      # each row says why
        for e in a["entries"]:                      # a refund also finds its purchase in the same file
            e["notes"] = [n for n in e["notes"] if name.startswith("new statements") is False or not n.startswith("refund of your purchase")]
        a["learn_ibans"].pop(OWN_IBAN, None)                        # the account number in the header of a statement is learned
    return a


def before(name, a):
    if name.startswith("data"):
        for x in a["accounts"]:
            x.pop("fixedName")                                      # any name can be changed now
    return a


def test_the_update_only_writes_what_the_name_decided_and_the_rules(old):
    was = tables(old)
    start()
    now = tables(old)
    names = {a["id"]: a["name"] for a in was["accounts"]}
    brought = [r for r in now["rules"] if r["bank"]]                        # 0005, and what rules.json said
    assert [(r["bank"], r["match"], r["pattern"], r["applies_to"], names[r["counter_account_id"]]) for r in brought] == [
        ("revolut", "contains", "liquidez", "transfer", "Liquidity (Paid Account)"), ("revolut", "exact", "To Jane Doe", "own_transfer", "Trade Republic"),
        ("imaginbank", "contains", "Revolut**9999", "any", "Revolut")]
    now["rules"] = [{k: v for k, v in r.items() if k not in ("bank", "counter_name")} for r in now["rules"] if r not in brought]
    assert [(p["written"], p["label"]) for p in now["people"] if p["written"]] == [("SOMEONE ELSE", "Someone Else")]
    now["people"] = [{k: v for k, v in p.items() if k != "written"} for p in now["people"] if not p["written"] or p["name_key"] in {o["name_key"] for o in was["people"]}]
    assert [(i["kind"], i["value"]) for i in now["account_identifiers"] if i not in was["account_identifiers"]] == [("card_last4", "1111")]
    now["account_identifiers"] = [i for i in now["account_identifiers"] if i in was["account_identifiers"]]
    kept = lambda t: [s for s in t["settings"] if s["key"] not in ("own_names", "rules_file", "notion_import")]
    assert {s["key"] for s in now["settings"]} == {s["key"] for s in was["settings"]} | {"own_names", "rules_file"}
    now["settings"], was["settings"] = kept(now), kept(was)
    assert (now.pop("statement_formats"), now.pop("statement_layouts")) == ([], [])     # 0004: the banks that the user teaches
    assert now.pop("category_groups") == []                     # 0006: the groups of categories
    assert {tuple(c.pop(k) for k in ("group_id", "position", "color", "icon")) for c in now["categories"]} == {(None, 0, None, None)}
    assert {line.pop("raw_key") for line in now["statement_lines"]} <= {None}
    assert now == was, "nothing to write: every account made by the app had its bank already"
    assert [n.split("_")[1] for n in list_backups(str(old))] == ["migration.tar.gz"]


def test_an_account_that_only_had_its_name_gets_its_bank(old):
    db = sqlite3.connect(old / "finance.db")
    db.execute("UPDATE accounts SET bank = NULL, cash_account_id = NULL")
    db.commit()
    db.close()
    start()
    found = {a["name"]: (a["type"], a["bank"], a["cash_account_id"]) for a in tables(old)["accounts"]}
    broker = next(a["id"] for a in tables(old)["accounts"] if a["name"] == "Trade Republic")
    assert found == {"Revolut": ("checking", "revolut", None), "ImaginBank": ("checking", "imaginbank", None), "Trade Republic": ("checking", "trade_republic", None),
                     "Trade Republic - Wallet": ("investment", None, broker), "MyInvestor": ("other", None, None), "Liquidity (Paid Account)": ("other", None, None)}


def test_every_answer_is_the_same_after_the_update(old):
    with open(os.path.join(FOLDER, "answers.json"), encoding="utf-8") as f:
        expected = json.load(f)
    answers = visit(start().app.test_client())
    assert [a[:2] for a in answers] == [a[:2] for a in expected]
    for (name, _, new), (_, _, was) in zip(answers, expected):
        assert foreseen(name, new) == before(name, was), name


def test_renaming_after_the_update_loses_nothing(old):
    """The same visit with every account renamed: the same answers, with the new names."""
    new_names = {"Trade Republic - Wallet": "Shares", "Trade Republic": "Broker", "ImaginBank": "Payroll", "Revolut": "Daily", "MyInvestor": "Funds"}
    with open(os.path.join(FOLDER, "answers.json"), encoding="utf-8") as f:
        expected = {a[0]: a[2] for a in json.load(f)}
    c = start().app.test_client()
    for a in c.get("/api/data").json["accounts"]:
        if a["account"] in new_names:
            assert c.post("/api/accounts/save", json={"id": a["id"], "name": new_names[a["account"]], "type": a["type"], "opening_balance": a["initialAmount"]}).status_code == 200
    answers = {a[0]: a[2] for a in visit(c)}
    money = lambda d: sorted((x["account"], x["balance"]) for x in d["accounts"])
    old_names = {v: k for k, v in new_names.items()}
    renamed_back = lambda d: sorted((old_names.get(n, n), b) for n, b in money(d))
    assert renamed_back(answers["data, with them"]) == money(expected["data, with them"])
    for name in ("the same statements", "new statements", "new statements, again", "a sale", "a sale, again"):
        assert answers[name]["summary"] == expected[name]["summary"], name
    assert [b["last"] for b in answers["status, with them"]["banks"]] == [b["last"] for b in expected["status, with them"]["banks"]]
    assert answers["portfolio, with them"] == expected["portfolio, with them"]
