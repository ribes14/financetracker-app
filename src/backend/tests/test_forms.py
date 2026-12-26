"""What people type, the update of a database made before that, and Notion mode, where nothing is done by hand. Synthetic data only."""
import sqlite3
import threading
from datetime import date, timedelta

import pytest

from ft import forms, migrate
from ft.backup import list_backups
from ft.storage import StorageError
from ft.storage.sqlite import SqliteStorage
from tests.storages import sqlite
from tests.test_api import api, notion_only  # noqa: F401 (fixture)
from tests.test_review import client
from tests.test_storage import START, state


# ------------------------------------------------------------------ what is typed
@pytest.mark.parametrize("typed,value", [("12,5", 12.5), ("12.50", 12.5), ("1.234,56", 1234.56), ("1,234.56", 1234.56), ("1.234.567", 1234567.0),
                                         (" 7 € ", 7.0), (",5", 0.5), ("0,07", 0.07), ("3,", 3.0), (4.35, 4.35), (3, 3.0), ("1234,56", 1234.56), (0.1, 0.1)])
def test_amounts_as_people_write_them(typed, value):
    assert forms.amount(typed) == value


@pytest.mark.parametrize("typed", ["", None, "abc", "1.234", "1,234", "1,2,3", "0", "0,00", "-5", "1.005", 1.005, "12..5", "1e5", float("nan"), float("inf"),
                                   "9999999999", True, [], "1.23.456,7", "12,345,67", "٣", 1e300])
def test_amounts_that_are_not_clear_are_asked(typed):
    with pytest.raises(forms.FormError):
        forms.amount(typed)


def test_an_opening_balance_can_be_zero_or_less():
    assert forms.amount("-20,5", zero=True, negative=True) == -20.5 and forms.amount("0", zero=True) == 0.0


@pytest.mark.parametrize("day", ["", None, "2026-02-30", "26-01-01", "0026-01-01", "2026-1-1", 5, f"{date.today() + timedelta(days=3)}"])
def test_dates_that_cannot_be(day):
    with pytest.raises(forms.FormError):
        forms.day(day)


# ------------------------------------------------------------------ older databases
def test_a_database_made_with_0001_is_updated_with_its_data(tmp_path):
    """The real one was created before this change."""
    old = tmp_path / "old"
    old.mkdir()
    with open(f"{migrate.FOLDER}/0001_initial.sql", encoding="utf-8") as f:
        (old / "0001_initial.sql").write_text(f.read())
    data = tmp_path / "data"
    data.mkdir()
    migrate.migrate(str(data / "finance.db"), lambda: None, str(old))
    # the same rows, made by the app in a new database and put in the old one
    store, _ = sqlite(tmp_path / "new", START)
    store.edit("expenses", "e1", {"text": "Trattoria Roma — x"})
    store.replace_income("i1", {"kind": "refund", "description": "x", "amount": 21.3, "account": "ImaginBank", "category": "Shopping"})
    db = sqlite3.connect(data / "finance.db")
    db.execute("ATTACH ? AS new", (str(tmp_path / "new" / "finance.db"),))
    for table, in db.execute("SELECT name FROM main.sqlite_master WHERE type = 'table' AND name <> 'rules'").fetchall():      # 0005 adds the one it has
        columns = ", ".join(r[1] for r in db.execute(f"PRAGMA main.table_info({table})"))
        db.execute(f"INSERT INTO main.{table} ({columns}) SELECT {columns} FROM new.{table}")
    db.commit()
    db.close()
    updated = SqliteStorage(str(data), threading.RLock())
    assert state(updated) == state(store) and len(updated.load()["expenses"]) == 4
    assert [n.split("_")[1] for n in list_backups(str(data))] == ["migration.tar.gz"]
    assert sqlite3.connect(data / "finance.db").execute("PRAGMA user_version").fetchone() == (6,)
    assert not any(r.get("typed") for s in ("expenses", "incomes") for r in updated.load()[s])         # old data was not typed here
    for a in reversed(updated.history()):
        updated.undo(a["id"])
    updated.remove("expenses", "e1")


# ------------------------------------------------------------------ Notion
@notion_only
def test_with_notion_it_is_refused_and_nothing_changes(api):  # noqa: F811
    c = client(api)
    before = state(api.store)
    for url in ("transactions/add", "transactions/remove", "categories/save", "categories/archive", "accounts/save", "accounts/archive"):
        for body in ({}, {"dry_run": True}, {"section": "expenses", "id": "e1", "name": "x", "archived": True}):
            r = c.post(f"/api/{url}", json=body)
            assert r.status_code == 409 and "in Notion" in r.json["message"]
    assert state(api.store) == before and "archived" not in c.get("/api/data").json
    with pytest.raises(StorageError):
        api.store.add({})
