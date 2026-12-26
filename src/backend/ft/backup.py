"""Dated copies of the local data, taken before anything is written.

A copy is one `backups/<UTC time>_<kind>.tar.gz` with every JSON file of the data folder (paths relative to it) and
`finance.db`, if there is one, and a note of which of them the app was using. Nothing else is taken, so the login key, uploaded statements and the copies themselves
are never inside. The database is copied with SQLite itself and checked: a plain copy of a file in use can be broken.

Old copies are dropped per kind of operation: many edits in a row only push out other edits, never the copy made
before an import. The first copy of each day is also kept for a while, whatever its kind.
"""
import glob
import os
import re
import sqlite3
import tarfile
from datetime import datetime, timedelta, timezone

from .migrate import DB_NAME, connect

FOLDER = "backups"
LAST_USED = "storage_in_use"        # which storage the data is for (see storage/choice.py)
KEEP_PER_KIND = 10
KEEP_DAYS = 30
_NAME = re.compile(r"(\d{8})T\d{12}Z_([a-z]+)\.tar\.gz")


class BackupError(RuntimeError):
    """No copy could be made: the operation that asked for it must not write."""


def _files(data_dir):
    found = glob.glob(os.path.join(data_dir, "*.json")) + glob.glob(os.path.join(data_dir, "processed", "*.json"))
    found.append(os.path.join(data_dir, LAST_USED))
    return sorted(p for p in found if os.path.isfile(p))


def _anonymous(info):
    info.uid = info.gid = 0
    info.uname = info.gname = ""
    return info


def _copy_database(path, copy):
    """A complete copy even if something is being written, checked before it is trusted."""
    os.close(os.open(copy, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600))
    source = target = None
    try:
        source, target = connect(path), sqlite3.connect(copy, isolation_level=None)
        target.execute("PRAGMA journal_mode = OFF")
        target.execute("PRAGMA synchronous = OFF")          # what has to survive a power cut is the .tar.gz
        source.backup(target)
        said = target.execute("PRAGMA quick_check(1)").fetchone()
        if said != ("ok",):
            raise sqlite3.DatabaseError("the copy of the database is damaged")
    finally:
        for db in (source, target):
            if db is not None:
                db.close()


def list_backups(data_dir: str) -> list:
    """Names of the finished copies, oldest first."""
    try:
        return sorted(n for n in os.listdir(os.path.join(data_dir, FOLDER)) if _NAME.fullmatch(n))
    except FileNotFoundError:
        return []


def make_backup(data_dir: str, kind: str, now: datetime = None):
    """Copy the data and drop old copies. Returns the new name, or None when there is no data yet."""
    now = now or datetime.now(timezone.utc)
    folder = os.path.join(data_dir, FOLDER)
    partial = None
    database, copy = os.path.join(data_dir, DB_NAME), os.path.join(folder, DB_NAME + ".partial")
    try:
        files = [(p, os.path.relpath(p, data_dir)) for p in _files(data_dir)]
        has_database = os.path.exists(database)
        if not has_database and not any(name != LAST_USED for _, name in files):
            return None
        os.makedirs(folder, mode=0o700, exist_ok=True)
        name = f"{now:%Y%m%dT%H%M%S%f}Z_{kind}.tar.gz"
        if not _NAME.fullmatch(name):
            raise ValueError(f"invalid kind {kind!r}")
        if has_database:
            _copy_database(database, copy)
            files.append((copy, DB_NAME))
        path = os.path.join(folder, name)
        partial = path + ".partial"
        with open(os.open(partial, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), "wb") as f:
            with tarfile.open(fileobj=f, mode="w:gz", compresslevel=6) as tar:
                for p, arcname in files:
                    tar.add(p, arcname=arcname, filter=_anonymous)
            f.flush()
            os.fsync(f.fileno())
        os.replace(partial, path)
    except (OSError, tarfile.TarError, sqlite3.Error) as ex:
        if partial:
            _remove(partial)
        raise BackupError("Nothing was changed: the safety copy of your data could not be made "
                          f"({getattr(ex, 'strerror', None) or (str(ex) if isinstance(ex, sqlite3.Error) else type(ex).__name__)}).") from ex
    finally:
        if os.path.exists(copy):
            _remove(copy)
    _rotate(data_dir, name, now)
    return name


def _remove(path):
    try:
        os.remove(path)
    except OSError as ex:             # an extra old copy is no reason to stop the operation
        if not isinstance(ex, FileNotFoundError):
            print(f"could not remove {path}: {ex}")


def _rotate(data_dir, newest, now):
    names = list_backups(data_dir)
    oldest_day = f"{now - timedelta(days=KEEP_DAYS):%Y%m%d}"
    keep, per_kind, first_of_day = {newest}, {}, {}
    for n in names:
        day, kind = _NAME.fullmatch(n).groups()
        per_kind.setdefault(kind, []).append(n)
        if day > oldest_day:
            first_of_day.setdefault(day, n)
    keep.update(first_of_day.values())
    for group in per_kind.values():
        keep.update(group[-KEEP_PER_KIND:])
    for n in names:
        if n not in keep:
            _remove(os.path.join(data_dir, FOLDER, n))
