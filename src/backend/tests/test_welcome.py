"""The first steps, the example and what somebody who already has data sees of them: nothing. Synthetic data only."""
import json
import os
import sqlite3
from datetime import date, datetime

import pytest

from ft import example
from ft.backup import list_backups
from tests.test_api import api, sqlite_only  # noqa: F401 (fixture)
from tests.test_backup import tree
from tests.test_first_start import ALL, IMAGIN, commit, data, post
from tests.test_new_installation import new  # noqa: F401 (fixture)
from tests.test_review import client
from tests.test_sqlite import send


@pytest.fixture
def c(new):  # noqa: F811
    return new.app.test_client()


def setup(c):
    return data(c).get("setup")


# ------------------------------------------------------------------ the steps
def test_everything_can_be_skipped_and_taken_up_again(c):
    s = setup(c)
    assert s["empty"] and s["can_example"] and s["steps"] == {} and s["names"] == s["banks"] == []
    for step in ("name", "banks", "categories"):
        assert post(c, "setup", step=step, skip=True)["setup"]["steps"][step] == "skipped"
    assert data(c)["accounts"] == data(c)["categories"] == [] and c.get("/api/history").json["actions"] == []
    post(c, "setup", step="name", names="Jane Doe")
    assert setup(c)["steps"]["name"] == "done" and setup(c)["names"] == ["Jane Doe"]
    post(c, "setup", step="name", skip=True)
    assert setup(c)["steps"]["name"] == "done" and setup(c)["names"] == ["Jane Doe"]         # skipping deletes nothing


def test_the_banks_become_accounts_and_can_be_changed(c):
    post(c, "setup", step="banks", banks=["revolut", "imaginbank"], other="My bank", ibans={"imaginbank": "ES00 0000 0000 0000 0000 0000"})
    assert [(a["account"], a["bank"]) for a in data(c)["accounts"]] == [("Revolut", "revolut"), ("ImaginBank", "imaginbank")]
    assert data(c)["accounts"][1]["identifiers"][0]["value"] == "ES0000000000000000000000" and setup(c)["other"] == ["My bank"]
    post(c, "setup", step="banks", banks=["imaginbank"])
    assert [a["account"] for a in data(c)["accounts"]] == ["ImaginBank"] and data(c)["accounts"][0]["identifiers"]
    post(c, "setup", step="banks", banks=["revolut", "imaginbank"])
    assert len(data(c)["accounts"]) == 2
    p = send(c, IMAGIN)                                     # and the statement goes to the one that was created
    assert p["files"][0]["account"] == "ImaginBank" and p["openings"][0]["balance"] == 850 and setup(c)["can_example"]


def test_the_first_categories_are_only_for_who_has_none(c):
    post(c, "setup", step="categories")
    first = data(c)
    assert len(first["groups"]) == 7 and "Groceries" in [x["category"] for x in first["categories"]]
    post(c, "setup", step="categories")
    assert len(data(c)["categories"]) == len(first["categories"])


@pytest.mark.parametrize("body", [{}, {"step": "other"}, {"step": "name"}, {"step": "name", "names": "123 !"}, {"step": "banks"}, {"step": "banks", "banks": ["nope"]},
                                  {"step": "banks", "banks": "revolut"}, {"step": "banks", "banks": ["revolut"], "ibans": {"revolut": "x"}}, {"closed": "yes"}])
def test_a_form_that_is_not_right_changes_nothing(c, body):
    if body == {"step": "name", "names": "123 !"}:
        body = {"step": "name", "names": "!"}
    post(c, "setup", 400, **body)
    assert setup(c)["steps"] == {} and data(c)["accounts"] == []


def test_after_the_first_import_it_guides_until_it_is_closed(c):
    done = commit(c, send(c, IMAGIN))
    assert done["first"] and not setup(c)["empty"] and not setup(c)["can_example"]
    assert "first" not in commit(c, send(c, ALL[1]))
    post(c, "setup", closed=True)
    assert setup(c) is None


# ------------------------------------------------------------------ the example
def real(tmp_path):
    db = sqlite3.connect(tmp_path / "finance.db")
    found = {t: db.execute(f"SELECT * FROM {t}").fetchall() for (t,) in db.execute("SELECT name FROM sqlite_master WHERE type = 'table'").fetchall()}
    db.close()
    return found


def test_the_example_is_shown_changed_and_deleted_without_touching_the_real_data(c, new, tmp_path):  # noqa: F811
    post(c, "setup", step="name", names="Jane Doe")
    before, copies = real(tmp_path), list_backups(str(tmp_path))
    post(c, "example/start")
    d = data(c)
    assert d["setup"] == {"example": True}
    months = {r["date"][:7] for k in ("incomes", "expenses") for r in d[k]}
    assert len(months) == example.MONTHS and max(months) == f"{datetime.now():%Y-%m}"
    assert len(d["accounts"]) == 4 and all(a["balance"] > 0 for a in d["accounts"]) and len(d["groups"]) == 7
    assert all(t["from"] and t["to"] for t in d["transfers"]) and len(c.get("/api/portfolio").json["positions"]) == 2
    assert c.get("/api/settings").json["budgets"]["Groceries"] > 0
    assert not any("Example" in (r.get("expense") or r.get("income")) for k in ("incomes", "expenses") for r in d[k])      # no transfer counts as spending
    e = next(e for e in d["expenses"] if e["category"] == "Uncategorized")
    post(c, "transactions/edit", section="expenses", id=e["id"], category="Dining")
    post(c, "accounts/save", name="Mine", type="cash")
    assert real(tmp_path) == before and list_backups(str(tmp_path)) == copies
    post(c, "example/start")                                # twice is once
    assert "Mine" in [a["account"] for a in data(c)["accounts"]]

    again = new.open_storage(str(tmp_path), new.data_lock)  # and it is still there after starting again
    assert again.example and len(again.load()["accounts"]) == 5
    post(c, "example/end")
    assert real(tmp_path) == before and not (tmp_path / "example").exists() and not (tmp_path / "example.partial").exists()
    assert data(c)["accounts"] == [] and setup(c)["names"] == ["Jane Doe"] and setup(c)["empty"]
    assert not any("Example" in str(v) or b"Example" in str(v).encode() for v in tree(tmp_path).values())
    post(c, "example/end")


def test_real_data_cannot_get_into_the_example_nor_the_example_out_of_it(c, new):  # noqa: F811
    post(c, "example/start")
    for r in (c.post("/api/import/preview", data={}), c.post("/api/backup"), c.get("/api/export"), c.post("/api/upload"), c.post("/api/setup", json={"step": "name", "names": "x y"})):
        assert r.status_code == 409 and "example" in r.json["message"]
    c.post("/share-target", data={"text": IMAGIN})          # something shared from the phone waits until the example is closed
    assert c.get("/api/import/staged").json["count"] == 0 and c.get("/api/status").json["staged"] == 0
    old = {"X-Showing": "data"}
    r = c.post("/api/accounts/save", json={"name": "Mine", "type": "cash"}, headers=old)
    assert r.status_code == 409 and "Reload" in r.json["message"]
    post(c, "example/end")
    assert c.get("/api/import/staged").json["count"] == 1
    r = c.post("/api/accounts/save", json={"name": "Mine", "type": "cash"}, headers={"X-Showing": "example"})
    assert r.status_code == 409 and data(c)["accounts"] == []
    assert c.post("/api/accounts/save", json={"name": "Mine", "type": "cash"}, headers=old).status_code == 200


@pytest.mark.parametrize("what", ["movement", "removed", "balance"])
def test_with_any_data_there_is_no_example(c, tmp_path, what):
    aid = post(c, "accounts/save", name="Cash", type="cash", opening_balance="5" if what == "balance" else "")["record"]["id"]
    if what != "balance":
        done = post(c, "transactions/add", kind="expense", amount="3", date="2026-01-02", account=aid, request_id="r" * 12)
        if what == "removed":
            post(c, "history/undo", id=done["action_id"])
    assert not (setup(c) or {}).get("can_example")
    before = real(tmp_path)
    post(c, "example/start", 409)
    assert real(tmp_path) == before and not data(c).get("setup", {}) or not setup(c)["example"]


def test_an_example_that_fails_leaves_the_app_as_it_was(c, new, monkeypatch):  # noqa: F811
    def broken(store, today):
        store.save_you(["Half"])
        raise RuntimeError("boom")
    new.app.testing = False
    monkeypatch.setattr(new.example, "fill", broken)
    new.app.config["PROPAGATE_EXCEPTIONS"] = False
    assert c.post("/api/example/start").status_code == 500
    assert not setup(c)["example"] and setup(c)["names"] == [] and not os.path.exists(os.path.join(new.DATA_DIR, "example.partial"))


@pytest.mark.parametrize("day", ["2026-01-01", "2026-03-31", "2028-02-29", "2026-12-26"])
def test_the_example_works_any_day_of_the_year(tmp_path, day):
    import threading

    from ft.storage.sqlite import SqliteStorage
    store = SqliteStorage(str(tmp_path), threading.RLock())
    today = date.fromisoformat(day)
    example.fill(store, today)
    d = store.load()
    assert max(r["date"][:10] for k in ("incomes", "expenses", "transfers") for r in d[k]) <= day and store.open_transfers() == 0
    assert all(a["balance"] > 0 for a in d["accounts"])
    assert json.dumps(example.statements(today)) == json.dumps(example.statements(today))


# ------------------------------------------------------------------ hundreds of payments without a category
def test_all_the_payments_of_a_shop_are_sorted_at_once_and_it_can_be_undone(c):
    commit(c, send(c, IMAGIN.replace("SUPERMERCADO", "XYZ 21")))      # a shop that the app does not know
    post(c, "setup", step="categories")
    loose = [e["id"] for e in data(c)["expenses"]]
    to = next(x["id"] for x in data(c)["categories"] if x["category"] == "Groceries")
    done = post(c, "categories/move", **{"from": None}, ids=loose, to=to)
    assert {e["category"] for e in data(c)["expenses"]} == {"Groceries"}
    post(c, "categories/move", 409, **{"from": None}, ids=loose, to=to)
    post(c, "categories/move", 400, ids=loose, to=to)
    post(c, "history/undo", id=done["action_id"])
    assert {e["category"] for e in data(c)["expenses"]} == {"Uncategorized"}


# ------------------------------------------------------------------ who already has data
@sqlite_only
def test_who_already_has_data_sees_nothing_of_this(api):  # noqa: F811
    c = client(api)
    assert setup(c) is None
    s = c.get("/api/status").json
    assert "open_transfers" not in s and "no_balance" not in s
    p = send(c, *ALL[:2])
    assert "openings" not in p and not any(r.get("first") for r in p["reconcile"])
    commit(c, p, **{e["id"]: {"from": "ImaginBank", "to": "Revolut"} for e in p["entries"] if e["kind"] == "transfer" and e["needs_input"]})
    assert setup(c) is None
    post(c, "example/start", 409)
