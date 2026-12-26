"""The database schema on its own, with made-up data."""
import os
import sqlite3

import pytest

SQL = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "ft", "migrations", "0001_initial.sql")
NOW = "2026-01-31T10:00:00Z"


def script():
    with open(SQL, encoding="utf-8") as f:
        return f.read()


def connect(path=":memory:"):
    db = sqlite3.connect(path, isolation_level=None)        # transactions are always explicit
    db.execute("PRAGMA foreign_keys = ON")
    return db


def migrate(db, sql, version):
    db.executescript(f"BEGIN IMMEDIATE;\n{sql}\nPRAGMA user_version = {version};\nCOMMIT;")


def add(db, table, **row):
    db.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))


def movement(db, mid, kind, amount, src=None, dst=None, **extra):
    add(db, "movements", **{"id": mid, "kind": kind, "amount_minor": amount, "currency": "EUR", "from_account_id": src,
                            "to_account_id": dst, "date": "2026-01-10", "description": mid, "created_at": NOW,
                            "updated_at": NOW, **extra})


def line(db, lid, key, account="bank", amount=-1000, **extra):
    add(db, "statement_lines", **{"id": lid, "file_id": f"file-{account}", "account_id": account, "row_number": 2,
                                  "line_key": key, "date": "2026-01-10", "amount_minor": amount, "description": "Shop",
                                  **extra})


def balances(db):
    return dict(db.execute("SELECT account_id, balance_minor FROM account_balances"))


def rejected(db, reason, fn, *args, **kwargs):
    with pytest.raises(sqlite3.IntegrityError, match=reason):
        fn(db, *args, **kwargs)


@pytest.fixture
def db():
    db = connect()
    migrate(db, script(), 1)
    for aid, kind, currency, opening in (("bank", "checking", "EUR", 100000), ("broker", "checking", "EUR", 0),
                                         ("wallet", "investment", "EUR", 0), ("dollars", "checking", "USD", 0)):
        add(db, "accounts", id=aid, name=aid, type=kind, currency=currency, opening_balance_minor=opening, created_at=NOW)
    db.execute("UPDATE accounts SET cash_account_id = 'broker' WHERE id = 'wallet'")
    add(db, "categories", id="food", name="Food")
    add(db, "actions", id="act", seq=1, at=NOW, type="import", title="Statement import")
    add(db, "imports", id="imp", at=NOW, source="statement", action_id="act")
    for aid in ("bank", "broker"):
        add(db, "statement_files", id=f"file-{aid}", import_id="imp", account_id=aid, date_from="2026-01-01",
            date_to="2026-01-31")
    add(db, "assets", id="fund", code="XX0000000001", name="Example Fund")
    yield db
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []
    db.close()


def trade(db, tid, side, shares, amount, ref=None, **extra):
    add(db, "trades", **{"id": tid, "account_id": "wallet", "currency": "EUR", "broker_ref": ref or tid, "asset_id": "fund",
                         "side": side, "date": "2026-01-10", "shares_e8": shares * 10**8, "amount_minor": amount, **extra})


# ---------------------------------------------------------------- creating it
def test_a_failed_migration_leaves_nothing_behind():
    db = connect()
    with pytest.raises(sqlite3.OperationalError):
        migrate(db, script() + "\nCREATE TABLE broken (;", 1)
    db.rollback()
    assert db.execute("SELECT count(*) FROM sqlite_master").fetchone() == (0,)
    assert db.execute("PRAGMA user_version").fetchone() == (0,)
    migrate(db, script(), 1)
    assert db.execute("PRAGMA user_version").fetchone() == (1,)
    assert db.execute("PRAGMA integrity_check").fetchone() == ("ok",)


def test_every_table_is_strict(db):
    loose = db.execute("SELECT name FROM pragma_table_list WHERE schema = 'main' AND type = 'table' AND strict = 0 "
                       "AND name NOT LIKE 'sqlite_%'").fetchall()
    assert loose == []


# ---------------------------------------------------------------- amounts, dates and currency
def test_amounts_are_exact(db):
    for i in range(10):
        movement(db, f"m{i}", "income", 10, dst="broker")       # 0.10 ten times
    assert balances(db)["broker"] == 100
    rejected(db, "cannot store REAL", movement, "float", "income", 12.34, dst="bank")
    rejected(db, "CHECK", movement, "zero", "income", 0, dst="bank")


@pytest.mark.parametrize("bad", [{"date": "2026-02-30"}, {"date": "10/01/2026"}, {"date": ""}, {"time": "25:00:00"}])
def test_impossible_dates_are_rejected(db, bad):
    rejected(db, "CHECK", movement, "m", "income", 100, dst="bank", **bad)


def test_currencies_do_not_mix(db):
    rejected(db, "FOREIGN KEY", movement, "m", "expense", 100, src="dollars")
    rejected(db, "FOREIGN KEY", movement, "m", "transfer", 100, src="bank", dst="dollars")
    movement(db, "ok", "expense", 100, src="dollars", currency="USD")


# ---------------------------------------------------------------- kinds of movement
def test_transfer_moves_money_without_creating_it(db):
    before = sum(balances(db).values())
    movement(db, "t", "transfer", 25000, src="bank", dst="broker")
    now = balances(db)
    assert (now["bank"], now["broker"], sum(now.values())) == (75000, 25000, before)


def test_transfer_needs_two_different_accounts(db):
    rejected(db, "CHECK", movement, "a", "transfer", 100, src="bank")
    rejected(db, "CHECK", movement, "b", "transfer", 100, src="bank", dst="bank")
    rejected(db, "CHECK", movement, "c", "transfer", -100, src="bank", dst="broker")
    movement(db, "old", "transfer", 100, src="bank", needs_review=1)       # old data is kept, and marked
    assert balances(db)["bank"] == 99900


def test_income_and_expense_use_their_own_side(db):
    rejected(db, "CHECK", movement, "a", "income", 100, src="bank")
    rejected(db, "CHECK", movement, "b", "expense", 100, dst="bank")
    rejected(db, "CHECK", movement, "c", "expense", 100)
    rejected(db, "CHECK", movement, "d", "income", 100, dst="bank", category_id="food")
    rejected(db, "FOREIGN KEY", movement, "e", "expense", 100, src="nowhere")


def test_refund_is_a_negative_expense_linked_to_its_purchase(db):
    movement(db, "buy", "expense", 3000, src="bank", category_id="food")
    movement(db, "back", "expense", -1000, src="bank", category_id="food", subtype="refund", refund_of_id="buy", note="one item")
    assert balances(db)["bank"] == 98000
    assert db.execute("SELECT SUM(amount_minor) FROM movements WHERE category_id = 'food'").fetchone() == (2000,)
    rejected(db, "CHECK", movement, "a", "expense", 1000, src="bank", subtype="refund")
    rejected(db, "CHECK", movement, "b", "income", 1000, dst="bank", subtype="payback")
    rejected(db, "CHECK", movement, "c", "expense", 1000, src="bank", refund_of_id="buy")


# ---------------------------------------------------------------- investments
def test_sale_with_profit_leaves_the_cost_of_what_is_left(db):
    # 10 shares at 50, then 4 sold at 60: cost 200, proceeds 240, profit 40
    movement(db, "in", "transfer", 60000, src="bank", dst="broker")
    trade(db, "t1", "BUY", 10, 50000)
    trade(db, "t2", "SELL", 4, 24000)
    movement(db, "buy", "transfer", 50000, src="broker", dst="wallet", subtype="purchase", trade_id="t1")
    movement(db, "sale", "transfer", 24000, src="wallet", dst="broker", subtype="sale", trade_id="t2")
    movement(db, "gain", "income", 4000, dst="wallet", subtype="realized_result", trade_id="t2")
    now = balances(db)
    assert now["wallet"] == 30000               # the 6 shares left cost 300
    assert now["broker"] == 60000 - 50000 + 24000


def test_a_sale_is_booked_once(db):
    trade(db, "t2", "SELL", 4, 24000)
    movement(db, "gain", "income", 4000, dst="wallet", subtype="realized_result", trade_id="t2")
    rejected(db, "UNIQUE", movement, "again", "income", 4000, dst="wallet", subtype="realized_result", trade_id="t2")
    db.execute("UPDATE movements SET deleted_at = ? WHERE id = 'gain'", (NOW,))
    movement(db, "again", "income", 4500, dst="wallet", subtype="realized_result", trade_id="t2")
    rejected(db, "UNIQUE", trade, "t3", "SELL", 4, 24000, ref="t2")
    rejected(db, "CHECK", trade, "t4", "BUY", 4, 24000, manual_cost_minor=1)


def test_half_a_sale_is_never_stored(db):
    trade(db, "t2", "SELL", 4, 24000)
    db.execute("BEGIN IMMEDIATE")
    movement(db, "sale", "transfer", 24000, src="wallet", dst="broker", subtype="sale", trade_id="t2")
    rejected(db, "CHECK", movement, "gain", "income", 0, dst="wallet", subtype="realized_result", trade_id="t2")
    db.execute("ROLLBACK")
    assert db.execute("SELECT count(*) FROM movements").fetchone() == (0,)


# ---------------------------------------------------------------- duplicates, archive and undo
def test_a_bank_line_is_stored_once_per_account(db):
    line(db, "l1", "ref:abc")
    rejected(db, "UNIQUE", line, "l2", "ref:abc")
    line(db, "l3", "ref:abc", account="broker")              # another bank may use the same id
    line(db, "l4", "hash:123:1")
    line(db, "l5", "hash:123:2")                             # two identical purchases in one statement
    rejected(db, "FOREIGN KEY", line, "l6", "ref:x", file_id="file-broker")


def test_a_bank_line_has_one_live_movement(db):
    line(db, "l1", "ref:abc")
    movement(db, "m1", "expense", 1000, src="bank")
    movement(db, "fee", "expense", 100, src="bank", subtype="fee")
    movement(db, "m2", "expense", 1000, src="bank")
    add(db, "movement_lines", movement_id="m1", line_id="l1")
    add(db, "movement_lines", movement_id="fee", line_id="l1", part="fee")
    rejected(db, "UNIQUE", add, "movement_lines", movement_id="m2", line_id="l1")

    db.execute("UPDATE movements SET deleted_at = ? WHERE id = 'm1'", (NOW,))       # undone: it can be imported again
    assert balances(db)["bank"] == 100000 - 100 - 1000
    add(db, "movement_lines", movement_id="m2", line_id="l1")
    with pytest.raises(sqlite3.IntegrityError, match="UNIQUE"):                     # and the old one cannot come back
        db.execute("UPDATE movements SET deleted_at = NULL WHERE id = 'm1'")
    db.execute("UPDATE movements SET deleted_at = ? WHERE id = 'm2'", (NOW,))
    db.execute("UPDATE movements SET deleted_at = NULL WHERE id = 'm1'")
    assert db.execute("SELECT movement_id FROM movement_lines WHERE active = 1 AND part = 'main'").fetchall() == [("m1",)]


def test_an_own_transfer_has_a_line_in_each_bank(db):
    line(db, "out", "hash:1:1", amount=-5000)
    line(db, "in", "ref:1", account="broker", amount=5000)
    movement(db, "t", "transfer", 5000, src="bank", dst="broker")
    for lid in ("out", "in"):
        add(db, "movement_lines", movement_id="t", line_id=lid)
    assert db.execute("SELECT count(*) FROM movement_lines WHERE movement_id = 't'").fetchone() == (2,)


def test_undoing_an_import_uncovers_its_days(db):
    assert dict(db.execute("SELECT * FROM account_coverage")) == {"bank": "2026-01-31", "broker": "2026-01-31"}
    db.execute("UPDATE actions SET undone_at = ? WHERE id = 'act'", (NOW,))
    assert db.execute("SELECT * FROM account_coverage").fetchall() == []


def test_history_needs_both_sides_of_an_edit(db):
    step = {"action_id": "act", "position": 1, "op": "update", "entity": "movement", "entity_id": "m"}
    rejected(db, "CHECK", add, "action_steps", **step, after='{"note": "x"}')
    rejected(db, "malformed JSON|CHECK", add, "action_steps", **step, before="{", after="{}")
    add(db, "action_steps", **step, before='{"note": null}', after='{"note": "x"}')


# ---------------------------------------------------------------- rules
def test_the_same_hint_is_learned_once(db):
    hint = {"account_id": "bank", "direction": "out", "match": "exact", "result": "transfer", "origin": "learned",
            "counter_account_id": "broker"}
    add(db, "rules", id="r1", pattern="To Me", **hint)
    add(db, "rules", id="r2", pattern="To ME", **hint)       # upper and lower case are different hints
    rejected(db, "UNIQUE", add, "rules", id="r3", pattern="To Me", **hint)


# ---------------------------------------------------------------- copy while in use, and simulation
def test_hot_copy_is_complete_and_ignores_unfinished_changes(tmp_path):
    live = connect(str(tmp_path / "finance.db"))
    migrate(live, script(), 1)
    add(live, "categories", id="food", name="Food")
    reader, copy = connect(str(tmp_path / "finance.db")), connect(str(tmp_path / "copy.db"))
    live.execute("BEGIN IMMEDIATE")
    add(live, "categories", id="fun", name="Fun")
    reader.backup(copy)
    live.execute("ROLLBACK")
    assert copy.execute("SELECT name FROM categories").fetchall() == [("Food",)]
    assert copy.execute("PRAGMA user_version").fetchone() == (1,)
    assert copy.execute("PRAGMA integrity_check").fetchone() == ("ok",)
    for c in (live, reader, copy):
        c.close()


def test_a_simulation_checks_the_same_rules_and_leaves_no_trace(db):
    before = list(db.iterdump())
    db.execute("BEGIN IMMEDIATE")
    movement(db, "m", "expense", 100, src="bank")
    assert balances(db)["bank"] == 99900
    db.execute("ROLLBACK")
    assert list(db.iterdump()) == before
