"""Creates finance.db and brings it up to date, before the app uses it.

`ft/migrations/NNNN_*.sql` are applied in order and `PRAGMA user_version` says which was the last one. Everything that
is missing goes in one transaction, after a safety copy: the database ends either fully up to date or as it was.
"""
import glob
import os
import re
import sqlite3
from typing import Callable
from urllib.parse import quote

DB_NAME = "finance.db"
FOLDER = os.path.join(os.path.dirname(os.path.abspath(__file__)), "migrations")
OLDEST_SQLITE = (3, 37, 0)          # STRICT tables


class MigrationError(RuntimeError):
    """The database cannot be used, and it was left as it was. The app must not start."""


def connect(path: str) -> sqlite3.Connection:
    """A connection to a database that already exists. Transactions are always explicit."""
    db = sqlite3.connect(f"file:{quote(os.path.abspath(path))}?mode=rw", uri=True, isolation_level=None, timeout=5)
    db.execute("PRAGMA foreign_keys = ON")
    return db


def _scripts(folder):
    """[(version, path)], which must be 1, 2, 3..."""
    found = sorted((int(m.group(1)), p) for p in glob.glob(os.path.join(folder, "*.sql"))
                   if (m := re.match(r"(\d{4})_\w+\.sql$", os.path.basename(p))))
    if not found or [v for v, _ in found] != list(range(1, len(found) + 1)):
        raise MigrationError("The app is damaged: its database migrations are missing or repeated.")
    return found


def migrate(path: str, before_change: Callable[[], object], folder: str = FOLDER) -> int:
    """Create or update the database. `before_change` makes the safety copy of an existing one: if it raises, nothing
    changes. Returns the version."""
    if sqlite3.sqlite_version_info < OLDEST_SQLITE:
        raise MigrationError(f"SQLite {sqlite3.sqlite_version} is too old: 3.37 or newer is needed.")
    scripts = _scripts(folder)
    latest = scripts[-1][0]
    created = not os.path.exists(path)
    if created:
        os.close(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600))      # bank data: only for its owner
    db = None
    try:
        db = connect(path)
        version, = db.execute("PRAGMA user_version").fetchone()
        if version > latest:
            raise MigrationError(f"{DB_NAME} was written by a newer version of the app (database {version}, this app knows up to "
                                 f"{latest}). Update the app, or restore a copy made with this version.")
        if version == latest:
            return version
        empty = db.execute("SELECT count(*) FROM sqlite_master").fetchone() == (0,)
        if version == 0 and not empty:
            raise MigrationError(f"{DB_NAME} is not a database of this app.")
        if not empty:
            before_change()
        _apply(db, [s for s in scripts if s[0] > version])
        return latest
    except sqlite3.Error as ex:
        raise MigrationError(f"{DB_NAME} could not be brought up to date and was left as it was: {ex}") from ex
    finally:
        if db is not None:
            db.close()
        if created and os.path.getsize(path) == 0:
            os.remove(path)


def _apply(db, scripts):
    # Rebuilding a table needs this off, and it cannot change inside a transaction. The result is checked below.
    db.execute("PRAGMA foreign_keys = OFF")
    sql = ["BEGIN IMMEDIATE;"]
    for version, path in scripts:
        with open(path, encoding="utf-8") as f:
            sql += [f.read() + "\n;", f"PRAGMA user_version = {version};"]
    try:
        db.executescript("\n".join(sql))
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise sqlite3.IntegrityError("some rows point to others that do not exist")
        db.execute("COMMIT")
    finally:
        if db.in_transaction:
            db.execute("ROLLBACK")
