"""The small statements that the parts of the SQLite storage share."""
import uuid
from datetime import datetime, timezone


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _new_id():
    return uuid.uuid4().hex


def _insert(db, table, **row):
    db.execute(f"INSERT INTO {table} ({', '.join(row)}) VALUES ({', '.join('?' * len(row))})", list(row.values()))


def _update(db, table, key, value, **changes):
    done = db.execute(f"UPDATE {table} SET {', '.join(f'{c} = ?' for c in changes)} WHERE {key} = ?", [*changes.values(), value])
    return done.rowcount


def _one(db, sql, *args):
    return db.execute(sql, args).fetchone()
