"""Each storage with made-up data, ready for the tests of the contract and of the routes."""
import copy
import sqlite3
import threading

from ft.storage.notion import NotionStorage
from ft.storage.sqlite import SqliteStorage
from tests.memory_storage import MemoryStorage


def break_saving(path, text, table="movements"):
    """Make the database reject any movement with this text (None = works again), as a full disk would: half-way."""
    db = sqlite3.connect(path)
    db.execute("DROP TRIGGER IF EXISTS test_failure")
    if text is not None:
        db.execute(f"CREATE TRIGGER test_failure BEFORE INSERT ON {table} WHEN instr(NEW.description, '{text}') "
                   "BEGIN SELECT RAISE(ABORT, 'boom'); END")
    db.commit()
    db.close()


def notion(folder, data):
    from tests.test_api import ACCOUNTS, FakeNotion
    fake = FakeNotion(ACCOUNTS)
    s = NotionStorage(str(folder), threading.RLock(), client=fake, push_delay=0,
                      databases={k: k.upper() for k in ("incomes", "expenses", "transfers", "categories", "accounts")})
    s.replace_sections(copy.deepcopy(data).items())
    return s, lambda text: setattr(fake, "fail_on", text)


def memory(folder, data):
    s = MemoryStorage(data)
    return s, lambda text: setattr(s, "fail_on", text)


def sqlite(folder, data):
    s = SqliteStorage(str(folder), threading.RLock())
    if data:
        s.replace_sections(copy.deepcopy(data).items())
    return s, lambda text: break_saving(folder / "finance.db", text)


STORAGES = {"notion": notion, "memory": memory, "sqlite": sqlite}
